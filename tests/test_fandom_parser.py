"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: FandomParser 离线单元测试模块。
@description: 覆盖 Fandom MediaWiki 角色列表分页解析、四语语音子页映射、HTML 语音表与 .ogg 直链提取、
             简繁标签页去重、跨行 rowspan 继承、重名标题消歧及异常边界处理。
"""

from __future__ import annotations

import json
import unittest
from typing import Optional
from urllib.parse import parse_qs, urlsplit

from src.core.models import CharacterEntry, WikiSite
from src.crawler.fandom_parser import FandomParser


class _StubFetcher:
    """用于离线测试的 WikiFetcher 替身，按顺序或 URL 映射返回预设响应并记录调用轨迹。"""

    def __init__(self, responses: dict[str, str] | list[str]) -> None:
        self._responses = responses
        self._index = 0
        self.calls: list[tuple[str, Optional[dict[str, str]]]] = []

    def fetch_html(
        self,
        url: str,
        encoding: str = "utf-8",
        headers: Optional[dict[str, str]] = None,
    ) -> str:
        self.calls.append((url, headers))
        if isinstance(self._responses, list):
            if self._index >= len(self._responses):
                raise AssertionError(f"超出预设响应数量，第 {self._index + 1} 次请求: {url}")
            resp = self._responses[self._index]
            self._index += 1
            return resp
        if url not in self._responses:
            raise AssertionError(f"未命中预设响应 URL: {url}")
        return self._responses[url]


class TestFandomParser(unittest.TestCase):
    """FandomParser 离线单元测试套件。"""

    def setUp(self) -> None:
        self.parser = FandomParser()
        self.site = WikiSite(name="Fandom", url="https://genshin-impact.fandom.com/")

    # ------------------------------------------------------------------
    # 请求头与入口 URL
    # ------------------------------------------------------------------
    def test_get_request_headers_contains_referer_and_ua(self) -> None:
        headers = self.parser.get_request_headers()
        self.assertIn("User-Agent", headers)
        self.assertEqual(headers["Referer"], "https://genshin-impact.fandom.com/")
        self.assertIn("Accept", headers)

    def test_get_character_list_url_variants(self) -> None:
        url_default = self.parser.get_character_list_url()
        url_str = self.parser.get_character_list_url("https://genshin-impact.fandom.com/wiki/Main_Page")
        url_site = self.parser.get_character_list_url(self.site)
        self.assertEqual(url_default, url_str)
        self.assertEqual(url_default, url_site)

        parsed = urlsplit(url_default)
        qs = parse_qs(parsed.query)
        self.assertEqual(parsed.netloc, "genshin-impact.fandom.com")
        self.assertEqual(parsed.path, "/api.php")
        self.assertEqual(qs["action"], ["query"])
        self.assertEqual(qs["list"], ["categorymembers"])
        self.assertEqual(qs["cmtitle"], ["Category:Character_Voice-Overs"])
        self.assertEqual(qs["format"], ["json"])

        url_page2 = self.parser.get_character_list_url(self.site, cmcontinue="page|12345")
        qs2 = parse_qs(urlsplit(url_page2).query)
        self.assertEqual(qs2["cmcontinue"], ["page|12345"])

    def test_extract_cmcontinue_and_next_page_url(self) -> None:
        payload = json.dumps(
            {
                "continue": {"cmcontinue": "page|4855|99", "continue": "-||"},
                "query": {"categorymembers": []},
            }
        )
        self.assertEqual(self.parser.extract_cmcontinue(payload), "page|4855|99")
        next_url = self.parser.extract_next_page_url(payload, self.site)
        self.assertIsNotNone(next_url)
        self.assertIn("cmcontinue=page%7C4855%7C99", next_url or "")

        no_more = json.dumps({"batchcomplete": "", "query": {"categorymembers": []}})
        self.assertIsNone(self.parser.extract_cmcontinue(no_more))
        self.assertIsNone(self.parser.extract_next_page_url(no_more, self.site))
        self.assertIsNone(self.parser.extract_cmcontinue("<html>not json</html>"))

    # ------------------------------------------------------------------
    # 角色列表解析与分页拉取
    # ------------------------------------------------------------------
    def test_parse_character_list_deduplicates_languages_and_regions(self) -> None:
        raw_json = json.dumps(
            {
                "query": {
                    "categorymembers": [
                        {"pageid": 1, "ns": 0, "title": "Hu Tao/Voice-Overs"},
                        {"pageid": 2, "ns": 0, "title": "Hu Tao/Voice-Overs/Chinese"},
                        {"pageid": 3, "ns": 0, "title": "Hu Tao/Voice-Overs/Japanese"},
                        {"pageid": 4, "ns": 0, "title": "Hu Tao/Voice-Overs/Korean"},
                        {"pageid": 5, "ns": 0, "title": "Traveler/Voice-Overs/Mondstadt"},
                        {"pageid": 6, "ns": 0, "title": "Traveler/Voice-Overs/Chinese/Liyue"},
                        {"pageid": 7, "ns": 0, "title": "Arataki Itto"},
                        {"pageid": 8, "ns": 0, "title": "Category:Ignored"},
                    ]
                }
            }
        )
        entries = self.parser.parse_character_list(raw_json, site_name="Fandom")
        self.assertEqual([e.name for e in entries], ["Hu Tao", "Traveler", "Arataki Itto"])
        self.assertEqual(
            entries[0].url,
            "https://genshin-impact.fandom.com/wiki/Hu_Tao/Voice-Overs",
        )
        self.assertEqual(
            entries[2].url,
            "https://genshin-impact.fandom.com/wiki/Arataki_Itto/Voice-Overs",
        )
        self.assertTrue(all(e.site_name == "Fandom" for e in entries))

    def test_parse_character_list_special_characters_and_html_fallback(self) -> None:
        special_json = json.dumps(
            {
                "query": {
                    "categorymembers": [
                        {"title": "Kujou Sara/Voice-Overs"},
                        {"title": "Character & Co?/Voice-Overs"},
                    ]
                }
            }
        )
        entries = self.parser.parse_character_list(special_json)
        self.assertEqual(len(entries), 2)
        self.assertIn("Character_%26_Co%3F/Voice-Overs", entries[1].url)

        html_fallback = (
            '<div><a href="/wiki/Amber/Voice-Overs">Amber</a>'
            '<a href="/wiki/Amber/Voice-Overs/Chinese">Amber ZH</a>'
            '<a href="/wiki/Kaedehara_Kazuha/Voice-Overs">Kazuha</a></div>'
        )
        html_entries = self.parser.parse_character_list(html_fallback)
        self.assertEqual([e.name for e in html_entries], ["Amber", "Kaedehara Kazuha"])
        self.assertEqual(self.parser.parse_character_list(""), [])

    def test_parse_character_list_raises_on_api_error(self) -> None:
        err_json = json.dumps({"error": {"code": "badtitle", "info": "Invalid category"}})
        with self.assertRaises(RuntimeError):
            self.parser.parse_character_list(err_json)

    def test_fetch_character_list_auto_pagination_and_cycle_guard(self) -> None:
        page1 = json.dumps(
            {
                "continue": {"cmcontinue": "tok_2"},
                "query": {
                    "categorymembers": [
                        {"title": "Amber/Voice-Overs"},
                        {"title": "Amber/Voice-Overs/Chinese"},
                        {"title": "Hu Tao/Voice-Overs"},
                    ]
                },
            }
        )
        page2 = json.dumps(
            {
                "batchcomplete": "",
                "query": {
                    "categorymembers": [
                        {"title": "Hu Tao/Voice-Overs/Korean"},
                        {"title": "Zhongli/Voice-Overs"},
                    ]
                },
            }
        )
        fetcher = _StubFetcher([page1, page2])
        entries = self.parser.fetch_character_list(fetcher, self.site)

        self.assertEqual([e.name for e in entries], ["Amber", "Hu Tao", "Zhongli"])
        self.assertEqual(len(fetcher.calls), 2)
        self.assertIn("cmcontinue=tok_2", fetcher.calls[1][0])
        self.assertEqual(fetcher.calls[0][1]["Referer"], "https://genshin-impact.fandom.com/")

        # 验证重复游标不会导致死循环
        loop_page = json.dumps(
            {
                "continue": {"cmcontinue": "same_token"},
                "query": {"categorymembers": [{"title": "Amber/Voice-Overs"}]},
            }
        )
        loop_fetcher = _StubFetcher([loop_page, loop_page])
        loop_entries = self.parser.fetch_character_list(loop_fetcher, self.site)
        self.assertEqual(len(loop_entries), 1)
        self.assertEqual(len(loop_fetcher.calls), 2)

    # ------------------------------------------------------------------
    # 四语子页映射与音频直链清洗
    # ------------------------------------------------------------------
    def test_build_voice_page_title_all_four_languages(self) -> None:
        self.assertEqual(
            self.parser.build_voice_page_title("Hu Tao", "en"),
            "Hu_Tao/Voice-Overs",
        )
        self.assertEqual(
            self.parser.build_voice_page_title("Hu Tao", "zh"),
            "Hu_Tao/Voice-Overs/Chinese",
        )
        self.assertEqual(
            self.parser.build_voice_page_title("Hu Tao", "ja"),
            "Hu_Tao/Voice-Overs/Japanese",
        )
        self.assertEqual(
            self.parser.build_voice_page_title("Hu Tao", "ko"),
            "Hu_Tao/Voice-Overs/Korean",
        )
        # 传入已带其他语言后缀的 URL 时自动归一化替换
        self.assertEqual(
            self.parser.build_voice_page_title(
                "https://genshin-impact.fandom.com/wiki/Yae_Miko/Voice-Overs/Japanese",
                "zh",
            ),
            "Yae_Miko/Voice-Overs/Chinese",
        )
        # 传入 api.php?page=... URL 时也能正确提取
        self.assertEqual(
            self.parser.build_voice_page_title(
                "https://genshin-impact.fandom.com/api.php?action=parse&page=Kaedehara_Kazuha%2FVoice-Overs",
                "ko",
            ),
            "Kaedehara_Kazuha/Voice-Overs/Korean",
        )

    def test_build_voice_page_title_invalid_inputs(self) -> None:
        with self.assertRaises(ValueError):
            self.parser.build_voice_page_title("Amber", "fr")
        with self.assertRaises(ValueError):
            self.parser.build_voice_page_title("   ", "en")

    def test_clean_audio_url(self) -> None:
        raw = (
            "https://static.wikia.nocookie.net/gensin-impact/images/c/cb/"
            "VO_ZH_Hu_Tao_Hello.ogg/revision/latest?cb=20210419174716&amp;path-prefix=en"
        )
        expected = "https://static.wikia.nocookie.net/gensin-impact/images/c/cb/VO_ZH_Hu_Tao_Hello.ogg"
        self.assertEqual(self.parser.clean_audio_url(raw), expected)

        proto_rel = "//static.wikia.nocookie.net/gensin-impact/images/a/a1/VO_Amber_Hello.ogg/revision/latest"
        self.assertEqual(
            self.parser.clean_audio_url(proto_rel),
            "https://static.wikia.nocookie.net/gensin-impact/images/a/a1/VO_Amber_Hello.ogg",
        )
        self.assertEqual(self.parser.clean_audio_url(expected), expected)

    # ------------------------------------------------------------------
    # 语音表格解析（真实 Fandom DOM 结构）
    # ------------------------------------------------------------------
    def test_parse_voice_list_zh_tabber_rowspan_and_multi_audio(self) -> None:
        sample_html = """
        <div class="mw-parser-output">
          <h2><span class="mw-headline" id="Story">Story</span><span class="mw-editsection">[edit]</span></h2>
          <div class="wds-tabber">
            <ul class="wds-tabs">
              <li class="wds-tabs__tab wds-is-current"><div class="wds-tabs__tab-label">Simplified</div></li>
              <li class="wds-tabs__tab"><div class="wds-tabs__tab-label">Traditional</div></li>
            </ul>
            <div class="wds-tab__content wds-is-current">
              <table class="wikitable voice-over-table">
                <tbody>
                  <tr class="hidden"><th>Title and Requirements</th><th>Details</th></tr>
                  <tr><th class="mobile-only"><span lang="zh">初次见面…</span><div><small>(Hello)</small></div></th></tr>
                  <tr>
                    <th class="hidden" rowspan="1"><span lang="zh">初次见面…</span><div id="Hello"><small>(Hello)</small></div></th>
                    <td>
                      <span class="audio-button custom-theme focusable">
                        <span class="hidden"><a href="https://static.wikia.nocookie.net/gensin-impact/images/c/cb/VO_ZH_Hu_Tao_Hello.ogg/revision/latest?cb=20210419" class="internal">Media:VO_ZH_Hu_Tao_Hello.ogg</a></span>
                        <span class="mobile-only"><audio data-src="https://static.wikia.nocookie.net/gensin-impact/images/c/cb/VO_ZH_Hu_Tao_Hello.ogg/revision/latest?cb=20210419"><a href="https://genshin-impact.fandom.com/wiki/File:VO_ZH_Hu_Tao_Hello.ogg">file</a></audio></span>
                      </span>&#160;<span lang="zh">唷，找本堂主有何贵干呀？</span><sup>[1]</sup>
                      <div lang="zh-rm"><small><i>Yo, zhao ben tangzhu?</i></small></div>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div class="wds-tab__content">
              <table class="wikitable voice-over-table">
                <tbody>
                  <tr>
                    <th class="hidden" rowspan="1"><span lang="zh-Hant">初次見面…</span></th>
                    <td>
                      <span class="audio-button">
                        <a href="https://static.wikia.nocookie.net/gensin-impact/images/c/cb/VO_ZH_Hu_Tao_Hello.ogg/revision/latest?cb=20210419">Media:VO_ZH_Hu_Tao_Hello.ogg</a>
                      </span><span lang="zh-Hant">唷，找本堂主有何貴幹呀？</span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <h2><span class="mw-headline" id="Combat">Combat</span><span class="mw-editsection">[edit]</span></h2>
          <div class="wds-tabber">
            <ul class="wds-tabs">
              <li class="wds-tabs__tab wds-is-current"><div class="wds-tabs__tab-label">Simplified</div></li>
              <li class="wds-tabs__tab"><div class="wds-tabs__tab-label">Traditional</div></li>
            </ul>
            <div class="wds-tab__content wds-is-current">
              <table class="wikitable">
                <tbody>
                  <tr class="hidden"><th>Title</th><th>Details</th></tr>
                  <tr class="mobile-only"><th><span lang="zh">元素战技</span></th></tr>
                  <tr>
                    <th class="hidden" rowspan="2"><span lang="zh">元素战技</span><br/><small>(Elemental Skill)</small></th>
                    <td>
                      <span class="audio-button"><a href="https://static.wikia.nocookie.net/gensin-impact/images/a/a1/VO_ZH_Hu_Tao_Skill_01.ogg/revision/latest?cb=1">Media:1</a></span>
                      <span lang="zh">喝！</span>
                    </td>
                  </tr>
                  <tr>
                    <td>
                      <span class="audio-button"><a href="https://static.wikia.nocookie.net/gensin-impact/images/a/a2/VO_ZH_Hu_Tao_Skill_02.ogg/revision/latest?cb=1">Media:2</a></span>
                      <span lang="zh">起！</span>
                    </td>
                  </tr>
                  <tr>
                    <th class="hidden" rowspan="1"><span lang="zh">受击</span></th>
                    <td>
                      <span class="audio-button"><a href="https://static.wikia.nocookie.net/gensin-impact/images/b/b1/VO_ZH_Hu_Tao_Hit_01.ogg/revision/latest?cb=1">Media:h1</a></span>
                      <span class="audio-button"><a href="https://static.wikia.nocookie.net/gensin-impact/images/b/b2/VO_ZH_Hu_Tao_Hit_02.ogg/revision/latest?cb=1">Media:h2</a></span>
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
            <div class="wds-tab__content">
              <table class="wikitable">
                <tbody>
                  <tr>
                    <th class="hidden"><span lang="zh-Hant">元素戰技</span></th>
                    <td><span class="audio-button"><a href="https://static.wikia.nocookie.net/gensin-impact/images/a/a1/VO_ZH_Hu_Tao_Skill_01.ogg/revision/latest?cb=1">Media:1</a></span>喝！</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>

          <h2><span class="mw-headline" id="Translation_Notes">Translation Notes</span></h2>
          <table class="wikitable">
            <tr><th>Note</th><td><span class="audio-button"><a href="https://static.wikia.nocookie.net/gensin-impact/images/z/zz/Should_Skip.ogg">skip</a></span></td></tr>
          </table>
        </div>
        """
        # 验证可直接传入 action=parse JSON 包装响应
        wrapped = json.dumps({"parse": {"title": "Hu Tao/Voice-Overs/Chinese", "text": {"*": sample_html}}})
        items = self.parser.parse_voice_list(wrapped, character="Hu Tao", language="zh")

        self.assertEqual(len(items), 5)
        # 1. Story 简体条目（无拼音、无脚注、无繁体重复）
        self.assertEqual(items[0].category, "Story")
        self.assertEqual(items[0].title, "初次见面…")
        self.assertEqual(items[0].text, "唷，找本堂主有何贵干呀？")
        self.assertEqual(items[0].language, "zh")
        self.assertTrue(items[0].audio_url.endswith("/VO_ZH_Hu_Tao_Hello.ogg"))
        self.assertNotIn("revision/latest", items[0].audio_url)

        # 2. Combat rowspan 跨行继承与自动编号
        self.assertEqual(items[1].category, "Combat")
        self.assertEqual(items[1].title, "元素战技 (1)")
        self.assertEqual(items[1].text, "喝！")
        self.assertEqual(items[2].title, "元素战技 (2)")
        self.assertEqual(items[2].text, "起！")

        # 3. 单 td 多音频按钮拆分为独立 VoiceItem 并消歧
        self.assertEqual(items[3].title, "受击 (1)")
        self.assertEqual(items[3].text, "")
        self.assertEqual(items[4].title, "受击 (2)")
        self.assertTrue(items[4].audio_url.endswith("/VO_ZH_Hu_Tao_Hit_02.ogg"))

    def test_parse_voice_list_traveler_aether_lumine_tabs_preserved(self) -> None:
        html = """
        <h2><span class="mw-headline">Combat</span></h2>
        <div class="wds-tabber">
          <ul class="wds-tabs">
            <li class="wds-tabs__tab wds-is-current"><div class="wds-tabs__tab-label">Aether</div></li>
            <li class="wds-tabs__tab"><div class="wds-tabs__tab-label">Lumine</div></li>
          </ul>
          <div class="wds-tab__content wds-is-current">
            <table class="wikitable">
              <tr><th>Elemental Skill</th><td><audio data-src="https://static.wikia.nocookie.net/gensin-impact/images/1/11/VO_Aether_Skill.ogg/revision/latest"></audio> Windblade!</td></tr>
            </table>
          </div>
          <div class="wds-tab__content">
            <table class="wikitable">
              <tr><th>Elemental Skill</th><td><audio data-src="https://static.wikia.nocookie.net/gensin-impact/images/2/22/VO_Lumine_Skill.ogg/revision/latest"></audio> Windblade!</td></tr>
            </table>
          </div>
        </div>
        """
        items = self.parser.parse_voice_list(html, character="Traveler", language="en")
        self.assertEqual(len(items), 2)
        self.assertEqual([i.title for i in items], ["Elemental Skill (1)", "Elemental Skill (2)"])
        self.assertTrue(items[0].audio_url.endswith("VO_Aether_Skill.ogg"))
        self.assertTrue(items[1].audio_url.endswith("VO_Lumine_Skill.ogg"))

    def test_parse_voice_list_filename_collision_and_error_handling(self) -> None:
        # 两个不同标点但清洗文件名后冲突的标题（Chat: A vs Chat/ A）
        html = """
        <h2>Story</h2>
        <table class="wikitable">
          <tr><th>Chat: A</th><td><a href="https://static.wikia.nocookie.net/gensin-impact/images/1/11/VO_1.ogg">m1</a>Line 1</td></tr>
          <tr><th>Chat/ A</th><td><a href="https://static.wikia.nocookie.net/gensin-impact/images/2/22/VO_2.ogg">m2</a>Line 2</td></tr>
        </table>
        """
        items = self.parser.parse_voice_list(html, character="Amber", language="en")
        self.assertEqual(len(items), 2)
        sanitized_titles = {self.parser._normalize_title_key(i.title) for i in items}
        self.assertEqual(len(sanitized_titles), 2)

        with self.assertRaises(RuntimeError):
            self.parser.parse_voice_list(
                json.dumps({"error": {"code": "missingtitle", "info": "Page does not exist"}}),
                character="Unknown",
                language="en",
            )
        self.assertEqual(self.parser.parse_voice_list("", character="Amber", language="en"), [])

    # ------------------------------------------------------------------
    # 高层 fetch_voice_list 集成测试
    # ------------------------------------------------------------------
    def test_fetch_voice_list_routes_language_subpage(self) -> None:
        entry = CharacterEntry(
            name="Hu Tao",
            url="https://genshin-impact.fandom.com/wiki/Hu_Tao/Voice-Overs",
            site_name="Fandom",
        )
        expected_api = self.parser.build_voice_api_url(entry.url, language="ja")
        payload = json.dumps(
            {
                "parse": {
                    "title": "Hu Tao/Voice-Overs/Japanese",
                    "text": {
                        "*": (
                            '<h2>Story</h2><table class="wikitable"><tr>'
                            '<th><span lang="ja">初めまして…</span></th>'
                            '<td><span class="audio-button">'
                            '<a href="https://static.wikia.nocookie.net/gensin-impact/images/f/fe/VO_JA_Hu_Tao_Hello.ogg/revision/latest?cb=1">m</a>'
                            '</span><span lang="ja">堂主の私に何か用かな？</span></td></tr></table>'
                        )
                    },
                }
            }
        )
        fetcher = _StubFetcher({expected_api: payload})
        items = self.parser.fetch_voice_list(fetcher, entry, language="ja")

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].language, "ja")
        self.assertEqual(items[0].title, "初めまして…")
        self.assertEqual(items[0].text, "堂主の私に何か用かな？")
        self.assertEqual(fetcher.calls[0][1]["Referer"], "https://genshin-impact.fandom.com/")

        with self.assertRaises(ValueError):
            self.parser.fetch_voice_list(fetcher, entry, language="es")


if __name__ == "__main__":
    unittest.main()
