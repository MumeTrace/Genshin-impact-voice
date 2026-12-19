"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: B站 BWIKI 解析器、下载防覆盖与业务路由单元测试模块。
@description: 覆盖 MediaWiki API/HTML 角色列表解析、中英日韩四语语音提取、重名标题消歧、音频路径去重防覆盖、URL 安全编码与站点解析器路由逻辑。
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.core.fetcher import WikiFetcher
from src.core.models import CharacterEntry, VoiceItem, WikiSite
from src.crawler.bwiki_parser import BwikiParser
from src.crawler.downloader import AudioDownloader
from src.crawler.fandom_parser import FandomParser
from src.crawler.miyoushe_parser import MiyousheParser
from src.crawler.parser import VoiceParser
from src.crawler.service import CrawlerService

SAMPLE_CATEGORY_API_JSON = json.dumps(
    {
        "batchcomplete": "",
        "continue": {
            "cmcontinue": "page|NEXT_CURSOR|1234",
            "continue": "-||",
        },
        "query": {
            "categorymembers": [
                {"pageid": 9241, "ns": 0, "title": "胡桃语音"},
                {"pageid": 560, "ns": 0, "title": "安柏语音"},
                {"pageid": 1001, "ns": 0, "title": "旅行者语音/荧"},
                {"pageid": 1002, "ns": 0, "title": "旅行者语音/空"},
                {"pageid": 2001, "ns": 0, "title": "「正机之神」"},
                {"pageid": 9991, "ns": 0, "title": "数据组指南/教程/角色语音页面"},
                {"pageid": 9992, "ns": 10, "title": "Template:角色语音模板"},
            ]
        },
    },
    ensure_ascii=False,
)

SAMPLE_CATEGORY_HTML = """
<div id="mw-pages">
  <ul>
    <li><a href="/ys/%E8%83%A1%E6%A1%83%E8%AF%AD%E9%9F%B3" title="胡桃语音">胡桃语音</a></li>
    <li><a href="/ys/%E6%97%85%E8%A1%8C%E8%80%85%E8%AF%AD%E9%9F%B3/%E8%8D%A7" title="旅行者语音/荧">旅行者语音/荧</a></li>
    <li><a href="/ys/%E6%95%B0%E6%8D%AE%E7%BB%84%E6%8C%87%E5%8D%97/%E6%95%99%E7%A8%8B/%E8%A7%92%E8%89%B2%E8%AF%AD%E9%9F%B3%E9%A1%B5%E9%9D%A2" title="数据组指南/教程/角色语音页面">数据组指南/教程/角色语音页面</a></li>
  </ul>
</div>
"""

SAMPLE_VOICE_PAGE_HTML = """
<div class="resp-tabs">
  <ul class="resp-tabs-list clearfix">
    <li class="active bili-list-style"><span class="tab-panel">角色语音</span></li>
    <li class="bili-list-style"><span class="tab-panel">元素战技</span></li>
    <li class="bili-list-style"><span class="tab-panel">其他</span></li>
  </ul>
  <div class="visible-xs">
    <table class="wikitable">
      <tbody>
        <tr><th colspan="4"><div class="voice_lang_m">文本语言：</div></th></tr>
        <tr><th>汉语CV:</th><td>陶典</td><th>日语CV:</th><td>高桥李依</td></tr>
      </tbody>
    </table>
  </div>
  <div class="resp-tabs-container">
    <div class="resp-tab-content">
      <div class="visible-md visible-sm visible-lg">
        <div style="margin:2px 0px;width:100%;display: table;overflow: hidden;padding:1px;">
          <div style="display: table-cell;width:180px;">初次见面…</div>
          <div style="display: table-cell;"><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/zh_meet.mp3"></div></div>
          <div style="display: table-cell;"><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ja_meet.mp3"></div></div>
          <div style="display: table-cell;"><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/en_meet.mp3"></div></div>
          <div style="display: table-cell;"><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ko_meet.mp3"></div></div>
          <div style="display: table-cell;">
            <div class="voice_text_chs vt_active">唷，找本堂主有何贵干呀？</div>
            <div class="voice_text_jp" lang="jp">堂主の私に何か用かな？</div>
            <div class="voice_text_en" lang="en">Yoh, now just why might you be looking for me?</div>
            <div class="voice_text_kr" lang="kr">안녕, 이 당주님한텐 무슨 볼 일이야?</div>
          </div>
        </div>
      </div>
      <div class="visible-xs">
        <table class="wikitable">
          <tbody>
            <tr><th colspan="4">初次见面…</th></tr>
            <tr><th>中</th><th>日</th><th>英</th><th>韩</th></tr>
            <tr>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/zh_meet.mp3" data-mode="default"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ja_meet.mp3" data-mode="default"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/en_meet.mp3" data-mode="default"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ko_meet.mp3" data-mode="default"></div></td>
            </tr>
            <tr>
              <td colspan="4">
                <div class="voice_text_chs_m vt_active_m">唷，找本堂主有何贵干呀？<br/>往生堂第七十七代堂主就是胡桃我啦！</div>
                <div class="voice_text_jp_m" lang="jp">堂主の私に何か用かな？</div>
                <div class="voice_text_en_m" lang="en">Yoh, now just why might you be looking for me?</div>
                <div class="voice_text_kr_m" lang="kr">안녕, 이 당주님한텐 무슨 볼 일이야?</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="visible-xs">
        <table class="wikitable">
          <tbody>
            <tr><th colspan="4">缺少韩语示例</th></tr>
            <tr><th>中</th><th>日</th><th>英</th><th>韩</th></tr>
            <tr>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/zh_partial.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ja_partial.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/en_partial.mp3"></div></td>
              <td></td>
            </tr>
            <tr>
              <td colspan="4">
                <div class="voice_text_chs_m">仅中英日有音频</div>
                <div class="voice_text_jp_m">日本語テキスト</div>
                <div class="voice_text_en_m">English text</div>
                <div class="voice_text_kr_m">한국어 텍스트</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <div class="resp-tab-content">
      <div class="visible-xs">
        <table class="wikitable">
          <tbody>
            <tr><th colspan="4">起！</th></tr>
            <tr><th>中</th><th>日</th><th>英</th><th>韩</th></tr>
            <tr>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/zh_skill_1.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ja_skill_1.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/en_skill_1.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ko_skill_1.mp3"></div></td>
            </tr>
            <tr>
              <td colspan="4">
                <div class="voice_text_chs_m">起！第一段</div>
                <div class="voice_text_jp_m">ほいっ！</div>
                <div class="voice_text_en_m">Rise!</div>
                <div class="voice_text_kr_m">일어나!</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="visible-xs">
        <table class="wikitable">
          <tbody>
            <tr><th colspan="4">起！</th></tr>
            <tr><th>中</th><th>日</th><th>英</th><th>韩</th></tr>
            <tr>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/zh_skill_2.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ja_skill_2.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/en_skill_2.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ko_skill_2.mp3"></div></td>
            </tr>
            <tr>
              <td colspan="4">
                <div class="voice_text_chs_m">起！第二段</div>
                <div class="voice_text_jp_m">せーの！</div>
                <div class="voice_text_en_m">Up we go!</div>
                <div class="voice_text_kr_m">자, 간다!</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
    <div class="resp-tab-content">
      <div class="visible-xs">
        <table class="wikitable">
          <tbody>
            <tr><th colspan="4">起！</th></tr>
            <tr><th>英</th><th>韩</th><th>中</th><th>日</th></tr>
            <tr>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/en_other.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ko_other.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/zh_other.mp3"></div></td>
              <td><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/ja_other.mp3"></div></td>
            </tr>
            <tr>
              <td colspan="4">
                <div class="voice_text_chs_m">跨分类同名测试</div>
                <div class="voice_text_jp_m">別カテゴリ同名テスト</div>
                <div class="voice_text_en_m">Cross category duplicate</div>
                <div class="voice_text_kr_m">다른 분류 중복 테스트</div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</div>
"""

DESKTOP_ONLY_HTML = """
<div class="resp-tabs-list"><span class="tab-panel">角色语音</span></div>
<div class="resp-tabs-container">
  <div class="resp-tab-content">
    <div class="visible-md">
      <div style="display: table; width: 100%;">
        <div style="display: table-cell;">桌面兜底标题</div>
        <div style="display: table-cell;"><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/d_zh.mp3"></div></div>
        <div style="display: table-cell;"><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/d_ja.mp3"></div></div>
        <div style="display: table-cell;"><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/d_en.mp3"></div></div>
        <div style="display: table-cell;"><div class="bikit-audio" data-src="https&#58;//patchwiki.biligame.com/images/ys/d_ko.mp3"></div></div>
        <div style="display: table-cell;">
          <div class="voice_text_chs">中文兜底</div>
          <div class="voice_text_jp">日文兜底</div>
          <div class="voice_text_en">English fallback</div>
          <div class="voice_text_kr">한국어 폴백</div>
        </div>
      </div>
    </div>
  </div>
</div>
"""


class TestBwikiParser(unittest.TestCase):
    """
    B站 BWIKI 解析器离线单元测试集。
    """

    def setUp(self) -> None:
        self.parser = BwikiParser(base_url="https://wiki.biligame.com/ys")
        self.bwiki_site = WikiSite(name="B站 BWIKI", url="https://wiki.biligame.com/ys")

    def test_parse_character_list_from_api_json(self) -> None:
        entries = self.parser.parse_character_list(
            SAMPLE_CATEGORY_API_JSON,
            site_name="B站 BWIKI",
        )
        names = [entry.name for entry in entries]
        self.assertEqual(
            names,
            ["胡桃", "安柏", "旅行者（荧）", "旅行者（空）", "「正机之神」"],
        )
        self.assertTrue(
            entries[0].url.startswith("https://wiki.biligame.com/ys/"),
        )
        # 旅行者子页路径斜杠应保留不被编码为 %2F
        self.assertIn("/", entries[2].url.removeprefix("https://wiki.biligame.com/ys/"))
        self.assertNotIn("%2F", entries[2].url)

    def test_extract_next_page_url(self) -> None:
        next_url = self.parser.extract_next_page_url(SAMPLE_CATEGORY_API_JSON, self.bwiki_site)
        self.assertIsNotNone(next_url)
        assert next_url is not None
        self.assertIn("cmcontinue=", next_url)
        self.assertIn("api.php", next_url)

        no_more_json = json.dumps({"batchcomplete": "", "query": {"categorymembers": []}})
        self.assertIsNone(self.parser.extract_next_page_url(no_more_json, self.bwiki_site))

    def test_parse_character_list_from_html_fallback(self) -> None:
        entries = self.parser.parse_character_list(SAMPLE_CATEGORY_HTML, site_name="B站 BWIKI")
        self.assertEqual([e.name for e in entries], ["胡桃", "旅行者（荧）"])

    def test_parse_voice_list_all_four_languages(self) -> None:
        zh_items = self.parser.parse_voice_list(SAMPLE_VOICE_PAGE_HTML, character="胡桃", language="zh")
        en_items = self.parser.parse_voice_list(SAMPLE_VOICE_PAGE_HTML, character="胡桃", language="en")
        ja_items = self.parser.parse_voice_list(SAMPLE_VOICE_PAGE_HTML, character="胡桃", language="ja")
        ko_items = self.parser.parse_voice_list(SAMPLE_VOICE_PAGE_HTML, character="胡桃", language="ko")

        # 中/英/日 均有 5 条（含不重名2条 + 重名3条）；韩语缺少 1 条音频，应解析出 4 条
        self.assertEqual(len(zh_items), 5)
        self.assertEqual(len(en_items), 5)
        self.assertEqual(len(ja_items), 5)
        self.assertEqual(len(ko_items), 4)

        # 验证首条四语直链反转义与台词映射
        self.assertEqual(zh_items[0].audio_url, "https://patchwiki.biligame.com/images/ys/zh_meet.mp3")
        self.assertIn("\n往生堂第七十七代堂主就是胡桃我啦！", zh_items[0].text)
        self.assertEqual(zh_items[0].category, "角色语音")

        self.assertEqual(ja_items[0].audio_url, "https://patchwiki.biligame.com/images/ys/ja_meet.mp3")
        self.assertEqual(ja_items[0].text, "堂主の私に何か用かな？")

        self.assertEqual(en_items[0].audio_url, "https://patchwiki.biligame.com/images/ys/en_meet.mp3")
        self.assertEqual(en_items[0].text, "Yoh, now just why might you be looking for me?")

        self.assertEqual(ko_items[0].audio_url, "https://patchwiki.biligame.com/images/ys/ko_meet.mp3")
        self.assertEqual(ko_items[0].text, "안녕, 이 당주님한텐 무슨 볼 일이야?")

        # 验证乱序表头（英/韩/中/日）列定位准确
        self.assertEqual(zh_items[-1].audio_url, "https://patchwiki.biligame.com/images/ys/zh_other.mp3")
        self.assertEqual(en_items[-1].audio_url, "https://patchwiki.biligame.com/images/ys/en_other.mp3")
        self.assertEqual(ja_items[-1].audio_url, "https://patchwiki.biligame.com/images/ys/ja_other.mp3")
        self.assertEqual(ko_items[-1].audio_url, "https://patchwiki.biligame.com/images/ys/ko_other.mp3")

    def test_disambiguate_duplicate_titles(self) -> None:
        zh_items = self.parser.parse_voice_list(SAMPLE_VOICE_PAGE_HTML, character="胡桃", language="zh")
        titles = [item.title for item in zh_items]
        # 所有标题均唯一，且跨分类先加分类前缀、同分类再加序号
        self.assertEqual(len(titles), len(set(titles)))
        self.assertEqual(
            titles[2:],
            ["元素战技_起！_1", "元素战技_起！_2", "其他_起！"],
        )

    def test_desktop_fallback_parsing(self) -> None:
        items = self.parser.parse_voice_list(DESKTOP_ONLY_HTML, character="测试", language="ja")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].title, "桌面兜底标题")
        self.assertEqual(items[0].audio_url, "https://patchwiki.biligame.com/images/ys/d_ja.mp3")
        self.assertEqual(items[0].text, "日文兜底")

    def test_unsupported_language_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            self.parser.parse_voice_list(SAMPLE_VOICE_PAGE_HTML, character="胡桃", language="fr")


class TestDownloaderAndServiceRouting(unittest.TestCase):
    """
    音频下载路径防覆盖、URL 编码与多站点服务路由测试集。
    """

    def test_normalize_url_handles_chinese_and_percent(self) -> None:
        raw = "https://wiki.biligame.com/ys/胡桃语音"
        normalized = WikiFetcher.normalize_url(raw)
        self.assertEqual(
            normalized,
            "https://wiki.biligame.com/ys/%E8%83%A1%E6%A1%83%E8%AF%AD%E9%9F%B3",
        )
        # 已编码 URL 不重复转义
        self.assertEqual(WikiFetcher.normalize_url(normalized), normalized)

    def test_downloader_prevents_collision_after_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            downloader = AudioDownloader(output_dir=tmpdir)
            used: set[Path] = set()
            item1 = VoiceItem("胡桃", "zh", "战斗", "语音:A/B", "1", "https://example.com/a.mp3")
            item2 = VoiceItem("胡桃", "zh", "战斗", "语音*A|B", "2", "https://example.com/b.mp3")

            path1 = downloader.build_target_path(item1, used_paths=used)
            path2 = downloader.build_target_path(item2, used_paths=used)

            self.assertNotEqual(path1, path2)
            self.assertEqual(path1.name, "语音_A_B.mp3")
            self.assertEqual(path2.name, "语音_A_B_2.mp3")

    def test_service_routes_all_three_sites_and_unknown_not_implemented(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            service = CrawlerService(
                audio_dir=Path(tmpdir) / "audio",
                metadata_dir=Path(tmpdir) / "metadata",
                delay=0.0,
            )
            bwiki_site = WikiSite("B站 BWIKI", "https://wiki.biligame.com/ys")
            mys_site = WikiSite("米游社观测枢", "https://baike.mihoyo.com/ys/obc/")
            fandom_site = WikiSite("Fandom", "https://genshin-impact.fandom.com/")
            unknown_site = WikiSite("未知站点", "https://example.com/")

            self.assertIsInstance(
                service.get_parser_for_site(bwiki_site.name, bwiki_site.url),
                BwikiParser,
            )
            self.assertIsInstance(
                service.get_parser_for_site(mys_site.name, mys_site.url),
                MiyousheParser,
            )
            self.assertIsInstance(
                service.get_parser_for_site(fandom_site.name, fandom_site.url),
                FandomParser,
            )
            self.assertIs(
                type(service.get_parser_for_site(unknown_site.name, unknown_site.url)),
                VoiceParser,
            )

            with patch.object(service.fetcher, "fetch_html", return_value="<html></html>"):
                with self.assertRaises(NotImplementedError):
                    service.list_characters(unknown_site)

    def test_service_list_characters_handles_pagination(self) -> None:
        page1 = json.dumps(
            {
                "continue": {"cmcontinue": "page|P2|2"},
                "query": {"categorymembers": [{"ns": 0, "title": "胡桃语音"}]},
            },
            ensure_ascii=False,
        )
        page2 = json.dumps(
            {
                "batchcomplete": "",
                "query": {"categorymembers": [{"ns": 0, "title": "安柏语音"}]},
            },
            ensure_ascii=False,
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            service = CrawlerService(
                audio_dir=Path(tmpdir) / "audio",
                metadata_dir=Path(tmpdir) / "metadata",
                delay=0.0,
            )
            bwiki_site = WikiSite("B站 BWIKI", "https://wiki.biligame.com/ys")
            with patch.object(service.fetcher, "fetch_html", side_effect=[page1, page2]) as mock_fetch:
                characters = service.list_characters(bwiki_site)

            self.assertEqual(mock_fetch.call_count, 2)
            self.assertEqual([c.name for c in characters], ["胡桃", "安柏"])
            self.assertEqual(
                [c.name for c in service.search_characters(characters, "胡")],
                ["胡桃"],
            )


if __name__ == "__main__":
    unittest.main()
