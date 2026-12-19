# Fandom分析开发文档

## 版本信息
- 当前文档版本：v1.2.0
- 对应软件版本：v0.3.0
- 更新日期：2026-12-19
- 目标站点：`https://genshin-impact.fandom.com/`
- 实现模块：`src/crawler/fandom_parser.py`、`tests/test_fandom_parser.py`

## 一、站点实测结论与网络特征
1. **接口可达性**：`https://genshin-impact.fandom.com/api.php` 在本机环境可直接访问，无 Cloudflare JS 挑战拦截；但单页解析响应体积较大（中文语音页约 524 KB），偶发响应耗时超过 20 秒，抓取器建议配置 `timeout >= 25.0s` 并保留重试与退避间隔（建议 `delay >= 1.0s`）。
2. **CDN 防盗链（Varnish HTTP 403）**：音频托管在 `static.wikia.nocookie.net`（路径使用历史库名 `gensin-impact`，而非 `genshin-impact`）。实测该 CDN 节点会强制校验请求头 `Referer`：
   - 不带 `Referer` 请求 `.ogg` 直链返回 **HTTP 403 Forbidden**（`Server: Varnish`）。
   - 携带 `Referer: https://genshin-impact.fandom.com/` 后返回 **HTTP 200**、`Content-Type: application/ogg`，文件头为标准 `OggS`。
3. **直链后缀清理**：页面内提取的原始链接通常带有 `/revision/latest?cb=<timestamp>`（如 `.../VO_ZH_Hu_Tao_Hello.ogg/revision/latest?cb=20210419174716`）。实测剥离 `/revision/latest...` 后，纯净 `.ogg` 地址与原地址返回完全一致的字节流（以胡桃中文「初次见面…」为例均为 238,269 字节），且能保证 `AudioDownloader.build_target_path()` 正确识别 `.ogg` 扩展名而不是回退为 `.mp3`。

## 二、MediaWiki API 协议与四语子页规律

### 1. 角色列表分页拉取
采用 MediaWiki 标准分类查询接口：
```http
GET https://genshin-impact.fandom.com/api.php?action=query&list=categorymembers&cmtitle=Category%3ACharacter_Voice-Overs&cmlimit=500&cmnamespace=0&format=json
```
- **分页续传**：当响应包含 `continue.cmcontinue` 时，将其作为下一请求的 `cmcontinue` 参数继续拉取，直到该字段消失（实测 536 条原始成员分 2 页返回）。
- **选用 `Category:Character_Voice-Overs` 的原因**：`Category:Playable_Characters` 包含 `Aether`、`Lumine` 及各元素 `Traveler (Anemo)` 等独立词条，但这些页面并不存在对应的 `/Voice-Overs` 子页（例如 `Aether/Voice-Overs` 返回 `missingtitle`）；而 `Category:Character_Voice-Overs` 涵盖全部实际存在语音页的角色，同时包含多语子页（`/Chinese`、`/Japanese`、`/Korean`）与旅行者地区子页（`/Mondstadt`、`/Liyue` 等）。按 `/Voice-Overs` 截断前缀并去重后，可得到 127 个有效角色入口（含 `Traveler`）。

### 2. 四语语音子页映射
实测确认英文、中文、日文、韩文四个语言版本分别位于独立子页：

| 语言代码 | Fandom 页面标题规律 | 示例（胡桃） |
| :--- | :--- | :--- |
| `en` | `<PageTitle>/Voice-Overs` | `Hu_Tao/Voice-Overs` |
| `zh` | `<PageTitle>/Voice-Overs/Chinese` | `Hu_Tao/Voice-Overs/Chinese` |
| `ja` | `<PageTitle>/Voice-Overs/Japanese` | `Hu_Tao/Voice-Overs/Japanese` |
| `ko` | `<PageTitle>/Voice-Overs/Korean` | `Hu_Tao/Voice-Overs/Korean` |

获取渲染后 HTML 的 API 请求为：
```http
GET https://genshin-impact.fandom.com/api.php?action=parse&page=Hu_Tao%2FVoice-Overs%2FChinese&prop=text&format=json
```
响应中的 HTML 位于 `parse.text["*"]`；若页面不存在，MediaWiki 返回 `{"error": {"code": "missingtitle", ...}}`。

## 三、页面 HTML 结构与解析规则
`FandomParser` 基于标准库 `html.parser.HTMLParser` 实现流式解析，针对 Fandom 原神 Wiki 的真实 DOM 结构做了以下处理：

1. **章节归类与无关区块过滤**：通过 `<h2>` / `<h3>` 识别语音分类（主要为 `Story` 与 `Combat`），剥离编辑按钮 `[edit]`；自动忽略 `Translation Notes`、`Navigation`、`Contents` 等非语音区块及 `navbox` 导航表。
2. **多标签页（`wds-tabber`）处理**：
   - 中文语音页（`/Chinese`）的 Story 与 Combat 表格均被 `wds-tabber` 包裹为 `Simplified`（简体）与 `Traditional`（繁体）两个页签，二者指向同一批 `.ogg` 音频。解析器检测到 `Simplified` / `Traditional` 成对标签时仅解析简体页签，避免音频双倍重复。
   - 旅行者页面的 `wds-tabber` 为 `Aether` / `Lumine` 双主角页签，二者对应不同配音文件，解析器会全部保留。
3. **响应式重复标题与 `rowspan` 继承**：
   - Fandom 表格为移动端额外插入 `<tr class="mobile-only">` 或 `<th class="mobile-only">` 重复行，桌面端标题行则标记 `<th class="hidden" rowspan="N">`。解析器跳过 `mobile-only` 元素，保留桌面端 `<th>` 并维护 `rowspan` 计数，使战斗语音的后续无 `<th>` 行正确继承所属标题。
   - 提取标题时默认忽略 `<small>` 附注（如外语页中的 `(Hello)` 英文对照、解锁条件或说明），保持文件名简洁。
4. **单单元格多音频拆分与台词清洗**：
   - 每个 `<span class="audio-button">` 内同时存在 `<a class="internal" href="...">` 与 `<audio data-src="...">` 两份相同直链，每个按钮仅采集一条并经 `clean_audio_url()` 清洗。
   - 战斗受击、跳跃、开伞等条目常在同一个 `<td>` 内并列多个 `audio-button`，解析器逐个拆分为独立 `VoiceItem`。
   - 台词正文自动剔除 `audio-button` 内部占位文本（`Media:VO_...`）、拼音/罗马音区块（`lang="zh-rm"` / `ja-rm` / `ko-rm`）与脚注 `<sup>`。
5. **去重与重名标题安全处理**：
   - 以清洗后的 `audio_url` 去重，防止同条音频重复下载。
   - 对同角色同语言下重名或经文件系统非法字符替换后冲突的标题（如 `Elemental Skill` 多条变体或 `Chat: A` / `Chat/ A`），统一追加 ` (1)`、` (2)` 编号，避免下载落盘时覆盖已有文件。

## 四、模块接口设计
`FandomParser(VoiceParser)`（位于 `src/crawler/fandom_parser.py`）向 `CrawlerService` 暴露的核心方法如下：

- `get_request_headers(self) -> dict[str, str]`：返回包含 `User-Agent`、`Referer`、`Accept`、`Accept-Language` 的请求头字典。
- `get_character_list_url(self, site_url: WikiSite | str = "", cmcontinue: Optional[str] = None) -> str`：构造角色分类查询 API URL（兼容基类传入 `WikiSite` 或直接传入字符串）。
- `extract_next_page_url(self, content: str, site: WikiSite | str = "") -> Optional[str]`：提取 `cmcontinue` 并生成下一页 URL。
- `parse_character_list(self, html: str, site_name: str = "Fandom") -> list[CharacterEntry]`：解析 MediaWiki JSON（支持 HTML 回退）并去重返回角色条目。
- `fetch_character_list(self, fetcher: WikiFetcher, site: WikiSite) -> list[CharacterEntry]`：自动翻页拉取全部角色条目（内置重复游标防死循环保护）。
- `parse_voice_list(self, html: str, character: str, language: str = "en") -> list[VoiceItem]`：解析原始 HTML 或 `action=parse` JSON，输出去重、标题唯一化的语音列表。
- `fetch_voice_list(self, fetcher: WikiFetcher, entry: CharacterEntry, language: str = "zh") -> list[VoiceItem]`：校验语言代码，映射到对应语言子页并抓取解析。
- 辅助方法：`build_voice_page_title(...)`、`build_voice_api_url(...)`、`clean_audio_url(...)`、`extract_cmcontinue(...)`。

## 五、集成注意事项与边界情况
1. **下载器请求头透传（关键）**：当前 `AudioDownloader.download()` 仅发送 `User-Agent`，未携带 `Referer`。主服务集成 Fandom 路由时，必须将 `FandomParser.get_request_headers()`（至少包含 `Referer: https://genshin-impact.fandom.com/`）传入音频下载请求，否则 `static.wikia.nocookie.net` 会稳定返回 HTTP 403。
2. **单角色部分语言缺失**：`Category:Character_Voice-Overs` 实测共有 127 个基础词条，其中 126 个具备中/日/韩全部三个外语子页（含 1 个非自机活动条目 `Night Hunt in Snow` 仅存在英文页）。当目标语言子页不存在时，`fetch_voice_list` 会抛出带 `missingtitle` 说明的 `RuntimeError`，上层调度需做好捕获与提示。
3. **旅行者地区子页**：`Traveler/Voice-Overs` 主页收录常规战斗语音（209 条，含空/荧双页签），而旅行者的区域闲聊/资料语音拆分在 `Traveler/Voice-Overs/<Region>`（如 `Mondstadt`、`Liyue`、`Fontaine` 等）独立子页中，当前默认按主语音页抓取。
4. **超时配置**：中文语音页体积接近 500 KB 以上，若网络波动易触发短超时，建议 `CrawlerService` 对 Fandom 站点使用 `timeout >= 25.0s`。

## 六、验证记录
- **离线单元测试**：执行 `python -m unittest tests.test_fandom_parser -v`，14 项用例全部通过（退出码 0），覆盖分类分页、循环游标保护、四语子页映射、简繁页签去重、旅行者双页签保留、`rowspan` 继承、单 `<td>` 多音频拆分、`.ogg` 直链清洗、重名与文件名冲突消歧及 API 异常处理。
- **联网冒烟测试**（临时目录执行并在结束后自动清理）：
  - `fetch_character_list` 自动翻页 2 次，获取去重后 **127** 个角色条目；
  - `fetch_voice_list` 实测解析胡桃（`Hu Tao`）四语语音：`en` **119** 条（Story 52 / Combat 67）、`zh` **118** 条（Story 52 / Combat 66）、`ja` **118** 条（Story 52 / Combat 66）、`ko` **118** 条（Story 52 / Combat 66）；
  - 携带 `Referer` 下载清洗后的 `VO_ZH_Hu_Tao_Hello.ogg` 成功，返回 HTTP 200、`application/ogg`、**238,269 字节**、文件头 `OggS`，保存文件名 `初次见面….ogg`。
