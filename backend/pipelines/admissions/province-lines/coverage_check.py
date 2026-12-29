"""Coverage check for the accepted 2026 set, keyed by admission province.

Reproduces the collector's two figures independently from the index:
  - school side: rows and distinct school codes with a numeric minimum score
  - major side:  rows and distinct school codes with a numeric minimum score
and reports how many of those schools have no verified external QID.

Run:
    python backend/pipelines/admissions/province-lines/coverage_check.py --db .cache/province-lines.sqlite3 \
        --out .cache/coverage-2026.json --md reports/province-lines-coverage-2026.md
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--md", default=None)
    args = ap.parse_args()

    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row

    per_province = []
    for row in con.execute(
        "SELECT admission_province_id AS id, max(admission_province) AS name, "
        "sum(kind IN ('school','group')) AS school_rows, "
        "count(DISTINCT CASE WHEN kind IN ('school','group') AND score_min_status='numeric' "
        "                   THEN school_id END) AS school_codes, "
        "sum(kind='major') AS major_rows, "
        "count(DISTINCT CASE WHEN kind='major' AND score_min_status='numeric' "
        "                   THEN school_id END) AS major_codes "
        "FROM line GROUP BY admission_province_id ORDER BY admission_province_id"
    ):
        per_province.append(dict(row))

    totals = {
        "school_rows": con.execute(
            "SELECT count(*) FROM line WHERE kind IN ('school','group')").fetchone()[0],
        "school_codes": con.execute(
            "SELECT count(DISTINCT school_id) FROM line WHERE kind IN ('school','group') "
            "AND score_min_status='numeric'").fetchone()[0],
        "major_rows": con.execute("SELECT count(*) FROM line WHERE kind='major'").fetchone()[0],
        "major_codes": con.execute(
            "SELECT count(DISTINCT school_id) FROM line WHERE kind='major' "
            "AND score_min_status='numeric'").fetchone()[0],
    }
    both = con.execute(
        "SELECT count(*) FROM (SELECT school_id FROM line WHERE kind IN ('school','group') "
        "INTERSECT SELECT school_id FROM line WHERE kind='major')").fetchone()[0]
    school_only = con.execute(
        "SELECT count(*) FROM (SELECT school_id FROM line WHERE kind IN ('school','group') "
        "EXCEPT SELECT school_id FROM line WHERE kind='major')").fetchone()[0]
    major_only = con.execute(
        "SELECT count(*) FROM (SELECT school_id FROM line WHERE kind='major' "
        "EXCEPT SELECT school_id FROM line WHERE kind IN ('school','group'))").fetchone()[0]

    mapped = con.execute(
        "SELECT count(DISTINCT school_id) FROM line WHERE qid IS NOT NULL").fetchone()[0]
    all_schools = con.execute("SELECT count(DISTINCT school_id) FROM line").fetchone()[0]

    report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "batch": "gaokao-cn-20261219",
        "year": 2026,
        "whitelist": {
            "paths_sha256": "5a89ebb18ca7c65b21f2290c5deaefe3e4df6be618a764998613a57ca574aec9",
            "sha256_manifest_sha256": "7f6cfd81809d92683ea50e6220f21a5dec99fc35d6d394bd3caee24bc0bfef12",
            "files": 6112,
        },
        "totals": totals,
        "schools": {
            "any_line": all_schools,
            "school_and_major": both,
            "school_only": school_only,
            "major_only": major_only,
            "with_qid": mapped,
            "without_qid": all_schools - mapped,
        },
        "per_province": per_province,
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    if args.md:
        lines = [
            "# 2026 已验收批次覆盖核对",
            "",
            f"生成时间：{report['generated_at']}（UTC）",
            "",
            f"白名单 {report['whitelist']['files']} 个文件；`accepted-2026.sha256` 摘要 "
            f"`{report['whitelist']['sha256_manifest_sha256']}`，`accepted-2026.paths` 摘要 "
            f"`{report['whitelist']['paths_sha256']}`。",
            "",
            "## 总量",
            "",
            "| 类别 | 行数 | 最低分有值的校码数 |",
            "| --- | ---: | ---: |",
            f"| 院校侧（院校线 + 专业组线） | {totals['school_rows']:,} | {totals['school_codes']:,} |",
            f"| 专业侧 | {totals['major_rows']:,} | {totals['major_codes']:,} |",
            "",
            f"有任一记录的学校 {all_schools:,} 个：两侧都有 {both:,}，仅院校侧 {school_only:,}，"
            f"仅专业侧 {major_only:,}。",
            "",
            "## 分省",
            "",
            "| 招生省 | 院校行数 | 院校校码 | 专业行数 | 专业校码 |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
        for p in per_province:
            lines.append(f"| {p['id']} {p['name']} | {p['school_rows']:,} | {p['school_codes']:,} "
                         f"| {p['major_rows']:,} | {p['major_codes']:,} |")
        lines += [
            "",
            "## 映射",
            "",
            f"有 QID 的学校 {mapped:,} 个，未匹配 {all_schools - mapped:,} 个。",
            "本地没有权威 `school_id → QID` 表；`verify-hist-final.entities.jsonl` 的 `entity_id` "
            "等于 `school_id`（且有回填），不能当作排名实体键，未用于匹配。",
        ]
        with open(args.md, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    print(json.dumps({"totals": totals, "schools": report["schools"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
