"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: 米游社观测枢原神角色列表与语音解析模块。
@description: 负责对接米游社观测枢（baike.mihoyo.com/ys/obc/）后台 JSON 接口，动态拉取角色列表、解析中/英/日/韩四语角色语音与音频直链，同时兼容新版 HoYoWiki wapi（entry_page）与旧版 blackboard（content/info）两种详情结构。
"""

import html
import json
import re
from html.parser import HTMLParser
from typing import Any, Optional
from urllib.parse import parse_qs, unquote, urlparse

from src.core.fetcher import DEFAULT_USER_AGENT, WikiFetcher
from src.core.models import SUPPORTED_LANGUAGES, CharacterEntry, VoiceItem, WikiSite
from src.crawler.parser import VoiceParser

MIYOUSHE_OBC_HOME_URL = "https://baike.mihoyo.com/ys/obc/"
MIYOUSHE_OBC_ORIGIN = "https://baike.mihoyo.com"
MIYOUSHE_CHARACTER_CHANNEL_ID = 25
MIYOUSHE_CHARACTER_LIST_API = (
    "https://api-takumi-static.mihoyo.com/common/blackboard/ys_obc/v1/"
    f"home/content/list?app_sn=ys_obc&channel_id={MIYOUSHE_CHARACTER_CHANNEL_ID}"
)
MIYOUSHE_ENTRY_PAGE_API_TEMPLATE = (
    "https://api-takumi-static.mihoyo.com/hoyowiki/genshin/wapi/"
    "entry_page?entry_page_id={content_id}"
)
MIYOUSHE_LEGACY_CONTENT_INFO_API_TEMPLATE = (
    "https://api-takumi-static.mihoyo.com/common/blackboard/ys_obc/v1/"
    "content/info?app_sn=ys_obc&content_id={content_id}"
)

# 观测枢配音标签名到项目标准语言代码的映射
LANGUAGE_TAB_ALIASES: dict[str, tuple[str, ...]] = {
    "zh": ("汉语", "中文", "中配", "汉语语音", "中文语音", "zh", "zh-cn", "cn"),
    "ja": ("日语", "日文", "日配", "日语语音", "日文语音", "ja", "jp"),
    "en": ("英语", "英文", "英配", "英语语音", "英文语音", "en", "en-us"),
    "ko": ("韩语", "韩文", "韩配", "韩语语音", "韩文语音", "ko", "kr"),
}

_TAB_ALIAS_TO_CODE: dict[str, str] = {
    alias.lower(): code
    for code, aliases in LANGUAGE_TAB_ALIASES.items()
    for alias in aliases
}

# 用于根据观测枢单表语音标题归类「战斗」与「资料」
COMBAT_VOICE_PREFIXES: tuple[str, ...] = (
    "元素战技",
    "元素爆发",
    "冲刺",
    "打开风之翼",
    "打开宝箱",
    "生命值低",
    "同伴生命值低",
    "倒下",
    "重受击",
    "普通受击",
    "轻受击",
    "受击",
    "加入队伍",
    "跳跃",
    "攀爬",
    "普通攻击",
    "重击",
    "下落攻击",
)

_FILENAME_UNSAFE_RE = re.compile(r'[\\/:*?"<>|]+')
_DATA_ATTR_RE = re.compile(r'data-data="([^"]+)"')
_OBC_DETAIL_PATH_ID_RE = re.compile(r"/content/(\d+)(?:/detail)?")


class _TextCleaner(HTMLParser):
    """
    基于标准库 HTMLParser 的轻量 HTML 文本提取器，用于剥离富文本标签并保留合理换行。
    """

    _BLOCK_TAGS = {"br", "p", "div", "li", "tr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag.lower() == "br":
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() in self._BLOCK_TAGS and tag.lower() != "br":
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        self._parts.append(data)

    def get_text(self) -> str:
        raw = "".join(self._parts)
        raw = raw.replace("\r\n", "\n").replace("\r", "\n")
        lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in raw.split("\n")]
        cleaned_lines = [line for line in lines if line]
        return "\n".join(cleaned_lines)


class _LegacyVoiceHtmlParser(HTMLParser):
    """
    兜底解析旧版 blackboard/content/info 返回的渲染态 voiceTab HTML。
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tab_names: dict[str, str] = {}
        self.tab_rows: dict[str, list[dict[str, str]]] = {}
        self._in_switch_btn = False
        self._btn_index: Optional[str] = None
        self._btn_buf: list[str] = []

        self._in_switch_item = False
        self._item_index: Optional[str] = None
        self._item_depth = 0
        self._in_mobile_table = False
        self._table_depth = 0

        self._in_title_span = False
        self._title_buf: list[str] = []
        self._in_bottom_td = False
        self._bottom_buf: list[str] = []
        self._current_row: Optional[dict[str, str]] = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        attr_map = {k: (v or "") for k, v in attrs}
        cls = attr_map.get("class", "")
        target = attr_map.get("data-target", "")

        if tag == "li" and target == "voiceTab.attr" and "obc-tmpl__switch-btn" in cls:
            self._in_switch_btn = True
            self._btn_index = attr_map.get("data-index")
            self._btn_buf = []
            return

        if tag == "li" and target == "voiceTab.attr" and "obc-tmpl__switch-item" in cls:
            self._in_switch_item = True
            self._item_index = attr_map.get("data-index")
            self._item_depth = 1
            if self._item_index is not None:
                self.tab_rows.setdefault(self._item_index, [])
            return

        if self._in_switch_item:
            if tag == "li":
                self._item_depth += 1
            if tag == "table" and "obc-tmpl-character__voice-mobile" in cls:
                self._in_mobile_table = True
                self._table_depth = 1
                return
            if self._in_mobile_table:
                if tag == "table":
                    self._table_depth += 1
                elif tag == "source":
                    src = attr_map.get("src", "").strip()
                    if src:
                        self._current_row = {"name": "", "content": "", "audio_url": src}
                elif tag == "span" and "obc-tmpl-character__voice-content" in cls:
                    self._in_title_span = True
                    self._title_buf = []
                elif tag == "td" and "obc-tmpl-character__voice-bottom" in cls:
                    self._in_bottom_td = True
                    self._bottom_buf = []
                elif tag == "br" and self._in_bottom_td:
                    self._bottom_buf.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self._in_switch_btn and tag == "li":
            if self._btn_index is not None:
                self.tab_names[self._btn_index] = "".join(self._btn_buf).strip()
            self._in_switch_btn = False
            self._btn_index = None
            return

        if self._in_mobile_table:
            if self._in_title_span and tag == "span":
                if self._current_row is not None:
                    self._current_row["name"] = "".join(self._title_buf).strip()
                self._in_title_span = False
            elif self._in_bottom_td and tag == "td":
                if self._current_row is not None and self._item_index is not None:
                    self._current_row["content"] = "".join(self._bottom_buf).strip()
                    self.tab_rows.setdefault(self._item_index, []).append(self._current_row)
                    self._current_row = None
                self._in_bottom_td = False
            elif tag == "table":
                self._table_depth -= 1
                if self._table_depth <= 0:
                    self._in_mobile_table = False

        if self._in_switch_item and tag == "li":
            self._item_depth -= 1
            if self._item_depth <= 0:
                self._in_switch_item = False
                self._item_index = None

    def handle_data(self, data: str) -> None:
        if self._in_switch_btn:
            self._btn_buf.append(data)
        elif self._in_title_span:
            self._title_buf.append(data)
        elif self._in_bottom_td:
            self._bottom_buf.append(data)


class MiyousheParser(VoiceParser):
    """
    米游社观测枢（https://baike.mihoyo.com/ys/obc/）角色列表与语音解析器。

    @note: 角色列表通过 blackboard `home/content/list`（channel_id=25）一次性获取；
           角色详情优先通过 HoYoWiki `entry_page` 接口拉取（全量兼容新旧角色词条，
           而旧版 `blackboard/v1/content/info` 对 content_id >= 500000 的新角色会返回 retcode=-2010）。
    """

    def get_request_headers(self) -> dict[str, str]:
        """
        返回请求米游社观测枢接口与音频 CDN 建议携带的 HTTP 请求头。

        @return: 请求头字典。
        @rtype: dict[str, str]
        """
        return {
            "User-Agent": DEFAULT_USER_AGENT,
            "Referer": MIYOUSHE_OBC_HOME_URL,
            "Origin": MIYOUSHE_OBC_ORIGIN,
            "Accept": "application/json, text/plain, */*",
        }

    def get_character_list_url(self, site_url: WikiSite | str = "") -> str:
        """
        返回米游社观测枢角色列表 JSON 接口 URL。

        @param site_url: 站点配置对象或站点 URL 字符串（可选，保留以兼容基类与调度层调用）。
        @type site_url: WikiSite | str
        @return: 观测枢角色频道（channel_id=25）JSON 接口完整 URL。
        @rtype: str
        """
        _ = site_url
        return MIYOUSHE_CHARACTER_LIST_API

    @staticmethod
    def extract_content_id(url_or_id: str) -> Optional[str]:
        """
        从词条 ID、观测枢网页 URL 或接口 URL 中提取纯数字词条 ID。

        @param url_or_id: 词条 ID 或相关 URL 字符串。
        @type url_or_id: str
        @return: 提取出的数字 ID 字符串；无法提取时返回 None。
        @rtype: Optional[str]
        """
        raw = str(url_or_id).strip()
        if not raw:
            return None
        if raw.isdigit():
            return raw

        parsed = urlparse(raw)
        query = parse_qs(parsed.query)
        for key in ("entry_page_id", "content_id"):
            values = query.get(key)
            if values and values[0].strip().isdigit():
                return values[0].strip()

        match = _OBC_DETAIL_PATH_ID_RE.search(parsed.path)
        if match:
            return match.group(1)
        return None

    @classmethod
    def build_detail_api_url(cls, content_id_or_url: str) -> str:
        """
        将词条 ID 或观测枢页面/旧版接口 URL 统一转换为 HoYoWiki `entry_page` 详情接口 URL。

        @param content_id_or_url: 词条 ID 或 URL。
        @type content_id_or_url: str
        @return: 标准化后的 `entry_page` 详情接口 URL。
        @rtype: str
        @raise ValueError: 当无法识别有效词条 ID 且输入不是合法详情接口时抛出。
        """
        content_id = cls.extract_content_id(content_id_or_url)
        if content_id:
            return MIYOUSHE_ENTRY_PAGE_API_TEMPLATE.format(content_id=content_id)
        raise ValueError(f"无法从米游社观测枢链接中提取有效词条 ID: {content_id_or_url}")

    @staticmethod
    def clean_text(raw_text: str) -> str:
        """
        清理台词或标题中的 HTML 标签、HTML 实体及多余空白字符。

        @param raw_text: 原始文本（可能包含 HTML 片段或换行符）。
        @type raw_text: str
        @return: 规范化后的纯文本。
        @rtype: str
        """
        if not raw_text:
            return ""
        text = str(raw_text)
        if "<" in text and ">" in text:
            cleaner = _TextCleaner()
            cleaner.feed(text)
            cleaner.close()
            return cleaner.get_text()
        text = html.unescape(text).replace("\r\n", "\n").replace("\r", "\n")
        lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in text.split("\n")]
        return "\n".join(line for line in lines if line)

    @staticmethod
    def _normalize_language(language: str) -> str:
        """
        校验并规范化外部传入的配音语言代码。

        @param language: 语言代码（zh/en/ja/ko）。
        @type language: str
        @return: 规范化后的语言代码。
        @rtype: str
        @raise ValueError: 当语言代码不受支持时抛出。
        """
        normalized = (language or "").strip().lower()
        if normalized not in SUPPORTED_LANGUAGES:
            supported = ", ".join(SUPPORTED_LANGUAGES.keys())
            raise ValueError(
                f"米游社观测枢不支持的配音语言: {language!r}，可选值为: {supported}"
            )
        return normalized

    @staticmethod
    def _map_tab_name_to_language(tab_name: str) -> Optional[str]:
        """
        将观测枢配音页签名称（如 汉语/日语/英语/韩语）映射到标准语言代码。

        @param tab_name: 接口返回的页签名称。
        @type tab_name: str
        @return: 对应的语言代码（zh/ja/en/ko），未匹配时返回 None。
        @rtype: Optional[str]
        """
        cleaned = re.sub(r"\s+", "", (tab_name or "").strip()).lower()
        if not cleaned:
            return None
        if cleaned in _TAB_ALIAS_TO_CODE:
            return _TAB_ALIAS_TO_CODE[cleaned]
        for alias, code in _TAB_ALIAS_TO_CODE.items():
            if len(alias) >= 2 and alias in cleaned:
                return code
        return None

    @staticmethod
    def _infer_category(title: str, explicit_category: str = "") -> str:
        """
        根据显式分类字段或语音标题推断语音所属分类（资料 / 战斗）。

        @param title: 清洗后的语音标题。
        @type title: str
        @param explicit_category: 原始数据中自带的分类名（如有）。
        @type explicit_category: str
        @return: 语音分类名称。
        @rtype: str
        """
        if explicit_category.strip():
            return explicit_category.strip()
        for prefix in COMBAT_VOICE_PREFIXES:
            if title.startswith(prefix):
                return "战斗"
        return "资料"

    @staticmethod
    def _disambiguate_titles(items: list[VoiceItem]) -> list[VoiceItem]:
        """
        确保同一角色同语言下的语音标题经文件名合法化后互不冲突，避免下载覆盖。

        @param items: 初步解析出的语音条目列表。
        @type items: list[VoiceItem]
        @return: 标题唯一化后的语音条目列表。
        @rtype: list[VoiceItem]
        """
        seen_keys: dict[str, int] = {}
        for item in items:
            base_title = item.title or "未命名语音"
            safe_key = _FILENAME_UNSAFE_RE.sub("_", base_title).strip().lower() or "untitled"
            count = seen_keys.get(safe_key, 0)
            if count == 0:
                seen_keys[safe_key] = 1
                item.title = base_title
            else:
                next_idx = count + 1
                while True:
                    candidate = f"{base_title} ({next_idx})"
                    cand_key = _FILENAME_UNSAFE_RE.sub("_", candidate).strip().lower()
                    if cand_key not in seen_keys:
                        seen_keys[safe_key] = next_idx
                        seen_keys[cand_key] = 1
                        item.title = candidate
                        break
                    next_idx += 1
        return items

    @staticmethod
    def _load_json_payload(raw_text: str, scene: str) -> dict[str, Any]:
        """
        安全反序列化 JSON 响应并校验米游社接口 `retcode` 字段。

        @param raw_text: 原始 JSON 响应字符串。
        @type raw_text: str
        @param scene: 调用场景描述（用于异常提示）。
        @type scene: str
        @return: 解析后的顶层字典。
        @rtype: dict[str, Any]
        @raise ValueError: 当文本为空或不是合法 JSON 对象时抛出。
        @raise RuntimeError: 当接口返回非 0 的业务错误码时抛出。
        """
        if not raw_text or not raw_text.strip():
            raise ValueError(f"米游社观测枢{scene}响应为空。")
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"米游社观测枢{scene}响应不是合法 JSON: {exc}") from exc

        if not isinstance(payload, dict):
            raise ValueError(f"米游社观测枢{scene} JSON 根节点必须为对象。")

        retcode = payload.get("retcode")
        if retcode is not None and retcode != 0:
            message = payload.get("message") or "未知接口错误"
            raise RuntimeError(
                f"米游社观测枢{scene}接口返回错误 (retcode={retcode}): {message}"
            )
        return payload

    def _collect_channel_entries(
        self,
        nodes: list[Any],
        prefer_character_channel: bool = True,
    ) -> list[dict[str, Any]]:
        """
        从 `data.list` 树形频道结构中提取角色条目列表。
        若响应为大频道（如 channel_id=189 图鉴），优先定位 `id == 25` 或 `name == "角色"` 子节点。

        @param nodes: 频道节点列表。
        @type nodes: list[Any]
        @param prefer_character_channel: 是否优先查找角色专属频道。
        @type prefer_character_channel: bool
        @return: 角色原始字典条目列表。
        @rtype: list[dict[str, Any]]
        """
        if prefer_character_channel:
            target = self._find_character_channel(nodes)
            if target is not None and isinstance(target.get("list"), list):
                return [item for item in target["list"] if isinstance(item, dict)]

        collected: list[dict[str, Any]] = []
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if "content_id" in node and "title" in node:
                collected.append(node)
                continue
            nested_list = node.get("list")
            if isinstance(nested_list, list):
                collected.extend(item for item in nested_list if isinstance(item, dict))
            children = node.get("children")
            if isinstance(children, list):
                collected.extend(
                    self._collect_channel_entries(children, prefer_character_channel=False)
                )
        return collected

    @classmethod
    def _find_character_channel(cls, nodes: list[Any]) -> Optional[dict[str, Any]]:
        """
        递归查找角色频道节点（`id == 25` 或 `name == "角色"`）。

        @param nodes: 频道节点列表。
        @type nodes: list[Any]
        @return: 匹配到的频道字典，未找到返回 None。
        @rtype: Optional[dict[str, Any]]
        """
        for node in nodes:
            if not isinstance(node, dict):
                continue
            node_id = node.get("id")
            node_name = str(node.get("name") or "").strip()
            if node_id == MIYOUSHE_CHARACTER_CHANNEL_ID or str(node_id) == str(
                MIYOUSHE_CHARACTER_CHANNEL_ID
            ):
                return node
            if node_name == "角色" and isinstance(node.get("list"), list):
                return node
            children = node.get("children")
            if isinstance(children, list):
                found = cls._find_character_channel(children)
                if found is not None:
                    return found
        return None

    def parse_character_list(
        self,
        html: str,
        site_name: str = "米游社观测枢",
    ) -> list[CharacterEntry]:
        """
        解析米游社观测枢角色列表 JSON，返回标准化 CharacterEntry 列表。

        @param html: `home/content/list` 返回的 JSON 响应字符串。
        @type html: str
        @param site_name: 所属站点显示名称，默认为「米游社观测枢」。
        @type site_name: str
        @return: 解析得到的角色条目列表；若存在同名不同词条 ID（如旅行者双主角），自动追加 `(<content_id>)` 消歧。
        @rtype: list[CharacterEntry]
        """
        payload = self._load_json_payload(html, scene="角色列表")
        data = payload.get("data")
        if not isinstance(data, dict):
            return []

        raw_nodes = data.get("list")
        if not isinstance(raw_nodes, list):
            return []

        raw_items = self._collect_channel_entries(raw_nodes, prefer_character_channel=True)

        # 按 content_id 去重并统计清洗后标题频次，用于给同名双主角等条目消歧
        deduped: list[tuple[str, str]] = []
        seen_ids: set[str] = set()
        title_counts: dict[str, int] = {}

        for item in raw_items:
            cid_raw = item.get("content_id")
            if cid_raw is None:
                continue
            cid = str(cid_raw).strip()
            if not cid.isdigit() or cid in seen_ids:
                continue
            title = self.clean_text(str(item.get("title") or ""))
            if not title:
                continue
            seen_ids.add(cid)
            deduped.append((cid, title))
            title_counts[title] = title_counts.get(title, 0) + 1

        entries: list[CharacterEntry] = []
        for cid, title in deduped:
            display_name = f"{title} ({cid})" if title_counts[title] > 1 else title
            detail_url = MIYOUSHE_ENTRY_PAGE_API_TEMPLATE.format(content_id=cid)
            entries.append(
                CharacterEntry(
                    name=display_name,
                    url=detail_url,
                    site_name=site_name,
                )
            )
        return entries

    def _extract_tabs_from_hoyowiki(
        self,
        page: dict[str, Any],
    ) -> list[tuple[str, list[dict[str, Any]]]]:
        """
        从 HoYoWiki `entry_page` 的 `data.page.modules` 中提取 `role_voice` 组件的各语言页签与表格行。

        @param page: `data.page` 字典对象。
        @type page: dict[str, Any]
        @return: `(tab_name, rows)` 元组列表。
        @rtype: list[tuple[str, list[dict[str, Any]]]]
        """
        tabs: list[tuple[str, list[dict[str, Any]]]] = []
        modules = page.get("modules")
        if not isinstance(modules, list):
            return tabs

        for module in modules:
            if not isinstance(module, dict):
                continue
            components = module.get("components")
            if not isinstance(components, list):
                continue
            for comp in components:
                if not isinstance(comp, dict):
                    continue
                if comp.get("component_id") != "role_voice":
                    continue
                raw_comp_data = comp.get("data")
                if isinstance(raw_comp_data, str):
                    if not raw_comp_data.strip():
                        continue
                    try:
                        comp_data = json.loads(raw_comp_data)
                    except json.JSONDecodeError:
                        continue
                elif isinstance(raw_comp_data, dict):
                    comp_data = raw_comp_data
                else:
                    continue

                tab_list = comp_data.get("list")
                if not isinstance(tab_list, list):
                    continue
                for tab in tab_list:
                    if not isinstance(tab, dict):
                        continue
                    tab_name = str(tab.get("tab_name") or "").strip()
                    rows = tab.get("table")
                    if isinstance(rows, list):
                        tabs.append((tab_name, [r for r in rows if isinstance(r, dict)]))
        return tabs

    def _extract_tabs_from_legacy_content_info(
        self,
        content_obj: dict[str, Any],
    ) -> list[tuple[str, list[dict[str, Any]]]]:
        """
        从旧版 `blackboard/ys_obc/v1/content/info` 的 `data.content.contents` 提取 `voiceTab` 数据。
        优先解析 `data-data` 内嵌 JSON；若缺失则兜底解析渲染态 HTML。

        @param content_obj: `data.content` 字典对象。
        @type content_obj: dict[str, Any]
        @return: `(tab_name, rows)` 元组列表。
        @rtype: list[tuple[str, list[dict[str, Any]]]]
        """
        contents = content_obj.get("contents")
        if not isinstance(contents, list):
            return []

        tabs: list[tuple[str, list[dict[str, Any]]]] = []
        fallback_html_blocks: list[str] = []

        for block in contents:
            if not isinstance(block, dict):
                continue
            block_html = block.get("text")
            if not isinstance(block_html, str) or not block_html:
                continue

            found_in_block = False
            for encoded in _DATA_ATTR_RE.findall(block_html):
                if "voiceTab" not in encoded:
                    continue
                decoded = unquote(encoded)
                try:
                    parts = json.loads(decoded)
                except json.JSONDecodeError:
                    continue
                if not isinstance(parts, list):
                    continue
                for part in parts:
                    if not isinstance(part, dict) or part.get("partKey") != "voiceTab":
                        continue
                    part_data = part.get("data")
                    if not isinstance(part_data, dict):
                        continue
                    attrs = part_data.get("attr")
                    if not isinstance(attrs, list):
                        continue
                    for attr in attrs:
                        if not isinstance(attr, dict):
                            continue
                        tab_name = str(attr.get("name_") or attr.get("name") or "").strip()
                        raw_rows = attr.get("items")
                        if isinstance(raw_rows, list):
                            tabs.append((tab_name, [r for r in raw_rows if isinstance(r, dict)]))
                            found_in_block = True

            if not found_in_block and "voiceTab.attr" in block_html:
                fallback_html_blocks.append(block_html)

        if tabs:
            return tabs

        # 若 data-data 缺失或被裁剪，兜底解析渲染态 HTML
        for block_html in fallback_html_blocks:
            parser = _LegacyVoiceHtmlParser()
            parser.feed(block_html)
            parser.close()
            for idx, tab_name in parser.tab_names.items():
                rows = parser.tab_rows.get(idx, [])
                if rows:
                    tabs.append((tab_name, rows))
        return tabs

    def _extract_voice_tabs(
        self,
        payload: dict[str, Any],
    ) -> list[tuple[str, list[dict[str, Any]]]]:
        """
        自动识别并从 HoYoWiki 或旧版 blackboard 详情 JSON 中提取语音页签数据。

        @param payload: 顶层详情 JSON 字典。
        @type payload: dict[str, Any]
        @return: `(tab_name, rows)` 列表。
        @rtype: list[tuple[str, list[dict[str, Any]]]]
        """
        data = payload.get("data")
        if not isinstance(data, dict):
            return []

        page = data.get("page")
        if isinstance(page, dict):
            return self._extract_tabs_from_hoyowiki(page)

        content_obj = data.get("content")
        if isinstance(content_obj, dict):
            return self._extract_tabs_from_legacy_content_info(content_obj)

        return []

    @staticmethod
    def _extract_audio_url(row: dict[str, Any]) -> str:
        """
        从单条语音记录中提取有效的音频 HTTP(S) 直链。

        @param row: 单条语音字典。
        @type row: dict[str, Any]
        @return: 清洗后的音频直链；无效或为空时返回空字符串。
        @rtype: str
        """
        for key in ("audio_url", "audio", "url"):
            val = row.get(key)
            if isinstance(val, str):
                cleaned = html.unescape(val).strip()
                if cleaned.startswith(("http://", "https://")):
                    return cleaned
        return ""

    def parse_voice_list(
        self,
        html: str,
        character: str,
        language: str = "zh",
    ) -> list[VoiceItem]:
        """
        解析米游社观测枢角色详情 JSON，提取指定语言的角色语音列表。

        @param html: 角色详情接口（HoYoWiki `entry_page` 或旧版 `content/info`）返回的 JSON 字符串。
        @type html: str
        @param character: 角色名称。
        @type character: str
        @param language: 配音语言代码（zh/en/ja/ko），默认为 zh。
        @type language: str
        @return: 解析并清洗后的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        @raise ValueError: 当传入不支持的语言代码、JSON 异常或目标语言页签在已有语音的角色中缺失时抛出。
        @raise RuntimeError: 当接口返回非 0 错误码时抛出。
        """
        target_lang = self._normalize_language(language)
        payload = self._load_json_payload(html, scene=f"角色 [{character}] 详情")
        tabs = self._extract_voice_tabs(payload)
        if not tabs:
            return []

        matched_rows: list[dict[str, Any]] = []
        available_lang_labels: list[str] = []
        has_any_recognized_audio_tab = False

        for tab_name, rows in tabs:
            mapped_code = self._map_tab_name_to_language(tab_name)
            has_audio = any(self._extract_audio_url(row) for row in rows)
            if mapped_code is not None:
                if has_audio:
                    has_any_recognized_audio_tab = True
                    label = f"{mapped_code}({tab_name})"
                    if label not in available_lang_labels:
                        available_lang_labels.append(label)
                if mapped_code == target_lang:
                    matched_rows.extend(rows)

        if not matched_rows:
            if has_any_recognized_audio_tab:
                available = "、".join(available_lang_labels)
                raise ValueError(
                    f"角色 [{character}] 在米游社观测枢未收录 [{target_lang}] 配音"
                    f"（当前页面可用语言：{available}）。"
                )
            return []

        items: list[VoiceItem] = []
        seen_urls: set[str] = set()

        for row in matched_rows:
            audio_url = self._extract_audio_url(row)
            if not audio_url or audio_url in seen_urls:
                continue
            seen_urls.add(audio_url)

            title = self.clean_text(str(row.get("name") or row.get("title") or ""))
            if not title:
                title = f"语音_{len(items) + 1}"
            text = self.clean_text(str(row.get("content") or row.get("text") or ""))
            explicit_cat = self.clean_text(str(row.get("category") or ""))
            category = self._infer_category(title, explicit_category=explicit_cat)

            items.append(
                VoiceItem(
                    character=character,
                    language=target_lang,
                    category=category,
                    title=title,
                    text=text,
                    audio_url=audio_url,
                )
            )

        return self._disambiguate_titles(items)

    def fetch_character_list(
        self,
        fetcher: WikiFetcher,
        site: WikiSite,
    ) -> list[CharacterEntry]:
        """
        通过 WikiFetcher 联网拉取并解析米游社观测枢完整角色列表。

        @param fetcher: HTTP 页面抓取器实例。
        @type fetcher: WikiFetcher
        @param site: 目标站点配置对象。
        @type site: WikiSite
        @return: 解析得到的 CharacterEntry 列表。
        @rtype: list[CharacterEntry]
        """
        list_url = self.get_character_list_url(site)
        raw_json = fetcher.fetch_html(list_url, headers=self.get_request_headers())
        return self.parse_character_list(raw_json, site_name=site.name)

    def fetch_voice_list(
        self,
        fetcher: WikiFetcher,
        entry: CharacterEntry,
        language: str = "zh",
    ) -> list[VoiceItem]:
        """
        通过 WikiFetcher 联网拉取并解析单个角色指定语言的语音列表。

        @param fetcher: HTTP 页面抓取器实例。
        @type fetcher: WikiFetcher
        @param entry: 目标角色条目对象。
        @type entry: CharacterEntry
        @param language: 配音语言代码（zh/en/ja/ko），默认为 zh。
        @type language: str
        @return: 解析得到的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        @raise ValueError: 当语言代码不受支持或无法提取词条 ID 时抛出。
        """
        target_lang = self._normalize_language(language)
        detail_url = self.build_detail_api_url(entry.url)
        raw_json = fetcher.fetch_html(detail_url, headers=self.get_request_headers())
        return self.parse_voice_list(raw_json, character=entry.name, language=target_lang)
