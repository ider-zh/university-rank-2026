"""阶段 0 离线夹具驱动测试：全部使用本地 fixtures，不发起任何网络请求。

运行：
    python -m unittest discover -s baseline/tests -p 'test_*.py' -v
或：
    python baseline/tests/test_verify_baseline.py -v
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent / "tools"
FROZEN = HERE.parent / "frozen"
sys.path.insert(0, str(TOOLS))

import verify_baseline as vb  # noqa: E402


def fixture(name):
    return json.loads((HERE / "fixtures" / name).read_text(encoding="utf-8"))


def frozen(name):
    return json.loads((FROZEN / name).read_text(encoding="utf-8"))


class VerifierFixtureTests(unittest.TestCase):
    def setUp(self):
        self.good = vb.run_checks(
            fixture("ranking_good.json"),
            fixture("manifest_good.json"),
            fixture("quality_good.json"),
        )
        self.bad = vb.run_checks(
            fixture("ranking_bad.json"),
            fixture("manifest_bad.json"),
            fixture("quality_bad.json"),
        )

    @staticmethod
    def codes(results):
        return {f["code"] for f in results.findings}

    def by_code(self, results, code):
        return [f for f in results.findings if f["code"] == code]

    # 1. 学校唯一标识：唯一性与缺失
    def test_identifiers_unique_and_missing(self):
        self.assertIn("ID_UNIQUE_OK", self.codes(self.good))
        bad = self.codes(self.bad)
        self.assertIn("ID_MISSING", bad)
        self.assertIn("ID_DUPLICATE", bad)
        self.assertEqual(
            self.by_code(self.bad, "ID_DUPLICATE")[0]["evidence"]["qid"], "Q2"
        )

    # 2. 重复记录与缺失记录
    def test_duplicate_and_missing_records(self):
        bad = self.codes(self.bad)
        self.assertIn("RECORD_MISSING", bad)       # selectedIds 有 Q3/Q4，榜单缺失
        self.assertIn("RECORD_EXTRA", bad)          # 空 id 记录不在 selectedIds
        self.assertIn("RECORD_EXCLUDED_LEAK", bad)  # 被排除的 Q1 仍在榜单
        self.assertIn("RECORDS_OK", self.codes(self.good))

    # 3. 名次：重复名次合理性、与分数排序一致性、复算、Top 1000 截断
    def test_site_rank_consistency(self):
        bad = self.codes(self.bad)
        for code in (
            "SITE_RANK_TIE_UNREASONABLE",
            "SITE_RANK_SCORE_INVERSION",
            "SITE_RANK_RECOMPUTE_MISMATCH",
        ):
            self.assertIn(code, bad)
        self.assertIn("SITE_RANK_OK", self.codes(self.good))

    def test_source_rank_and_gap_explanation(self):
        self.assertIn("SOURCE_RANK_SCORE_INVERSION", self.codes(self.bad))
        self.assertIn("SOURCE_RANK_OK", self.codes(self.good))

    def test_top_n_cutoff(self):
        ranking = fixture("ranking_good.json")
        extra = dict(ranking["universities"][0])
        extra["id"] = "Q6"
        extra["sourceRank"] = 6
        extra["siteRank"] = 6
        ranking["universities"].append(extra)
        results = vb.run_checks(
            ranking, fixture("manifest_good.json"), fixture("quality_good.json")
        )
        self.assertIn("TOP_N_CUTOFF", self.codes(results))

    # 4. 来源分数：存在性、范围、与名次关系、按权重复算
    def test_source_score_checks(self):
        bad = self.codes(self.bad)
        for code in ("SCORE_RANGE", "METRIC_RANGE", "SCORE_RECOMPUTE_MISMATCH"):
            self.assertIn(code, bad)
        self.assertIn("SOURCE_SCORE_OK", self.codes(self.good))

    # 5. 评分依赖：口径、依赖字段、方法版本与缺口
    def test_scoring_dependencies_and_gaps(self):
        deps = self.good.dependencies
        self.assertTrue(deps["sourceScore"]["reproducible"])
        self.assertIn("metrics.reputation", deps["sourceScore"]["dependsOn"])
        self.assertIn("0.25", deps["sourceScore"]["formula"])
        self.assertTrue(deps["siteRank"]["reproducible"])
        self.assertFalse(deps["sourceRank"]["reproducible"])
        self.assertIn("SCORING_DEP_OK", self.codes(self.good))
        columns = {g["column"] for g in self.good.gaps}
        self.assertTrue(any("faculty" in c for c in columns))
        self.assertTrue(any("subject" in c or "学科" in c for c in columns))

    # 6. 已知差异逐项列示（带证据位置）
    def test_explained_differences_listed(self):
        results = vb.run_checks(
            fixture("ranking_good.json"),
            fixture("manifest_good.json"),
            fixture("quality_good.json"),
            population_summary={
                "initialMissing": {"students": 14, "faculty": 82},
                "directFilled": {"students": 4, "faculty": 4},
                "facultyMissingWithTHEEstimate": 50,
                "historicalInstitutionsAmongMissing": 6,
                "remainingDirectMissing": {"students": 10, "faculty": 78},
                "rankingChanged": False,
            },
            population_unresolved=[{"id": "Q9", "fields": ["faculty"], "reason": "no-direct-count"}],
        )
        codes = self.codes(results)
        for code in (
            "DIFF_SELECTION_FUNNEL",
            "DIFF_COLLAPSED_DUPLICATES",
            "DIFF_EXCLUDED_CONFLICT",
            "DIFF_LEGACY_SUBJECTS",
            "DIFF_POPULATION_ESTIMATES",
            "DIFF_POPULATION_UNRESOLVED",
        ):
            self.assertIn(code, codes)

    # 7. 每条发现必须带证据位置与合法严重级
    def test_every_finding_has_evidence_and_severity(self):
        for results in (self.good, self.bad):
            for f in results.findings:
                self.assertIn("file", f["evidence"])
                self.assertIn("pointer", f["evidence"])
                self.assertIn(f["severity"], ("error", "warning", "info"))

    # 8. 机构映射台账导出：四类记录齐全且可离线复现
    def test_institution_mapping_export(self):
        with tempfile.TemporaryDirectory() as d:
            path = vb.write_mapping_outputs(
                fixture("ranking_good.json"),
                fixture("quality_good.json"),
                [{"id": "Q9", "name": "X", "fields": ["faculty"],
                  "reason": "no-direct-count", "hasSameSourceTHEEstimate": False}],
                d,
            )
            with open(path, encoding="utf-8-sig", newline="") as fh:
                rows = list(csv.DictReader(fh))
            types = Counter(r["record_type"] for r in rows)
            self.assertEqual(types["selected"], 5)
            self.assertEqual(types["gap"], 1)
            self.assertEqual(rows[0]["qid"], "Q1")
            self.assertEqual(rows[0]["source_rank"], "1")

    # 9. 真实冻结基线：对全部冻结输入离线复核，应为 0 错误
    def test_real_frozen_baseline_is_clean(self):
        results = vb.run_checks(
            frozen("ranking.json"),
            frozen("manifest.json"),
            frozen("quality.json"),
            population_summary=frozen("population-summary.json"),
            population_unresolved=frozen("population-unresolved.json"),
        )
        errors = [f for f in results.findings if f["severity"] == "error"]
        self.assertEqual(errors, [])
        for code in ("ID_UNIQUE_OK", "RECORDS_OK", "SOURCE_RANK_OK",
                     "SITE_RANK_OK", "SOURCE_SCORE_OK", "SCORING_DEP_OK"):
            self.assertIn(code, self.codes(results))


if __name__ == "__main__":
    unittest.main(verbosity=2)
