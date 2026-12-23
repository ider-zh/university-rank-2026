"""Package DB-derived campus albums into the versioned release source.

The Cloudflare Pages build cannot reach the intranet PostgreSQL, so every
album that ships must also be materialized as tracked release artifacts under
`archives/campus-release/`:

  - `archives/campus-release/<QID>.json`  — DB-derived frontend manifest
  - `archives/campus-release/<QID>/<sha256>.webp` — verified bytes copied
    from the discovery cache; no bytes are fabricated here
  - `archives/campus-release/release-manifest.json` — explicit {qid, sha256}
    admission list, merged idempotently.

This module never invents a reviewer, reviewedAt, cleared license, or
affiliation record; those come straight from the DB rows. A `--dry-run` lists
what would be added or skipped without touching the tree.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

from . import config, db
from .export_manifest import build_manifest, _cache_paths

RELEASE_MANIFEST = config.ARCHIVE_RELEASE / "release-manifest.json"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _db_photo_rows(qid: str) -> list[dict[str, Any]]:
    with db.connect("ro") as conn:
        with conn.cursor(row_factory=db.psycopg.rows.dict_row) as cur:
            cur.execute(
                """SELECT sha256, width, height, bytes, rights_status, publish_status
                   FROM campus.photos WHERE qid=%s ORDER BY photo_id""",
                (qid,),
            )
            return cur.fetchall()


def pack_qid(qid: str, dry_run: bool) -> dict[str, Any]:
    manifest = build_manifest(qid)
    if manifest is None:
        return {"qid": qid, "status": "skipped", "reason": "no DB album"}

    rows = {row["sha256"]: row for row in _db_photo_rows(qid)}
    out_dir = config.ARCHIVE_RELEASE / qid
    added: list[str] = []
    missing_bytes: list[dict[str, str]] = []

    for photo in manifest["photos"]:
        sha = photo["hash"]
        row = rows.get(sha)
        if row is None:
            missing_bytes.append({"qid": qid, "sha256": sha, "reason": "absent from DB"})
            continue
        candidates = [p for p in _cache_paths(qid, sha) if p.exists()]
        if not candidates:
            missing_bytes.append({"qid": qid, "sha256": sha, "reason": "cache file missing"})
            continue
        data = candidates[0].read_bytes()
        if _sha256(data) != sha:
            missing_bytes.append({"qid": qid, "sha256": sha, "reason": "cache hash mismatch"})
            continue
        if row["bytes"] != len(data):
            missing_bytes.append({"qid": qid, "sha256": sha,
                                  "reason": f"bytes DB={row['bytes']} file={len(data)}"})
            continue
        if not dry_run:
            out_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(candidates[0], out_dir / f"{sha}.webp")
        added.append(sha)

    if not dry_run:
        (config.ARCHIVE_RELEASE / f"{qid}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    return {
        "qid": qid,
        "status": "packed" if added and not missing_bytes else "partial",
        "photos": len(manifest["photos"]),
        "added": added,
        "missing_bytes": missing_bytes,
        "galleryStatus": manifest["galleryStatus"],
        "runId": manifest["runId"],
    }


def merge_release_manifest(entries: list[dict[str, str]], dry_run: bool) -> dict[str, Any]:
    if not RELEASE_MANIFEST.exists():
        raise FileNotFoundError(f"release manifest absent: {RELEASE_MANIFEST}")
    manifest = json.loads(RELEASE_MANIFEST.read_text(encoding="utf-8"))
    items = manifest.setdefault("items", [])
    existing = {(item["qid"], item["sha256"]) for item in items}
    added: list[dict[str, str]] = []
    for entry in entries:
        key = (entry["qid"], entry["sha256"])
        if key in existing:
            continue
        if not (isinstance(entry["qid"], str) and entry["qid"].startswith("Q") and
                isinstance(entry["sha256"], str) and len(entry["sha256"]) == 64):
            raise ValueError(f"invalid release pair: {entry}")
        items.append({"qid": entry["qid"], "sha256": entry["sha256"]})
        existing.add(key)
        added.append(entry)

    if not dry_run and added:
        RELEASE_MANIFEST.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return {"existing": len(items) - len(added), "added": added}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Package DB albums into archives/campus-release")
    parser.add_argument("--qids", default="", help="Comma-separated QIDs; defaults to all DB albums")
    parser.add_argument("--dry-run", action="store_true", help="Report actions without writing")
    parser.add_argument("--report", default=None, help="Write JSON report to this path")
    args = parser.parse_args(argv)

    config.load_dotenv()
    if args.qids:
        qids = [q.strip() for q in args.qids.split(",") if q.strip()]
    else:
        with db.connect("ro") as conn:
            qids = [row[0] for row in conn.execute("SELECT qid FROM campus.albums ORDER BY qid")]

    packed = [pack_qid(qid, args.dry_run) for qid in qids]
    entries = [{"qid": p["qid"], "sha256": sha} for p in packed for sha in p["added"]]
    merge_report = merge_release_manifest(entries, args.dry_run)

    report = {"dry_run": args.dry_run, "albums": packed, "release_manifest": merge_report}
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
