"""Independent reconciliation for the province-line index.

Two checks that do not reuse the ingest counters:

1. Aggregate vs the collector's accepted totals (565,845 rows; 159,818 school-side
   and 406,027 major-side; per-province counts from the dispatch report).
2. Row-level sampling: re-read the source partition files and compare every field
   that matters for display against the indexed row, keyed by match_key.

Writes a JSON report and prints a summary. Read-only over the batch.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sqlite3
import sys
import time

EXPECTED_PROVINCE = {
    11: (2005, 3040), 12: (3509, 4073), 13: (5772, 50371), 14: (8971, 9747),
    15: (7429, 21600), 21: (3523, 21420), 22: (5314, 17897), 23: (6582, 7437),
    31: (1952, 2098), 32: (7062, 7749), 33: (2583, 25743), 34: (9439, 10311),
    35: (5745, 12335), 36: (2610, 9843), 37: (3459, 38812), 41: (8695, 15277),
    42: (7877, 7365), 43: (8716, 9916), 44: (9353, 9000), 45: (8216, 9966),
    46: (4024, 4197), 50: (4313, 26387), 51: (3375, 11418), 52: (5183, 36273),
    53: (4890, 8313), 54: (51, 206), 61: (1947, 6752), 62: (8290, 7358),
    63: (573, 2647), 64: (1292, 3560), 65: (7068, 4916),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--batch", default="gaokao-cn-20261219")
    ap.add_argument("--sample", type=int, default=20)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    problems: list[dict] = []

    totals = {
        "lines": con.execute("SELECT count(*) FROM line").fetchone()[0],
        "school_side": con.execute("SELECT count(*) FROM line WHERE kind IN ('school','group')").fetchone()[0],
        "major_side": con.execute("SELECT count(*) FROM line WHERE kind='major'").fetchone()[0],
        "partitions": con.execute("SELECT count(*) FROM partition").fetchone()[0],
    }
    expected_totals = {"lines": 565845, "school_side": 159818, "major_side": 406027, "partitions": 6112}
    for key, want in expected_totals.items():
        if totals[key] != want:
            problems.append({"check": f"total.{key}", "expected": want, "actual": totals[key]})

    per_province = []
    for row in con.execute(
        "SELECT admission_province_id AS id, admission_province AS name, "
        "sum(kind IN ('school','group')) AS school_rows, sum(kind='major') AS major_rows "
        "FROM line GROUP BY admission_province_id ORDER BY admission_province_id"):
        want = EXPECTED_PROVINCE.get(row["id"])
        ok = want is not None and (row["school_rows"], row["major_rows"]) == want
        per_province.append({
            "province_id": row["id"], "province": row["name"],
            "school_rows": row["school_rows"], "major_rows": row["major_rows"],
            "expected": {"school_rows": want[0], "major_rows": want[1]} if want else None,
            "match": ok,
        })
        if not ok:
            problems.append({"check": f"province.{row['id']}",
                             "expected": want, "actual": [row["school_rows"], row["major_rows"]]})

    # ---- row-level sampling against the source files ----
    batch_dir = os.path.join(args.root, "full", "batches", args.batch)
    sample_ids = [r["school_id"] for r in con.execute(
        "SELECT DISTINCT school_id FROM line ORDER BY school_id")]
    random.seed(20261219)
    picked = random.sample(sample_ids, min(args.sample, len(sample_ids)))
    sampled, mismatches = 0, []
    for sid in picked:
        for dataset in ("province", "special"):
            pdir = os.path.join(batch_dir, "parts", dataset, f"school-{sid}", "year-2026")
            if not os.path.isdir(pdir):
                continue
            src = os.path.join(pdir, "repair", "rows.jsonl")
            if not os.path.exists(src):
                src = os.path.join(pdir, "rows.jsonl")
            if not os.path.exists(src):
                continue
            with open(src, encoding="utf-8") as fh:
                for line in fh:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if row.get("dataset") != dataset:
                        continue
                    db_rows = con.execute(
                        "SELECT score_min, rank_min, special_group, major_code, major_name, "
                        "batch_name, subject_category FROM line "
                        "WHERE school_id=? AND dataset=? AND admission_province_id=? "
                        "AND batch_name=? AND subject_category=? "
                        "AND coalesce(special_group,'')=coalesce(?,'') "
                        "AND coalesce(major_code,'')=coalesce(?,'') "
                        "AND coalesce(dedup_key,'')=?",
                        (sid, dataset, row.get("admission_province_id"), row.get("batch_name"),
                         row.get("subject_category"), row.get("special_group"),
                         row.get("major_code"), row.get("dedup_key"))).fetchall()
                    sampled += 1
                    if len(db_rows) != 1:
                        mismatches.append({"school_id": sid, "dataset": dataset,
                                           "dedup_key": row.get("dedup_key"), "found": len(db_rows)})
                        continue
                    got = db_rows[0]
                    for field in ("score_min", "rank_min", "special_group", "major_code", "major_name"):
                        if got[field] != row.get(field):
                            mismatches.append({"school_id": sid, "dataset": dataset,
                                               "dedup_key": row.get("dedup_key"),
                                               "field": field, "source": row.get(field),
                                               "index": got[field]})
    if mismatches:
        problems.append({"check": "row_sample", "mismatches": mismatches[:20],
                         "count": len(mismatches)})

    integrity = {
        "duplicate_dedup_keys": con.execute(
            "SELECT count(*) FROM (SELECT dedup_key FROM line GROUP BY dedup_key HAVING count(*)>1)"
        ).fetchone()[0],
        "score_min_null_but_status_numeric": con.execute(
            "SELECT count(*) FROM line WHERE score_min IS NULL AND score_min_status='numeric'").fetchone()[0],
        "school_names_missing": con.execute(
            "SELECT count(*) FROM line WHERE school_title IS NULL OR school_title=''").fetchone()[0],
    }
    for key, val in integrity.items():
        if val:
            problems.append({"check": f"integrity.{key}", "value": val})

    # Source-shape facts, not failures: a province that publishes plain major lines
    # without groups keeps special_group/group_status absent.
    coverage_notes = {
        "major_without_group": con.execute(
            "SELECT count(*) FROM line WHERE kind='major' AND (special_group IS NULL OR special_group='')"
        ).fetchone()[0],
        "major_with_group": con.execute(
            "SELECT count(*) FROM line WHERE kind='major' AND special_group IS NOT NULL AND special_group<>''"
        ).fetchone()[0],
        "plan_count_numeric": con.execute(
            "SELECT count(*) FROM line WHERE plan_count_status='numeric'").fetchone()[0],
        "rank_min_numeric": con.execute(
            "SELECT count(*) FROM line WHERE rank_min_status='numeric'").fetchone()[0],
        "rank_min_blank": con.execute(
            "SELECT count(*) FROM line WHERE rank_min_status='blank'").fetchone()[0],
    }

    partition_status = dict(con.execute("SELECT status, count(*) FROM partition GROUP BY status").fetchall())
    if sum(partition_status.values()) != 6112 or partition_status.get("empty", 0) + \
            partition_status.get("complete", 0) + partition_status.get("repaired", 0) != 6112:
        problems.append({"check": "partition_status", "actual": partition_status})

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "db": args.db,
        "totals": totals,
        "expected_totals": expected_totals,
        "partitions": partition_status,
        "per_province": per_province,
        "sample": {"schools": len(picked), "rows_checked": sampled,
                   "mismatches": len(mismatches)},
        "integrity": integrity,
        "coverage_notes": coverage_notes,
        "problems": problems,
        "ok": not problems,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: report[k] for k in ("totals", "partitions", "sample", "integrity", "ok")},
                     ensure_ascii=False, indent=2))
    if problems:
        print("PROBLEMS:", json.dumps(problems[:5], ensure_ascii=False))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
