"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.1.0
@summary: 基础读取与公共设施子包。
@description: 提供配置读取、数据模型、日志初始化与基础 HTTP 抓取能力。
"""

from src.core.config_loader import (
    DEFAULT_AUDIO_DIR,
    DEFAULT_CONFIG_PATH,
    DEFAULT_DATA_DIR,
    DEFAULT_LOG_DIR,
    DEFAULT_METADATA_DIR,
    PROJECT_ROOT,
    load_config,
    load_wiki_sites,
)
from src.core.fetcher import WikiFetcher
from src.core.logger import setup_logger
from src.core.models import SUPPORTED_LANGUAGES, CharacterEntry, VoiceItem, WikiSite

__all__ = [
    "CharacterEntry",
    "DEFAULT_AUDIO_DIR",
    "DEFAULT_CONFIG_PATH",
    "DEFAULT_DATA_DIR",
    "DEFAULT_LOG_DIR",
    "DEFAULT_METADATA_DIR",
    "PROJECT_ROOT",
    "SUPPORTED_LANGUAGES",
    "VoiceItem",
    "WikiSite",
    "WikiFetcher",
    "load_config",
    "load_wiki_sites",
    "setup_logger",
]
