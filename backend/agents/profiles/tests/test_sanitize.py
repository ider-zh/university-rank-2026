import unittest

from backend.agents.profiles.sanitize import (
    LABELS,
    ValidationError,
    invariant_tokens,
    normalize_infobox,
    numeric_render_variant_allowed,
    order_infobox,
    validate_profile,
    validate_website,
)

DESC = (
    "**清华大学**是位于中国北京的公立研究型大学，成立于1911年，"
    "以工程、计算机与自然科学研究著称，校园位于海淀区，学科门类齐全。"
)


def block(locale, keys=("founded", "location", "website")):
    values = {
        "founded": {"zh": "1911年", "en": "1911", "ja": "1911年"},
        "location": {"zh": "中国北京", "en": "Beijing, China", "ja": "中国北京"},
        "website": {
            "zh": "https://www.tsinghua.edu.cn",
            "en": "https://www.tsinghua.edu.cn",
            "ja": "https://www.tsinghua.edu.cn",
        },
    }
    return {
        "descriptionMd": DESC
        if locale == "zh"
        else (
            "Tsinghua University is a public research university in Beijing, "
            "China, founded in 1911, known for engineering and sciences. "
            "It has a comprehensive range of disciplines and campuses."
        ),
        "infobox": [{"key": k, "valueMd": values[k][locale]} for k in keys],
    }


class SanitizeTest(unittest.TestCase):
    def test_key_order_and_labels(self):
        items = order_infobox(
            [
                {"key": "website", "valueMd": "https://e.edu"},
                {"key": "founded", "valueMd": "1911"},
            ],
            "zh",
        )
        self.assertEqual([i["key"] for i in items], ["founded", "website"])
        self.assertEqual(items[0]["label"], LABELS["founded"]["zh"])

    def test_native_name_language_prefix_removed(self):
        item = normalize_infobox("native_name", "ja: 京都大学", "en")
        self.assertEqual(item["valueMd"], "京都大学")

    def test_triple_emphasis_flattened_for_frontend(self):
        item = normalize_infobox("campus", "***Large city***", "en")
        self.assertEqual(item["valueMd"], "**Large city**")

    def test_leading_duplicate_localized_name_removed_from_alias_list(self):
        from backend.agents.profiles.sanitize import sanitize_markdown

        text = "**清華大学**（清華大学、略称「清华」、英語名 Tsinghua University）である。"
        self.assertEqual(
            sanitize_markdown(text),
            "**清華大学**（略称「清华」、英語名 Tsinghua University）である。",
        )

    def test_internal_edition_wording_normalized(self):
        from backend.agents.profiles.sanitize import sanitize_markdown

        self.assertIn("英文版记载为1897年6月18日", sanitize_markdown("英文资料记为1897年6月18日"))

    def test_pku_post_1949_range_and_edition_narration_removed(self):
        from backend.agents.profiles.sanitize import sanitize_markdown

        zh = sanitize_markdown(
            "校名多次变更，1949年改称北京大学。根据英文页面资料，截至**2024年**有院士。"
            "中文页面则称，截至2026年有获奖者。"
        )
        self.assertIn("1949年后改称北京大学", zh)
        self.assertNotIn("英文页面", zh)
        self.assertNotIn("中文页面则称", zh)
        self.assertIn("截至**2024年**", zh)
        self.assertIn("。截至2026年", zh)

        en = sanitize_markdown(
            "its name changed afterwards, and in 1949 it took the name Peking University. "
            "According to the English-language page, as of **2024**, academicians. "
            "The Chinese-language page states that as of 2026, laureates."
        )
        self.assertIn("after 1949 it took", en)
        self.assertNotIn("English-language page", en)
        self.assertNotIn("Chinese-language page", en)
        self.assertIn("As of **2024**", en)
        self.assertIn(" As of 2026,", en)

        ja = sanitize_markdown(
            "幾度も変更され、1949年に北京大学と改称した。"
            "英語版の記事によれば、**2024年**時点で院士。"
            "中国語版の記事では、2026年時点で受賞者。"
        )
        self.assertIn("1949年以後に北京大学", ja)
        self.assertNotIn("英語版の記事", ja)
        self.assertNotIn("中国語版の記事", ja)

    def test_eth_edition_attribution_removed(self):
        from backend.agents.profiles.sanitize import sanitize_markdown

        zh = sanitize_markdown("据德语版条目，目前注册学生约23,000人。")
        en = sanitize_markdown(
            "According to the German-language article, some 23,000 students are enrolled."
        )
        ja = sanitize_markdown("ドイツ語版の記事によれば、現在 enroll している学生は約23,000人である。")
        self.assertEqual(zh, "目前注册学生约23,000人。")
        self.assertTrue(en.startswith("Some 23,000"))
        self.assertNotIn("German-language article", en)
        self.assertIn("現在在籍する学生", ja)
        self.assertNotIn("ドイツ語版の記事", ja)
        self.assertNotIn("enroll", ja)

    def test_goettingen_reader_prose_and_professor_exclusion(self):
        from backend.agents.profiles.sanitize import sanitize_markdown

        zh = sanitize_markdown(
            "关于创办年份，源数据分别给出1732/1734与1734的说法，落成启用则记为1737年；"
            "德语版本将开始教学的时间定为1734年，英语版本则将其定为开始招收学生的时间。"
            "其学术鼎盛时期在源资料中被描述为19世纪末至20世纪初。"
            "其中3,941名为教学科研人员、515名为教授；"
            "学生人数与预算数据在各语言版本之间有所不同，因此未作合并。"
        )
        self.assertNotIn("源数据", zh)
        self.assertNotIn("德语版本", zh)
        self.assertNotIn("英语版本", zh)
        self.assertNotIn("未作合并", zh)
        self.assertIn("1732/1734", zh)
        self.assertIn("1737", zh)
        self.assertIn("3,941名教学科研人员（不含教授），另有515名教授", zh)
        self.assertIn("学术鼎盛时期为19世纪末", zh)

        en = sanitize_markdown(
            "The source data give the founding as 1732/1734 or 1734, with inauguration "
            "in 1737; the German-language sources date teaching to 1734, while the "
            "English-language sources date admission to 1737. Its academic heyday is "
            "described in the source as the late 19th century. Of them 3,941 were "
            "academic staff and 515 were professors; the figures differ between "
            "the language versions and are therefore not combined."
        )
        self.assertNotIn("source data", en.lower())
        self.assertNotIn("German-language sources", en)
        self.assertNotIn("not combined", en)
        self.assertIn("3,941 academic staff (excluding professors)", en)
        self.assertIn("515 professors", en)

        ja = sanitize_markdown(
            "2025年版では、ライプニッツ大学ハノーバー（Leibniz Universität Hannover）"
            "に続いて不是一个ではなく州最大の大学とされる。"
            "創設年については、ソースデータで1732/1734および1734が示され、"
            "式典は1737年とされる。ドイツ語版は授業開始を1734年、"
            "英語版は学生受け入れを1737年としている。"
            "学術的な最盛期は、同じくソース資料では19世紀後半に置かれた。"
            "うち3,941人が研究職員、515人が教授である。"
            "学生数と予算の数字は言語版之间で异なっており、そのため統合されていない。"
        )
        self.assertNotIn("ソースデータ", ja)
        self.assertNotIn("ドイツ語版", ja)
        self.assertNotIn("英語版", ja)
        self.assertNotIn("不是一个", ja)
        self.assertNotIn("統合されていない", ja)
        self.assertIn("教授を含まない研究職員", ja)
        self.assertIn("別に教授515人", ja)

        infobox = sanitize_markdown("3,941名教学科研人员、515名教授")
        self.assertIn("（不含教授）", infobox)

    def test_thousands_apostrophe_and_composite_cjk_scale(self):
        tokens = invariant_tokens("CHF 2'051 Mio；13億9,400万スイスフラン")
        self.assertIn("2051", tokens["numbers"])
        self.assertIn("1394000000", tokens["numbers"])
        self.assertNotIn("9400", tokens["numbers"])
        self.assertTrue(numeric_render_variant_allowed("1394000000", ["1394"]))

    def test_billion_to_cjk_yi_expanded_value(self):
        tokens = invariant_tokens("179亿美元（$17.9 billion）")
        self.assertIn("17900000000", tokens["numbers"])
        self.assertTrue(numeric_render_variant_allowed("17900000000", ["17.9"]))

    def test_website_validation(self):
        self.assertTrue(validate_website("https://example.edu"))
        self.assertFalse(validate_website("javascript:alert(1)"))
        self.assertFalse(validate_website("not a url"))

    def test_valid_profile(self):
        doc = {
            "schemaVersion": "school-profile-v1",
            "release": "r1",
            "qid": "Q16955",
            "locales": {loc: block(loc) for loc in ("zh", "en", "ja")},
        }
        out = validate_profile(doc, "r1", "Q16955")
        self.assertEqual(set(out["locales"]), {"zh", "en", "ja"})
        for loc in ("zh", "en", "ja"):
            self.assertEqual(
                [i["key"] for i in out["locales"][loc]["infobox"]], ["founded", "location", "website"]
            )

    def test_reject_html_and_inline_links(self):
        bad = block("zh")
        bad["descriptionMd"] = DESC + "<script>x</script>"
        doc = {
            "schemaVersion": "school-profile-v1",
            "release": "r1",
            "qid": "Q1",
            "locales": {"zh": bad, "en": block("en"), "ja": block("ja")},
        }
        with self.assertRaises(ValidationError):
            validate_profile(doc, "r1", "Q1")

    def test_key_parity_required(self):
        zh = block("zh", keys=("founded", "website"))
        doc = {
            "schemaVersion": "school-profile-v1",
            "release": "r1",
            "qid": "Q1",
            "locales": {"zh": zh, "en": block("en"), "ja": block("ja")},
        }
        with self.assertRaises(ValidationError) as ctx:
            validate_profile(doc, "r1", "Q1")
        codes = [i["code"] for i in ctx.exception.issues]
        self.assertTrue(any("parity" in c or "order" in c for c in codes))

    def test_cross_language_year_drift_blocked(self):
        ja = block("ja")
        ja["descriptionMd"] = ja["descriptionMd"].replace("1911", "1912")
        doc = {
            "schemaVersion": "school-profile-v1",
            "release": "r1",
            "qid": "Q16955",
            "locales": {"zh": block("zh"), "en": block("en"), "ja": ja},
        }
        with self.assertRaises(ValidationError) as ctx:
            validate_profile(doc, "r1", "Q16955")
        self.assertTrue(any("token-drift:years" in i["code"] for i in ctx.exception.issues))

    def test_localized_date_number_not_hard_drift(self):
        # Month/day components may appear as digits in one locale and month
        # names in another; year/URL invariants are still checked.
        zh = block("zh")
        zh["descriptionMd"] = zh["descriptionMd"].replace("1911", "4月29日1911年")
        doc = {
            "schemaVersion": "school-profile-v1",
            "release": "r1",
            "qid": "Q16955",
            "locales": {"zh": zh, "en": block("en"), "ja": block("ja")},
        }
        validate_profile(doc, "r1", "Q16955")

    def test_release_qid_mismatch(self):
        doc = {
            "schemaVersion": "school-profile-v1",
            "release": "other",
            "qid": "Q1",
            "locales": {loc: block(loc) for loc in ("zh", "en", "ja")},
        }
        with self.assertRaises(ValidationError):
            validate_profile(doc, "r1", "Q1")


if __name__ == "__main__":
    unittest.main()
