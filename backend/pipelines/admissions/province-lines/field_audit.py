"""Check the collector's field claims against the index, one line per claim.

Every row prints: claim name, expected value (from the handoff), actual value from
SQL, and OK/DIFF. Nothing is corrected here; a DIFF is reported, not hidden.

    python backend/pipelines/admissions/province-lines/field_audit.py --db .cache/province-lines.sqlite3
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys

CLAIMS = [
    ("province rows", 159818,
     "SELECT count(*) FROM line WHERE dataset='province'"),
    ("special rows", 406027,
     "SELECT count(*) FROM line WHERE dataset='special'"),
    ("group present (special)", 191437,
     "SELECT count(*) FROM line WHERE dataset='special' AND special_group IS NOT NULL AND special_group<>''"),
    ("group present (province)", 125606,
     "SELECT count(*) FROM line WHERE dataset='province' AND special_group IS NOT NULL AND special_group<>''"),
    ("group absent (special)", 214590,
     "SELECT count(*) FROM line WHERE dataset='special' AND (special_group IS NULL OR special_group='')"),
    ("group absent (province)", 34212,
     "SELECT count(*) FROM line WHERE dataset='province' AND (special_group IS NULL OR special_group='')"),
    ("rank dash (province)", 7044,
     "SELECT count(*) FROM line WHERE dataset='province' AND rank_min_status='not-applicable'"),
    ("rank dash (special)", 2083,
     "SELECT count(*) FROM line WHERE dataset='special' AND rank_min_status='not-applicable'"),
    ("plan numeric (province)", 42651,
     "SELECT count(*) FROM line WHERE dataset='province' AND plan_count_status='numeric'"),
    ("plan numeric (special)", 0,
     "SELECT count(*) FROM line WHERE dataset='special' AND plan_count_status='numeric'"),
    ("batch_id missing (special)", 406027,
     "SELECT count(*) FROM line WHERE dataset='special' AND batch_id IS NULL"),
    ("batch_id present (province)", 159818,
     "SELECT count(*) FROM line WHERE dataset='province' AND batch_id IS NOT NULL"),
    ("admission_type dash (special)", 364561,
     "SELECT count(*) FROM line WHERE dataset='special' AND admission_type='-'"),
    ("major_code missing", 2787,
     "SELECT count(*) FROM line WHERE kind='major' AND (major_code IS NULL OR major_code='')"),
    ("level3_name missing (专业类)", 4598,
     "SELECT count(*) FROM line WHERE kind='major' AND (level3_name IS NULL OR level3_name IN ('','-','--'))"),
    ("score_min missing", 0,
     "SELECT count(*) FROM line WHERE score_min IS NULL"),
    ("campus filled", 0,
     "SELECT count(*) FROM line WHERE campus IS NOT NULL AND campus<>''"),
    ("level2_name usable", 401429,
     "SELECT count(*) FROM line WHERE level2_name IS NOT NULL AND level2_name NOT IN ('','-','--')"),
    ("level3_name usable", 401429,
     "SELECT count(*) FROM line WHERE level3_name IS NOT NULL AND level3_name NOT IN ('','-','--')"),
    ("duplicate dedup_key", 0,
     "SELECT count(*) FROM (SELECT dedup_key FROM line GROUP BY dedup_key HAVING count(*)>1)"),
]


def raw_claim(con: sqlite3.Connection, expr: str) -> tuple[int, int]:
    """Rows where raw.<expr> is a usable value, and rows where it is present at all.

    read_json(raw,'$.level2_name') needs the JSON1 extension; fall back to a scan.
    """
    rows = con.execute(f"SELECT raw, school_id FROM line WHERE raw IS NOT NULL").fetchall()
    usable = present = 0
    for raw, _ in rows:
        try:
            d = json.loads(raw)
        except (TypeError, ValueError):
            continue
        if expr in d and d[expr] not in (None, "", "-", "--"):
            present += 1
            usable += 1
    return usable, present


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--raw", action="store_true", help="also count raw.level2_name / level3_name")
    args = ap.parse_args()
    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    out, failures = [], 0
    for name, expected, sql in CLAIMS:
        actual = con.execute(sql).fetchone()[0]
        ok = actual == expected
        failures += 0 if ok else 1
        out.append({"claim": name, "expected": expected, "actual": actual, "ok": ok})
    if args.raw:
        for field, expected in (("level2_name", 401429), ("level3_name", 401429)):
            usable, present = raw_claim(con, field)
            ok = usable == expected
            failures += 0 if ok else 1
            out.append({"claim": f"raw.{field}", "expected": expected,
                        "actual": usable, "present": present, "ok": ok})
    for row in out:
        flag = "OK  " if row["ok"] else "DIFF"
        print(f"{flag} {row['claim']:<28} expected={row['expected']:>7} actual={row['actual']:>7}"
              + (f" present={row['present']}" if "present" in row else ""))
    print(f"\n{len(out) - failures}/{len(out)} claims match")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
