"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.1.0
@summary: Wiki 页面基础抓取模块。
@description: 封装 HTTP 页面请求，支持 User-Agent、超时控制、请求限速与失败重试。
"""

import time
from typing import Optional
from urllib.error import URLError
from urllib.request import Request, urlopen


class WikiFetcher:
    """
    负责向目标原神 Wiki 站点发起 HTTP 请求并获取页面内容。

    @ivar user_agent: 请求使用的 User-Agent 字符串。
    @type user_agent: str
    @ivar timeout: 单次请求超时时间（秒）。
    @type timeout: float
    @ivar delay: 请求间隔限速时间（秒）。
    @type delay: float
    @ivar max_retries: 请求失败时的最大重试次数。
    @type max_retries: int
    """

    def __init__(
        self,
        user_agent: str = "Mozilla/5.0 (compatible; GenshinVoiceCrawler/0.1.0)",
        timeout: float = 15.0,
        delay: float = 1.0,
        max_retries: int = 3,
    ) -> None:
        """
        初始化抓取器参数。

        @param user_agent: HTTP User-Agent 请求头。
        @type user_agent: str
        @param timeout: 请求超时时间（秒）。
        @type timeout: float
        @param delay: 每次请求后的等待间隔（秒）。
        @type delay: float
        @param max_retries: 最大重试次数。
        @type max_retries: int
        """
        self.user_agent = user_agent
        self.timeout = timeout
        self.delay = delay
        self.max_retries = max_retries

    def fetch_html(self, url: str, encoding: str = "utf-8") -> str:
        """
        抓取指定 URL 的 HTML 页面文本。

        @param url: 目标 Wiki 页面 URL。
        @type url: str
        @param encoding: 页面解码字符集，默认为 utf-8。
        @type encoding: str
        @return: 解码后的 HTML 字符串。
        @rtype: str
        @raise RuntimeError: 当超过最大重试次数仍无法获取页面时抛出。
        """
        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                request = Request(url, headers={"User-Agent": self.user_agent})
                with urlopen(request, timeout=self.timeout) as response:
                    html = response.read().decode(encoding, errors="replace")
                if self.delay > 0:
                    time.sleep(self.delay)
                return html
            except (URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(self.delay)

        raise RuntimeError(f"抓取页面失败 ({url}): {last_error}")
