"""Group-linkage and no-row-loss rules, checked on a synthetic index.

The counts asserted here are the rules, not the production numbers: a unique
same-type candidate links, a unique blank-type candidate links as group-only,
multiple candidates stay ambiguous, and every major row survives.
"""

from __future__ import annotations

import importlib.util
import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.normpath(os.path.join(HERE, "..", "..", 'backend/pipelines/admissions/province-lines'))
sys.path.insert(0, SCRIPTS)

from link import build  # noqa: E402

INGEST = os.path.join(SCRIPTS, "ingest.py")
_spec = importlib.util.spec_from_file_location("ingest_mod", INGEST)
_ingest = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ingest)

COLUMNS = ("kind, dataset, school_id, school_title, admission_province_id, admission_province, "
           "year, batch_name, subject_category, admission_type, special_group, group_name, "
           "group_subject, major_code, major_name, score_min, score_min_status, rank_min_status, "
           "dedup_key")


def add(con, kind, sid, group, mtype, code=None, name=None, dedup=""):
    con.execute(
        f"INSERT INTO line ({COLUMNS}) VALUES ({','.join('?' * 19)})",
        (kind, "province" if kind != "major" else "special", sid, f"校{sid}", 22, "吉林",
         2026, "本科批", "物理类", mtype, group, "（008）" if group else None,
         "首选物理，再选化学" if group else None, code, name,
         600, "numeric", "numeric", dedup or f"{kind}-{sid}-{group}-{mtype}-{code}"))


class LinkRulesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        path = os.path.join(self.tmp.name, "t.db")
        self.con = sqlite3.connect(path)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(_ingest.SCHEMA)
        c = self.con
        # linked: one group line, same admission type
        add(c, "group", 1, "G1", "普通类")
        add(c, "major", 1, "G1", "普通类", "01", "计算机类")
        # group_only: one group line, major type blank
        add(c, "group", 2, "G2", "普通类")
        add(c, "major", 2, "G2", "-", "02", "法学")
        # ambiguous: two group lines, major type blank
        add(c, "group", 3, "G3", "普通类")
        add(c, "group", 3, "G3", "国家专项")
        add(c, "major", 3, "G3", "-", "03", "临床医学")
        # type_mismatch: group is 普通类, major is 国家专项
        add(c, "group", 4, "G4", "普通类")
        add(c, "major", 4, "G4", "国家专项", "04", "生物技术")
        # no_candidate: group key present, no group line
        add(c, "major", 5, "G5", "普通类", "05", "护理学")
        # no_group: no group key at all
        add(c, "major", 6, None, "普通类", "06", "数学类")
        self.con.commit()

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_classification_and_no_row_loss(self):
        result = build(self.con)
        stats = result["stats"]
        self.assertEqual(stats["linked"], 1)
        self.assertEqual(stats["group_only"], 1)
        self.assertEqual(stats["ambiguous"], 1)
        self.assertEqual(stats["type_mismatch"], 1)
        self.assertEqual(stats["no_candidate"], 1)
        self.assertEqual(stats["no_group"], 1)
        self.assertEqual(stats["total"], 6)
        self.assertEqual(sum(v for k, v in stats.items() if k in
                             ("linked", "group_only", "ambiguous", "type_mismatch",
                              "no_candidate", "no_group")), 6)

    def test_ambiguous_and_mismatch_stay_unlinked(self):
        result = build(self.con)
        by_major = {m: (status, gid) for m, status, gid in result["links"]}
        statuses = sorted(v[0] for v in by_major.values())
        self.assertEqual(statuses.count("ambiguous"), 1)
        for status, gid in by_major.values():
            if status in ("ambiguous", "type_mismatch", "no_candidate", "no_group"):
                self.assertIsNone(gid)

    def test_group_only_link_does_not_copy_type(self):
        result = build(self.con)
        row = self.con.execute(
            "SELECT admission_type FROM line WHERE kind='major' AND school_id=2").fetchone()
        self.assertEqual(row[0], "-")
        self.assertTrue(any(s == "group_only" and g for _, s, g in result["links"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
