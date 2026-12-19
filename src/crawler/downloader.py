"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.2.0
@summary: 语音音频下载与本地去重模块。
@description: 负责音频文件下载、文件名合法化过滤、按角色与语言分目录保存、已存在文件跳过及本地路径回填。
@change: 2026-12-19 MumeTrace 新增按语言代码（zh/en/ja/ko）分子目录保存。
"""

import re
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from src.core.models import VoiceItem


class AudioDownloader:
    """
    负责将语音音频下载到本地并支持已存在文件跳过。

    @ivar output_dir: 音频文件保存根目录。
    @type output_dir: Path
    @ivar user_agent: 下载请求使用的 User-Agent。
    @type user_agent: str
    @ivar timeout: 单次下载超时时间（秒）。
    @type timeout: float
    """

    def __init__(
        self,
        output_dir: Path | str = "data/audio",
        user_agent: str = "Mozilla/5.0 (compatible; GenshinVoiceCrawler/0.1.0)",
        timeout: float = 30.0,
    ) -> None:
        """
        初始化音频下载器。

        @param output_dir: 音频保存根目录。
        @type output_dir: Path | str
        @param user_agent: HTTP User-Agent 请求头。
        @type user_agent: str
        @param timeout: 下载超时时间（秒）。
        @type timeout: float
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent
        self.timeout = timeout

    @staticmethod
    def sanitize_filename(name: str) -> str:
        """
        过滤文件名中的 Windows/POSIX 非法路径字符。

        @param name: 原始名称字符串。
        @type name: str
        @return: 合法化的安全文件名。
        @rtype: str
        """
        cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
        return cleaned or "untitled"

    def build_target_path(self, item: VoiceItem) -> Path:
        """
        根据语音条目生成本地保存路径（按角色与配音语言分目录，避免多语言覆盖）。

        @param item: 语音数据模型实例。
        @type item: VoiceItem
        @return: 目标音频文件的本地 Path 对象。
        @rtype: Path
        """
        lang_code = self.sanitize_filename(item.language or "zh")
        char_dir = self.output_dir / self.sanitize_filename(item.character) / lang_code
        char_dir.mkdir(parents=True, exist_ok=True)

        parsed_url = urlparse(item.audio_url)
        suffix = Path(parsed_url.path).suffix or ".mp3"
        filename = f"{self.sanitize_filename(item.title)}{suffix}"
        return char_dir / filename

    def download(self, item: VoiceItem, overwrite: bool = False) -> Path:
        """
        下载单条语音音频文件，并回填 VoiceItem.local_path。

        @param item: 语音数据模型实例。
        @type item: VoiceItem
        @param overwrite: 若文件已存在是否覆盖下载，默认为 False。
        @type overwrite: bool
        @return: 本地音频文件路径。
        @rtype: Path
        """
        target_path = self.build_target_path(item)
        if target_path.exists() and not overwrite:
            item.local_path = str(target_path)
            return target_path

        request = Request(item.audio_url, headers={"User-Agent": self.user_agent})
        with urlopen(request, timeout=self.timeout) as response:
            data = response.read()

        target_path.write_bytes(data)
        item.local_path = str(target_path)
        return target_path
