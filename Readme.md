# Genshin-impact-voice

原神 Wiki 角色语音爬虫工具（当前版本：**v0.3.0**），基于 Python 标准库实现，零第三方依赖，内置 Tkinter 图形界面，支持下载角色语音音频及对应的台词元数据。

## 功能特性

- **多站点支持**：
  | 站点 | 数据来源 | 音频格式 | 多语言支持 |
  | --- | --- | --- | --- |
  | **B站 BWIKI** | `wiki.biligame.com/ys`（MediaWiki API + 页面 DOM） | `.mp3` | 中 / 英 / 日 / 韩 |
  | **米游社观测枢** | `baike.mihoyo.com/ys/obc/`（频道列表 + HoYoWiki `entry_page`） | `.mp3` | 中 / 英 / 日 / 韩 |
  | **Fandom** | `genshin-impact.fandom.com`（MediaWiki `api.php`） | `.ogg` | 中 / 英 / 日 / 韩 |
- **四语自由切换**：支持选择中文（`zh`）、英文（`en`）、日文（`ja`）、韩文（`ko`），按 `data/audio/<角色名>/<语言代码>/` 自动分目录归档。
- **图形界面操作**：下拉选择 Wiki 站点与配音语言，实时关键字搜索匹配角色名称，支持单个角色下载与批量全部下载。
- **稳定下载机制**：内置请求限速、退避重试、断点跳过已存在文件、`.part` 原子写入与重名标题自动编号防覆盖。

## 快速开始

### 方式一：直接运行独立 `.exe`（推荐，免装 Python）

1. 前往 [Releases](https://github.com/MumeTrace/Genshin-impact-voice/releases/latest) 下载 `GenshinVoiceCrawler.exe`。
2. 双击运行即可打开图形界面，无需配置 Python 环境。
3. 下载结果默认保存在 `.exe` 同级目录的 `data/` 下，运行日志保存在 `logs/` 下；如需自定义站点配置，可在同级目录放置 `config/configuration.json` 覆盖内置配置。

### 方式二：从源码运行

需要 Python 3.12+（无需额外安装第三方依赖）：

```powershell
# 启动图形界面
python -m src.main

# 命令行模式查看已配置站点与语言
python -m src.main --cli --lang ja

# 运行全部单元测试
python -m unittest discover -s tests -v
```

### 自行打包独立 `.exe`

如已安装 PyInstaller，可在项目根目录执行：

```powershell
python -m PyInstaller --noconfirm --clean --onefile --windowed --name "GenshinVoiceCrawler" --paths "." --add-data "config/configuration.json;config" src/main.py
```

## 项目结构

```text
Genshin-impact-voice/
├── config/                  # 站点配置文件（configuration.json）
├── data/                    # 输出目录（audio/ 音频、metadata/ 元数据）
├── docs/                    # 开发规范、技术文档、使用手册及各站点分析文档
├── logs/                    # 运行日志
├── src/
│   ├── core/                # 基础配置加载、数据模型、日志与 HTTP 抓取
│   ├── crawler/             # 三站解析器、下载器、导出器与业务调度服务
│   ├── ui/                  # Tkinter 桌面界面
│   └── main.py              # 程序入口
└── tests/                   # 各站点离线单元测试
```

## 文档索引

- [用户使用手册](docs/使用手册.md)
- [项目开发技术文档](docs/项目开发技术文档.md)
- [开发规范](docs/开发规范.md)
- [BWIKI 分析开发文档](docs/BWIKI分析开发文档.md)
- [米游社观测分析开发文档](docs/米游社观测分析开发文档.md)
- [Fandom 分析开发文档](docs/Fandom分析开发文档.md)

## 说明

角色名称、台词文本及语音音频版权均归属米哈游（HoYoverse）及各 Wiki 站点维护方，本项目仅限个人学习与研究使用，请合理控制抓取频率。
