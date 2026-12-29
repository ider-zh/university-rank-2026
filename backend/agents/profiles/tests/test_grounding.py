import unittest

from backend.agents.profiles.generate import verify_draft

RAW = (
    "{{Infobox university\n| name = 示例大学\n| location = 示例市\n}}\n"
    "'''示例大学'''位于示例市，[[示例大学历史|学校]]起源于[[1911年]]的学堂，"
    "是一所以研究著称的大学，学科齐全，校园广阔，历史悠久，"
    "与当地产业联系紧密，培养了众多人才，研究活动活跃。\n"
)

DESC = (
    "**示例大学**位于示例市，学校起源于1911年的学堂，是一所以研究著称的"
    "大学，学科齐全，校园广阔，历史悠久，与当地产业联系紧密，"
    "培养了众多人才，研究活动活跃，国际交流广泛。"
)


class GroundingCorpusTest(unittest.TestCase):
    def test_quote_interrupted_by_wikilinks_matches_clean_view(self):
        pages = {"zh": {"title": "示例大学", "revision_id": 42, "wikitext": RAW}}
        answer = {
            "primary_language": "zh",
            "description_md": DESC,
            "claims": [
                {
                    "id": "c1",
                    "text_md": "学校起源于1911年的学堂。",
                    "evidence": {"lang": "zh", "quote": "学校起源于1911年的学堂"},
                }
            ],
            "infobox": [],
            "gaps": [],
            "conflicts": [],
        }
        draft = verify_draft(answer, pages, "Q00000")
        self.assertEqual(draft.claims[0]["evidence"]["corpus"], "source_view")
        self.assertEqual(draft.claims[0]["evidence"]["revision_id"], 42)

    def test_unknown_number_still_blocked(self):
        pages = {"zh": {"title": "示例大学", "revision_id": 42, "wikitext": RAW}}
        answer = {
            "primary_language": "zh",
            "description_md": DESC.replace("1911", "1899"),
            "claims": [
                {
                    "id": "c1",
                    "text_md": "学校位于示例市。",
                    "evidence": {"lang": "zh", "quote": "位于示例市"},
                }
            ],
            "infobox": [],
            "gaps": [],
            "conflicts": [],
        }
        from backend.agents.profiles.generate import FactVerificationError

        with self.assertRaises(FactVerificationError) as ctx:
            verify_draft(answer, pages, "Q00000")
        self.assertTrue(any(i.get("code") == "ungrounded-number" for i in ctx.exception.issues))


class InfoboxAtomGroundingTest(unittest.TestCase):
    RAW = (
        "{{Infobox university\n| name = 示例大学\n| type = 研究型大學；综合性大學\n"
        "| leader = 李路明\n| location = 示例市\n}}\n"
        "'''示例大学'''位于示例市，是一所以研究著称的大学，学科齐全，"
        "校园广阔，历史悠久，与当地产业联系紧密，培养了众多人才，"
        "研究活动活跃，国际交流广泛，师资力量雄厚。\n"
    )
    DESC = (
        "**示例大学**位于示例市，是一所以研究著称的大学，学科齐全，"
        "校园广阔，历史悠久，与当地产业联系紧密，培养了众多人才，"
        "研究活动活跃，国际交流广泛，师资力量雄厚，办学特色鲜明。"
    )

    def test_short_name_and_composite_field_verify(self):
        pages = {"zh": {"title": "示例大学", "revision_id": 7, "wikitext": self.RAW}}
        answer = {
            "primary_language": "zh",
            "description_md": self.DESC,
            "claims": [],
            "infobox": [
                {"key": "leader", "value_md": "李路明", "evidence": {"lang": "zh", "quote": "李路明"}},
                {
                    "key": "type",
                    "value_md": "研究型大學; 综合性大學",
                    "evidence": {"lang": "zh", "quote": "研究型大學；综合性大學"},
                },
            ],
            "gaps": [],
            "conflicts": [],
        }
        draft = verify_draft(answer, pages, "Q00000")
        keys = {i["key"]: i for i in draft.infobox}
        for key in ("leader", "type"):
            ev = keys[key]["evidence"]
            self.assertIn(ev["match"], ("exact", "normalized", "compact-normalized", "value-atoms"))
            self.assertEqual(ev["revision_id"], 7)

    def test_unverified_field_is_gap_not_block(self):
        pages = {"zh": {"title": "示例大学", "revision_id": 7, "wikitext": self.RAW}}
        answer = {
            "primary_language": "zh",
            "description_md": self.DESC,
            "claims": [],
            "infobox": [
                {
                    "key": "leader",
                    "value_md": "不存在的人",
                    "evidence": {"lang": "zh", "quote": "不存在的人"},
                },
            ],
            "gaps": [],
            "conflicts": [],
        }
        draft = verify_draft(answer, pages, "Q00000")
        self.assertEqual(draft.infobox, [])
        self.assertTrue(
            any(g.get("field") == "leader" and g.get("reason") == "unverified_value" for g in draft.gaps)
        )


class NumericVariantTest(unittest.TestCase):
    def test_date_and_scale_rendering_allowed_but_invention_not(self):
        from backend.agents.profiles.pipeline import _numeric_variant_allowed

        locked = ["1911", "310.7", "62496", "12"]
        self.assertTrue(_numeric_variant_allowed("4", locked))  # month/day
        self.assertTrue(_numeric_variant_allowed("31.07", locked))  # 亿 -> billion
        self.assertFalse(_numeric_variant_allowed("999", locked))


class TranslationPayloadTest(unittest.TestCase):
    def test_target_title_passed_for_localized_name(self):
        from backend.agents.profiles.generate import (
            VerifiedDraft,
            build_translation_payload,
        )

        draft = VerifiedDraft(
            primary_language="en",
            description_md="x" * 90,
            infobox=[],
            claims=[],
            gaps=[],
            conflicts=[],
            evidence={},
        )
        payload = build_translation_payload(draft, "ja", "コロンビア大学")
        self.assertEqual(payload["target_wikipedia_title"], "コロンビア大学")
        self.assertIn("localized display name", payload["instruction"])


if __name__ == "__main__":
    unittest.main()
