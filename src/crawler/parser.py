"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: Wiki 角色列表与语音页面解析基类模块。
@description: 定义各原神 Wiki 站点解析器的统一抽象接口，包含角色列表入口构造、分页续传提取与语音明细解析。
@change: 2026-12-19 MumeTrace 新增 get_character_list_url 与 extract_next_page_url 可选扩展钩子。
"""

from typing import Optional

from src.core.models import CharacterEntry, VoiceItem, WikiSite


class VoiceParser:
    """
    负责从原神 Wiki 页面中提取角色列表与角色语音信息的解析器基类。
    """

    def get_character_list_url(self, site: WikiSite) -> str:
        """
        根据站点配置返回实际用于拉取角色列表的入口 URL。

        @param site: 目标 Wiki 站点配置。
        @type site: WikiSite
        @return: 角色列表页面或 API 的完整 URL。
        @rtype: str
        """
        return site.url

    def extract_next_page_url(self, content: str, site: WikiSite) -> Optional[str]:
        """
        若角色列表响应包含分页游标，返回下一页请求 URL；否则返回 None。

        @param content: 当前页抓取到的原始响应文本。
        @type content: str
        @param site: 目标 Wiki 站点配置。
        @type site: WikiSite
        @return: 下一页 URL，无后续分页时返回 None。
        @rtype: Optional[str]
        """
        return None

    def parse_character_list(
        self,
        html: str,
        site_name: str,
    ) -> list[CharacterEntry]:
        """
        解析 Wiki 站点的角色列表页面。

        @param html: 抓取到的 Wiki 页面 HTML 或 API 文本原文。
        @type html: str
        @param site_name: 所属 Wiki 站点名称。
        @type site_name: str
        @return: 解析得到的 CharacterEntry 列表。
        @rtype: list[CharacterEntry]
        @raise NotImplementedError: 尚未针对具体目标 Wiki 站点实现角色列表解析规则。
        """
        raise NotImplementedError(
            f"站点 [{site_name}] 尚未实现角色列表解析规则，请先接入对应站点解析逻辑。"
        )

    def parse_voice_list(
        self,
        html: str,
        character: str,
        language: str = "zh",
    ) -> list[VoiceItem]:
        """
        解析角色语音页面并返回结构化语音列表。

        @param html: 抓取到的 Wiki 页面 HTML 原文。
        @type html: str
        @param character: 角色名称。
        @type character: str
        @param language: 配音语言标识，默认为 zh。
        @type language: str
        @return: 解析得到的 VoiceItem 列表。
        @rtype: list[VoiceItem]
        @raise NotImplementedError: 尚未针对具体目标 Wiki 站点实现语音解析规则。
        """
        raise NotImplementedError(
            "请根据目标 Wiki 站点（如 B站 BWIKI、米游社观测枢或 Fandom）的页面/接口结构实现解析逻辑。"
        )
