"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.1.0
@summary: Wiki 角色列表与语音页面解析模块。
@description: 预留目标原神 Wiki 站点的角色列表与语音明细解析接口。
"""

from src.core.models import CharacterEntry, VoiceItem


class VoiceParser:
    """
    负责从原神 Wiki 页面中提取角色列表与角色语音信息。
    """

    def parse_character_list(
        self,
        html: str,
        site_name: str,
    ) -> list[CharacterEntry]:
        """
        解析 Wiki 站点的角色列表页面。

        @param html: 抓取到的 Wiki 页面 HTML 原文。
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
