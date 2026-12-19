"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: B站 BWIKI 原神角色列表与多语言语音页面解析模块。
@description: 基于 Python 标准库实现 BWIKI MediaWiki API 角色列表解析及角色语音页面 DOM 解析，完整支持中/英/日/韩四语台词文本、音频直链提取与重名标题消歧。
"""

from collections import Counter
from dataclasses import dataclass, field
import html as html_lib
from html.parser import HTMLParser
import json
import re
from typing import Optional
from urllib.parse import quote, unquote

from src.core.models import SUPPORTED_LANGUAGES, CharacterEntry, VoiceItem, WikiSite
from src.crawler.parser import VoiceParser

DEFAULT_BWIKI_BASE_URL = "https://wiki.biligame.com/ys"
VOICE_CATEGORY_TITLE = "Category:角色语音"

# 语言代码 -> BWIKI 表格列头关键词
_LANGUAGE_HEADER_KEYWORDS: dict[str, tuple[str, ...]] = {
    "zh": ("中", "中文", "汉语", "简中", "中配"),
    "ja": ("日", "日文", "日语", "日配"),
    "en": ("英", "英文", "英语", "英配"),
    "ko": ("韩", "韩文", "韩语", "韩配"),
}

# 语言代码 -> BWIKI 台词容器 CSS class（优先移动版，兼容桌面版）
_LANGUAGE_TEXT_CLASSES: dict[str, tuple[str, ...]] = {
    "zh": ("voice_text_chs_m", "voice_text_chs"),
    "ja": ("voice_text_jp_m", "voice_text_jp"),
    "en": ("voice_text_en_m", "voice_text_en"),
    "ko": ("voice_text_kr_m", "voice_text_kr"),
}

# 默认音频列顺序（BWIKI 标准顺序：中、日、英、韩）
_DEFAULT_LANG_COLUMN_ORDER: tuple[str, ...] = ("zh", "ja", "en", "ko")

# 非角色语音页面黑名单关键词
_EXCLUDED_PAGE_KEYWORDS: tuple[str, ...] = (
    "数据组指南",
    "教程",
    "模板",
    "Template:",
    "Category:",
    "分类:",
    "User:",
    "用户:",
    "Help:",
)

_VOID_HTML_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}


@dataclass
class _HtmlNode:
    """
    轻量级 HTML DOM 节点，用于标准库零依赖解析页面结构。

    @ivar tag: 小写 HTML 标签名。
    @type tag: str
    @ivar attrs: 标签属性字典。
    @type attrs: dict[str, str]
    @ivar children: 子节点与文本片段列表。
    @type children: list[_HtmlNode | str]
    """

    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list["_HtmlNode | str"] = field(default_factory=list)

    @property
    def classes(self) -> set[str]:
        """
        返回节点 class 属性拆解后的集合。

        @return: CSS 类名集合。
        @rtype: set[str]
        """
        raw = self.attrs.get("class", "")
        return {part for part in raw.split() if part}

    def has_class(self, class_name: str) -> bool:
        """
        判断节点是否包含指定 CSS 类名。

        @param class_name: 目标 CSS 类名。
        @type class_name: str
        @return: 是否包含该类名。
        @rtype: bool
        """
        return class_name in self.classes

    def iter_elements(self) -> list["_HtmlNode"]:
        """
        深度优先遍历当前节点及所有子元素节点。

        @return: 元素节点列表。
        @rtype: list[_HtmlNode]
        """
        result: list[_HtmlNode] = [self]
        for child in self.children:
            if isinstance(child, _HtmlNode):
                result.extend(child.iter_elements())
        return result

    def find_all(
        self,
        tag: Optional[str] = None,
        class_name: Optional[str] = None,
    ) -> list["_HtmlNode"]:
        """
        按标签名和/或 CSS 类名查找后代元素（含自身）。

        @param tag: 目标标签名（小写），None 表示不限。
        @type tag: Optional[str]
        @param class_name: 目标 CSS 类名，None 表示不限。
        @type class_name: Optional[str]
        @return: 匹配的节点列表。
        @rtype: list[_HtmlNode]
        """
        matched: list[_HtmlNode] = []
        for node in self.iter_elements():
            if tag is not None and node.tag != tag:
                continue
            if class_name is not None and not node.has_class(class_name):
                continue
            matched.append(node)
        return matched

    def get_text(self) -> str:
        """
        提取节点内部纯文本，将 <br> 转为换行并规整多余空白。

        @return: 清洗后的文本内容。
        @rtype: str
        """
        parts: list[str] = []

        def _collect(node: "_HtmlNode") -> None:
            for child in node.children:
                if isinstance(child, str):
                    parts.append(child)
                elif child.tag == "br":
                    parts.append("\n")
                else:
                    _collect(child)

        _collect(self)
        raw_text = "".join(parts)
        lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in raw_text.splitlines()]
        cleaned = "\n".join(line for line in lines if line)
        return cleaned.strip()


class _DomTreeBuilder(HTMLParser):
    """
    基于标准库 HTMLParser 的容错 DOM 树构造器。
    """

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _HtmlNode(tag="document")
        self._stack: list[_HtmlNode] = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag_lower = tag.lower()
        attr_map = {k.lower(): (v if v is not None else "") for k, v in attrs}
        node = _HtmlNode(tag=tag_lower, attrs=attr_map)
        self._stack[-1].children.append(node)
        if tag_lower not in _VOID_HTML_TAGS:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        tag_lower = tag.lower()
        attr_map = {k.lower(): (v if v is not None else "") for k, v in attrs}
        node = _HtmlNode(tag=tag_lower, attrs=attr_map)
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        tag_lower = tag.lower()
        for idx in range(len(self._stack) - 1, 0, -1):
            if self._stack[idx].tag == tag_lower:
                del self._stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if data:
            self._stack[-1].children.append(data)


def _parse_dom(html_text: str) -> _HtmlNode:
    """
    将 HTML 字符串解析为轻量 DOM 树根节点。

    @param html_text: 原始 HTML 文本。
    @type html_text: str
    @return: DOM 根节点。
    @rtype: _HtmlNode
    """
    builder = _DomTreeBuilder()
    builder.feed(html_text)
    builder.close()
    return builder.root


class BwikiParser(VoiceParser):
    """
    B站 BWIKI（https://wiki.biligame.com/ys）专用角色列表与多语言语音解析器。

    @ivar base_url: BWIKI 原神分区基础 URL（无尾斜杠）。
    @type base_url: str
    """

    def __init__(self, base_url: str = DEFAULT_BWIKI_BASE_URL) -> None:
        """
        初始化 BWIKI 解析器。

        @param base_url: BWIKI 分区根地址，默认 https://wiki.biligame.com/ys。
        @type base_url: str
        """
        self.base_url = base_url.rstrip("/") or DEFAULT_BWIKI_BASE_URL

    def get_request_headers(self) -> dict[str, str]:
        """
        返回访问 BWIKI 页面及音频 CDN 时推荐携带的请求头（降低 EdgeOne 567 触发概率）。

        @return: HTTP 请求头字典。
        @rtype: dict[str, str]
        """
        return {
            "Referer": f"{self.base_url}/",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }

    def build_character_list_url(
        self,
        base_url: Optional[str] = None,
        cmcontinue: Optional[str] = None,
    ) -> str:
        """
        构造 BWIKI MediaWiki API 角色语音分类成员查询 URL。

        @param base_url: 站点基础 URL，不传时使用实例默认 base_url。
        @type base_url: Optional[str]
        @param cmcontinue: MediaWiki 分页游标，首次请求为 None。
        @type cmcontinue: Optional[str]
        @return: 完整的 MediaWiki API 查询 URL。
        @rtype: str
        """
        root = (base_url or self.base_url).rstrip("/")
        url = (
            f"{root}/api.php?action=query&list=categorymembers"
            f"&cmtitle={quote(VOICE_CATEGORY_TITLE)}"
            "&cmlimit=500&format=json"
        )
        if cmcontinue:
            url += f"&cmcontinue={quote(cmcontinue)}"
        return url

    def get_character_list_url(self, site: WikiSite) -> str:
        """
        根据站点配置构造 BWIKI 角色列表 API 地址。

        @param site: 目标 Wiki 站点对象。
        @type site: WikiSite
        @return: MediaWiki API 分类查询 URL。
        @rtype: str
        """
        return self.build_character_list_url(base_url=site.url)

    def extract_next_page_url(self, content: str, site: WikiSite) -> Optional[str]:
        """
        解析 MediaWiki API JSON 响应中的分页游标并返回下一页 URL。

        @param content: 当前页 API JSON 响应文本。
        @type content: str
        @param site: 目标 Wiki 站点对象。
        @type site: WikiSite
        @return: 下一页查询 URL，无后续分页时返回 None。
        @rtype: Optional[str]
        """
        stripped = content.lstrip()
        if not stripped.startswith("{"):
            return None
        try:
            payload = json.loads(stripped)
        except json.JSONDecodeError:
            return None

        cmcontinue = payload.get("continue", {}).get("cmcontinue")
        if cmcontinue:
            return self.build_character_list_url(base_url=site.url, cmcontinue=str(cmcontinue))
        return None

    @staticmethod
    def _is_valid_voice_page_title(title: str) -> bool:
        """
        判断分类成员标题是否为有效角色语音页面。

        @param title: MediaWiki 页面标题。
        @type title: str
        @return: 是否为有效角色语音页。
        @rtype: bool
        """
        cleaned = title.strip()
        if not cleaned:
            return False
        return not any(keyword in cleaned for keyword in _EXCLUDED_PAGE_KEYWORDS)

    @staticmethod
    def _normalize_character_name(page_title: str) -> str:
        """
        将 BWIKI 语音页面标题规整为便于检索与归档的角色名称。

        例如：
        - "胡桃语音" -> "胡桃"
        - "旅行者语音/荧" -> "旅行者（荧）"
        - "「正机之神」" -> "「正机之神」"

        @param page_title: BWIKI 页面标题。
        @type page_title: str
        @return: 规整后的角色显示名称。
        @rtype: str
        """
        title = page_title.strip()
        traveler_match = re.match(r"^旅行者语音/(.+)$", title)
        if traveler_match:
            return f"旅行者（{traveler_match.group(1).strip()}）"
        if title.endswith("语音") and len(title) > 2:
            return title[:-2].strip()
        return title

    def _build_page_url(self, page_title: str) -> str:
        """
        将页面标题编码为 BWIKI 完整页面 URL（保留子页面路径斜杠）。

        @param page_title: BWIKI 页面标题。
        @type page_title: str
        @return: 完整页面 URL。
        @rtype: str
        """
        encoded_title = quote(page_title.strip().replace(" ", "_"), safe="/")
        return f"{self.base_url}/{encoded_title}"

    def parse_character_list(
        self,
        html: str,
        site_name: str = "B站 BWIKI",
    ) -> list[CharacterEntry]:
        """
        解析 BWIKI 角色语音列表，同时兼容 MediaWiki API JSON 与分类/筛选 HTML 页面。

        @param html: MediaWiki API JSON 文本或 BWIKI HTML 页面文本。
        @type html: str
        @param site_name: 所属 Wiki 站点名称。
        @type site_name: str
        @return: 去重后的 CharacterEntry 列表。
        @rtype: list[CharacterEntry]
        """
        stripped = html.lstrip()
        if stripped.startswith("{"):
            return self._parse_character_list_from_api_json(stripped, site_name=site_name)
        return self._parse_character_list_from_html(html, site_name=site_name)

    def _parse_character_list_from_api_json(
        self,
        json_text: str,
        site_name: str,
    ) -> list[CharacterEntry]:
        """
        从 MediaWiki API `list=categorymembers` JSON 响应提取角色语音条目。

        @param json_text: API 返回的 JSON 字符串。
        @type json_text: str
        @param site_name: 所属站点名称。
        @type site_name: str
        @return: 角色条目列表。
        @rtype: list[CharacterEntry]
        """
        payload = json.loads(json_text)
        members = payload.get("query", {}).get("categorymembers", [])
        entries: list[CharacterEntry] = []
        seen_urls: set[str] = set()

        for member in members:
            if not isinstance(member, dict):
                continue
            if member.get("ns", 0) != 0:
                continue
            title = str(member.get("title", "")).strip()
            if not self._is_valid_voice_page_title(title):
                continue
            page_url = self._build_page_url(title)
            if page_url in seen_urls:
                continue
            seen_urls.add(page_url)
            entries.append(
                CharacterEntry(
                    name=self._normalize_character_name(title),
                    url=page_url,
                    site_name=site_name,
                )
            )
        return entries

    def _parse_character_list_from_html(
        self,
        html_text: str,
        site_name: str,
    ) -> list[CharacterEntry]:
        """
        从 BWIKI 分类页或角色筛选页 HTML 提取角色语音条目（兼容离线/降级场景）。

        @param html_text: HTML 页面原文。
        @type html_text: str
        @param site_name: 所属站点名称。
        @type site_name: str
        @return: 角色条目列表。
        @rtype: list[CharacterEntry]
        """
        root = _parse_dom(html_text)
        entries: list[CharacterEntry] = []
        seen_urls: set[str] = set()

        # 优先匹配 Category:角色语音 的页面列表区块 (#mw-pages)
        mw_pages = [n for n in root.iter_elements() if n.attrs.get("id") == "mw-pages"]
        search_scope = mw_pages[0] if mw_pages else root

        for anchor in search_scope.find_all(tag="a"):
            href = anchor.attrs.get("href", "").strip()
            title = anchor.attrs.get("title", "").strip() or anchor.get_text()
            if not href.startswith("/ys/"):
                continue
            page_title = unquote(href[len("/ys/") :]).split("#", 1)[0].split("?", 1)[0]
            if not self._is_valid_voice_page_title(page_title):
                continue
            # 若是全页兜底，仅收集标题含“语音”或位于角色筛选表格行内的链接
            if not mw_pages and "语音" not in page_title:
                continue
            page_url = self._build_page_url(page_title)
            if page_url in seen_urls:
                continue
            seen_urls.add(page_url)
            display_title = title if "语音" in title else page_title
            entries.append(
                CharacterEntry(
                    name=self._normalize_character_name(display_title),
                    url=page_url,
                    site_name=site_name,
                )
            )

        if entries:
            return entries

        # 兜底：解析角色筛选页 <tr data-param1="..."> 表格行并拼接 <角色名>语音 URL
        for row in root.find_all(tag="tr"):
            if "data-param1" not in row.attrs:
                continue
            anchors = row.find_all(tag="a")
            for anchor in anchors:
                href = anchor.attrs.get("href", "").strip()
                char_name = anchor.attrs.get("title", "").strip() or anchor.get_text()
                if not href.startswith("/ys/") or not char_name:
                    continue
                voice_page_title = (
                    char_name if char_name.endswith("语音") else f"{char_name}语音"
                )
                page_url = self._build_page_url(voice_page_title)
                if page_url in seen_urls:
                    continue
                seen_urls.add(page_url)
                entries.append(
                    CharacterEntry(
                        name=char_name,
                        url=page_url,
                        site_name=site_name,
                    )
                )
                break

        return entries

    @staticmethod
    def _map_header_to_language(header_text: str) -> Optional[str]:
        """
        将表格列头文本映射为标准语言代码（zh/en/ja/ko）。

        @param header_text: 列头文本（如 "中"、"日"、"英"、"韩"）。
        @type header_text: str
        @return: 标准语言代码，无法识别时返回 None。
        @rtype: Optional[str]
        """
        cleaned = header_text.strip()
        if not cleaned:
            return None
        for lang_code, keywords in _LANGUAGE_HEADER_KEYWORDS.items():
            if cleaned in keywords or any(cleaned.startswith(kw) for kw in keywords):
                return lang_code
        return None

    @staticmethod
    def _extract_audio_url(node: _HtmlNode) -> str:
        """
        从指定节点内提取音频直链并执行 HTML 实体反转义。

        @param node: 单元格或音频容器节点。
        @type node: _HtmlNode
        @return: 清洗后的音频直链 URL，未找到时返回空字符串。
        @rtype: str
        """
        for audio_div in node.find_all(class_name="bikit-audio"):
            raw_src = audio_div.attrs.get("data-src", "").strip()
            if raw_src:
                url = html_lib.unescape(raw_src).strip()
                if url.startswith(("http://", "https://")):
                    return url

        for media_tag in ("audio", "source"):
            for elem in node.find_all(tag=media_tag):
                raw_src = (
                    elem.attrs.get("src", "").strip()
                    or elem.attrs.get("data-src", "").strip()
                )
                if raw_src:
                    url = html_lib.unescape(raw_src).strip()
                    if url.startswith(("http://", "https://")):
                        return url
        return ""

    @staticmethod
    def _extract_language_text(node: _HtmlNode, language: str) -> str:
        """
        从文本容器节点中按语言提取对应的台词文本。

        @param node: 包含多语言文本 div 的容器节点。
        @type node: _HtmlNode
        @param language: 配音语言代码（zh/en/ja/ko）。
        @type language: str
        @return: 清洗后的台词文本。
        @rtype: str
        """
        target_classes = _LANGUAGE_TEXT_CLASSES[language]
        for class_name in target_classes:
            matched = node.find_all(class_name=class_name)
            if matched:
                return matched[0].get_text()
        return ""

    @staticmethod
    def _get_direct_rows(table: _HtmlNode) -> list[_HtmlNode]:
        """
        获取表格的直接行节点（兼容 tbody 包装与无 tbody 结构）。

        @param table: table 元素节点。
        @type table: _HtmlNode
        @return: 按出现顺序排列的 tr 节点列表。
        @rtype: list[_HtmlNode]
        """
        rows: list[_HtmlNode] = []
        for child in table.children:
            if not isinstance(child, _HtmlNode):
                continue
            if child.tag == "tr":
                rows.append(child)
            elif child.tag in ("tbody", "thead", "tfoot"):
                for sub in child.children:
                    if isinstance(sub, _HtmlNode) and sub.tag == "tr":
                        rows.append(sub)
        return rows

    @staticmethod
    def _get_row_cells(row: _HtmlNode) -> list[_HtmlNode]:
        """
        获取表格行的直接单元格（th / td）。

        @param row: tr 元素节点。
        @type row: _HtmlNode
        @return: 单元格节点列表。
        @rtype: list[_HtmlNode]
        """
        return [
            child
            for child in row.children
            if isinstance(child, _HtmlNode) and child.tag in ("th", "td")
        ]

    def _parse_mobile_voice_table(
        self,
        table: _HtmlNode,
        character: str,
        category: str,
        language: str,
    ) -> Optional[VoiceItem]:
        """
        解析单条 BWIKI 移动版语音表格（div.visible-xs > table.wikitable）。

        @param table: 语音 wikitable 节点。
        @type table: _HtmlNode
        @param character: 角色名称。
        @type character: str
        @param category: 所属分类标签名。
        @type category: str
        @param language: 目标语言代码（zh/en/ja/ko）。
        @type language: str
        @return: 成功解析时返回 VoiceItem，非语音表或缺少音频直链时返回 None。
        @rtype: Optional[VoiceItem]
        """
        # 跳过顶部 CV 信息与语言切换表
        if table.find_all(class_name="voice_lang_m"):
            return None
        if not table.find_all(class_name="bikit-audio") and not table.find_all(tag="audio"):
            return None

        rows = self._get_direct_rows(table)
        if len(rows) < 3:
            return None

        title_cells = self._get_row_cells(rows[0])
        if not title_cells:
            return None
        title = title_cells[0].get_text()
        if not title or "CV" in title:
            return None

        # 定位语言列头行与音频单元格行
        lang_col_map: dict[str, int] = {}
        audio_row_index: Optional[int] = None

        for idx in range(1, len(rows)):
            cells = self._get_row_cells(rows[idx])
            if not cells:
                continue
            mapped = {
                lang: col_idx
                for col_idx, cell in enumerate(cells)
                if (lang := self._map_header_to_language(cell.get_text())) is not None
            }
            if mapped and all(cell.tag == "th" for cell in cells):
                lang_col_map = mapped
                continue
            if any(
                cell.find_all(class_name="bikit-audio") or cell.find_all(tag="audio")
                for cell in cells
            ):
                audio_row_index = idx
                break

        if audio_row_index is None:
            return None

        audio_cells = self._get_row_cells(rows[audio_row_index])
        if not lang_col_map:
            lang_col_map = {
                lang: idx
                for idx, lang in enumerate(_DEFAULT_LANG_COLUMN_ORDER)
                if idx < len(audio_cells)
            }

        target_col = lang_col_map.get(language)
        if target_col is None or target_col >= len(audio_cells):
            return None

        audio_url = self._extract_audio_url(audio_cells[target_col])
        if not audio_url:
            return None

        text = ""
        for idx in range(audio_row_index + 1, len(rows)):
            extracted = self._extract_language_text(rows[idx], language)
            if extracted:
                text = extracted
                break
        if not text and audio_row_index + 1 < len(rows):
            # 若页面未区分多语文本 class，降级取文本行纯文本
            fallback_row = rows[audio_row_index + 1]
            has_any_lang_div = any(
                fallback_row.find_all(class_name=cls)
                for classes in _LANGUAGE_TEXT_CLASSES.values()
                for cls in classes
            )
            if not has_any_lang_div:
                text = fallback_row.get_text()

        return VoiceItem(
            character=character,
            language=language,
            category=category,
            title=title,
            text=text,
            audio_url=audio_url,
        )

    def _parse_desktop_voice_blocks(
        self,
        container: _HtmlNode,
        character: str,
        category: str,
        language: str,
    ) -> list[VoiceItem]:
        """
        兜底解析 BWIKI 桌面版语音区块（div.visible-md 内的 display: table 布局）。

        @param container: 面板或页面容器节点。
        @type container: _HtmlNode
        @param character: 角色名称。
        @type character: str
        @param category: 语音分类名称。
        @type category: str
        @param language: 目标语言代码。
        @type language: str
        @return: 解析得到的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        """
        items: list[VoiceItem] = []
        lang_index = _DEFAULT_LANG_COLUMN_ORDER.index(language)

        for div in container.find_all(tag="div"):
            style = div.attrs.get("style", "").replace(" ", "").lower()
            if "display:table;" not in style and not style.endswith("display:table"):
                continue
            cell_divs = [
                child
                for child in div.children
                if isinstance(child, _HtmlNode)
                and child.tag == "div"
                and "display:table-cell" in child.attrs.get("style", "").replace(" ", "").lower()
            ]
            if len(cell_divs) < 6:
                continue
            # 跳过表头栏
            if div.find_all(class_name="voice_lang"):
                continue
            title = cell_divs[0].get_text()
            if not title:
                continue
            audio_cell = cell_divs[1 + lang_index]
            audio_url = self._extract_audio_url(audio_cell)
            if not audio_url:
                continue
            text = self._extract_language_text(cell_divs[5], language)
            items.append(
                VoiceItem(
                    character=character,
                    language=language,
                    category=category,
                    title=title,
                    text=text,
                    audio_url=audio_url,
                )
            )
        return items

    @staticmethod
    def _disambiguate_titles(items: list[VoiceItem]) -> list[VoiceItem]:
        """
        对同一角色下重名的语音标题进行消歧，避免音频下载覆盖与元数据标题冲突。

        优先使用分类名区分跨分类重名；若同分类内仍重名，则按出现顺序追加序号后缀。

        @param items: 原始解析出的语音列表。
        @type items: list[VoiceItem]
        @return: 标题唯一化后的语音列表。
        @rtype: list[VoiceItem]
        """
        title_counts = Counter(item.title for item in items)
        duplicate_titles = {title for title, count in title_counts.items() if count > 1}
        if not duplicate_titles:
            return items

        # 若同名条目分属不同分类，先补充分类前缀区分
        categories_by_title: dict[str, set[str]] = {}
        for item in items:
            if item.title in duplicate_titles:
                categories_by_title.setdefault(item.title, set()).add(item.category)

        for item in items:
            if (
                item.title in duplicate_titles
                and len(categories_by_title.get(item.title, set())) > 1
                and item.category
                and not item.title.startswith(f"{item.category}_")
            ):
                item.title = f"{item.category}_{item.title}"

        # 若仍存在同分类重名，按出现顺序统一追加 _1、_2、... 后缀
        final_counts = Counter(item.title for item in items)
        still_duplicated = {title for title, count in final_counts.items() if count > 1}
        if not still_duplicated:
            return items

        seq_tracker: dict[str, int] = {}
        for item in items:
            if item.title in still_duplicated:
                seq = seq_tracker.get(item.title, 0) + 1
                seq_tracker[item.title] = seq
                item.title = f"{item.title}_{seq}"

        return items

    def parse_voice_list(
        self,
        html: str,
        character: str,
        language: str = "zh",
    ) -> list[VoiceItem]:
        """
        解析 BWIKI 角色语音页面并返回指定语言（zh/en/ja/ko）的结构化语音列表。

        @param html: 抓取到的 BWIKI 角色语音页面 HTML 原文。
        @type html: str
        @param character: 角色名称。
        @type character: str
        @param language: 配音语言代码（zh/en/ja/ko），默认为 zh。
        @type language: str
        @return: 解析得到的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        @raise ValueError: 当传入不支持的语言代码时抛出。
        """
        if language not in SUPPORTED_LANGUAGES:
            supported = ", ".join(SUPPORTED_LANGUAGES.keys())
            raise ValueError(f"不支持的配音语言: {language}，可选值为: {supported}")

        root = _parse_dom(html)

        # 提取顶部 Tab 分类名（如：角色语音、元素战技、元素爆发、倒下等）
        tab_categories: list[str] = []
        tab_lists = root.find_all(class_name="resp-tabs-list")
        if tab_lists:
            for panel_label in tab_lists[0].find_all(class_name="tab-panel"):
                label_text = panel_label.get_text()
                if label_text:
                    tab_categories.append(label_text)

        # 提取与 Tab 对应的内容面板
        tab_containers = root.find_all(class_name="resp-tabs-container")
        panels: list[tuple[str, _HtmlNode]] = []
        if tab_containers:
            content_divs = [
                child
                for child in tab_containers[0].children
                if isinstance(child, _HtmlNode) and child.has_class("resp-tab-content")
            ]
            if not content_divs:
                content_divs = tab_containers[0].find_all(class_name="resp-tab-content")
            for idx, panel in enumerate(content_divs):
                category = (
                    tab_categories[idx]
                    if idx < len(tab_categories)
                    else (tab_categories[-1] if tab_categories else "角色语音")
                )
                panels.append((category, panel))
        else:
            panels.append(("角色语音", root))

        items: list[VoiceItem] = []
        for category, panel in panels:
            panel_items: list[VoiceItem] = []

            # 优先解析移动版表格（结构语义明确且避免与桌面版重复）
            mobile_blocks = panel.find_all(class_name="visible-xs")
            candidate_tables: list[_HtmlNode] = []
            if mobile_blocks:
                for block in mobile_blocks:
                    candidate_tables.extend(block.find_all(tag="table", class_name="wikitable"))
            else:
                candidate_tables = panel.find_all(tag="table", class_name="wikitable")

            for table in candidate_tables:
                parsed = self._parse_mobile_voice_table(
                    table=table,
                    character=character,
                    category=category,
                    language=language,
                )
                if parsed is not None:
                    panel_items.append(parsed)

            # 若无移动版表格，兜底解析桌面版表格布局
            if not panel_items:
                panel_items = self._parse_desktop_voice_blocks(
                    container=panel,
                    character=character,
                    category=category,
                    language=language,
                )

            items.extend(panel_items)

        return self._disambiguate_titles(items)
