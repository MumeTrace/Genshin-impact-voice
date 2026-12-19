"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.1.0
@summary: 日志初始化与管理模块。
@description: 创建并配置同时输出到控制台与 logs/ 文件的 Logger 实例。
"""

import logging
import sys
from pathlib import Path

from src.core.config_loader import DEFAULT_LOG_DIR


def setup_logger(
    name: str = "genshin_voice",
    log_dir: Path | str = DEFAULT_LOG_DIR,
    level: int = logging.INFO,
) -> logging.Logger:
    """
    创建并配置输出到控制台与日志文件的 Logger 实例。

    @param name: Logger 名称。
    @type name: str
    @param log_dir: 日志文件存放目录。
    @type log_dir: Path | str
    @param level: 日志级别，默认为 logging.INFO。
    @type level: int
    @return: 配置完成的 Logger 对象。
    @rtype: logging.Logger
    """
    logger = logging.getLogger(name)
    logger.setLevel(level)

    if logger.handlers:
        return logger

    log_path = Path(log_dir)
    log_path.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = logging.FileHandler(
        log_path / f"{name}.log",
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)

    if sys.stderr is not None:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    logger.addHandler(file_handler)
    return logger
