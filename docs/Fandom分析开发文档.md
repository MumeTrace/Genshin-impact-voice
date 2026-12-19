# Fandom分析开发文档

## 版本信息
- 当前文档版本：v1.1.0
- 对应软件版本：v0.2.0
- 调研日期：2026-12-19
- 目标站点：`https://genshin-impact.fandom.com/`

> **真实性说明**：本文档基于公开资料整理，区分「已确认机制」与「待实机抓包/请求核验项」。编写解析器前需确认本机网络可达性及目标页面模板结构。

## 一、站点技术特征（已确认）
- **底层架构**：基于 **MediaWiki** 托管的国际化百科站点。
- **编程接口**：提供标准官方 MediaWiki API：`https://genshin-impact.fandom.com/api.php`。
  - 获取页面 HTML：`action=parse&page=<页面名>&format=json`
  - 解析文件直链：`action=query&titles=File:<文件名>&prop=imageinfo&iiprop=url&format=json`
- **页面组织**：角色语音通常位于独立子页（如 `Character_Name/Voice-Overs`）或分类页面（`Category:Character Voice-Overs`）。
- **音频托管**：托管于 `static.wikia.nocookie.net`，主要格式为 **`.ogg`**（形如 `https://static.wikia.nocookie.net/genshin-impact/images/.../filename.ogg`）。
- **多语言覆盖**：英文站为主，部分角色语音子页包含多语言（`zh` / `en` / `ja` / `ko`）台词与音频链接。

## 二、抓取与开发方案
1. **角色列表获取**：通过 `api.php` 查询角色分类或一览页，构建 `CharacterEntry(name, url, site_name="Fandom")`。
2. **多语言语音提取**：
   - 根据用户选择的语言代码（`zh` / `en` / `ja` / `ko`），匹配对应语音子页或音频文件命名/列。
   - 优先使用 `action=parse` 获取结构化 HTML 提取 `static.wikia.nocookie.net` 的 `.ogg` 链接；若仅获得 `File:` 标题，再调用 `prop=imageinfo` 解析真实下载直链。
3. **请求头与限速**：设置清晰的自定义 `User-Agent`（避免被默认脚本 UA 拦截），保留请求间隔（建议 `>= 1.0s`）。
4. **存储路径**：按 `data/audio/<角色名>/<语言代码>/<语音标题>.ogg` 归档，元数据导出为 `data/metadata/<角色名>_<语言代码>.json`。

## 三、待实机核验项
- 本机网络直连 `genshin-impact.fandom.com` 与 `static.wikia.nocookie.net` 的可达性与超时表现。
- 中/英/日/韩语音子页面命名规律及各角色覆盖完整度。
- 音频直链是否带查询参数（如 `?cb=...`）以及去重规则。
