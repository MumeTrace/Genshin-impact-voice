"""
@author: MumeTrace
@date: 2026-12-19
@version: v0.3.0
@summary: 米游社观测枢语音解析器离线单元测试模块。
@description: 基于观测枢真实 JSON 响应结构构造离线测试样本，覆盖角色列表解析、HoYoWiki 与旧版 content/info 双格式语音解析、四语切换、富文本清洗、标题防覆盖及异常处理。
"""

import json
import unittest
from urllib.parse import quote

from src.core.models import CharacterEntry, WikiSite
from src.crawler.miyoushe_parser import (
    MIYOUSHE_CHARACTER_LIST_API,
    MIYOUSHE_ENTRY_PAGE_API_TEMPLATE,
    MiyousheParser,
)


def _build_hoyowiki_payload(tabs: list[dict]) -> str:
    """构造贴合真实 HoYoWiki entry_page 结构的测试 JSON。"""
    role_voice_data = {
        "moduleName": "配音展示",
        "layout_": "banner",
        "list": tabs,
    }
    payload = {
        "retcode": 0,
        "message": "OK",
        "data": {
            "page": {
                "id": "1627",
                "name": "胡桃",
                "modules": [
                    {
                        "id": "145",
                        "name": "角色展示",
                        "components": [
                            {"component_id": "map_desc", "data": "{}"},
                        ],
                    },
                    {
                        "id": "153",
                        "name": "配音展示",
                        "components": [
                            {
                                "component_id": "role_voice",
                                "data": json.dumps(role_voice_data, ensure_ascii=False),
                            }
                        ],
                    },
                ],
            }
        },
    }
    return json.dumps(payload, ensure_ascii=False)


class _FakeFetcher:
    """用于测试 fetch_character_list / fetch_voice_list 的离线抓取替身。"""

    def __init__(self, responses: dict[str, str]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict | None]] = []

    def fetch_html(
        self,
        url: str,
        encoding: str = "utf-8",
        headers: dict[str, str] | None = None,
    ) -> str:
        _ = encoding
        self.calls.append((url, headers))
        if url not in self.responses:
            raise AssertionError(f"未预期的请求 URL: {url}")
        return self.responses[url]


class TestMiyousheParser(unittest.TestCase):
    """米游社观测枢解析器单元测试。"""

    def setUp(self) -> None:
        self.parser = MiyousheParser()

    def test_get_character_list_url_and_headers(self) -> None:
        site = WikiSite(name="米游社观测枢", url="https://baike.mihoyo.com/ys/obc/")
        self.assertEqual(self.parser.get_character_list_url(), MIYOUSHE_CHARACTER_LIST_API)
        self.assertEqual(self.parser.get_character_list_url(site.url), MIYOUSHE_CHARACTER_LIST_API)
        self.assertEqual(self.parser.get_character_list_url(site), MIYOUSHE_CHARACTER_LIST_API)

        headers = self.parser.get_request_headers()
        self.assertIn("User-Agent", headers)
        self.assertEqual(headers["Referer"], "https://baike.mihoyo.com/ys/obc/")
        self.assertEqual(headers["Origin"], "https://baike.mihoyo.com")

    def test_extract_content_id_and_build_detail_api_url(self) -> None:
        cases = [
            ("1627", "1627"),
            ("https://baike.mihoyo.com/ys/obc/content/500291/detail", "500291"),
            ("https://bbs.mihoyo.com/ys/obc/content/507503/detail?bbs_presentation_style=no_header", "507503"),
            ("https://api-takumi-static.mihoyo.com/common/blackboard/ys_obc/v1/content/info?app_sn=ys_obc&content_id=54", "54"),
            ("https://api-takumi-static.mihoyo.com/hoyowiki/genshin/wapi/entry_page?entry_page_id=1627", "1627"),
        ]
        for raw, expected_id in cases:
            self.assertEqual(self.parser.extract_content_id(raw), expected_id)
            self.assertEqual(
                self.parser.build_detail_api_url(raw),
                MIYOUSHE_ENTRY_PAGE_API_TEMPLATE.format(content_id=expected_id),
            )

        with self.assertRaises(ValueError):
            self.parser.build_detail_api_url("https://baike.mihoyo.com/ys/obc/")

    def test_parse_character_list_channel_25_and_disambiguation(self) -> None:
        raw_json = json.dumps(
            {
                "retcode": 0,
                "message": "OK",
                "data": {
                    "list": [
                        {
                            "id": 25,
                            "name": "角色",
                            "children": [],
                            "list": [
                                {"content_id": 1627, "title": "胡桃"},
                                {"content_id": 1627, "title": "胡桃"},  # 同 ID 去重
                                {"content_id": 500291, "title": "芙宁娜"},
                                {"content_id": 4073, "title": "旅行者·火 "},  # 尾部空格 + 重名
                                {"content_id": 4074, "title": "旅行者·火"},
                                {"content_id": "invalid", "title": "无效ID"},
                                {"content_id": 9999, "title": "   "},
                            ],
                        }
                    ]
                },
            },
            ensure_ascii=False,
        )

        entries = self.parser.parse_character_list(raw_json, site_name="米游社观测枢")
        self.assertEqual(len(entries), 4)
        self.assertEqual(entries[0].name, "胡桃")
        self.assertEqual(
            entries[0].url,
            MIYOUSHE_ENTRY_PAGE_API_TEMPLATE.format(content_id="1627"),
        )
        self.assertEqual(entries[0].site_name, "米游社观测枢")
        self.assertEqual(entries[1].name, "芙宁娜")
        self.assertEqual(entries[2].name, "旅行者·火 (4073)")
        self.assertEqual(entries[3].name, "旅行者·火 (4074)")

    def test_parse_character_list_nested_channel_189(self) -> None:
        raw_json = json.dumps(
            {
                "retcode": 0,
                "message": "OK",
                "data": {
                    "list": [
                        {
                            "id": 189,
                            "name": "图鉴",
                            "list": [],
                            "children": [
                                {
                                    "id": 5,
                                    "name": "武器",
                                    "list": [{"content_id": 1001, "title": "护摩之杖"}],
                                    "children": [],
                                },
                                {
                                    "id": 25,
                                    "name": "角色",
                                    "list": [{"content_id": 54, "title": "安柏"}],
                                    "children": [],
                                },
                            ],
                        }
                    ]
                },
            },
            ensure_ascii=False,
        )

        entries = self.parser.parse_character_list(raw_json)
        self.assertEqual([(e.name, e.url) for e in entries], [
            ("安柏", MIYOUSHE_ENTRY_PAGE_API_TEMPLATE.format(content_id="54")),
        ])

    def test_parse_voice_list_hoyowiki_all_four_languages(self) -> None:
        raw_json = _build_hoyowiki_payload(
            [
                {
                    "tab_name": "汉语",
                    "table": [
                        {
                            "name": "初次见面…",
                            "content": "<p>唷，找本堂主有何贵干呀？<br/>&nbsp;往生堂第七十七代堂主！</p>",
                            "audio_url": "https://uploadstatic.mihoyo.com/ys-obc/hutao_zh_1.mp3",
                        },
                        {
                            "name": "元素战技·其一",
                            "content": "起！",
                            "audio_url": "https://uploadstatic.mihoyo.com/ys-obc/hutao_zh_2.mp3",
                        },
                        {
                            "name": "重复链接应跳过",
                            "content": "重复",
                            "audio_url": "https://uploadstatic.mihoyo.com/ys-obc/hutao_zh_2.mp3",
                        },
                        {
                            "name": "无音频占位行",
                            "content": "暂无音频",
                            "audio_url": "",
                        },
                    ],
                },
                {
                    "tab_name": "日语",
                    "table": [
                        {
                            "name": "初次见面…",
                            "content": "日配台词",
                            "audio_url": "https://uploadstatic.mihoyo.com/ys-obc/hutao_ja_1.mp3",
                        }
                    ],
                },
                {
                    "tab_name": "英语",
                    "table": [
                        {
                            "name": "初次见面…",
                            "content": "英配台词",
                            "audio_url": "https://uploadstatic.mihoyo.com/ys-obc/hutao_en_1.mp3",
                        }
                    ],
                },
                {
                    "tab_name": "韩语",
                    "table": [
                        {
                            "name": "初次见面…",
                            "content": "韩配台词",
                            "audio_url": "https://uploadstatic.mihoyo.com/ys-obc/hutao_ko_1.mp3",
                        }
                    ],
                },
            ]
        )

        zh_items = self.parser.parse_voice_list(raw_json, character="胡桃", language="zh")
        self.assertEqual(len(zh_items), 2)
        self.assertEqual(zh_items[0].category, "资料")
        self.assertEqual(zh_items[0].title, "初次见面…")
        self.assertEqual(zh_items[0].text, "唷，找本堂主有何贵干呀？\n往生堂第七十七代堂主！")
        self.assertEqual(zh_items[0].audio_url, "https://uploadstatic.mihoyo.com/ys-obc/hutao_zh_1.mp3")
        self.assertEqual(zh_items[1].category, "战斗")
        self.assertEqual(zh_items[1].title, "元素战技·其一")

        for lang, expected_url in [
            ("ja", "https://uploadstatic.mihoyo.com/ys-obc/hutao_ja_1.mp3"),
            ("en", "https://uploadstatic.mihoyo.com/ys-obc/hutao_en_1.mp3"),
            ("ko", "https://uploadstatic.mihoyo.com/ys-obc/hutao_ko_1.mp3"),
        ]:
            lang_items = self.parser.parse_voice_list(raw_json, character="胡桃", language=lang)
            self.assertEqual(len(lang_items), 1)
            self.assertEqual(lang_items[0].language, lang)
            self.assertEqual(lang_items[0].audio_url, expected_url)

    def test_parse_voice_list_title_collision_disambiguation(self) -> None:
        raw_json = _build_hoyowiki_payload(
            [
                {
                    "tab_name": "汉语",
                    "table": [
                        {
                            "name": "闲聊:喝茶",
                            "content": "台词1",
                            "audio_url": "https://act-upload.mihoyo.com/a1.mp3",
                        },
                        {
                            "name": "闲聊/喝茶",
                            "content": "台词2",
                            "audio_url": "https://act-upload.mihoyo.com/a2.mp3",
                        },
                        {
                            "name": "闲聊:喝茶",
                            "content": "台词3",
                            "audio_url": "https://act-upload.mihoyo.com/a3.mp3",
                        },
                    ],
                }
            ]
        )

        items = self.parser.parse_voice_list(raw_json, character="芙宁娜", language="zh")
        self.assertEqual([i.title for i in items], ["闲聊:喝茶", "闲聊/喝茶 (2)", "闲聊:喝茶 (3)"])

    def test_parse_voice_list_language_validation_and_missing_tab(self) -> None:
        raw_zh_only = _build_hoyowiki_payload(
            [
                {
                    "tab_name": "汉语",
                    "table": [
                        {
                            "name": "初次见面…",
                            "content": "你好",
                            "audio_url": "https://act-upload.mihoyo.com/zh.mp3",
                        }
                    ],
                }
            ]
        )

        with self.assertRaises(ValueError) as ctx_invalid:
            self.parser.parse_voice_list(raw_zh_only, character="测试角色", language="fr")
        self.assertIn("不支持的配音语言", str(ctx_invalid.exception))

        with self.assertRaises(ValueError) as ctx_missing:
            self.parser.parse_voice_list(raw_zh_only, character="测试角色", language="ko")
        self.assertIn("未收录 [ko] 配音", str(ctx_missing.exception))
        self.assertIn("zh(汉语)", str(ctx_missing.exception))

        # 仅有空占位页签（如旅行者·风/火）时应安全返回空列表而非报错
        raw_placeholder = _build_hoyowiki_payload(
            [
                {
                    "tab_name": "默认标题",
                    "table": [{"name": "", "content": "", "audio_url": ""}],
                }
            ]
        )
        self.assertEqual(
            self.parser.parse_voice_list(raw_placeholder, character="旅行者·火", language="zh"),
            [],
        )

    def test_parse_voice_list_legacy_data_data_and_html_fallback(self) -> None:
        # 1. 旧版 blackboard/v1/content/info 带 data-data URL 编码 JSON
        voice_tab_parts = [
            {
                "tmplKey": "character",
                "partKey": "voiceTab",
                "data": {
                    "layout_": "banner",
                    "name": "配音展示",
                    "attr": [
                        {
                            "name_": "汉语",
                            "items": [
                                {
                                    "name": "初次见面…",
                                    "content": "旧版接口台词",
                                    "audio": "https://uploadstatic.mihoyo.com/ys-obc/legacy_zh.mp3",
                                }
                            ],
                        },
                        {
                            "name_": "日语",
                            "items": [
                                {
                                    "name": "初次见面…",
                                    "content": "旧版日配台词",
                                    "audio": "https://uploadstatic.mihoyo.com/ys-obc/legacy_ja.mp3",
                                }
                            ],
                        },
                    ],
                },
            }
        ]
        encoded = quote(json.dumps(voice_tab_parts, ensure_ascii=False))
        legacy_json = json.dumps(
            {
                "retcode": 0,
                "message": "OK",
                "data": {
                    "content": {
                        "id": 1627,
                        "title": "胡桃",
                        "contents": [
                            {
                                "name": "角色展示",
                                "text": f'<div class="obc-tmpl" data-data="{encoded}"></div>',
                            }
                        ],
                    }
                },
            },
            ensure_ascii=False,
        )

        items_ja = self.parser.parse_voice_list(legacy_json, character="胡桃", language="ja")
        self.assertEqual(len(items_ja), 1)
        self.assertEqual(items_ja[0].audio_url, "https://uploadstatic.mihoyo.com/ys-obc/legacy_ja.mp3")
        self.assertEqual(items_ja[0].text, "旧版日配台词")

        # 2. 旧版仅剩渲染态 HTML 时兜底解析
        fallback_html = """
        <div data-part="voiceTab">
          <ul data-target="voiceTab.attr" class="obc-tmpl__switch-btn-list">
            <li data-target="voiceTab.attr" data-index="0" class="obc-tmpl__switch-btn">汉语</li>
            <li data-target="voiceTab.attr" data-index="1" class="obc-tmpl__switch-btn">英语</li>
          </ul>
          <ul data-target="voiceTab.attr" class="obc-tmpl__switch-list">
            <li data-target="voiceTab.attr" data-index="0" class="obc-tmpl__switch-item">
              <table class="obc-tmpl-character__voice-mobile"><tbody>
                <tr><td class="h3">
                  <div class="obc-tmpl-character__voice-btn">
                    <audio><source src="https://uploadstatic.mihoyo.com/ys-obc/html_zh.mp3"></audio>
                  </div>
                  <span class="obc-tmpl-character__voice-content"> 早上好… </span>
                </td></tr>
                <tr><td class="obc-tmpl-character__voice-bottom">早起身体好。<br/>晚睡人会飘。</td></tr>
              </tbody></table>
            </li>
          </ul>
        </div>
        """
        legacy_html_json = json.dumps(
            {
                "retcode": 0,
                "message": "OK",
                "data": {
                    "content": {
                        "id": 1627,
                        "contents": [{"name": "角色展示", "text": fallback_html}],
                    }
                },
            },
            ensure_ascii=False,
        )
        items_html = self.parser.parse_voice_list(legacy_html_json, character="胡桃", language="zh")
        self.assertEqual(len(items_html), 1)
        self.assertEqual(items_html[0].title, "早上好…")
        self.assertEqual(items_html[0].text, "早起身体好。\n晚睡人会飘。")
        self.assertEqual(items_html[0].audio_url, "https://uploadstatic.mihoyo.com/ys-obc/html_zh.mp3")

    def test_error_responses(self) -> None:
        with self.assertRaises(ValueError):
            self.parser.parse_character_list("")
        with self.assertRaises(ValueError):
            self.parser.parse_character_list("<html>not json</html>")
        with self.assertRaises(RuntimeError) as ctx:
            self.parser.parse_voice_list(
                json.dumps({"retcode": -2010, "message": "内容不存在o(╥﹏╥)o", "data": None}),
                character="未知角色",
                language="zh",
            )
        self.assertIn("-2010", str(ctx.exception))

    def test_fetch_character_list_and_fetch_voice_list_integration(self) -> None:
        list_json = json.dumps(
            {
                "retcode": 0,
                "message": "OK",
                "data": {
                    "list": [
                        {
                            "id": 25,
                            "name": "角色",
                            "list": [{"content_id": 500291, "title": "芙宁娜"}],
                        }
                    ]
                },
            },
            ensure_ascii=False,
        )
        detail_url = MIYOUSHE_ENTRY_PAGE_API_TEMPLATE.format(content_id="500291")
        detail_json = _build_hoyowiki_payload(
            [
                {
                    "tab_name": "汉语",
                    "table": [
                        {
                            "name": "初次见面…",
                            "content": "枫丹大明星芙宁娜。",
                            "audio_url": "https://act-upload.mihoyo.com/furina_zh.mp3",
                        }
                    ],
                }
            ]
        )
        fetcher = _FakeFetcher({MIYOUSHE_CHARACTER_LIST_API: list_json, detail_url: detail_json})
        site = WikiSite(name="米游社观测枢", url="https://baike.mihoyo.com/ys/obc/")

        chars = self.parser.fetch_character_list(fetcher, site)
        self.assertEqual(len(chars), 1)
        self.assertEqual(chars[0].name, "芙宁娜")
        self.assertEqual(fetcher.calls[0][0], MIYOUSHE_CHARACTER_LIST_API)
        self.assertEqual(fetcher.calls[0][1]["Referer"], "https://baike.mihoyo.com/ys/obc/")

        # 即便传入网页版 detail URL，fetch_voice_list 也应自动转为 entry_page 接口
        page_entry = CharacterEntry(
            name="芙宁娜",
            url="https://baike.mihoyo.com/ys/obc/content/500291/detail",
            site_name="米游社观测枢",
        )
        voices = self.parser.fetch_voice_list(fetcher, page_entry, language="zh")
        self.assertEqual(len(voices), 1)
        self.assertEqual(fetcher.calls[1][0], detail_url)
        self.assertEqual(voices[0].audio_url, "https://act-upload.mihoyo.com/furina_zh.mp3")

        # 非法语言应在发起网络请求前被拦截
        call_count_before = len(fetcher.calls)
        with self.assertRaises(ValueError):
            self.parser.fetch_voice_list(fetcher, page_entry, language="de")
        self.assertEqual(len(fetcher.calls), call_count_before)


if __name__ == "__main__":
    unittest.main()
