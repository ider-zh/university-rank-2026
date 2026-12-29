import hashlib
import json
import tempfile
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]

from backend.agents.profiles import repair_exported_profiles as repair_export
from backend.agents.profiles.pipeline import SchoolPipeline, sha256_file
from backend.agents.profiles.roster import Roster
from backend.agents.profiles.sources import MissingPage, WikiPage
from backend.agents.profiles.tests.scripted import ScriptedSession

ZH = """{{Infobox university
| name = 清华大学
| established = 1911年
| location = [[北京]]，中国
| website = https://www.tsinghua.edu.cn
}}
'''清华大学'''是位于[[北京]]的研究型大学，成立于1911年，以工程与自然科学著称，校园位于海淀区，学科门类齐全，培养了大量工程与科研人才。
"""

EN = """{{Infobox university
| name = Tsinghua University
| established = 1911
| location = Beijing, China
| website = https://www.tsinghua.edu.cn
}}
Tsinghua University is a public research university in Beijing, China, founded in 1911, known for engineering and sciences, with a comprehensive set of disciplines.
"""


def page(lang, text, rev):
    return WikiPage(
        language=lang,
        title="T" if lang == "en" else "清华大学",
        page_id=1,
        revision_id=rev,
        retrieved_at="2026-12-21T00:00:00Z",
        timestamp="2026-12-01T00:00:00Z",
        wikitext=text,
        qid="Q16955",
    )


class FakeSources:
    def __init__(self, pages, links):
        self._pages = pages
        self._links = links
        self.hits = self.misses = 0

    def sitelinks(self, qid):
        return self._links

    def get(self, qid, lang, title=None, revision=None):
        if lang not in self._pages:
            raise MissingPage(lang)
        return self._pages[lang]


def roster():
    return Roster(
        release="catalog-test",
        schema_version="1.0.0",
        universities={
            "Q16955": {"names": {"zh": "清华大学", "en": "Tsinghua University"}, "countryCode": "CN"}
        },
        eligible={"Q16955"},
    )


def draft_answer(bad_number=None):
    desc = (
        "**清华大学**是位于中国北京的公立研究型大学，成立于1911年，"
        "以工程、计算机与自然科学研究著称，校园位于海淀区，学科门类齐全，"
        "培养了大量工程与科研人才，与产业界联系紧密。"
    )
    if bad_number:
        desc = desc.replace("1911", f"1911年，约有{bad_number}名学生")
    return {
        "primary_language": "zh",
        "description_md": desc,
        "claims": [
            {
                "id": "c1",
                "text_md": "清华大学位于北京，成立于1911年。",
                "evidence": {
                    "lang": "zh",
                    "quote": "'''清华大学'''是位于[[北京]]的研究型大学，成立于1911年",
                },
            }
        ],
        "infobox": [
            {
                "key": "founded",
                "value_md": "1911年",
                "evidence": {"lang": "zh", "quote": "| established = 1911年"},
            },
            {
                "key": "location",
                "value_md": "北京，中国",
                "evidence": {"lang": "zh", "quote": "| location = [[北京]]，中国"},
            },
            {
                "key": "website",
                "value_md": "https://www.tsinghua.edu.cn",
                "evidence": {"lang": "zh", "quote": "| website = https://www.tsinghua.edu.cn"},
            },
        ],
        "gaps": [],
        "conflicts": [],
    }


def translation(locale):
    if locale == "en":
        return {
            "description_md": (
                "Tsinghua University is a public research university "
                "in Beijing, China, founded in 1911, known for "
                "engineering and sciences, with comprehensive disciplines."
            ),
            "infobox": [
                {"key": "founded", "value_md": "1911"},
                {"key": "location", "value_md": "Beijing, China"},
                {"key": "website", "value_md": "https://www.tsinghua.edu.cn"},
            ],
        }
    return {
        "description_md": (
            "清華大学は中国北京にある研究型大学で、1911年に創立され、"
            "工学と自然科学で知られ、幅広い学問分野を備えています。"
        ),
        "infobox": [
            {"key": "founded", "value_md": "1911年"},
            {"key": "location", "value_md": "中国北京"},
            {"key": "website", "value_md": "https://www.tsinghua.edu.cn"},
        ],
    }


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.state, self.public, self.evidence = (root / "state", root / "public", root / "evidence")
        self.links = {"zh": "清华大学", "en": "Tsinghua University"}

    def tearDown(self):
        self.tmp.cleanup()

    def _pipe(self, answers, pages=None):
        p = SchoolPipeline(
            roster(),
            state_dir=self.state,
            public_root=self.public,
            evidence_root=self.evidence,
            session_factory=lambda: ScriptedSession(answers),
            primary_overrides={"Q16955": "zh"},
        )
        p.sources = FakeSources(
            pages or {"zh": page("zh", ZH, 95795559), "en": page("en", EN, 12345)}, self.links
        )
        return p

    def test_end_to_end_export_evidence_and_idempotent_rerun(self):
        p = self._pipe([draft_answer(), translation("en"), translation("ja")])
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "exported", result)

        pub = self.public / "school-profiles/v1/catalog-test/Q16955.json"
        self.assertTrue(pub.is_file())
        doc = json.loads(pub.read_text(encoding="utf-8"))
        self.assertEqual(set(doc), {"schemaVersion", "release", "qid", "locales"})
        self.assertEqual(doc["schemaVersion"], "school-profile-v1")
        self.assertEqual(set(doc["locales"]), {"zh", "en", "ja"})
        for loc in ("zh", "en", "ja"):
            keys = [i["key"] for i in doc["locales"][loc]["infobox"]]
            self.assertEqual(keys, ["founded", "location", "website"])
            self.assertTrue(all(i["label"] for i in doc["locales"][loc]["infobox"]))

        raw_public = pub.read_bytes()
        self.assertNotIn(b"\r\n", raw_public)
        ev = json.loads((self.evidence / "catalog-test/Q16955.json").read_text("utf-8"))
        self.assertEqual(ev["public_sha256"], hashlib.sha256(raw_public).hexdigest())
        self.assertEqual(ev["public_sha256"], sha256_file(pub))
        self.assertEqual(ev["source"]["revisions"], {"zh": 95795559, "en": 12345})
        self.assertTrue(ev["session_id"].startswith("ses_"))
        self.assertIn("draft", ev["turns"])
        self.assertEqual(ev["field_evidence"]["website"]["revision_id"], 95795559)

        # Rerun: identical input must skip without any model session.
        p2 = self._pipe([])
        p2.sources = p.sources

        def boom():
            raise AssertionError("model called on unchanged rerun")

        p2.session_factory = boom
        again = p2.run_school("Q16955")
        self.assertTrue(again.get("skipped"))

    def test_ungrounded_number_blocks_without_public_switch(self):
        p = self._pipe([draft_answer(bad_number="99999")])
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "blocked")
        self.assertFalse((self.public / "school-profiles/v1/catalog-test/Q16955.json").exists())
        blocked = json.loads((self.state / "schools/Q16955/blocked.json").read_text("utf-8"))
        self.assertEqual(blocked["stage"], "validation")

    def test_japanese_translation_context(self):
        self.links["ja"] = "清華大学"
        raw = "{{大学|大学名=清華大学}}\n清華大学は北京にある。\n== 沿革 ==\n創立の経緯。\n== 脚注 ==\n不要な注釈"
        p = self._pipe([], {"zh": page("zh", ZH, 1), "en": page("en", EN, 2), "ja": page("ja", raw, 3)})
        session = ScriptedSession([draft_answer(), translation("en"), translation("ja")])
        p.session_factory = lambda: session
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "exported", result)
        self.assertEqual(len(session.calls), 3)
        for call in session.calls:
            self.assertIn("wikidata_sitelink_titles", call["prompt"])
            self.assertIn("清華大学", call["prompt"])
        self.assertNotIn("創立の経緯", session.calls[0]["prompt"])
        prompt = session.calls[-1]["prompt"]
        self.assertIn("創立の経緯", prompt)
        self.assertIn("清華大学は北京にある", prompt)
        self.assertNotIn("不要な注釈", prompt)
        self.assertTrue(p.run_school("Q16955")["skipped"])
        self.assertEqual(len(session.calls), 3)

    def test_missing_optional_japanese_and_primary_dedup(self):
        p = self._pipe([])
        self.links["ja"] = "清華大学"
        pages, binding, gaps = p.fetch_pages("Q16955")
        self.assertNotIn("ja", pages)
        self.assertEqual(binding["titles_by_locale"]["ja"], "清華大学")
        self.assertTrue(any(g["field"] == "page.ja" for g in gaps))
        p.overrides["Q16955"] = "ja"
        p.sources._pages["ja"] = page("ja", "本文", 3)
        from unittest.mock import Mock

        p.sources.get = Mock(wraps=p.sources.get)
        pages, _, _ = p.fetch_pages("Q16955")
        self.assertEqual(set(pages), {"ja", "en"})
        self.assertEqual(p.sources.get.call_count, 2)

    def test_japanese_section_without_standalone_lead(self):
        from backend.agents.profiles.generate import japanese_reference

        ref = japanese_reference(
            {
                "title": "ユトレヒト大学",
                "revision_id": 22,
                "wikitext": "{{大学\n| ふりがな = ゆとれひとだいがく\n}}\n"
                "== 沿革 ==\n[[ファイル:Campus.jpg|thumb|写真]]\n大学の沿革。\n"
                "== 外部リンク ==\n除外",
            }
        )
        self.assertEqual(ref["name_fields"][0]["value"], "ゆとれひとだいがく")
        self.assertEqual(ref["sections"], [{"heading": "沿革", "text": "大学の沿革。"}])

    def test_short_name_needs_exact_subject_office_and_person(self):
        from backend.agents.profiles.generate import FactVerificationError, verify_draft

        line = "| 书记 = [[邱勇 (1964年)|邱勇]]"
        pages = {
            "zh": {
                "title": "清华大学",
                "revision_id": 1,
                "wikitext": ZH.replace("| name", line + "\n| name"),
            }
        }
        draft = draft_answer()
        claim = draft["claims"][0]
        claim["evidence"]["quote"] = "邱勇"
        for text in ("清华大学校长为邱勇。", "北京大学书记为邱勇。", "清华大学书记为邱勇，任职十年。"):
            claim["text_md"] = text
            with self.assertRaises(FactVerificationError):
                verify_draft(draft, pages, "Q16955")
        claim["text_md"] = "清华大学书记为邱勇。"
        self.assertEqual(verify_draft(draft, pages, "Q16955").claims[0]["evidence"]["quote"], line)

    def test_japanese_residual_fragments(self):
        from backend.agents.profiles.sanitize import (
            ValidationError,
            mixed_japanese_prose,
            validate_profile,
        )

        self.assertFalse(mixed_japanese_prose("清華大学（英語名 Tsinghua University）はC9に加盟。"))
        self.assertTrue(mixed_japanese_prose("清代の皇family園の跡groundを占める。"))
        p = self._pipe([draft_answer(), translation("en"), translation("ja")])
        p.run_school("Q16955")
        doc = json.loads(p.public_path("Q16955").read_text(encoding="utf8"))
        doc["locales"]["ja"]["descriptionMd"] += "理学のresearch機関。"
        with self.assertRaises(ValidationError) as caught:
            validate_profile(doc, "catalog-test", "Q16955")
        self.assertIn("mixed-translation", str(caught.exception.issues))

    def test_japanese_district(self):
        from backend.agents.profiles.sanitize import shortened_district

        source = "中国北京市海淀区清華園"
        self.assertTrue(shortened_district(source, "北京市海淀区に所在", "北京市海区清華園"))
        self.assertFalse(shortened_district(source, "北京市海淀区に所在", "北京市海淀区清華園"))
        self.assertFalse(shortened_district(source, "北京に所在", "北京"))

    def test_crlf_public_drift_is_normalized_and_audited_from_actual_bytes(self):
        backend = Path(self.tmp.name) / "backend"
        self.state = backend / "state"
        self.public = backend / "public"
        self.evidence = backend / "evidence"
        p = self._pipe([draft_answer(), translation("en"), translation("ja")])
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "exported", result)

        pub = self.public / "school-profiles/v1/catalog-test/Q16955.json"
        ev_path = self.evidence / "catalog-test/Q16955.json"
        lf_bytes = pub.read_bytes()
        crlf_bytes = lf_bytes.replace(b"\n", b"\r\n")
        pub.write_bytes(crlf_bytes)
        self.assertEqual(sha256_file(pub), hashlib.sha256(crlf_bytes).hexdigest())

        repaired = repair_export.repair_one(
            backend_root=backend,
            release="catalog-test",
            qid="Q16955",
            state_root=None,
            repair_id="byte-eol-windows-regression",
            tests="unit test",
        )

        self.assertTrue(repaired["changed"])
        self.assertTrue(repaired["line_ending_only_changed"])
        self.assertFalse(repaired["semantic_content_changed"])
        final_bytes = pub.read_bytes()
        self.assertNotIn(b"\r\n", final_bytes)
        self.assertEqual(sha256_file(pub), hashlib.sha256(final_bytes).hexdigest())

        ev = json.loads(ev_path.read_text("utf-8"))
        self.assertEqual(ev["public_sha256"], sha256_file(pub))
        repair = ev["deterministic_repairs"][-1]
        self.assertEqual(repair["id"], "byte-eol-windows-regression")
        self.assertGreater(repair["line_endings_before"]["crlf"], 0)
        self.assertEqual(repair["line_endings_after"]["crlf"], 0)
        self.assertEqual(repair["model_calls"], 0)

    def test_missing_english_blocks(self):
        p = self._pipe([], pages={"zh": page("zh", ZH, 1)})
        result = p.run_school("Q16955")
        self.assertEqual(result["status"], "blocked")
        self.assertIn("missing", result["issues"][0]["code"])


if __name__ == "__main__":
    unittest.main()
