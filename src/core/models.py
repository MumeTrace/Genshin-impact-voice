"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.2.0
@summary: 核心数据模型定义模块。
@description: 定义 WikiSite、CharacterEntry、VoiceItem 数据类及支持的配音语言映射。
@change: 2026-12-19 MumeTrace 新增 SUPPORTED_LANGUAGES（zh/en/ja/ko）。
"""

from dataclasses import asdict, dataclass
from typing import Optional

SUPPORTED_LANGUAGES: dict[str, str] = {
    "zh": "中文",
    "en": "英文 (English)",
    "ja": "日文 (日本語)",
    "ko": "韩文 (한국어)",
}


@dataclass
class WikiSite:
    """
    Wiki 站点配置数据结构。

    @ivar name: 站点显示名称。
    @type name: str
    @ivar url: 站点主页或入口 URL。
    @type url: str
    """

    name: str
    url: str


@dataclass
class CharacterEntry:
    """
    角色条目数据结构，用于搜索匹配与下载调度。

    @ivar name: 角色名称。
    @type name: str
    @ivar url: 角色语音页面 URL。
    @type url: str
    @ivar site_name: 所属 Wiki 站点名称。
    @type site_name: str
    """

    name: str
    url: str
    site_name: str = ""


@dataclass
class VoiceItem:
    """
    单条角色语音的数据结构。

    @ivar character: 角色名称。
    @type character: str
    @ivar language: 配音语言（如 中/日/英/韩）。
    @type language: str
    @ivar category: 语音分类（如 战斗、闲聊、资料等）。
    @type category: str
    @ivar title: 语音标题。
    @type title: str
    @ivar text: 语音对应的台词文本。
    @type text: str
    @ivar audio_url: Wiki 原始音频链接。
    @type audio_url: str
    @ivar local_path: 下载后的本地音频保存路径。
    @type local_path: Optional[str]
    """

    character: str
    language: str
    category: str
    title: str
    text: str
    audio_url: str
    local_path: Optional[str] = None

    def to_dict(self) -> dict:
        """
        将语音数据模型转换为字典。

        @return: 包含所有语音字段的字典。
        @rtype: dict
        """
        return asdict(self)
