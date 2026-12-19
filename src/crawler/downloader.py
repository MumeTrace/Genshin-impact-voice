"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: 语音音频下载与本地去重模块。
@description: 负责音频文件下载、URL 规范化编码、文件名合法化过滤、按角色与语言分目录保存、重名防覆盖、失败重试、已存在文件跳过及本地路径回填。
@change: 2026-12-19 MumeTrace 新增按语言代码（zh/en/ja/ko）分子目录保存。
@change: 2026-12-19 MumeTrace 新增 Referer 请求头、URL 安全编码、重试机制、非空校验与批次重名防覆盖。
"""

import re
import time
from pathlib import Path
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from src.core.config_loader import DEFAULT_AUDIO_DIR
from src.core.fetcher import DEFAULT_USER_AGENT, RETRYABLE_STATUS_CODES, WikiFetcher
from src.core.models import VoiceItem


class AudioDownloader:
    """
    负责将语音音频下载到本地并支持已存在文件跳过与重名防覆盖。

    @ivar output_dir: 音频文件保存根目录。
    @type output_dir: Path
    @ivar user_agent: 下载请求使用的 User-Agent。
    @type user_agent: str
    @ivar timeout: 单次下载超时时间（秒）。
    @type timeout: float
    @ivar referer: 默认附带的 HTTP Referer 请求头。
    @type referer: Optional[str]
    @ivar delay: 每次下载完成后的礼貌等待间隔（秒）。
    @type delay: float
    @ivar max_retries: 下载失败时的最大重试次数。
    @type max_retries: int
    """

    def __init__(
        self,
        output_dir: Path | str = DEFAULT_AUDIO_DIR,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 30.0,
        referer: Optional[str] = "https://wiki.biligame.com/ys/",
        delay: float = 0.2,
        max_retries: int = 3,
    ) -> None:
        """
        初始化音频下载器。

        @param output_dir: 音频保存根目录。
        @type output_dir: Path | str
        @param user_agent: HTTP User-Agent 请求头。
        @type user_agent: str
        @param timeout: 下载超时时间（秒）。
        @type timeout: float
        @param referer: 默认 HTTP Referer，可为 None。
        @type referer: Optional[str]
        @param delay: 下载间隔时间（秒）。
        @type delay: float
        @param max_retries: 最大重试次数。
        @type max_retries: int
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.user_agent = user_agent
        self.timeout = timeout
        self.referer = referer
        self.delay = delay
        self.max_retries = max_retries

    @staticmethod
    def sanitize_filename(name: str) -> str:
        """
        过滤文件名中的 Windows/POSIX 非法路径字符与首尾空白/点号。

        @param name: 原始名称字符串。
        @type name: str
        @return: 合法化的安全文件名。
        @rtype: str
        """
        cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip().rstrip(".")
        return cleaned or "untitled"

    def build_target_path(
        self,
        item: VoiceItem,
        used_paths: Optional[set[Path]] = None,
    ) -> Path:
        """
        根据语音条目生成本地保存路径（按角色与配音语言分目录，支持批次内重名自动编号防覆盖）。

        @param item: 语音数据模型实例。
        @type item: VoiceItem
        @param used_paths: 当前下载批次已占用的目标路径集合，用于防止重名覆盖。
        @type used_paths: Optional[set[Path]]
        @return: 目标音频文件的本地 Path 对象。
        @rtype: Path
        """
        lang_code = self.sanitize_filename(item.language or "zh")
        char_dir = self.output_dir / self.sanitize_filename(item.character) / lang_code
        char_dir.mkdir(parents=True, exist_ok=True)

        parsed_url = urlparse(item.audio_url)
        suffix = Path(parsed_url.path).suffix.lower() or ".mp3"
        base_stem = self.sanitize_filename(item.title)
        candidate = char_dir / f"{base_stem}{suffix}"

        if used_paths is not None:
            counter = 2
            while candidate in used_paths:
                candidate = char_dir / f"{base_stem}_{counter}{suffix}"
                counter += 1
            used_paths.add(candidate)

        return candidate

    def download(
        self,
        item: VoiceItem,
        overwrite: bool = False,
        referer: Optional[str] = None,
        used_paths: Optional[set[Path]] = None,
        extra_headers: Optional[dict[str, str]] = None,
    ) -> Path:
        """
        下载单条语音音频文件，并回填 VoiceItem.local_path。

        @param item: 语音数据模型实例。
        @type item: VoiceItem
        @param overwrite: 若文件已存在是否覆盖下载，默认为 False。
        @type overwrite: bool
        @param referer: 单次下载可覆盖的 HTTP Referer。
        @type referer: Optional[str]
        @param used_paths: 当前批次已分配路径集合，避免清洗后重名互相覆盖。
        @type used_paths: Optional[set[Path]]
        @param extra_headers: 单次下载附加的自定义请求头（如站点专用 Referer / Origin）。
        @type extra_headers: Optional[dict[str, str]]
        @return: 本地音频文件路径。
        @rtype: Path
        @raise ValueError: 当音频直链为空或非法时抛出。
        @raise RuntimeError: 当下载失败或返回空内容时抛出。
        """
        if not item.audio_url or not item.audio_url.strip().startswith(("http://", "https://")):
            raise ValueError(f"无效的音频直链: {item.audio_url!r}")

        target_path = self.build_target_path(item, used_paths=used_paths)
        if target_path.exists() and target_path.stat().st_size > 0 and not overwrite:
            item.local_path = str(target_path)
            return target_path

        target_url = WikiFetcher.normalize_url(item.audio_url)
        headers = {"User-Agent": self.user_agent}
        if extra_headers:
            headers.update(extra_headers)
        effective_referer = referer if referer is not None else headers.get("Referer", self.referer)
        if effective_referer:
            headers["Referer"] = WikiFetcher.normalize_url(effective_referer)

        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                request = Request(target_url, headers=headers)
                with urlopen(request, timeout=self.timeout) as response:
                    data = response.read()
                if not data:
                    raise RuntimeError(f"下载音频返回空内容 ({item.audio_url})")

                temp_path = target_path.with_suffix(target_path.suffix + ".part")
                temp_path.write_bytes(data)
                temp_path.replace(target_path)

                if self.delay > 0:
                    time.sleep(self.delay)
                item.local_path = str(target_path)
                return target_path
            except HTTPError as exc:
                last_error = exc
                if exc.code not in RETRYABLE_STATUS_CODES:
                    raise RuntimeError(
                        f"下载音频失败 ({item.audio_url}): HTTP {exc.code} {exc.reason}"
                    ) from exc
                if attempt < self.max_retries:
                    time.sleep(max(self.delay, 1.5) * attempt)
            except (URLError, TimeoutError, OSError, RuntimeError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(max(self.delay, 1.0) * attempt)

        raise RuntimeError(f"下载音频失败 ({item.audio_url}): {last_error}")
