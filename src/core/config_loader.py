"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: 配置文件读取与运行路径解析模块。
@description: 负责读取 config/configuration.json 并解析为站点列表；同时兼容源码运行与 PyInstaller 单文件 exe 运行路径。
@change: 2026-12-19 MumeTrace 新增 PyInstaller frozen 模式路径解析与内置配置兜底。
"""

import json
import sys
from pathlib import Path
from typing import Any

from src.core.models import WikiSite

# 兼容源码运行与 PyInstaller 打包后的 exe 运行路径
if getattr(sys, "frozen", False):
    PROJECT_ROOT = Path(sys.executable).resolve().parent
    BUNDLE_ROOT = Path(getattr(sys, "_MEIPASS", PROJECT_ROOT)).resolve()
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
    BUNDLE_ROOT = PROJECT_ROOT

DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "configuration.json"
BUNDLED_CONFIG_PATH = BUNDLE_ROOT / "config" / "configuration.json"
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_AUDIO_DIR = DEFAULT_DATA_DIR / "audio"
DEFAULT_METADATA_DIR = DEFAULT_DATA_DIR / "metadata"
DEFAULT_LOG_DIR = PROJECT_ROOT / "logs"


def load_config(
    config_path: Path | str = DEFAULT_CONFIG_PATH,
) -> list[dict[str, Any]] | dict[str, Any]:
    """
    从指定路径加载 JSON 配置文件；打包为独立 exe 时若外部无配置文件则自动回退至内置默认配置。

    @param config_path: 配置文件路径。
    @type config_path: Path | str
    @return: 解析后的配置数据。
    @rtype: list[dict[str, Any]] | dict[str, Any]
    @raise FileNotFoundError: 当外部与内置配置文件均不存在时抛出。
    """
    path = Path(config_path)
    candidates: list[Path] = [path]
    if not path.is_absolute():
        candidates.append(PROJECT_ROOT / path)
        candidates.append(BUNDLE_ROOT / path)
    if path == DEFAULT_CONFIG_PATH or path.name == "configuration.json":
        candidates.append(BUNDLED_CONFIG_PATH)

    resolved_path: Path | None = None
    for candidate in candidates:
        if candidate.exists():
            resolved_path = candidate.resolve()
            break

    if resolved_path is None:
        raise FileNotFoundError(f"配置文件不存在: {path.resolve()}")

    with resolved_path.open("r", encoding="utf-8") as file:
        return json.load(file)


def load_wiki_sites(
    config_path: Path | str = DEFAULT_CONFIG_PATH,
) -> list[WikiSite]:
    raw = load_config(config_path)
    entries = raw if isinstance(raw, list) else raw.get("sites", [])

    sites: list[WikiSite] = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name", "")).strip()
        url = str(item.get("url", "")).strip()
        if url:
            sites.append(WikiSite(name=name or url, url=url))
    return sites
