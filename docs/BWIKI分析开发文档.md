# BWIKI分析开发文档

## 版本信息
- 当前文档版本：v1.2.0
- 对应软件版本：v0.3.0
- 更新日期：2026-12-19
- 目标站点：`https://wiki.biligame.com/ys`
- 对应实现：[bwiki_parser.py](../src/crawler/bwiki_parser.py) / [service.py](../src/crawler/service.py) / [fetcher.py](../src/core/fetcher.py) / [downloader.py](../src/crawler/downloader.py)

## 一、站点架构与实测结论
- **底层系统**：MediaWiki，开放标准 API 接口 `https://wiki.biligame.com/ys/api.php`。
- **接入与限流**：站点前端接入腾讯云 EdgeOne（响应头 `Server: TencentEdgeOne`）。连续无间隔的高频页面请求或触发重定向时，网关会返回 **HTTP 567** 限流页。
  - 页面抓取默认设置请求间隔 `delay = 1.5s`，并对状态码 `429 / 500 / 502 / 503 / 504 / 567` 启用阶梯退避重试（`max(delay, 2.0) * attempt`）。
  - 静态音频 CDN（`patchwiki.biligame.com`）相对宽松，默认下载间隔为 `0.2s`，同样具备失败重试。
- **渲染方式**：语音列表、四语台词文本与音频直链全部直接包含在服务端返回的静态 HTML 中，无需浏览器引擎渲染，仅使用 Python 标准库（`urllib.request` + `html.parser` + `json` + `re`）即可完成全链路抓取。

## 二、角色列表获取方案
### 1. 入口接口与分页
使用 MediaWiki 分类成员查询接口拉取「角色语音」分类下全部页面：
```text
https://wiki.biligame.com/ys/api.php?action=query&list=categorymembers&cmtitle=Category%3A%E8%A7%92%E8%89%B2%E8%AF%AD%E9%9F%B3&cmlimit=500&format=json
```
- 单次请求最多返回 500 条（实测当前全量 136 条原始成员，1 次请求即可拉完，无重定向）。
- 若响应 JSON 包含 `continue.cmcontinue`，通过 `BwikiParser.extract_next_page_url` 自动拼接 `&cmcontinue=<cursor>` 翻页合并并按 URL 去重。
- 离线/降级兼容：`BwikiParser.parse_character_list` 同时支持解析 `#mw-pages` 分类页 HTML 及「角色筛选」页 `tr[data-param1]` 表格。

### 2. 过滤与名称规整规则
- 仅保留主命名空间（`ns == 0`），并过滤包含 `数据组指南`、`教程`、`模板`、`Category:`、`Template:`、`User:` 等关键词的非角色语音页（实测过滤掉 `数据组指南/教程/角色语音页面` 后得到 **135** 个有效条目）。
- 页面标题到展示名称的映射：
  - `<角色名>语音` -> `<角色名>`（例如 `胡桃语音` -> `胡桃`、`安柏语音` -> `安柏`）
  - `旅行者语音/<分支>` -> `旅行者（<分支>）`（例如 `旅行者语音/荧` -> `旅行者（荧）`、`旅行者语音/空` -> `旅行者（空）`）
  - 其余特殊语音页（如 `「正机之神」`、`纯水精灵·洛蒂娅`）保留原标题。
- 语音页 URL 拼接规则：`https://wiki.biligame.com/ys/<URL编码后的页面标题>`，编码时保留子页面斜杠 `/`（避免 `旅行者语音/荧` 被编码成 `%2F` 引发跳转）。

## 三、语音页面 DOM 结构与四语映射
角色语音页将全部语音按分类组织在标签页组件内，且每条语音同时输出桌面端（`div.visible-md`）与移动端（`div.visible-xs`）两套视图：

### 1. 分类标签映射
- 标签栏：`<ul class="resp-tabs-list ...">` 下的 `<span class="tab-panel">分类名</span>`（如：`角色语音`、`元素战技`、`元素爆发`、`打开宝箱`、`生命值低`、`同伴生命值低`、`倒下`、`受击`、`加入队伍`、`其他`）。
- 内容区：`<div class="resp-tabs-container">` 下的直接子级 `<div class="resp-tab-content">`，与 `tab-panel` 按下标一一对应。

### 2. 语音条目结构（主解析：移动端表格 `div.visible-xs > table.wikitable`）
主解析仅提取移动端视图以获得清晰的表头语义并避免与桌面端重复抓取：
- 自动跳过顶部含 `div.voice_lang_m` 或不含音频节点的 CV 信息表。
- 标准 4 行结构：
  1. `tr[0]`：`<th colspan="4">语音标题</th>`
  2. `tr[1]`：`<th>中</th><th>日</th><th>英</th><th>韩</th>`（按表头文字动态建立语言列索引，不依赖固定列顺序）
  3. `tr[2]`：4 个 `<td>` 音频单元格，内含播放器占位节点：
     ```html
     <div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/3/3f/73ne3fbhw4emno2z3ss6wf7zjdmpph9.mp3" data-mode="default"></div>
     ```
     注意 `data-src` 中的冒号会被 HTML 实体转义为 `&#58;`，提取后必须执行 `html.unescape()`。
  4. `tr[3]`：`<td colspan="4">` 内嵌四语台词文本容器：
     | 内部语言代码 | 表格列头关键词 | 移动端文本 class | 桌面端文本 class |
     | :--- | :--- | :--- | :--- |
     | `zh` | `中` / `中文` / `汉语` | `voice_text_chs_m` | `voice_text_chs` |
     | `ja` | `日` / `日文` / `日语` | `voice_text_jp_m` | `voice_text_jp` |
     | `en` | `英` / `英文` / `英语` | `voice_text_en_m` | `voice_text_en` |
     | `ko` | `韩` / `韩文` / `韩语` | `voice_text_kr_m` | `voice_text_kr` |
- **缺失音频处理**：若某条语音在所选语言列中无 `bikit-audio[data-src]`（例如部分角色个别英文/韩文槽位未上传），解析器跳过该空槽而不中断整页抓取。
- **桌面端兜底**：若页面不存在 `visible-xs` 表格，自动降级解析 `visible-md` 下的 `display: table` 6 列结构（第 1 列标题、第 2~5 列依次为中/日/英/韩音频、第 6 列四语文本）。

## 四、音频 CDN、下载与防覆盖策略
- **CDN 路径**：`https://patchwiki.biligame.com/images/ys/<hash前缀>/<随机文件名>.mp3`，实测响应头 `Content-Type: audio/mpeg`，文件头为标准 `ID3`（MP3）。
- **请求头要求**：实测 `patchwiki.biligame.com` 不强制校验 `Referer` 与 Cookie，但 `AudioDownloader` 默认携带标准浏览器 `User-Agent` 及 `Referer: <角色语音页URL>`（兜底 `https://wiki.biligame.com/ys/`），并对非 ASCII URL 路径自动进行安全编码。
- **重名消歧与防覆盖**：
  1. 解析阶段（`BwikiParser._disambiguate_titles`）：同一角色若出现重名标题，跨分类先添加 `<分类>_<标题>` 前缀，同分类再按序追加 `_1`、`_2`。
  2. 下载阶段（`AudioDownloader.build_target_path`）：清洗 Windows/POSIX 非法路径字符后，借助批次 `used_paths` 集合检测碰撞并自动追加 `_2`、`_3`，避免不同语音覆盖同一路径；采用 `.part` 临时文件写入并校验非空后再原子替换。
- **保存路径**：
  - 音频：`data/audio/<角色名>/<语言代码>/<语音标题>.<原后缀>`
  - 元数据：`data/metadata/<角色名>_<语言代码>.json`

## 五、实测记录（2026-12-19）
- **角色列表 API**：拉取 `Category:角色语音` 返回 135 个有效角色条目（含可玩角色、旅行者空/荧分页面及部分周本 BOSS 语音页）。
- **单角色四语解析（胡桃 `胡桃语音`，HTML 424,064 字节）**：
  - `zh`：77 条（10 个分类，标题全部唯一）
  - `en`：76 条（10 个分类，1 条缺失音频直链自动跳过）
  - `ja`：77 条（10 个分类，标题全部唯一）
  - `ko`：77 条（10 个分类，标题全部唯一）
- **音频下载验证**：
  - 中文「初次见面…」：`160,876` 字节，HTTP 200，`ID3` MP3 文件头有效。
  - 日文「初次见面…」：`185,644` 字节，HTTP 200，`ID3` MP3 文件头有效。
