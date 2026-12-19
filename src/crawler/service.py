"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.2.0
@summary: 爬虫业务调度服务模块。
@description: 统一封装站点读取、角色列表拉取、名称搜索匹配、多语言参数校验、单个下载与批量下载流程，供 UI 与 CLI 调用。
@change: 2026-12-19 MumeTrace 新增中/英/日/韩配音语言校验与按语言导出元数据。
"""

from collections.abc import Callable
from pathlib import Path

from src.core.config_loader import load_wiki_sites
from src.core.fetcher import WikiFetcher
from src.core.logger import setup_logger
from src.core.models import SUPPORTED_LANGUAGES, CharacterEntry, VoiceItem, WikiSite
from src.crawler.downloader import AudioDownloader
from src.crawler.exporter import MetadataExporter
from src.crawler.parser import VoiceParser


class CrawlerService:
    """
    原神 Wiki 语音爬虫业务服务层。

    @ivar config_path: 站点配置文件路径。
    @type config_path: Path | str
    @ivar fetcher: Wiki 页面抓取器。
    @type fetcher: WikiFetcher
    @ivar parser: Wiki 页面解析器。
    @type parser: VoiceParser
    @ivar downloader: 音频下载器。
    @type downloader: AudioDownloader
    @ivar exporter: 元数据导出器。
    @type exporter: MetadataExporter
    """

    def __init__(
        self,
        config_path: Path | str = "config/configuration.json",
        audio_dir: Path | str = "data/audio",
        metadata_dir: Path | str = "data/metadata",
        timeout: float = 15.0,
        delay: float = 1.0,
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
        @param timeout: 页面请求超时时间（秒）。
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

    def get_sites(self) -> list[WikiSite]:
        """
        读取配置文件中可用的 Wiki 站点列表。

        @return: WikiSite 对象列表。
        @rtype: list[WikiSite]
        """
        return load_wiki_sites(self.config_path)

    def list_characters(self, site: WikiSite) -> list[CharacterEntry]:
        """
        从指定 Wiki 站点获取角色条目列表。

        @param site: 目标 Wiki 站点对象。
        @type site: WikiSite
        @return: 角色条目列表。
        @rtype: list[CharacterEntry]
        """
        self.logger.info("正在加载站点 [%s] 角色列表: %s", site.name, site.url)
        html = self.fetcher.fetch_html(site.url)
        return self.parser.parse_character_list(html, site_name=site.name)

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

        self.logger.info(
            "正在抓取角色 [%s]（语言: %s）页面: %s",
            entry.name,
            SUPPORTED_LANGUAGES[language],
            entry.url,
        )
        html = self.fetcher.fetch_html(entry.url)
        items = self.parser.parse_voice_list(html, character=entry.name, language=language)

        for item in items:
            self.downloader.download(item)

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
    ) -> dict[str, int]:
        """
        批量下载列表中全部角色的语音。

        @param entries: 待下载的角色条目列表。
        @type entries: list[CharacterEntry]
        @param language: 配音语言标识，默认为 zh。
        @type language: str
        @param on_progress: 进度回调函数，签名为 (current, total, message)。
        @type on_progress: Callable[[int, int, str], None] | None
        @return: 各角色已下载语音数量的字典映射。
        @rtype: dict[str, int]
        """
        total = len(entries)
        summary: dict[str, int] = {}
        for index, entry in enumerate(entries, start=1):
            if on_progress:
                on_progress(index, total, f"正在下载 [{entry.name}] ({index}/{total})...")
            items = self.download_character(entry, language=language)
            summary[entry.name] = len(items)
        return summary
