"""DB-driven manifest export.

Reads campus DB rows and produces manifests that match the frontend contract
(`schemaVersion/release/id/photos[]`). A school with a finished run but no
publishable photo gets an explicit terminal empty manifest; a school that has
never been discovered has no album row and therefore no manifest at all.

Exported WebP bytes are copied from the local discovery cache
(`archives/campus/<qid>/<sha>.webp`, Harvard cache for Q13371) into the public
media directory. No bytes are fabricated; a missing cache file is reported.
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, db

# A rights_pending record is still exported as a pending-rights entry; the
# 2026-12-19 decision does not block publication on license clearance.
PUBLISHABLE = ("processed", "publishable", "published", "rights_pending")
EMPTY_REASONS = {"no_candidate", "all_failed", "rights_blocked_internal"}


def _caption(row: dict[str, Any]) -> list[str | None]:
    caption = row.get("caption") or {}
    return [caption.get("zh"), caption.get("en"), caption.get("ja")]


def _credits(row: dict[str, Any]) -> list[dict[str, Any]]:
    credit = {
        "title": row.get("title") or "",
        "source": row.get("commons_page") or row.get("source_url") or "",
        "author": row.get("author"),
        "license": row.get("license"),
        "licenseUrl": row.get("license_url"),
        "rightsStatus": row.get("rights_status"),
    }
    return [credit]


def _small(row: dict[str, Any]) -> bool:
    w, h = row.get("width") or 0, row.get("height") or 0
    return min(w, h) < 480 or max(w, h) < 1024


def build_manifest(qid: str) -> dict[str, Any] | None:
    """Return the frontend manifest for a qid, or None when never discovered."""
    with db.connect("ro") as conn:
        with conn.cursor(row_factory=db.psycopg.rows.dict_row) as cur:
            cur.execute("SELECT * FROM campus.albums WHERE qid=%s", (qid,))
            album = cur.fetchone()
            if album is None:
                return None

            cur.execute(
                """SELECT * FROM campus.photos
                   WHERE qid=%s AND publish_status = ANY(%s)
                   ORDER BY photo_id""",
                (qid, list(PUBLISHABLE)),
            )
            photos = cur.fetchall()

            cur.execute(
                """SELECT status, detail FROM campus.run_items
                   WHERE run_id=%s AND qid=%s ORDER BY finished_at DESC NULLS LAST""",
                (album["latest_run_id"], qid),
            )
            last_item = cur.fetchone()

    records = []
    if any((row.get("run_id") or "").startswith("stream-") for row in photos):
        from .visibility import STREAM, export_author, load_exclusions
        excluded = load_exclusions()
    for row in photos:
        if (row.get("run_id") or "").startswith("stream-"):
            if (qid, row["sha256"]) in excluded:
                continue
            display = export_author(STREAM, qid, row, config.RELEASE, with_caption=True)
            if not display:
                continue
            row = dict(row, **display)
        records.append({
            "hash": row["sha256"],
            "width": row["width"],
            "height": row["height"],
            "caption": _caption(row),
            "parts": None,
            "total": None,
            "low": False,
            "small": _small(row),
            "credits": _credits(row),
            "rightsStatus": row["rights_status"],
            "url": f"/media/{config.RELEASE}/campus/{qid}/{row['sha256']}.webp",
        })

    if records:
        return {
            "schemaVersion": 1,
            "release": config.RELEASE,
            "id": qid,
            "galleryStatus": "ready",
            "runId": album["latest_run_id"],
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "photos": records,
        }

    # Terminal empty state only: a finished run with no publishable photo.
    reason = "no_candidate"
    if last_item and last_item["status"] == "failed":
        reason = "all_failed"
    elif album["rights_status"] == "pending-rights":
        reason = "rights_blocked_internal"
    return {
        "schemaVersion": 1,
        "release": config.RELEASE,
        "id": qid,
        "galleryStatus": "empty",
        "emptyReason": reason,
        "runId": album["latest_run_id"],
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "photos": [],
    }


def _cache_paths(qid: str, sha: str) -> list[Path]:
    roots = [config.DATA_ROOT / "archives" / "campus" / qid]
    if qid == "Q13371":
        roots.append(config.DATA_ROOT / "archives" / "harvard")
    return [root / f"{sha}.webp" for root in roots]


def export_static(limit_qids: list[str] | None = None) -> dict[str, Any]:
    """Write DB-derived manifests and WebP bytes into the public media dir."""
    config.PUBLIC_MEDIA.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {"schools": [], "missing_bytes": []}

    with db.connect("ro") as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT qid FROM campus.albums ORDER BY qid")
            qids = [row[0] for row in cur.fetchall()]
    if limit_qids:
        qids = [q for q in qids if q in limit_qids]

    index: dict[str, dict[str, Any]] = {}
    for qid in qids:
        manifest = build_manifest(qid)
        if manifest is None:
            continue
        out_dir = config.PUBLIC_MEDIA / qid
        out_dir.mkdir(parents=True, exist_ok=True)
        (config.PUBLIC_MEDIA / f"{qid}.json").write_text(
            json.dumps(manifest, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
        )
        hashes: list[str] = []
        for photo in manifest["photos"]:
            sha = photo["hash"]
            hashes.append(sha)
            candidates = [p for p in _cache_paths(qid, sha) if p.exists()]
            if not candidates:
                summary["missing_bytes"].append({"qid": qid, "sha256": sha})
                continue
            target = out_dir / f"{sha}.webp"
            if not target.exists() or target.read_bytes() != candidates[0].read_bytes():
                shutil.copyfile(candidates[0], target)
        index[qid] = {"hashes": hashes, "galleryStatus": manifest["galleryStatus"],
                      "emptyReason": manifest.get("emptyReason")}
        summary["schools"].append({"qid": qid, "photos": len(manifest["photos"]),
                                   "galleryStatus": manifest["galleryStatus"],
                                   "emptyReason": manifest.get("emptyReason")})
    # Sidecar index so the site export's quarantine knows which DB-derived
    # files are expected; nothing here is hand-staged into the public tree.
    (config.PUBLIC_MEDIA / ".db-export.json").write_text(
        json.dumps({"release": config.RELEASE, "albums": index}, ensure_ascii=False,
                   separators=(",", ":")), encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Export DB-derived campus manifests and bytes")
    parser.add_argument("--qids", default="", help="Comma-separated QIDs; defaults to all DB albums")
    args = parser.parse_args(argv)
    config.load_dotenv()
    qids = [q.strip() for q in args.qids.split(",") if q.strip()] or None
    summary = export_static(qids)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
