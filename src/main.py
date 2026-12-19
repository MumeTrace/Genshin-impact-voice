"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: 原神 Wiki 语音爬虫主入口模块。
@description: 默认启动 Tkinter 桌面界面，也支持通过 --cli 与 --lang 参数查看站点与配音语言配置。
@change: 2026-12-19 MumeTrace 新增 --lang 参数支持（zh/en/ja/ko）。
@change: 2026-12-19 MumeTrace 同步版本说明至 v0.3.0。
"""

import argparse
import sys
import tkinter as tk
from pathlib import Path

if not getattr(sys, "frozen", False):
    _PROJECT_ROOT = Path(__file__).resolve().parents[1]
    if str(_PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(_PROJECT_ROOT))

from src import __version__
from src.core.config_loader import DEFAULT_CONFIG_PATH
from src.core.models import SUPPORTED_LANGUAGES
from src.crawler.service import CrawlerService
from src.ui.app import VoiceCrawlerApp, launch_app


def run_self_test(
    output_file: str,
    config_path: Path | str = DEFAULT_CONFIG_PATH,
) -> None:
    """
    无阻塞打包自检：验证配置加载、三站路由与 Tkinter 界面初始化并写入结果文件。

    @param output_file: 自检结果输出文件路径。
    @type output_file: str
    @param config_path: 配置文件路径。
    @type config_path: Path | str
    """
    service = CrawlerService(config_path=config_path)
    sites = service.get_sites()
    parsers = [type(service.get_parser_for_site(s.name, s.url)).__name__ for s in sites]
    root = tk.Tk()
    root.withdraw()
    app = VoiceCrawlerApp(root, service=service)
    site_count = len(app.sites)
    langs = list(app._language_codes)
    root.destroy()
    Path(output_file).write_text(
        f"version={__version__}\nsites={site_count}\nparsers={','.join(parsers)}\nlangs={','.join(langs)}\n",
        encoding="utf-8",
    )


def run_cli(
    config_path: Path | str = DEFAULT_CONFIG_PATH,
    language: str = "zh",
) -> None:
    """
    命令行模式入口：输出已配置的 Wiki 站点与当前选中的配音语言。

    @param config_path: 配置文件路径，默认动态定位至项目根目录下的 config/configuration.json。
    @type config_path: Path | str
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
        default=str(DEFAULT_CONFIG_PATH),
        help="指定 JSON 配置文件路径",
    )
    parser.add_argument(
        "--lang",
        default="zh",
        choices=list(SUPPORTED_LANGUAGES.keys()),
        help="指定配音语言（zh/en/ja/ko），默认 zh",
    )
    parser.add_argument(
        "--self-test",
        default="",
        help="运行打包自检并将结果写入指定文件后退出",
    )
    args = parser.parse_args()

    if args.self_test:
        run_self_test(output_file=args.self_test, config_path=args.config)
    elif args.cli:
        run_cli(config_path=args.config, language=args.lang)
    else:
        launch_app()


if __name__ == "__main__":
    main()
