"""Contract tests for the province-line ingest and query layer.

They run against a synthetic mini-batch in a temp directory, so they assert the
rules (classification, repair selection, no zero-fill, trend gaps) without
needing the 7 GB private batch.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", 'backend/pipelines/admissions/province-lines'))
INGEST = os.path.join(SCRIPTS, "ingest.py")
sys.path.insert(0, SCRIPTS)

from store import Store  # noqa: E402

YEAR = 2026
BATCH = "gaokao-cn-test"


def province_row(sid, title, prov_id, prov, group, min_score, batch="本科批", subject="物理类"):
    return {
        "dataset": "province", "school_id": sid, "school_title": title,
        "school_province": "北京", "year": YEAR, "source": "gaokao.cn",
        "collection_batch": BATCH, "admission_province_id": prov_id,
        "admission_province": prov, "batch_name": batch, "subject_category": subject,
        "admission_type": "普通类", "special_group": group, "group_name": "（01）" if group else None,
        "group_status": "present" if group else "absent", "group_subject": "不限",
        "line_type": "院校录取线", "score_min": min_score,
        "score_min_status": "numeric" if min_score is not None else "blank",
        "score_min_display": str(min_score) if min_score is not None else "",
        "rank_min": None, "rank_min_status": "blank", "rank_min_display": "",
        "campus": None, "campus_text": None, "major_code": None, "major_name": None,
        "dedup_key": f"p-{sid}-{prov_id}-{group}", "source_record_id": f"p-{sid}-{prov_id}-{group}",
    }


def major_row(sid, title, prov_id, prov, group, major_code, major_name, min_score,
              spe_id=1, special_id=2, batch="本科批", subject="物理类"):
    return {
        "dataset": "special", "school_id": sid, "school_title": title,
        "school_province": None, "year": YEAR, "source": "gaokao.cn",
        "collection_batch": BATCH, "admission_province_id": prov_id,
        "admission_province": prov, "batch_name": batch, "subject_category": subject,
        "admission_type": "-", "special_group": group, "group_name": "（02）",
        "group_status": "present", "group_subject": "首选物理，再选化学",
        "major_code": major_code, "major_name": major_name,
        "major_spe_id": spe_id, "major_special_id": special_id,
        "line_type": "专业录取线", "score_min": min_score,
        "score_min_status": "numeric" if min_score is not None else "blank",
        "score_min_display": str(min_score) if min_score is not None else "",
        "rank_min": 88 if min_score else None, "rank_min_status": "numeric" if min_score else "blank",
        "rank_min_display": "88" if min_score else "",
        "campus": None, "campus_text": "（实验班）",
        "dedup_key": f"m-{sid}-{prov_id}-{major_code}", "source_record_id": f"m-{sid}-{prov_id}-{major_code}",
    }


def write_partition(root, dataset, sid, rows, status="complete", dedup=None):
    year_dir = os.path.join(root, "full", "batches", BATCH, "parts", dataset,
                            f"school-{sid}", f"year-{YEAR}")
    os.makedirs(year_dir, exist_ok=True)
    body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows).encode("utf-8")
    with open(os.path.join(year_dir, "rows.jsonl"), "wb") as fh:
        fh.write(body)
    part = {"dataset": dataset, "school_id": sid, "year": YEAR, "status": status,
            "num_found": len(rows), "unique": len(rows), "items": len(rows)}
    with open(os.path.join(year_dir, "partition.json"), "w", encoding="utf-8") as fh:
        json.dump(part, fh)
    return year_dir, body


def build_batch(root):
    entries = []
    # complete partition: one school-level line, one group line
    year_dir, body = write_partition(root, "province", 31, [
        province_row(31, "北京大学", 33, "浙江", None, 700),
        province_row(31, "北京大学", 33, "浙江", "5001", 695),
    ])
    entries.append(("parts/province/school-31/year-2026/rows.jsonl", body))

    # unstable partition: original rows are incomplete, repair carries the truth
    year_dir, body = write_partition(root, "province", 32, [
        province_row(32, "复旦大学", 33, "浙江", "6001", None),
    ], status="unstable")
    repair_dir = os.path.join(year_dir, "repair")
    os.makedirs(repair_dir, exist_ok=True)
    repair_rows = [
        province_row(32, "复旦大学", 33, "浙江", "6001", 680),
        province_row(32, "复旦大学", 33, "浙江", "6002", 675),
    ]
    repair_body = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in repair_rows).encode("utf-8")
    with open(os.path.join(repair_dir, "rows.jsonl"), "wb") as fh:
        fh.write(repair_body)
    with open(os.path.join(repair_dir, "repair.json"), "w", encoding="utf-8") as fh:
        json.dump({"status": "complete", "unique": len(repair_rows),
                   "original_num_found": len(repair_rows)}, fh)
    entries.append(("parts/province/school-32/year-2026/repair/rows.jsonl", repair_body))

    # empty partition
    year_dir, body = write_partition(root, "province", 33, [])
    with open(os.path.join(year_dir, "partition.json"), "w", encoding="utf-8") as fh:
        json.dump({"dataset": "province", "school_id": 33, "year": YEAR, "status": "empty",
                   "num_found": 0, "unique": 0, "items": 0}, fh)
    entries.append(("parts/province/school-33/year-2026/rows.jsonl", body))

    # special partition: a major with a class name and one with no score
    year_dir, body = write_partition(root, "special", 31, [
        major_row(31, "北京大学", 33, "浙江", "5001", "01", "理科试验班类", 690),
        major_row(31, "北京大学", 33, "浙江", "5001", "02", "法学", None, spe_id=2, special_id=3),
    ])
    entries.append(("parts/special/school-31/year-2026/rows.jsonl", body))

    paths = "".join(p + "\n" for p, _ in entries)
    with open(os.path.join(root, "accepted-2026.paths"), "w", encoding="utf-8") as fh:
        fh.write(paths)
    with open(os.path.join(root, "accepted-2026.sha256"), "w", encoding="utf-8") as fh:
        for path, body in entries:
            fh.write(f"{hashlib.sha256(body).hexdigest()} *{path}\n")


class IngestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = cls.tmp.name
        build_batch(cls.root)
        cls.db = os.path.join(cls.root, "index.sqlite3")
        cls.report_path = os.path.join(cls.root, "report.json")
        subprocess.run(
            [sys.executable, INGEST, "--root", cls.root, "--batch", BATCH,
             "--db", cls.db, "--report", cls.report_path],
            check=True, capture_output=True, text=True)
        cls.store = Store(cls.db)

    @classmethod
    def tearDownClass(cls):
        cls.store.con.close()
        cls.tmp.cleanup()

    def test_repair_partition_used_instead_of_original(self):
        rows = self.store.school_lines({"school_id": 32}, limit=10)["rows"]
        self.assertEqual({r["admission"]["group"] for r in rows}, {"6001", "6002"})
        self.assertEqual(self.store.reconcile()["skipped"], 0)

    def test_kind_classification(self):
        kinds = self.store.reconcile()["actual"]["kinds"]
        self.assertEqual(kinds, {"school": 1, "group": 3, "major": 2})

    def test_missing_score_is_null_not_zero(self):
        rows = self.store.major_lines({"school_id": 31, "major_code": "02"})["rows"]
        self.assertIsNone(rows[0]["score_min"]["value"])
        self.assertEqual(rows[0]["score_min"]["status"], "blank")

    def test_major_form_grouping(self):
        rows = self.store.major_lines({"school_id": 31})["rows"]
        forms = {r["major"]["code"]: r["major_form"] for r in rows}
        self.assertEqual(forms["01"], "experimental")
        self.assertEqual(forms["02"], "single")

    def test_trend_reports_gaps_without_interpolating(self):
        out = self.store.trend({"school_id": 31, "kind": "major"})
        for series in out["series"]:
            self.assertFalse(series["interpolated"])
            self.assertEqual(len(series["years"]), 1)
            self.assertFalse(series["comparable"])

    def test_unmapped_lists_every_school_when_no_qid_map(self):
        # school 33 has no accepted rows at all, so only 31 and 32 are listed.
        out = self.store.unmapped()
        self.assertEqual(out["total"], 2)

    def test_reconcile_counts_match_partitions(self):
        rec = self.store.reconcile()
        self.assertEqual(rec["actual"]["school_rows"], 4)
        self.assertEqual(rec["actual"]["major_rows"], 2)


class TrendGapTest(unittest.TestCase):
    """Cross-year comparability: gaps are reported, never interpolated."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.db")
        import sqlite3
        import importlib.util
        spec = importlib.util.spec_from_file_location("ingest_mod", INGEST)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        con = sqlite3.connect(self.db)
        con.executescript(mod.SCHEMA)
        rows = [
            ("school", None, "province", 140, None, "清华大学", None, None, None, 33, "浙江",
             2024, None, "本科批", "综合", "普通类", "5001", "(01)", "不限",
             None, None, None, None, "院校录取线", 690.0, "numeric", "690"),
            ("school", None, "province", 140, None, "清华大学", None, None, None, 33, "浙江",
             2026, None, "本科批", "综合", "普通类", "5001", "(01)", "不限",
             None, None, None, None, "院校录取线", 700.0, "numeric", "700"),
        ]
        cols = ("kind, major_form, dataset, school_id, qid, school_title, school_province, "
                "campus, campus_text, admission_province_id, admission_province, year, batch_id, "
                "batch_name, subject_category, admission_type, special_group, group_name, "
                "group_subject, major_code, major_name, major_spe_id, major_special_id, line_type, "
                "score_min, score_min_status, score_min_display")
        con.executemany(f"INSERT INTO line ({cols}) VALUES ({','.join('?' * 27)})", rows)
        con.execute("UPDATE line SET compare_key='school|140||33|本科批|综合|普通类|5001', "
                    "match_key='school|140||33|'||year||'|本科批|综合|普通类|5001'")
        con.commit()
        con.close()
        self.store = Store(self.db)

    def tearDown(self):
        self.store.con.close()
        self.tmp.cleanup()

    def test_gap_between_years(self):
        out = self.store.trend({"school_id": 140})
        self.assertEqual(out["count"], 1)
        series = out["series"][0]
        self.assertEqual(series["years"], [2024, 2026])
        self.assertEqual(series["gaps"], [2025])
        self.assertTrue(series["comparable"])
        self.assertFalse(series["interpolated"])
        self.assertNotIn("2025", series["points"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
