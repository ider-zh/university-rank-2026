"""No network, model, or private cache required."""

import csv
from copy import deepcopy
import json
import unittest

from backend.research import budget_supplement as module


class SupplementTests(unittest.TestCase):
    def setUp(self):
        self.sources = json.loads((module.ROOT / "sources.json").read_bytes())
        self.proof = json.loads((module.ROOT / "proof.json").read_bytes())
        with module.BASE.open(encoding="utf-8-sig", newline="") as stream:
            self.baseline = list(csv.DictReader(stream))
        self.source = next(
            s for s in self.sources if s["type"] == "original" and s["year"] == 2026 and "notice" in s
        )
        self.row = next(r for r in self.baseline if r["任务摘要"] == self.source["task"])

    def run_overlay(self, *extra):
        return list(module.overlay(self.baseline, [*self.sources, *extra]))

    def test_replay_and_preservation(self):
        frozen = deepcopy(self.baseline)
        records = self.run_overlay()
        self.assertEqual(records, self.run_overlay(*self.sources))
        self.assertEqual(self.baseline, frozen)
        self.assertEqual([{k: r[k] for k in frozen[0]} for r in records], frozen)
        self.assertEqual(len(records), 50)
        self.assertEqual(sum(r["复核状态"] == "candidate" for r in records), 42)
        self.assertEqual(sum(r["增量样本"] == "候选对照" for r in records), 4)
        self.assertEqual(sum(r.get("另表数值差异") == "是" for r in records), 1)
        gaps = [r for r in records if r.get("复算差（亿元）") in ("0.01", "-0.01")]
        self.assertEqual(len(gaps), 7)
        for r in gaps:
            self.assertEqual(r["总额及可比列吻合"], "是")
            self.assertEqual(module.Decimal(r["复算差（亿元）"]), module.Decimal(r["分项和减总收入（亿元）"]))
        result = module.render(module.BASE, self.sources, self.proof)
        self.assertEqual(result, (module.ROOT / "review.csv").read_text(encoding="utf-8-sig"))

    def test_key_separates_source_version_and_task(self):
        key = module.evidence_key(self.source)
        for k, v in dict(
            qid="Q1",
            year=1999,
            task="other",
            url="https://example.org",
            version="2",
            metric="other",
            sha256="0" * 64,
        ).items():
            self.assertNotEqual(key, module.evidence_key({**self.source, k: v}))
        for k, v in dict(
            qid="Q1",
            year=1999,
            metric="other",
            name="其他学校",
            unit="元",
            title="2024年预算",
            table="支出表",
        ).items():
            with self.assertRaises(ValueError):
                self.run_overlay({**self.source, k: v, "version": "2"})
        with self.assertRaisesRegex(ValueError, "collision"):
            self.run_overlay(dict(self.source, scope="other"))
        row = next(
            r
            for r in self.run_overlay(dict(self.source, scope="other", version="2"))
            if r["任务摘要"] == self.source["task"]
        )
        self.assertIn("留审", row["增量建议"])
        self.assertNotIn("增量收入总计（万元）", row)

    def test_missing_or_misgrouped_column(self):
        for field in module.FIELDS:
            bad = deepcopy(self.source)
            del bad["rows"][field]
            with self.assertRaises(ValueError):
                module.compare(self.row, bad)
        for field in ("使用非财政拨款结余", "支出总计"):
            bad = deepcopy(self.source)
            bad["rows"][field] = "0"
            with self.assertRaisesRegex(ValueError, "unbalanced"):
                module.compare(self.row, bad)
        wrong = dict(self.row)
        wrong[module.CARRY] = str(module.yi(module.number(self.source["rows"]["上年结转"])))
        self.assertEqual(module.compare(wrong, self.source)["总额及可比列吻合"], "否")

    def test_copy_and_receipt_drift(self):
        copied = next(s for s in self.sources if s["type"] == "copy" and s["year"] == 2025)
        copied["cells"][4] = copied["cells"][1]
        with self.assertRaises(ValueError):
            self.run_overlay()
        self.proof["after"]["ids"] = "other"
        with self.assertRaisesRegex(ValueError, "ledger drift"):
            module.render(module.BASE, self.sources, self.proof)

    def test_source_substitution_and_repeated_task(self):
        self.source["url"] = "https://example.org/file"
        with self.assertRaisesRegex(ValueError, "unbound"):
            module.render(module.BASE, self.sources, self.proof)
        self.baseline.append(self.row)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.run_overlay()
