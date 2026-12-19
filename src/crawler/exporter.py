"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.1.0
@summary: 语音元数据导出模块。
@description: 将结构化 VoiceItem 列表导出为 UTF-8 JSON 或 CSV 文件至 data/metadata/。
"""

import csv
import json
from pathlib import Path

from src.core.config_loader import DEFAULT_METADATA_DIR
from src.core.models import VoiceItem


class MetadataExporter:
    """
    负责将爬取到的语音元数据导出为 JSON 或 CSV 文件。

    @ivar output_dir: 元数据输出根目录。
    @type output_dir: Path
    """

    def __init__(self, output_dir: Path | str = DEFAULT_METADATA_DIR) -> None:
        """
        初始化元数据导出器。

        @param output_dir: 元数据保存目录。
        @type output_dir: Path | str
        """
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def export_json(self, items: list[VoiceItem], filename: str) -> Path:
        """
        将语音列表导出为 JSON 文件。

        @param items: 语音数据模型列表。
        @type items: list[VoiceItem]
        @param filename: 输出文件名（例如 "hutao.json"）。
        @type filename: str
        @return: 导出的 JSON 文件路径。
        @rtype: Path
        """
        target_path = self.output_dir / filename
        payload = [item.to_dict() for item in items]
        with target_path.open("w", encoding="utf-8") as file:
            json.dump(payload, file, ensure_ascii=False, indent=2)
        return target_path

    def export_csv(self, items: list[VoiceItem], filename: str) -> Path:
        """
        将语音列表导出为 CSV 文件。

        @param items: 语音数据模型列表。
        @type items: list[VoiceItem]
        @param filename: 输出文件名（例如 "hutao.csv"）。
        @type filename: str
        @return: 导出的 CSV 文件路径。
        @rtype: Path
        """
        target_path = self.output_dir / filename
        fieldnames = [
            "character",
            "language",
            "category",
            "title",
            "text",
            "audio_url",
            "local_path",
        ]
        with target_path.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fieldnames)
            writer.writeheader()
            for item in items:
                writer.writerow(item.to_dict())
        return target_path
