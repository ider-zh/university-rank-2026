"""ACCEPTANCE boundary cases:

non-English primary outside zh/en/ja, missing English (in pipeline tests),
missing Infobox, conflicting values, same-name / campus cross-subject quotes.
"""

import json
import tempfile
import unittest
from pathlib import Path

from backend.agents.profiles.pipeline import SchoolPipeline
from backend.agents.profiles.tests.scripted import ScriptedSession
from backend.agents.profiles.tests.test_pipeline import EN, FakeSources, page, roster

NO_INFOBOX_ZH = (
    "'''示例大学'''是一所示例研究型大学，位于示例市，以示例学科闻名，"
    "学校历史悠久，校园由多个校区组成，学科设置完整，"
    "研究活动活跃，与当地社区和产业保持长期联系，培养了大批毕业生。"
)

DE = (
    "{{Infobox university\n| name = Beispiel-Universität\n"
    "| location = Beispielstadt\n}}\n"
    "Die '''Beispiel-Universität''' ist eine Forschungsuniversität in "
    "Beispielstadt, die für ihre Naturwissenschaften bekannt ist und "
    "mehrere Standorte hat.\n"
)


def plain_translation(locale, with_location=False):
    desc = {
        "zh": "这是一所示例研究型大学，位于示例市，以示例学科和完整的学科设置闻名，校园由多个校区组成。",
        "en": "This is an example research university in Example City, known for its subjects and comprehensive disciplines across several campuses.",
        "ja": "これは示例市にある示例研究型大学で、幅広い学問分野と複数のキャンパスで知られています。",
    }[locale]
    items = []
    if with_location:
        value = {"zh": "示例市", "en": "Example City", "ja": "示例市"}[locale]
        items = [{"key": "location", "value_md": value}]
    return {"description_md": desc, "infobox": items}


class BoundaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.state, self.public, self.evidence = (root / "state", root / "public", root / "evidence")

    def tearDown(self):
        self.tmp.cleanup()

    def _pipe(self, answers, pages, links, overrides=None):
        p = SchoolPipeline(
            roster(),
            state_dir=self.state,
            public_root=self.public,
            evidence_root=self.evidence,
            session_factory=lambda: ScriptedSession(answers),
            primary_overrides=overrides or {"Q16955": "zh"},
        )
        p.sources = FakeSources(pages, links)
        return p

    def test_missing_infobox_still_exports_with_claims(self):
        draft = {
            "primary_language": "zh",
            "description_md": NO_INFOBOX_ZH,
            "claims": [
                {
                    "id": "c1",
                    "text_md": "示例大学位于示例市。",
                    "evidence": {"lang": "zh", "quote": "位于示例市，以示例学科闻名"},
                }
            ],
            "infobox": [],
            "gaps": [{"field": "infobox", "reason": "missing"}],
            "conflicts": [],
        }
        answers = [draft, plain_translation("en"), plain_translation("ja")]
        p = self._pipe(
            answers,
            {"zh": page("zh", NO_INFOBOX_ZH, 2), "en": page("en", EN, 3)},
            {"zh": "X", "en": "X U"},
        )
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "exported", result)
        doc = json.loads((self.public / "school-profiles/v1/catalog-test/Q16955.json").read_text("utf-8"))
        self.assertEqual(doc["locales"]["zh"]["infobox"], [])
        self.assertTrue(doc["locales"]["zh"]["descriptionMd"])

    def test_conflicting_field_is_dropped_and_recorded(self):
        body = (
            "'''示例大学'''是一所大学，学生规模存在不同统计口径，"
            "数字彼此冲突，学校位于示例市，以工程学科著称，校园规模较大。"
        )
        draft = {
            "primary_language": "zh",
            "description_md": (
                "**示例大学**是位于示例市的大学，以工程学科著称，"
                "校园规模较大，学科设置完整，研究活动活跃，"
                "与当地产业保持密切联系，培养了大量工程技术人才，"
                "并持续开展跨学科研究与国际交流合作。"
            ),
            "claims": [
                {
                    "id": "c1",
                    "text_md": "学校位于示例市。",
                    "evidence": {"lang": "zh", "quote": "学校位于示例市"},
                }
            ],
            "infobox": [],
            "gaps": [{"field": "students", "reason": "conflict"}],
            "conflicts": [{"field": "students", "values": ["conflicting"]}],
        }
        answers = [draft, plain_translation("en"), plain_translation("ja")]
        p = self._pipe(
            answers, {"zh": page("zh", body, 4), "en": page("en", EN, 5)}, {"zh": "X", "en": "X U"}
        )
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "exported", result)
        ev = json.loads((self.evidence / "catalog-test/Q16955.json").read_text("utf-8"))
        self.assertEqual(ev["conflicts"][0]["field"], "students")
        self.assertTrue(any(g.get("field") == "students" for g in ev["gaps"]))

    def test_cross_subject_same_name_quote_blocks(self):
        body = "'''清华大学'''位于北京，以工程闻名，校园广阔，学科齐全，历史悠久。"
        draft = {
            "primary_language": "zh",
            "description_md": (
                "**清华大学**位于北京，以工程闻名，校园广阔，"
                "学科齐全，历史悠久，与产业联系紧密，研究活跃。"
            ),
            "claims": [
                {
                    "id": "c1",
                    "text_md": "北京大学位于北京。",
                    "evidence": {"lang": "zh", "quote": "北京大学创办于1898年"},
                }
            ],
            "infobox": [],
            "gaps": [],
            "conflicts": [],
        }
        p = self._pipe(
            [draft],
            {"zh": page("zh", body, 6), "en": page("en", EN, 7)},
            {"zh": "清华大学", "en": "Tsinghua University"},
        )
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "blocked")
        blocked = json.loads((self.state / "schools/Q16955/blocked.json").read_text("utf-8"))
        self.assertTrue(any(i.get("code") == "quote-not-found" for i in blocked["issues"]))

    def test_primary_outside_target_locales_generates_three(self):
        draft_de = {
            "primary_language": "de",
            "description_md": (
                "Die **Beispiel-Universität** ist eine Forschungsuniversität "
                "in Beispielstadt, die für ihre Naturwissenschaften bekannt "
                "ist und mehrere Standorte hat."
            ),
            "claims": [
                {
                    "id": "c1",
                    "text_md": "Standort Beispielstadt.",
                    "evidence": {"lang": "de", "quote": "in Beispielstadt"},
                }
            ],
            "infobox": [
                {
                    "key": "location",
                    "value_md": "Beispielstadt",
                    "evidence": {"lang": "de", "quote": "| location = Beispielstadt"},
                }
            ],
            "gaps": [],
            "conflicts": [],
        }
        answers = [
            draft_de,
            plain_translation("zh", True),
            plain_translation("en", True),
            plain_translation("ja", True),
        ]
        p = self._pipe(
            answers,
            {"de": page("de", DE, 8), "en": page("en", EN, 9)},
            {"de": "Beispiel", "en": "Example U"},
            overrides={"Q16955": "de"},
        )
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "exported", result)
        doc = json.loads((self.public / "school-profiles/v1/catalog-test/Q16955.json").read_text("utf-8"))
        self.assertEqual(set(doc["locales"]), {"zh", "en", "ja"})
        for loc in ("zh", "en", "ja"):
            self.assertEqual(doc["locales"][loc]["infobox"][0]["key"], "location")


if __name__ == "__main__":
    unittest.main()
