"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: Wiki 页面基础抓取模块。
@description: 封装 HTTP 页面请求，支持中文 URL 规范化编码、自定义请求头、超时控制、请求限速及 HTTP 429/567 退避重试。
@change: 2026-12-19 MumeTrace 新增 URL 路径安全编码、自定义请求头与 BWIKI EdgeOne 567/429 退避重试机制。
"""

import time
from typing import Optional
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request, urlopen

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504, 567}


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
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 20.0,
        delay: float = 1.5,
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

    @staticmethod
    def normalize_url(url: str) -> str:
        """
        对包含中文或特殊字符的 URL 路径与查询串进行安全百分号编码。

        @param url: 原始 URL 字符串。
        @type url: str
        @return: 可直接用于 urllib 请求的 ASCII 安全 URL。
        @rtype: str
        """
        parts = urlsplit(url.strip())
        safe_path = quote(parts.path, safe="/:@!$&'()*+,;=-._~%")
        safe_query = quote(parts.query, safe="=&:@!$'()*+,;/-._~%")
        safe_fragment = quote(parts.fragment, safe=":@!$&'()*+,;=-._~%")
        return urlunsplit((parts.scheme, parts.netloc, safe_path, safe_query, safe_fragment))

    def fetch_html(
        self,
        url: str,
        encoding: str = "utf-8",
        headers: Optional[dict[str, str]] = None,
    ) -> str:
        """
        抓取指定 URL 的 HTML 或 API 文本响应。

        @param url: 目标 Wiki 页面或 API URL。
        @type url: str
        @param encoding: 页面解码字符集，默认为 utf-8。
        @type encoding: str
        @param headers: 可选附加 HTTP 请求头。
        @type headers: Optional[dict[str, str]]
        @return: 解码后的响应文本字符串。
        @rtype: str
        @raise RuntimeError: 当超过最大重试次数或遇到不可重试 HTTP 错误时抛出。
        """
        target_url = self.normalize_url(url)
        request_headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        if headers:
            request_headers.update(headers)

        last_error: Optional[Exception] = None
        for attempt in range(1, self.max_retries + 1):
            try:
                request = Request(target_url, headers=request_headers)
                with urlopen(request, timeout=self.timeout) as response:
                    html = response.read().decode(encoding, errors="replace")
                if self.delay > 0:
                    time.sleep(self.delay)
                return html
            except HTTPError as exc:
                last_error = exc
                if exc.code not in RETRYABLE_STATUS_CODES:
                    raise RuntimeError(
                        f"抓取页面失败 ({url}): HTTP {exc.code} {exc.reason}"
                    ) from exc
                if attempt < self.max_retries:
                    backoff = max(self.delay, 2.0) * attempt
                    time.sleep(backoff)
            except (URLError, TimeoutError, OSError) as exc:
                last_error = exc
                if attempt < self.max_retries:
                    backoff = max(self.delay, 1.0) * attempt
                    time.sleep(backoff)

        raise RuntimeError(f"抓取页面失败 ({url}): {last_error}")
