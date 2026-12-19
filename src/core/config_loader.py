"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.1.0
@summary: 配置文件读取模块。
@description: 负责读取 E:/其他/Genshin-impact-voice/config/configuration.json 并解析为站点列表或通用配置对象。
"""

import json
from pathlib import Path
from typing import Any

from src.core.models import WikiSite

# 假设当前文件位于 <项目根目录>/src/core/config.py
# parents[0] 是 core，parents[1] 是 src，parents[2] 是项目根目录
# 如果你的文件在 src/config.py（只嵌套了一层），请改成 parents[1]
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config" / "configuration.json"


def load_config(
    config_path: Path | str = DEFAULT_CONFIG_PATH,
) -> list[dict[str, Any]] | dict[str, Any]:
    path = Path(config_path)
    # 如果外部传了相对路径且当前工作目录下找不到，再尝试从项目根目录拼接
    if not path.is_absolute() and not path.exists():
        path = PROJECT_ROOT / path

    resolved_path = path.resolve()
    if not resolved_path.exists():
        raise FileNotFoundError(f"配置文件不存在: {resolved_path}")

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
