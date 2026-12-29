"""Link major lines to their own group line, without inventing a group.

Six keys: school_id, admission_province_id, year, batch_name, subject_category,
special_group. Group attributes (group_name, group_subject, admission_type) are
checked as evidence, never used to widen the join.

The join is a left join: every major row survives. A major row is only attached to
a group line when the match is unique; otherwise it stays alone with a reason.

    python backend/pipelines/admissions/province-lines/link.py --db .cache/province-lines.sqlite3 --materialize
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict

BLANK_TYPES = {"", "-", "--", None}


def _key(row) -> tuple:
    return (row["school_id"], row["admission_province_id"], row["year"],
            row["batch_name"], row["subject_category"], row["special_group"])


def build(con: sqlite3.Connection) -> dict:
    groups: dict[tuple, list[sqlite3.Row]] = defaultdict(list)
    for row in con.execute(
            "SELECT id, school_id, admission_province_id, year, batch_name, subject_category, "
            "special_group, group_name, group_subject, admission_type, score_min, rank_min "
            "FROM line WHERE kind IN ('school','group') AND special_group IS NOT NULL "
            "AND special_group<>''"):
        groups[_key(row)].append(row)

    stats = defaultdict(int)
    links: list[tuple] = []
    for m in con.execute(
            "SELECT id, school_id, admission_province_id, year, batch_name, subject_category, "
            "special_group, group_name, group_subject, admission_type "
            "FROM line WHERE kind='major'"):
        stats["total"] += 1
        if not m["special_group"]:
            stats["no_group"] += 1
            links.append((m["id"], "no_group", None))
            continue
        cands = groups.get(_key(m), [])
        if not cands:
            stats["no_candidate"] += 1
            links.append((m["id"], "no_candidate", None))
            continue
        mtype = m["admission_type"] if m["admission_type"] not in BLANK_TYPES else None
        if mtype is None:
            if len(cands) == 1:
                stats["group_only"] += 1
                links.append((m["id"], "group_only", cands[0]["id"]))
            else:
                stats["ambiguous"] += 1
                links.append((m["id"], "ambiguous", None))
            continue
        exact = [c for c in cands if c["admission_type"] == mtype]
        if len(exact) == 1:
            stats["linked"] += 1
            links.append((m["id"], "linked", exact[0]["id"]))
        elif len(exact) > 1:
            stats["ambiguous"] += 1
            links.append((m["id"], "ambiguous", None))
        else:
            stats["type_mismatch"] += 1
            links.append((m["id"], "type_mismatch", None))
    stats["total_linked"] = stats["linked"] + stats["group_only"]
    stats["unlinked"] = stats["total"] - stats["total_linked"]
    return {"stats": dict(stats), "links": links}


def materialize(con: sqlite3.Connection, links: list[tuple]) -> None:
    con.execute("DROP TABLE IF EXISTS major_link")
    con.execute("CREATE TABLE major_link (major_id INTEGER PRIMARY KEY, status TEXT NOT NULL, "
                "group_line_id INTEGER)")
    con.executemany("INSERT INTO major_link VALUES (?,?,?)", links)
    con.execute("CREATE INDEX idx_major_link_status ON major_link(status, group_line_id)")
    con.commit()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--materialize", action="store_true")
    args = ap.parse_args()
    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    result = build(con)
    stats = result["stats"]
    if args.materialize:
        materialize(con, result["links"])

    checked = {k: stats.get(k, 0) for k in
               ("linked", "group_only", "ambiguous", "type_mismatch", "no_candidate", "no_group")}
    total = sum(checked.values())
    report = {
        "join_keys": ["school_id", "admission_province_id", "year", "batch_name",
                      "subject_category", "special_group"],
        "counts": checked,
        "total_major_rows": stats["total"],
        "accounted": total,
        "row_loss": stats["total"] - total,
        "linked_total": stats["total_linked"],
        "rules": {
            "linked": "唯一候选且招生类型相等",
            "group_only": "唯一候选但专业侧招生类型为空，仅作组关联，不补类型",
            "ambiguous": "候选多于一个，不推断",
            "type_mismatch": "有候选但无同类型，保留专业原行",
            "no_candidate": "有组键但无对应组线",
            "no_group": "无组键，不挂组",
        },
    }
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["row_loss"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
