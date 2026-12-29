"""Surface candidate QID <-> school_id pairs for human review. No guess is confirmed.

A pair is only marked `confirmed` when an authoritative identifier (not the name)
ties the two sides. This script never writes `src/data/gaokao-links.json`; it
prints the candidates, the ambiguity and the missing evidence.

    python backend/pipelines/admissions/province-lines/qid_candidates.py --db .cache/province-lines.sqlite3 \
        --catalog-dir <site>/public/content/catalog-20260913T072051Z \
        --roster <run>/schools.csv --out reports/qid-candidates-2026.json
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sqlite3


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--catalog-dir", required=True)
    ap.add_argument("--roster", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    roster: dict[int, str] = {}
    with io.open(args.roster, encoding="utf-8-sig") as fh:
        for rec in csv.DictReader(fh):
            roster[int(rec["school_id"])] = rec["title"].strip()

    by_title: dict[str, list[int]] = {}
    for sid, title in roster.items():
        by_title.setdefault(title, []).append(sid)

    manifest = json.load(open(os.path.join(args.catalog_dir, "manifest.json"), encoding="utf-8"))
    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    rows = []
    for qid in manifest["ids"]:
        path = os.path.join(args.catalog_dir, f"{qid}.json")
        title = None
        if os.path.exists(path):
            entity = json.load(open(path, encoding="utf-8"))
            title = (entity.get("title") or {}).get("zh") if isinstance(entity.get("title"), dict) else entity.get("title")
            title = title or entity.get("name")
        hits = by_title.get(title or "", [])
        status = "missing" if not hits else ("unique_candidate" if len(hits) == 1 else "ambiguous")
        has_lines = []
        for sid in hits:
            n = con.execute("SELECT count(*) FROM line WHERE school_id=?", (sid,)).fetchone()[0]
            has_lines.append({"school_id": sid, "rows": n})
        rows.append({"qid": qid, "title": title, "status": status,
                     "candidates": [{"school_id": sid, "title": roster[sid]} for sid in hits],
                     "lines": has_lines,
                     "confirmed": False,
                     "evidence": "仅校名完全相等；缺少权威标识，未确认"})

    summary = {
        "catalog": manifest.get("release"),
        "entities": len(rows),
        "unique_candidate": sum(1 for r in rows if r["status"] == "unique_candidate"),
        "ambiguous": sum(1 for r in rows if r["status"] == "ambiguous"),
        "missing": sum(1 for r in rows if r["status"] == "missing"),
        "confirmed": 0,
        "note": "同名不是证据。确认需要学校官方标识码或站内实体与校码的权威对照。",
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump({"summary": summary, "pairs": rows}, fh, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
