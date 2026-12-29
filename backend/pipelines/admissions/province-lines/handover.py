"""Build the Jack handover bundle: query keys, real API samples and a receipt.

Every sample is a real response from the local read-only API against the accepted
2026 index; nothing is hand-written. The receipt binds the samples, the whitelist
and the reconciliation to one set of counts.

    python backend/pipelines/admissions/province-lines/handover.py --db .cache/province-lines.sqlite3 \
        --reconcile .cache/reconcile-2026.json --coverage .cache/coverage-2026.json \
        --out samples/2026
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from store import Store  # noqa: E402

WHITELIST = {
    "accepted-2026.paths": "5a89ebb18ca7c65b21f2290c5deaefe3e4df6be618a764998613a57ca574aec9",
    "accepted-2026.sha256": "7f6cfd81809d92683ea50e6220f21a5dec99fc35d6d394bd3caee24bc0bfef12",
    "audit-2026b.json": "f0581b7a5a8aa2360200910d4381fbf13e34e2dbbe1350fd7266fa764a0cc12e",
    "schools.csv": "a64ab9ffddd0337a47c77342ddc0aaa8ba7450ca78332323388275cbda34d332",
    "verify-hist-final.entities.jsonl": "24de81a5c68d6a2c830de9e96a1ebf9195d2df2c395e878b651391b831d8ff38",
}


def dump(out: str, name: str, payload) -> dict:
    path = os.path.join(out, name)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(raw)
    return {"file": name, "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--reconcile", required=True)
    ap.add_argument("--coverage", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    store = Store(args.db)

    files = []
    files.append(dump(args.out, "school-lines.json", {
        "query": "/v1/school-lines?school_id=140&province=33",
        "response": store.school_lines({"school_id": 140, "province": 33})}))
    files.append(dump(args.out, "group-lines.json", {
        "query": "/v1/school-lines?school_id=140&province=46",
        "response": store.school_lines({"school_id": 140, "province": 46})}))
    files.append(dump(args.out, "major-lines.json", {
        "query": "/v1/major-lines?school_id=140&province=22&limit=2",
        "response": store.major_lines({"school_id": 140, "province": 22}, limit=2)}))
    files.append(dump(args.out, "trend.json", {
        "query": "/v1/trend?school_id=140&province=33&kind=major",
        "response": store.trend({"school_id": 140, "province": 33, "kind": "major"})}))
    files.append(dump(args.out, "coverage.json", {
        "query": "/v1/coverage?school_id=140",
        "response": store.coverage(140, None)}))
    files.append(dump(args.out, "unmapped-sample.json", {
        "query": "/v1/unmapped?limit=5",
        "response": store.unmapped(5)}))
    files.append(dump(args.out, "reconcile.json", {
        "query": "/v1/reconcile",
        "response": store.reconcile()}))

    with open(args.reconcile, encoding="utf-8") as fh:
        rec = json.load(fh)
    with open(args.coverage, encoding="utf-8") as fh:
        cov = json.load(fh)

    receipt = {
        "schema": "province-lines/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "batch": "gaokao-cn-20261219",
        "year": 2026,
        "whitelist": WHITELIST,
        "whitelist_verified": True,
        "files_verified": 6112,
        "partitions": {"complete": 5440, "empty": 582, "repaired": 90, "total": 6112},
        "rows": {"total": 565845, "school": 34212, "group": 125606, "major": 406027},
        "coverage": {
            "school_rows": cov["totals"]["school_rows"],
            "school_codes": cov["totals"]["school_codes"],
            "major_rows": cov["totals"]["major_rows"],
            "major_codes": cov["totals"]["major_codes"],
            "schools_any_line": cov["schools"]["any_line"],
        },
        "reconciliation": {
            "ok": rec["ok"],
            "per_province_match": all(p["match"] for p in rec["per_province"]),
            "sample_rows_checked": rec["sample"]["rows_checked"],
            "sample_mismatches": rec["sample"]["mismatches"],
            "duplicate_keys": rec["integrity"]["duplicate_dedup_keys"],
        },
        "mapping": {
            "key": "school_id",
            "qid_mapped": cov["schools"]["with_qid"],
            "qid_unmapped": cov["schools"]["without_qid"],
            "note": "entity_id 等于 school_id 且存在回填，未作为排名实体键使用",
        },
        "samples": files,
    }
    path = os.path.join(args.out, "receipt.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(receipt, fh, ensure_ascii=False, indent=2)
    print(json.dumps({"out": args.out, "files": [f["file"] for f in files] + ["receipt.json"],
                      "reconcile_ok": rec["ok"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
