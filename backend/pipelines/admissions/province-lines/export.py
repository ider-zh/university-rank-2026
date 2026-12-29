"""Export per-province JSON snapshots plus a manifest for Jack to publish.

The snapshot rows use exactly the same shape as the HTTP API (`store._shape`),
so one schema serves both the live query and the static build.

    python backend/pipelines/admissions/province-lines/export.py --db .cache/province-lines.sqlite3 --out dist/province-lines
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from store import PROVINCES, ROW_COLUMNS, Store, _shape  # noqa: E402

SCHEMA_VERSION = "province-lines/1"


def write_json(path: str, payload) -> tuple[str, int]:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    with open(path, "wb") as fh:
        fh.write(raw)
    with gzip.open(path + ".gz", "wb", compresslevel=6) as fh:
        fh.write(raw)
    return hashlib.sha256(raw).hexdigest(), len(raw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    store = Store(args.db)
    os.makedirs(args.out, exist_ok=True)

    provinces = store.provinces()
    entries = []
    for p in provinces:
        pid = p["id"]
        rows = store.con.execute(
            f"SELECT {','.join(ROW_COLUMNS)} FROM line WHERE admission_province_id = ? "
            "ORDER BY school_id, kind, coalesce(special_group,''), coalesce(major_code,''), id",
            (pid,)).fetchall()
        payload = {
            "schema": SCHEMA_VERSION,
            "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "scope": {"admission_province_id": pid, "admission_province": PROVINCES.get(pid), "year": 2026},
            "totals": {"lines": len(rows), "school_rows": p["school"], "group_rows": p["grp"],
                       "major_rows": p["major"], "schools": p["schools"]},
            "notes": {
                "source": "gaokao.cn 第三方聚合录取线，非省级考试院投档线",
                "missing": "缺失值保持 null 并带 status，未补零",
                "kinds": "school=院校线（无专业组）、group=专业组线、major=专业线",
            },
            "rows": [_shape(r) for r in rows],
        }
        name = f"p{pid}.json"
        digest, size = write_json(os.path.join(args.out, name), payload)
        entries.append({"province_id": pid, "province": PROVINCES.get(pid), "file": name,
                        "sha256": digest, "bytes": size,
                        "lines": len(rows), "school_rows": p["school"],
                        "group_rows": p["grp"], "major_rows": p["major"]})
        print(f"  p{pid} {PROVINCES.get(pid)} {len(rows)} rows {size/1e6:.1f} MB")

    meta = store.meta()
    manifest = {
        "schema": SCHEMA_VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "batch": meta["batch"],
        "year": 2026,
        "totals": {
            "lines": sum(e["lines"] for e in entries),
            "school_rows": sum(e["school_rows"] for e in entries),
            "group_rows": sum(e["group_rows"] for e in entries),
            "major_rows": sum(e["major_rows"] for e in entries),
        },
        "provinces": entries,
    }
    with open(os.path.join(args.out, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, indent=2)
    print(json.dumps(manifest["totals"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
