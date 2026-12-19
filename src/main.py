"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.2.0
@summary: 原神 Wiki 语音爬虫主入口模块。
@description: 默认启动 Tkinter 桌面界面，也支持通过 --cli 与 --lang 参数查看站点与配音语言配置。
@change: 2026-12-19 MumeTrace 新增 --lang 参数支持（zh/en/ja/ko）。
"""

import argparse

from src.core.models import SUPPORTED_LANGUAGES
from src.crawler.service import CrawlerService
from src.ui.app import launch_app


def run_cli(
    config_path: str = "config/configuration.json",
    language: str = "zh",
) -> None:
    """
    命令行模式入口：输出已配置的 Wiki 站点与当前选中的配音语言。

    @param config_path: 配置文件路径，默认为 config/configuration.json。
    @type config_path: str
    @param language: 配音语言代码（zh/en/ja/ko），默认为 zh。
    @type language: str
    @return: 无返回值。
    @rtype: None
    """
    service = CrawlerService(config_path=config_path)
    sites = service.get_sites()
    print(f"当前配音语言：{SUPPORTED_LANGUAGES[language]} ({language})")
    print(f"已加载 {len(sites)} 个 Wiki 站点：")
    for idx, site in enumerate(sites, start=1):
        print(f"  {idx}. {site.name} -> {site.url}")


def main() -> None:
    """
    解析命令行参数并启动界面或命令行模式。
    """
    parser = argparse.ArgumentParser(description="原神 Wiki 语音爬虫")
    parser.add_argument(
        "--cli",
        action="store_true",
        help="以命令行模式运行（不启动图形界面）",
    )
    parser.add_argument(
        "--config",
        default="config/configuration.json",
        help="指定 JSON 配置文件路径",
    )
    parser.add_argument(
        "--lang",
        default="zh",
        choices=list(SUPPORTED_LANGUAGES.keys()),
        help="指定配音语言（zh/en/ja/ko），默认 zh",
    )
    args = parser.parse_args()

    if args.cli:
        run_cli(config_path=args.config, language=args.lang)
    else:
        launch_app()


if __name__ == "__main__":
    main()
