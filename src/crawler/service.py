"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: 爬虫业务调度服务模块。
@description: 统一封装站点读取、B站 BWIKI / 米游社观测枢 / Fandom 三站解析器路由、分页拉取角色列表、名称搜索匹配、多语言参数校验、单个下载与批量下载流程，供 UI 与 CLI 调用。
@change: 2026-12-19 MumeTrace 新增中/英/日/韩配音语言校验与按语言导出元数据。
@change: 2026-12-19 MumeTrace 完整接入 B站 BWIKI、米游社观测枢、Fandom 三站解析器路由与请求头透传。
"""

from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

from src.core.config_loader import (
    DEFAULT_AUDIO_DIR,
    DEFAULT_CONFIG_PATH,
    DEFAULT_METADATA_DIR,
    load_wiki_sites,
)
from src.core.fetcher import WikiFetcher
from src.core.logger import setup_logger
from src.core.models import SUPPORTED_LANGUAGES, CharacterEntry, VoiceItem, WikiSite
from src.crawler.bwiki_parser import DEFAULT_BWIKI_BASE_URL, BwikiParser
from src.crawler.downloader import AudioDownloader
from src.crawler.exporter import MetadataExporter
from src.crawler.fandom_parser import FandomParser
from src.crawler.miyoushe_parser import MiyousheParser
from src.crawler.parser import VoiceParser


class CrawlerService:
    """
    原神 Wiki 语音爬虫业务服务层。

    @ivar config_path: 站点配置文件路径。
    @type config_path: Path | str
    @ivar fetcher: Wiki 页面抓取器。
    @type fetcher: WikiFetcher
    @ivar parser: 默认或外部注入的 Wiki 页面解析器。
    @type parser: VoiceParser
    @ivar downloader: 音频下载器。
    @type downloader: AudioDownloader
    @ivar exporter: 元数据导出器。
    @type exporter: MetadataExporter
    """

    def __init__(
        self,
        config_path: Path | str = DEFAULT_CONFIG_PATH,
        audio_dir: Path | str = DEFAULT_AUDIO_DIR,
        metadata_dir: Path | str = DEFAULT_METADATA_DIR,
        timeout: float = 30.0,
        delay: float = 1.5,
        max_retries: int = 3,
    ) -> None:
        """
        初始化业务服务与下属模块。

        @param config_path: 配置文件路径。
        @type config_path: Path | str
        @param audio_dir: 音频输出目录。
        @type audio_dir: Path | str
        @param metadata_dir: 元数据输出目录。
        @type metadata_dir: Path | str
        @param timeout: 页面请求超时时间（秒），默认 30.0 以兼顾大体积 Fandom 页面。
        @type timeout: float
        @param delay: 请求间隔（秒）。
        @type delay: float
        @param max_retries: 最大重试次数。
        @type max_retries: int
        """
        self.config_path = config_path
        self.logger = setup_logger()
        self.fetcher = WikiFetcher(timeout=timeout, delay=delay, max_retries=max_retries)
        self.parser = VoiceParser()
        self.downloader = AudioDownloader(output_dir=audio_dir)
        self.exporter = MetadataExporter(output_dir=metadata_dir)

    @staticmethod
    def _extract_bwiki_base_url(url: str) -> str:
        """
        从完整 BWIKI 页面或入口 URL 提取分区根路径（如 https://wiki.biligame.com/ys）。

        @param url: 任意 BWIKI URL。
        @type url: str
        @return: 规范化后的 BWIKI 分区根地址。
        @rtype: str
        """
        parts = urlsplit(url.strip())
        if not parts.scheme or not parts.netloc:
            return DEFAULT_BWIKI_BASE_URL
        segments = [seg for seg in parts.path.split("/") if seg]
        wiki_prefix = f"/{segments[0]}" if segments else "/ys"
        return f"{parts.scheme}://{parts.netloc}{wiki_prefix}"

    def get_parser_for_site(self, site_name: str, site_url: str = "") -> VoiceParser:
        """
        根据站点名称或 URL 路由到对应的 Wiki 解析器。

        若外部测试或调用方替换了 self.parser 为自定义子类，优先使用该实例。

        @param site_name: 站点显示名称。
        @type site_name: str
        @param site_url: 站点首页或角色页面 URL。
        @type site_url: str
        @return: 匹配到的 VoiceParser 实例。
        @rtype: VoiceParser
        """
        if type(self.parser) is not VoiceParser:
            return self.parser

        normalized_url = site_url.lower()
        normalized_name = site_name.lower()
        if "wiki.biligame.com" in normalized_url or "bwiki" in normalized_name:
            base_url = self._extract_bwiki_base_url(site_url) if site_url else DEFAULT_BWIKI_BASE_URL
            return BwikiParser(base_url=base_url)
        if (
            "baike.mihoyo.com" in normalized_url
            or "mihoyo.com" in normalized_url
            or "miyoushe" in normalized_url
            or "米游社" in normalized_name
            or "观测" in normalized_name
        ):
            return MiyousheParser()
        if "fandom.com" in normalized_url or "fandom" in normalized_name:
            return FandomParser()

        return self.parser

    def get_sites(self) -> list[WikiSite]:
        """
        读取配置文件中可用的 Wiki 站点列表。

        @return: WikiSite 对象列表。
        @rtype: list[WikiSite]
        """
        return load_wiki_sites(self.config_path)

    def list_characters(self, site: WikiSite) -> list[CharacterEntry]:
        """
        从指定 Wiki 站点获取完整角色条目列表（自动处理分页续传）。

        @param site: 目标 Wiki 站点对象。
        @type site: WikiSite
        @return: 角色条目列表。
        @rtype: list[CharacterEntry]
        """
        parser = self.get_parser_for_site(site.name, site.url)
        fetch_characters = getattr(parser, "fetch_character_list", None)
        if callable(fetch_characters):
            self.logger.info("正在加载站点 [%s] 角色列表: %s", site.name, site.url)
            entries = fetch_characters(self.fetcher, site)
            self.logger.info("站点 [%s] 共加载 %d 个角色条目。", site.name, len(entries))
            return entries

        next_url: str | None = parser.get_character_list_url(site)
        entries: list[CharacterEntry] = []
        seen_urls: set[str] = set()
        visited_pages: set[str] = set()

        while next_url and next_url not in visited_pages:
            visited_pages.add(next_url)
            self.logger.info("正在加载站点 [%s] 角色列表: %s", site.name, next_url)
            content = self.fetcher.fetch_html(next_url)
            page_entries = parser.parse_character_list(content, site_name=site.name)
            for entry in page_entries:
                if entry.url not in seen_urls:
                    seen_urls.add(entry.url)
                    entries.append(entry)
            next_url = parser.extract_next_page_url(content, site)

        self.logger.info("站点 [%s] 共加载 %d 个角色条目。", site.name, len(entries))
        return entries

    @staticmethod
    def search_characters(
        characters: list[CharacterEntry],
        keyword: str,
    ) -> list[CharacterEntry]:
        """
        根据关键字对角色列表进行不区分大小写的模糊匹配。

        @param characters: 候选角色列表。
        @type characters: list[CharacterEntry]
        @param keyword: 搜索关键字；为空时返回全部角色。
        @type keyword: str
        @return: 匹配到的角色列表。
        @rtype: list[CharacterEntry]
        """
        normalized = keyword.strip().lower()
        if not normalized:
            return list(characters)
        return [entry for entry in characters if normalized in entry.name.lower()]

    def download_character(
        self,
        entry: CharacterEntry,
        language: str = "zh",
    ) -> list[VoiceItem]:
        """
        下载单个角色指定语言（zh/en/ja/ko）的全部语音并导出 JSON 元数据。

        @param entry: 目标角色条目。
        @type entry: CharacterEntry
        @param language: 配音语言标识（zh/en/ja/ko），默认为 zh。
        @type language: str
        @return: 已处理的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        @raise ValueError: 当传入不支持的语言代码时抛出。
        """
        if language not in SUPPORTED_LANGUAGES:
            supported = ", ".join(SUPPORTED_LANGUAGES.keys())
            raise ValueError(f"不支持的配音语言: {language}，可选值为: {supported}")

        parser = self.get_parser_for_site(entry.site_name, entry.url)
        self.logger.info(
            "正在抓取角色 [%s]（语言: %s）页面: %s",
            entry.name,
            SUPPORTED_LANGUAGES[language],
            entry.url,
        )
        get_headers = getattr(parser, "get_request_headers", None)
        extra_headers = get_headers() if callable(get_headers) else None
        fetch_voices = getattr(parser, "fetch_voice_list", None)
        if callable(fetch_voices):
            items = fetch_voices(self.fetcher, entry, language=language)
        else:
            if extra_headers:
                html = self.fetcher.fetch_html(entry.url, headers=extra_headers)
            else:
                html = self.fetcher.fetch_html(entry.url)
            items = parser.parse_voice_list(html, character=entry.name, language=language)

        referer = (
            extra_headers.get("Referer")
            if isinstance(extra_headers, dict) and extra_headers.get("Referer")
            else entry.url
        )

        used_paths: set[Path] = set()
        for item in items:
            self.downloader.download(
                item,
                referer=referer,
                used_paths=used_paths,
                extra_headers=extra_headers,
            )

        safe_name = self.downloader.sanitize_filename(entry.name)
        self.exporter.export_json(items, f"{safe_name}_{language}.json")
        self.logger.info(
            "角色 [%s]（%s）处理完成，共 %d 条语音。",
            entry.name,
            SUPPORTED_LANGUAGES[language],
            len(items),
        )
        return items

    def download_all(
        self,
        entries: list[CharacterEntry],
        language: str = "zh",
        on_progress: Callable[[int, int, str], None] | None = None,
        skip_errors: bool = True,
    ) -> dict[str, int]:
        """
        批量下载列表中全部角色的语音。

        @param entries: 待下载的角色条目列表。
        @type entries: list[CharacterEntry]
        @param language: 配音语言标识（zh/en/ja/ko），默认为 zh。
        @type language: str
        @param on_progress: 进度回调函数，签名为 (current, total, message)。
        @type on_progress: Callable[[int, int, str], None] | None
        @param skip_errors: 单个角色失败时是否记录并跳过继续，默认为 True。
        @type skip_errors: bool
        @return: 各角色已下载语音数量的字典映射。
        @rtype: dict[str, int]
        """
        total = len(entries)
        summary: dict[str, int] = {}
        for index, entry in enumerate(entries, start=1):
            if on_progress:
                on_progress(index, total, f"正在下载 [{entry.name}] ({index}/{total})...")
            try:
                items = self.download_character(entry, language=language)
                summary[entry.name] = len(items)
            except Exception as exc:
                if not skip_errors:
                    raise
                self.logger.warning("角色 [%s] 下载跳过: %s", entry.name, exc)
                summary[entry.name] = 0
                if on_progress:
                    on_progress(index, total, f"跳过 [{entry.name}] ({index}/{total}): {exc}")
        return summary
