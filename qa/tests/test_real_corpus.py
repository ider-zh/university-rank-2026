#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Real-corpus regression tests for事项 138 (NOT synthetic fixtures).

Reads only the 20 verified live wikitext records in qa/baseline/inputs/ and the
built baseline. Run from the worktree root:
    python -B -X utf8 -m unittest discover -s qa/tests -p 'test_real_corpus.py' -v
"""

from __future__ import annotations

import json
import os
import sys
import unittest

QA_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(QA_DIR)
sys.path.insert(0, QA_DIR)
sys.path.insert(0, os.path.join(QA_DIR, "baseline"))

import acceptance_tool as at  # noqa: E402
import build_baseline as bb  # noqa: E402

BASELINE_PATH = os.path.join(QA_DIR, "baseline", "baseline.json")
LIVE_PATH = os.path.join(QA_DIR, "baseline", "inputs", "live_wikitext.jsonl")


class RealLeadExcerptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BASELINE_PATH, "r", encoding="utf-8-sig") as fh:
            cls.baseline = json.load(fh)
        with open(LIVE_PATH, "r", encoding="utf-8") as fh:
            cls.live = [json.loads(line) for line in fh if line.strip()]
        cls.by_key = {
            (s["qid"], src["language"]): (s, src)
            for s in cls.baseline["schools"] for src in s["liveSources"]
        }

    def test_20_verified_sources_present(self):
        self.assertEqual(len(self.live), 20)
        self.assertTrue(all(r["sha_ok"] for r in self.live))
        self.assertEqual(len(self.by_key), 20)

    def test_all_leads_are_complete_sentences_with_subject(self):
        for (qid, lang), (school, src) in self.by_key.items():
            lead = src["leadExcerpt"]
            with self.subTest(qid=qid, lang=lang, lead=lead[:60]):
                self.assertTrue(lead)
                self.assertFalse(lead.startswith("{{"), "导语从 Infobox 模板开始")
                self.assertFalse(lead.startswith("mini|"), "导语从图片模板残留开始")
                self.assertFalse(lead.startswith("]]"), "导语从链接残留开始")
                self.assertFalse(lead.startswith(("，", "(", "（", ",", ";", "；")),
                                 "导语从句子中段/标点开始")
                self.assertNotIn(", or ", lead[:16], "导语丢失主语，残留 ', or , is'")
                self.assertTrue(lead[0].isalnum() or "\u4e00" <= lead[0] <= "\u9fff")
                tokens = [t.casefold() for t in bb._title_tokens(src["title"])]
                self.assertTrue(any(t in lead.casefold() for t in tokens),
                                "导语缺少标题中的主语线索")

    def test_leads_are_derived_from_cached_wikitext(self):
        for r in self.live:
            school, src = self.by_key[(r["qid"], r["language"])]
            full = bb.lead_full_text(r["wikitext"], r["title"])
            with self.subTest(qid=r["qid"], lang=r["language"]):
                self.assertIn(src["leadExcerpt"][:40], full)

    def test_named_six_plus_german_goettingen(self):
        expected = {
            ("Q49088", "en"): "Columbia University in the City of New York, commonly referred to as Columbia University, is a private Ivy League research university",
            ("Q11942", "de"): "Die Eidgenössische Technische Hochschule Zürich, kurz ETH Zürich",
            ("Q221653", "nl"): "De Universiteit Utrecht (UU) is een Nederlandse universiteit",
            ("Q336264", "en"): "Kyoto University, or KyotoU, is a national research university",
            ("Q16952", "zh"): "北京大学，简称北大，是位于中华人民共和国北京市海淀区燕园街道的公立大学",
            ("Q15570", "en"): "The Chinese University of Hong Kong (CUHK) is a public research university",
            # 本轮全量检查发现的第七处同类问题
            ("Q152838", "de"): "Die Georg-August-Universität (Georgia Augusta) in Göttingen",
        }
        for key, needle in expected.items():
            with self.subTest(qid=key[0], lang=key[1]):
                self.assertIn(needle, self.by_key[key][1]["leadExcerpt"])

    def test_key_parentheticals_preserved(self):
        checks = {
            ("Q16952", "en"): "(PKU)",
            ("Q738236", "en"): "(NUS)",
            ("Q15570", "en"): "(CUHK)",
            ("Q221653", "nl"): "(UU)",
            ("Q152838", "de"): "(Georgia Augusta)",
            ("Q11942", "en"): "Eidgenössische Technische Hochschule Zürich",
        }
        for key, needle in checks.items():
            with self.subTest(qid=key[0], lang=key[1]):
                self.assertTrue(any(needle in p for p in self.by_key[key][1]["keyParentheticals"]))


class RealNumberEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(BASELINE_PATH, "r", encoding="utf-8-sig") as fh:
            cls.baseline = json.load(fh)
        cls.utrecht = next(s for s in cls.baseline["schools"] if s["qid"] == "Q221653")

    def _findings(self, description: str):
        profile = {
            "schemaVersion": "school-profile-v1", "release": self.baseline["release"],
            "qid": "Q221653",
            "locales": {
                loc: {"descriptionMd": description, "infobox": []}
                for loc in ("zh", "en", "ja")
            },
        }
        return at.Checker(profile, self.baseline, "Q221653").run()

    def test_current_revision_field_has_38493(self):
        self.assertIn("38493", self.utrecht["currentRevisionFieldNumbers"])
        cmp = next(c for c in self.utrecht["liveFieldComparison"]
                   if c["key"] == "students" and c["language"] == "en")
        self.assertEqual(cmp["liveValue"], "38,493")

    def test_38493_is_supported_not_unreported(self):
        findings = self._findings("Utrecht University has 38,493 students.")
        nums = [f for f in findings if f.check == "FACT.no_unsupported_addition"]
        self.assertTrue(nums)
        self.assertTrue(all(f.status == at.PASS for f in nums))

    def test_unsupported_number_still_errors(self):
        findings = self._findings("Utrecht University has 999999 students.")
        self.assertTrue(any(f.check == "FACT.no_unsupported_addition" and f.status == at.ERROR
                            for f in findings))

    def test_snapshot_conflict_is_review(self):
        conflicts = [c for c in self.utrecht["snapshotCurrentConflicts"]
                     if c["key"] == "students" and c["language"] == "en"]
        self.assertTrue(conflicts)
        self.assertEqual(conflicts[0]["oldNumbers"], ["39008"])
        self.assertEqual(conflicts[0]["liveNumbers"], ["38493"])
        findings = self._findings("Utrecht University has 38,493 students.")
        conf = [f for f in findings if f.check == "FACT.snapshot_conflict"]
        self.assertTrue(conf)
        self.assertTrue(all(f.status == at.REVIEW for f in conf))
        self.assertFalse(any(f.status == at.ERROR for f in conf))


if __name__ == "__main__":
    unittest.main(verbosity=2)
