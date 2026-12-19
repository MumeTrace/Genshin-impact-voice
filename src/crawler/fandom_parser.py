"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: Fandom 原神 Wiki 角色列表与四语语音解析模块。
@description: 基于 MediaWiki 官方 api.php 接口实现 Fandom 原神 Wiki（genshin-impact.fandom.com）的
             角色分类自动翻页拉取、中/英/日/韩四语语音子页映射、HTML 语音表解析与 .ogg 音频直链规范化。
"""

from __future__ import annotations

import html as html_lib
import json
import re
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from src.core.fetcher import WikiFetcher
from src.core.models import CharacterEntry, VoiceItem, WikiSite
from src.crawler.parser import VoiceParser


class _FandomVoiceHTMLParser(HTMLParser):
    """
    面向 Fandom 原神 Wiki 语音页面 HTML 的流式解析器。

    处理以下站点特征：
    1. 忽略移动端的 ``mobile-only`` 重复标题行，保留桌面端 ``<th>``（含 ``rowspan`` 跨行标题继承）。
    2. 识别 ``wds-tabber`` 标签页，中文页存在简体/繁体双标签页（``Simplified`` / ``Traditional``）时
       自动跳过繁体重复表格，避免音频双倍重复；旅行者页的 ``Aether`` / ``Lumine`` 标签页则全部保留。
    3. 每个 ``<span class="audio-button">`` 仅提取一条规范化后的音频直链，支持单个 ``<td>`` 内包含多条
       战斗语音（如受击、开伞等）。
    4. 提取台词正文时过滤音频按钮内隐藏文本、罗马音/拼音注释（``lang="*-rm"``）与脚注上标 ``<sup>``。
    """

    _AUDIO_EXT_RE = re.compile(r"\.(?:ogg|mp3|wav|m4a)(?:/|$|\?)", re.IGNORECASE)
    _HEADER_TITLES = frozenset(
        {
            "title",
            "title and requirements",
            "details",
            "voice-over",
            "transcript",
            "audio",
        }
    )
    _IGNORED_CATEGORIES = frozenset(
        {
            "contents",
            "navigation",
            "translation notes",
            "change history",
            "gallery",
            "other languages",
            "references",
            "trivia",
            "notes",
            "see also",
        }
    )
    _SIMPLIFIED_TRADITIONAL_LABELS = frozenset({"simplified", "traditional"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.records: list[dict[str, str]] = []

        # 章节标题（h2/h3）状态
        self._current_category: str = "Story"
        self._in_heading: bool = False
        self._heading_edit_depth: int = 0
        self._heading_parts: list[str] = []

        # wds-tabber 状态栈（支持嵌套）
        self._div_stack: list[str] = []
        self._tabber_stack: list[dict[str, object]] = []
        self._in_tab_label: bool = False
        self._tab_label_parts: list[str] = []
        self._skip_tab_depth: int = 0

        # 表格与单元格状态（支持嵌套表格保护）
        self._table_stack: list[dict[str, object]] = []
        self._in_tr: bool = False
        self._tr_mobile_only: bool = False
        self._in_th: bool = False
        self._th_mobile_only: bool = False
        self._th_rowspan: int = 1
        self._th_small_depth: int = 0
        self._th_main_parts: list[str] = []
        self._th_all_parts: list[str] = []

        self._in_td: bool = False
        self._row_title: str = ""
        self._row_has_th: bool = False
        self._row_has_td: bool = False
        self._td_audio_urls: list[str] = []
        self._td_text_parts: list[str] = []

        # 音频按钮与过滤区域深度栈
        self._audio_btn_depth: int = 0
        self._audio_btn_captured: bool = False
        self._rm_skip_depth: int = 0
        self._sup_skip_depth: int = 0
        self._ignored_tag_depth: int = 0

    @staticmethod
    def _parse_classes(attrs_dict: dict[str, Optional[str]]) -> set[str]:
        raw = attrs_dict.get("class") or ""
        return {cls.strip() for cls in raw.split() if cls.strip()}

    @staticmethod
    def _clean_whitespace(text: str) -> str:
        text = text.replace("\u00a0", " ")
        text = re.sub(r"[ \t\r\f\v]+", " ", text)
        text = re.sub(r"\n\s*\n+", "\n", text)
        return text.strip()

    def _current_voice_table(self) -> Optional[dict[str, object]]:
        if not self._table_stack:
            return None
        top = self._table_stack[-1]
        return top if top.get("is_voice_table") else None

    def _should_skip_content(self) -> bool:
        return self._skip_tab_depth > 0 or self._ignored_tag_depth > 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag_lower = tag.lower()
        attrs_dict = {k.lower(): v for k, v in attrs}
        classes = self._parse_classes(attrs_dict)

        if tag_lower in ("script", "style", "noscript"):
            self._ignored_tag_depth += 1
            return

        # 维护 wds-tabber 栈，用于在中文页跳过 Traditional 重复页签
        if tag_lower == "div":
            div_role = "plain"
            if "wds-tabber" in classes:
                div_role = "tabber"
                self._tabber_stack.append({"labels": [], "content_index": 0})
            elif "wds-tabs__tab-label" in classes and self._tabber_stack:
                div_role = "tab_label"
                self._in_tab_label = True
                self._tab_label_parts = []
            elif "wds-tab__content" in classes and self._tabber_stack:
                div_role = "tab_content"
                tabber = self._tabber_stack[-1]
                labels = tabber["labels"]
                idx = int(tabber["content_index"])
                tabber["content_index"] = idx + 1
                normalized_labels = {str(lbl).strip().lower() for lbl in labels}
                current_label = str(labels[idx]).strip().lower() if idx < len(labels) else ""
                is_current = "wds-is-current" in classes
                if (
                    self._SIMPLIFIED_TRADITIONAL_LABELS.issubset(normalized_labels)
                    and (current_label == "traditional" or (not is_current and idx > 0))
                ):
                    div_role = "tab_content_skip"
                    self._skip_tab_depth += 1
            self._div_stack.append(div_role)

        if self._should_skip_content():
            return

        # 章节标题 h2 / h3
        if tag_lower in ("h2", "h3") and not self._table_stack:
            self._in_heading = True
            self._heading_edit_depth = 0
            self._heading_parts = []
            return

        if self._in_heading:
            if "mw-editsection" in classes:
                self._heading_edit_depth += 1
            elif self._heading_edit_depth > 0:
                self._heading_edit_depth += 1
            return

        # 表格跟踪
        if tag_lower == "table":
            is_voice = (
                "wikitable" in classes
                and "navbox" not in classes
                and "navbox-inner" not in classes
                and self._current_category.lower() not in self._IGNORED_CATEGORIES
            )
            self._table_stack.append(
                {
                    "is_voice_table": is_voice,
                    "active_title": "",
                    "remaining_rowspan": 0,
                    "last_title": "",
                }
            )
            return

        table = self._current_voice_table()
        if table is None:
            return

        if tag_lower == "tr":
            self._in_tr = True
            self._tr_mobile_only = "mobile-only" in classes
            self._row_title = ""
            self._row_has_th = False
            self._row_has_td = False
            return

        if not self._in_tr or self._tr_mobile_only:
            return

        if tag_lower == "th" and not self._in_td:
            self._in_th = True
            self._th_mobile_only = "mobile-only" in classes
            self._th_small_depth = 0
            self._th_main_parts = []
            self._th_all_parts = []
            raw_rowspan = attrs_dict.get("rowspan") or "1"
            try:
                self._th_rowspan = max(1, int(raw_rowspan))
            except ValueError:
                self._th_rowspan = 1
            return

        if self._in_th:
            if tag_lower in ("small", "sup"):
                self._th_small_depth += 1
            elif tag_lower == "br":
                self._th_all_parts.append(" ")
                if self._th_small_depth == 0:
                    self._th_main_parts.append(" ")
            return

        if tag_lower == "td" and not self._in_th:
            self._in_td = True
            self._row_has_td = True
            self._td_audio_urls = []
            self._td_text_parts = []
            self._audio_btn_depth = 0
            self._audio_btn_captured = False
            self._rm_skip_depth = 0
            self._sup_skip_depth = 0
            return

        if self._in_td:
            self._handle_td_starttag(tag_lower, attrs_dict, classes)

    def _handle_td_starttag(
        self,
        tag_lower: str,
        attrs_dict: dict[str, Optional[str]],
        classes: set[str],
    ) -> None:
        # 追踪 audio-button 容器：每个按钮仅提取一条音频直链，且忽略其内部占位文本
        if self._audio_btn_depth > 0:
            self._audio_btn_depth += 1
            if not self._audio_btn_captured:
                candidate = self._extract_audio_url_from_tag(tag_lower, attrs_dict)
                if candidate:
                    self._td_audio_urls.append(candidate)
                    self._audio_btn_captured = True
            return

        if tag_lower == "span" and "audio-button" in classes:
            self._audio_btn_depth = 1
            self._audio_btn_captured = False
            return

        # 兼容无 audio-button 包裹的独立 <audio> / <source> / <a class="internal">
        candidate = self._extract_audio_url_from_tag(tag_lower, attrs_dict)
        if candidate:
            self._td_audio_urls.append(candidate)
            if tag_lower in ("audio", "a"):
                self._audio_btn_depth = 1
                self._audio_btn_captured = True
            return

        # 过滤拼音 / 罗马音（lang="zh-rm" / "ja-rm" / "ko-rm"）
        lang_attr = (attrs_dict.get("lang") or "").strip().lower()
        if self._rm_skip_depth > 0:
            self._rm_skip_depth += 1
            return
        if lang_attr.endswith("-rm"):
            self._rm_skip_depth = 1
            return

        # 过滤脚注上标 <sup>
        if self._sup_skip_depth > 0:
            self._sup_skip_depth += 1
            return
        if tag_lower == "sup":
            self._sup_skip_depth = 1
            return

        if tag_lower == "br":
            self._td_text_parts.append("\n")
        elif tag_lower in ("p", "div", "li") and self._td_text_parts:
            self._td_text_parts.append(" ")

    def _extract_audio_url_from_tag(
        self,
        tag_lower: str,
        attrs_dict: dict[str, Optional[str]],
    ) -> Optional[str]:
        raw_url: Optional[str] = None
        if tag_lower == "a":
            href = attrs_dict.get("href") or ""
            if self._is_direct_audio_url(href):
                raw_url = href
        elif tag_lower in ("audio", "source"):
            for attr_name in ("data-src", "src"):
                val = attrs_dict.get(attr_name) or ""
                if self._is_direct_audio_url(val):
                    raw_url = val
                    break
        if not raw_url:
            return None
        return FandomParser.clean_audio_url(raw_url)

    def _is_direct_audio_url(self, url: str) -> bool:
        cleaned = url.strip()
        if not cleaned:
            return False
        if not (cleaned.startswith("http://") or cleaned.startswith("https://") or cleaned.startswith("//")):
            return False
        # 排除指向 Wiki 文件介绍页（/wiki/File:...）而非真实媒体直链的链接
        if "/wiki/File:" in cleaned or "/wiki/Media:" in cleaned:
            return False
        return bool(self._AUDIO_EXT_RE.search(cleaned))

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()

        if tag_lower in ("script", "style", "noscript"):
            if self._ignored_tag_depth > 0:
                self._ignored_tag_depth -= 1
            return

        if tag_lower == "div" and self._div_stack:
            role = self._div_stack.pop()
            if role == "tab_label":
                self._in_tab_label = False
                if self._tabber_stack:
                    label = self._clean_whitespace("".join(self._tab_label_parts))
                    self._tabber_stack[-1]["labels"].append(label)
                self._tab_label_parts = []
            elif role == "tab_content_skip":
                if self._skip_tab_depth > 0:
                    self._skip_tab_depth -= 1
            elif role == "tabber":
                if self._tabber_stack:
                    self._tabber_stack.pop()
            return

        if self._should_skip_content():
            return

        if self._in_heading:
            if tag_lower in ("h2", "h3"):
                heading = self._clean_whitespace("".join(self._heading_parts))
                heading = re.sub(r"\[\s*(?:edit)?\s*\]$", "", heading, flags=re.IGNORECASE).strip()
                if heading and heading not in ("&nsbp;", "&nbsp;"):
                    self._current_category = heading
                self._in_heading = False
                self._heading_edit_depth = 0
                self._heading_parts = []
            elif self._heading_edit_depth > 0:
                self._heading_edit_depth -= 1
            return

        if tag_lower == "table" and self._table_stack:
            self._table_stack.pop()
            self._in_tr = False
            self._in_th = False
            self._in_td = False
            return

        table = self._current_voice_table()
        if table is None:
            return

        if tag_lower == "th" and self._in_th:
            if not self._th_mobile_only:
                main_title = self._clean_whitespace("".join(self._th_main_parts))
                full_title = self._clean_whitespace("".join(self._th_all_parts))
                candidate = main_title or full_title
                if candidate and candidate.lower() not in self._HEADER_TITLES:
                    self._row_title = candidate
                    self._row_has_th = True
                    table["active_title"] = candidate
                    table["last_title"] = candidate
                    table["remaining_rowspan"] = max(0, self._th_rowspan - 1)
            self._in_th = False
            self._th_mobile_only = False
            self._th_small_depth = 0
            return

        if self._in_th and tag_lower in ("small", "sup") and self._th_small_depth > 0:
            self._th_small_depth -= 1
            return

        if tag_lower == "td" and self._in_td:
            self._finalize_td(table)
            self._in_td = False
            self._audio_btn_depth = 0
            self._audio_btn_captured = False
            self._rm_skip_depth = 0
            self._sup_skip_depth = 0
            return

        if self._in_td:
            if self._audio_btn_depth > 0:
                self._audio_btn_depth -= 1
                if self._audio_btn_depth == 0:
                    self._audio_btn_captured = False
            elif self._rm_skip_depth > 0:
                self._rm_skip_depth -= 1
            elif self._sup_skip_depth > 0:
                self._sup_skip_depth -= 1
            return

        if tag_lower == "tr" and self._in_tr:
            if not self._tr_mobile_only and self._row_has_td and not self._row_has_th:
                remaining = int(table["remaining_rowspan"])
                if remaining > 0:
                    table["remaining_rowspan"] = remaining - 1
            self._in_tr = False
            self._tr_mobile_only = False

    def _finalize_td(self, table: dict[str, object]) -> None:
        if not self._td_audio_urls:
            return

        if self._row_title:
            title = self._row_title
        elif int(table["remaining_rowspan"]) > 0 and table["active_title"]:
            title = str(table["active_title"])
        elif table["last_title"]:
            title = str(table["last_title"])
        else:
            title = "Voice"

        text = self._clean_whitespace("".join(self._td_text_parts))
        for audio_url in self._td_audio_urls:
            self.records.append(
                {
                    "category": self._current_category or "Story",
                    "title": title,
                    "text": text,
                    "audio_url": audio_url,
                }
            )

    def handle_data(self, data: str) -> None:
        if self._in_tab_label:
            self._tab_label_parts.append(data)
            return

        if self._should_skip_content():
            return

        if self._in_heading:
            if self._heading_edit_depth == 0:
                self._heading_parts.append(data)
            return

        if self._in_th and not self._th_mobile_only:
            self._th_all_parts.append(data)
            if self._th_small_depth == 0:
                self._th_main_parts.append(data)
            return

        if self._in_td:
            if self._audio_btn_depth > 0 or self._rm_skip_depth > 0 or self._sup_skip_depth > 0:
                return
            self._td_text_parts.append(data)


class FandomParser(VoiceParser):
    """
    Fandom 原神 Wiki（genshin-impact.fandom.com）专用解析器。

    提供 MediaWiki ``api.php`` 角色列表分页拉取、中/英/日/韩四语语音子页映射、
    语音表格与 ``.ogg`` 音频直链提取，以及防热链请求头构造。
    """

    BASE_URL: str = "https://genshin-impact.fandom.com"
    API_PATH: str = "/api.php"
    DEFAULT_CATEGORY: str = "Category:Character_Voice-Overs"
    DEFAULT_CMLIMIT: int = 500
    MAX_PAGINATION_PAGES: int = 50

    LANGUAGE_SUBPAGE_SUFFIX: dict[str, str] = {
        "en": "",
        "zh": "/Chinese",
        "ja": "/Japanese",
        "ko": "/Korean",
    }

    _REVISION_SUFFIX_RE = re.compile(r"/revision/latest(?:/[^?]*)?(?:\?.*)?$", re.IGNORECASE)
    _VOICE_SUBPAGE_RE = re.compile(r"/Voice-Overs(?:/.*)?$", re.IGNORECASE)
    _HTML_VOICE_LINK_RE = re.compile(r'href="/wiki/([^"#?]+/Voice-Overs(?:/[^"#?]*)?)"', re.IGNORECASE)
    _INVALID_FS_CHARS_RE = re.compile(r'[\\/:*?"<>|]+')

    def get_request_headers(self) -> dict[str, str]:
        """
        返回访问 Fandom API 及下载 ``static.wikia.nocookie.net`` 音频所需的 HTTP 请求头。

        @note: Fandom 静态资源 CDN（Varnish）会校验 ``Referer``，缺失时下载 ``.ogg`` 将返回 HTTP 403。
        @return: HTTP 请求头字典。
        @rtype: dict[str, str]
        """
        return {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": f"{self.BASE_URL}/",
            "Accept": "application/json, text/html;q=0.9, */*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
        }

    @classmethod
    def _resolve_origin(cls, site_or_url: WikiSite | str = "") -> str:
        """
        从 WikiSite 或 URL 中提取站点协议与域名部分，缺省回退至官方 Fandom 域名。

        @param site_or_url: WikiSite 对象或站点 URL。
        @type site_or_url: WikiSite | str
        @return: 形如 ``https://genshin-impact.fandom.com`` 的站点根地址。
        @rtype: str
        """
        raw = site_or_url.url if isinstance(site_or_url, WikiSite) else str(site_or_url or "")
        raw = raw.strip()
        if not raw:
            return cls.BASE_URL
        parts = urlsplit(raw)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
        return cls.BASE_URL

    def get_character_list_url(
        self,
        site_url: WikiSite | str = "",
        cmcontinue: Optional[str] = None,
    ) -> str:
        """
        构造用于查询角色语音分类的 MediaWiki ``api.php`` 请求 URL。

        同时兼容 ``VoiceParser.get_character_list_url(site: WikiSite)`` 与直接传入 URL 字符串。

        @param site_url: 站点 URL 字符串或 WikiSite 对象，默认使用 Fandom 主站地址。
        @type site_url: WikiSite | str
        @param cmcontinue: 可选的 MediaWiki 分页续传游标。
        @type cmcontinue: Optional[str]
        @return: 完整的 MediaWiki categorymembers API URL。
        @rtype: str
        """
        origin = self._resolve_origin(site_url)
        params: dict[str, str] = {
            "action": "query",
            "list": "categorymembers",
            "cmtitle": self.DEFAULT_CATEGORY,
            "cmlimit": str(self.DEFAULT_CMLIMIT),
            "cmnamespace": "0",
            "format": "json",
        }
        if cmcontinue:
            params["cmcontinue"] = cmcontinue
        return f"{origin}{self.API_PATH}?{urlencode(params)}"

    @staticmethod
    def extract_cmcontinue(content: str) -> Optional[str]:
        """
        从 MediaWiki ``api.php`` JSON 响应中提取 ``continue.cmcontinue`` 分页游标。

        @param content: API 返回的原始响应文本。
        @type content: str
        @return: 下一页游标字符串；无后续分页或非 JSON 响应时返回 None。
        @rtype: Optional[str]
        """
        stripped = content.strip()
        if not stripped.startswith("{"):
            return None
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            return None
        if not isinstance(payload, dict):
            return None
        cont = payload.get("continue")
        if isinstance(cont, dict):
            token = cont.get("cmcontinue")
            if isinstance(token, str) and token:
                return token
        return None

    def extract_next_page_url(
        self,
        content: str,
        site: WikiSite | str = "",
    ) -> Optional[str]:
        """
        若当前角色列表响应包含 ``cmcontinue``，返回下一页请求 URL；否则返回 None。

        @param content: 当前页 API 响应文本。
        @type content: str
        @param site: 目标站点配置或 URL。
        @type site: WikiSite | str
        @return: 下一页 API URL 或 None。
        @rtype: Optional[str]
        """
        token = self.extract_cmcontinue(content)
        if not token:
            return None
        return self.get_character_list_url(site, cmcontinue=token)

    @classmethod
    def _build_character_wiki_url(cls, character_name: str, origin: str = "") -> str:
        """
        将角色显示名转换为标准 Fandom 英文语音页 URL（安全百分号编码）。

        @param character_name: 角色名称（如 ``Hu Tao``）。
        @type character_name: str
        @param origin: 站点根地址，缺省使用 ``BASE_URL``。
        @type origin: str
        @return: 规范化后的 ``/wiki/<Encoded>/Voice-Overs`` URL。
        @rtype: str
        """
        base = origin or cls.BASE_URL
        slug = character_name.strip().replace(" ", "_")
        encoded = quote(slug, safe="/:_()-.")
        return f"{base}/wiki/{encoded}/Voice-Overs"

    @classmethod
    def _extract_character_name_from_title(cls, page_title: str) -> str:
        """
        从 MediaWiki 页面标题提取规范角色名。

        例如 ``Hu Tao/Voice-Overs/Chinese`` -> ``Hu Tao``，``Amber`` -> ``Amber``。

        @param page_title: MediaWiki 原始页面标题。
        @type page_title: str
        @return: 清洗后的角色名称；无效标题返回空字符串。
        @rtype: str
        """
        cleaned = page_title.strip().replace("_", " ")
        if not cleaned or cleaned.startswith("Category:") or cleaned.startswith("Template:"):
            return ""
        base_name = cls._VOICE_SUBPAGE_RE.sub("", cleaned).strip()
        # 若仍含额外子页斜杠（例如非标准子页），仅取首段角色名
        if "/" in base_name:
            base_name = base_name.split("/", 1)[0].strip()
        return base_name

    def parse_character_list(
        self,
        html: str,
        site_name: str = "Fandom",
    ) -> list[CharacterEntry]:
        """
        解析 Fandom 角色列表响应（支持 MediaWiki API JSON 与分类页面 HTML 回退）。

        @param html: MediaWiki ``categorymembers`` JSON 响应或分类页 HTML 原文。
        @type html: str
        @param site_name: 所属 Wiki 站点名称，默认为 ``Fandom``。
        @type site_name: str
        @return: 去重后的 CharacterEntry 列表。
        @rtype: list[CharacterEntry]
        @raise RuntimeError: 当 MediaWiki API 返回 error 字段时抛出。
        """
        stripped = (html or "").strip()
        if not stripped:
            return []

        names: list[str] = []
        if stripped.startswith("{"):
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                payload = None
            if isinstance(payload, dict):
                if "error" in payload:
                    err = payload["error"]
                    code = err.get("code", "unknown") if isinstance(err, dict) else "unknown"
                    info = err.get("info", str(err)) if isinstance(err, dict) else str(err)
                    raise RuntimeError(f"Fandom API 返回错误 ({code}): {info}")
                members = payload.get("query", {}).get("categorymembers", [])
                if isinstance(members, list):
                    for member in members:
                        if not isinstance(member, dict):
                            continue
                        raw_title = str(member.get("title") or "")
                        name = self._extract_character_name_from_title(raw_title)
                        if name:
                            names.append(name)
        else:
            for match in self._HTML_VOICE_LINK_RE.finditer(stripped):
                decoded = unquote(match.group(1))
                name = self._extract_character_name_from_title(decoded)
                if name:
                    names.append(name)

        entries: list[CharacterEntry] = []
        seen: set[str] = set()
        for name in names:
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            entries.append(
                CharacterEntry(
                    name=name,
                    url=self._build_character_wiki_url(name),
                    site_name=site_name,
                )
            )
        return entries

    def fetch_character_list(
        self,
        fetcher: WikiFetcher,
        site: WikiSite,
    ) -> list[CharacterEntry]:
        """
        自动处理 MediaWiki ``cmcontinue`` 翻页并拉取 Fandom 完整角色列表。

        @param fetcher: HTTP 页面抓取器实例。
        @type fetcher: WikiFetcher
        @param site: 目标 Fandom WikiSite 配置对象。
        @type site: WikiSite
        @return: 合并去重后的全部角色条目列表。
        @rtype: list[CharacterEntry]
        """
        origin = self._resolve_origin(site)
        headers = self.get_request_headers()
        next_url: Optional[str] = self.get_character_list_url(site)
        seen_tokens: set[str] = set()
        seen_names: set[str] = set()
        results: list[CharacterEntry] = []

        for _ in range(self.MAX_PAGINATION_PAGES):
            if not next_url:
                break
            raw_response = fetcher.fetch_html(next_url, headers=headers)
            page_entries = self.parse_character_list(raw_response, site_name=site.name)
            for entry in page_entries:
                key = entry.name.casefold()
                if key in seen_names:
                    continue
                seen_names.add(key)
                if origin != self.BASE_URL:
                    entry = CharacterEntry(
                        name=entry.name,
                        url=self._build_character_wiki_url(entry.name, origin=origin),
                        site_name=entry.site_name,
                    )
                results.append(entry)

            token = self.extract_cmcontinue(raw_response)
            if not token or token in seen_tokens:
                break
            seen_tokens.add(token)
            next_url = self.get_character_list_url(site, cmcontinue=token)

        return results

    @classmethod
    def build_voice_page_title(
        cls,
        character_or_url: str,
        language: str = "en",
    ) -> str:
        """
        根据角色名或角色页面 URL 构造对应语言（en/zh/ja/ko）的 Fandom 语音子页标题。

        映射规律（经实测验证）：
        - ``en`` -> ``<Character>/Voice-Overs``
        - ``zh`` -> ``<Character>/Voice-Overs/Chinese``
        - ``ja`` -> ``<Character>/Voice-Overs/Japanese``
        - ``ko`` -> ``<Character>/Voice-Overs/Korean``

        @param character_or_url: 角色名（如 ``Hu Tao``）或角色 Fandom URL。
        @type character_or_url: str
        @param language: 配音语言代码（``en`` / ``zh`` / ``ja`` / ``ko``）。
        @type language: str
        @return: 适用于 MediaWiki ``action=parse&page=...`` 的页面标题。
        @rtype: str
        @raise ValueError: 当语言代码不受支持或角色标识为空时抛出。
        """
        lang = (language or "").strip().lower()
        if lang not in cls.LANGUAGE_SUBPAGE_SUFFIX:
            supported = ", ".join(cls.LANGUAGE_SUBPAGE_SUFFIX.keys())
            raise ValueError(f"不支持的 Fandom 配音语言: {language}，可选值为: {supported}")

        raw = (character_or_url or "").strip()
        base_title = ""
        if raw.startswith("http://") or raw.startswith("https://"):
            parts = urlsplit(raw)
            query_page = parse_qs(parts.query).get("page", [""])[0]
            if query_page:
                base_title = unquote(query_page).strip()
            elif "/wiki/" in parts.path:
                wiki_part = parts.path.split("/wiki/", 1)[1]
                base_title = unquote(wiki_part).strip()
        else:
            base_title = raw

        base_title = cls._VOICE_SUBPAGE_RE.sub("", base_title).strip("/")
        if not base_title:
            raise ValueError("无法从输入中提取有效的角色页面标题。")

        normalized_base = base_title.replace(" ", "_")
        return f"{normalized_base}/Voice-Overs{cls.LANGUAGE_SUBPAGE_SUFFIX[lang]}"

    def build_voice_api_url(
        self,
        character_or_url: str,
        language: str = "en",
        base_url: str = "",
    ) -> str:
        """
        构造拉取指定角色及语言语音子页 HTML 的 MediaWiki ``action=parse`` API URL。

        @param character_or_url: 角色名或角色页面 URL。
        @type character_or_url: str
        @param language: 配音语言代码（``en`` / ``zh`` / ``ja`` / ``ko``）。
        @type language: str
        @param base_url: 可选的站点根 URL（用于自定义镜像或测试站点）。
        @type base_url: str
        @return: 完整的 MediaWiki ``action=parse`` 请求 URL。
        @rtype: str
        """
        origin = self._resolve_origin(base_url or (character_or_url if character_or_url.startswith("http") else ""))
        page_title = self.build_voice_page_title(character_or_url, language=language)
        params = {
            "action": "parse",
            "page": page_title,
            "prop": "text",
            "format": "json",
        }
        return f"{origin}{self.API_PATH}?{urlencode(params)}"

    @classmethod
    def clean_audio_url(cls, url: str) -> str:
        """
        规范化 Fandom ``static.wikia.nocookie.net`` 音频直链。

        处理内容：
        - 还原 HTML 实体（如 ``&amp;``）；
        - 补全协议相对链接（``//static.wikia.nocookie.net/...`` -> ``https://...``）；
        - 去除 ``/revision/latest?cb=...`` 后缀，保留可直接下载且以 ``.ogg`` 结尾的纯净直链，
          以便 ``AudioDownloader`` 准确识别文件扩展名并去重。

        @param url: 原始音频 URL。
        @type url: str
        @return: 清洗后的音频直链。
        @rtype: str
        """
        cleaned = html_lib.unescape((url or "").strip())
        if cleaned.startswith("//"):
            cleaned = f"https:{cleaned}"
        cleaned = cls._REVISION_SUFFIX_RE.sub("", cleaned)
        return cleaned

    @staticmethod
    def _unwrap_parse_html(raw_content: str) -> str:
        """
        若输入为 MediaWiki ``action=parse`` JSON 响应则解包其 ``parse.text["*"]`` 字段；
        若为原始 HTML 字符串则直接返回。

        @param raw_content: API JSON 文本或页面 HTML 原文。
        @type raw_content: str
        @return: 解包后的 HTML 字符串。
        @rtype: str
        @raise RuntimeError: 当 MediaWiki API 返回 error 字段时抛出。
        """
        stripped = (raw_content or "").strip()
        if not stripped:
            return ""
        if stripped.startswith("{"):
            try:
                payload = json.loads(stripped)
            except json.JSONDecodeError:
                return raw_content
            if isinstance(payload, dict):
                if "error" in payload:
                    err = payload["error"]
                    code = err.get("code", "unknown") if isinstance(err, dict) else "unknown"
                    info = err.get("info", str(err)) if isinstance(err, dict) else str(err)
                    raise RuntimeError(f"Fandom 语音页面请求失败 ({code}): {info}")
                parse_obj = payload.get("parse")
                if isinstance(parse_obj, dict):
                    text_obj = parse_obj.get("text")
                    if isinstance(text_obj, dict) and isinstance(text_obj.get("*"), str):
                        return text_obj["*"]
                    if isinstance(text_obj, str):
                        return text_obj
        return raw_content

    @classmethod
    def _normalize_title_key(cls, title: str) -> str:
        """
        计算与文件系统安全文件名一致的归一化键，用于检测重名标题冲突。

        @param title: 语音标题。
        @type title: str
        @return: 小写化、非法路径字符替换后的比较键。
        @rtype: str
        """
        sanitized = cls._INVALID_FS_CHARS_RE.sub("_", title).strip() or "untitled"
        return sanitized.casefold()

    @classmethod
    def _disambiguate_titles(cls, items: list[VoiceItem]) -> list[VoiceItem]:
        """
        对同角色同语言下重名（或清洗为文件名后冲突）的语音标题追加 ``(1)``、``(2)`` 编号，
        防止下载落盘时发生覆盖。

        @param items: 原始 VoiceItem 列表。
        @type items: list[VoiceItem]
        @return: 标题唯一化后的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        """
        counts: dict[str, int] = {}
        for item in items:
            key = cls._normalize_title_key(item.title)
            counts[key] = counts.get(key, 0) + 1

        used_keys: set[str] = set()
        seq_map: dict[str, int] = {}
        for item in items:
            base_title = item.title.strip() or "Voice"
            key = cls._normalize_title_key(base_title)
            if counts.get(key, 0) > 1 or key in used_keys:
                seq = seq_map.get(key, 0) + 1
                candidate = f"{base_title} ({seq})"
                while cls._normalize_title_key(candidate) in used_keys:
                    seq += 1
                    candidate = f"{base_title} ({seq})"
                seq_map[key] = seq
                item.title = candidate
                used_keys.add(cls._normalize_title_key(candidate))
            else:
                item.title = base_title
                used_keys.add(key)
        return items

    def parse_voice_list(
        self,
        html: str,
        character: str,
        language: str = "en",
    ) -> list[VoiceItem]:
        """
        解析 Fandom 角色语音页面 HTML（或 ``action=parse`` JSON）并输出结构化语音列表。

        @param html: 抓取到的页面 HTML 或 MediaWiki ``action=parse`` JSON 文本。
        @type html: str
        @param character: 角色名称。
        @type character: str
        @param language: 配音语言标识（``en`` / ``zh`` / ``ja`` / ``ko``），默认为 ``en``。
        @type language: str
        @return: 去重且标题唯一化的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        """
        unwrapped_html = self._unwrap_parse_html(html)
        if not unwrapped_html:
            return []

        lang_code = (language or "en").strip().lower()
        parser = _FandomVoiceHTMLParser()
        parser.feed(unwrapped_html)
        parser.close()

        items: list[VoiceItem] = []
        seen_urls: set[str] = set()
        for record in parser.records:
            audio_url = record["audio_url"]
            if not audio_url or audio_url in seen_urls:
                continue
            seen_urls.add(audio_url)
            items.append(
                VoiceItem(
                    character=character,
                    language=lang_code,
                    category=record["category"],
                    title=record["title"],
                    text=record["text"],
                    audio_url=audio_url,
                )
            )

        return self._disambiguate_titles(items)

    def fetch_voice_list(
        self,
        fetcher: WikiFetcher,
        entry: CharacterEntry,
        language: str = "zh",
    ) -> list[VoiceItem]:
        """
        根据角色条目与目标语言拉取对应 Fandom 语音子页并解析为 VoiceItem 列表。

        @param fetcher: HTTP 页面抓取器实例。
        @type fetcher: WikiFetcher
        @param entry: 目标角色条目。
        @type entry: CharacterEntry
        @param language: 配音语言代码（``zh`` / ``en`` / ``ja`` / ``ko``），默认为 ``zh``。
        @type language: str
        @return: 解析得到的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        @raise ValueError: 当传入不支持的语言代码时抛出。
        @raise RuntimeError: 当目标语言语音子页不存在或请求失败时抛出。
        """
        source = entry.url if entry.url and "/wiki/" in entry.url else entry.name
        base_url = entry.url if entry.url and entry.url.startswith("http") else ""
        api_url = self.build_voice_api_url(source, language=language, base_url=base_url)
        raw_response = fetcher.fetch_html(api_url, headers=self.get_request_headers())
        return self.parse_voice_list(raw_response, character=entry.name, language=language)
