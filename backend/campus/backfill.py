"""Deterministic backfill of the 30 already-published schools into campus DB.

This is a one-shot historical run (`backfill-static-20261219`, trigger=backfill):
every photo, source, selected candidate and the run itself are recorded in the DB.
No bytes are re-downloaded; existing WebP bytes under `public/media/.../campus/`
are re-verified (sha256, bytes, dimensions). Missing provenance fields are set
to NULL and recorded in evidence, never fabricated.

Idempotent: a second run reconciles associations without duplicating photos,
sources or candidates.
"""
from __future__ import annotations

import csv
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import re

from PIL import Image

from . import config, db

RUN_ID = "backfill-static-20261219"
ADMISSION_REASON = "owner-authorized static release manifest (release-manifest.json, 2026-12-19)"

_LICENSE_RE = re.compile(r"^(CC BY|CC BY-SA) ([1-4]\.0|2\.5)$")
_COMMONS_PAGE_RE = re.compile(r"^https://commons\.wikimedia\.org/wiki/File:[^\s]+$")


def _licensed(item: dict[str, Any]) -> bool:
    """Mirror `licensed()` in src/lib/campus.mjs: attribution-ready free record."""
    author = (item.get("author") or "").strip()
    match = _LICENSE_RE.match(item.get("license") or "")
    if match:
        branch = "by" if match.group(1) == "CC BY" else "by-sa"
        path = f"licenses/{branch}/{match.group(2)}"
    elif item.get("license") == "CC0":
        path = "publicdomain/zero/1.0"
    else:
        path = None
    return bool(
        author and path and _COMMONS_PAGE_RE.match(item.get("commonsPage") or "")
        and item.get("licenseUrl") in (
            f"https://creativecommons.org/{path}",
            f"https://creativecommons.org/{path}/",
            f"https://creativecommons.org/{path}/deed.en",
        )
    )


def _rights(item: dict[str, Any]) -> str:
    if item.get("rightsStatus"):
        return item["rightsStatus"]
    return "licensed" if _licensed(item) else "pending-rights"


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_admission() -> set[tuple[str, str]]:
    manifest = json.loads((config.ARCHIVE_RELEASE / "release-manifest.json").read_text(encoding="utf-8"))
    return {(item["qid"], item["sha256"]) for item in manifest["items"]}


def load_names() -> dict[str, dict[str, str]]:
    ranking = json.loads(
        (config.REPO_ROOT / "public" / "data" / config.RELEASE / "ranking.json").read_text(encoding="utf-8")
    )
    return {u["id"]: u.get("names", {}) for u in ranking["universities"]}


def load_cdn_map() -> dict[tuple[str, str], str]:
    mapping: dict[tuple[str, str], str] = {}
    csv_path = config.REPORTS / "campus-cdn-retained.csv"
    if not csv_path.exists():
        return mapping
    with csv_path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            mapping[(row["qid"], row["sha256"])] = row["cdn_url"]
    return mapping


def verify_webp(path: Path, expected_sha: str) -> dict[str, Any]:
    data = path.read_bytes()
    actual = _digest(data)
    if actual != expected_sha:
        raise ValueError(f"sha256 mismatch for {path.name}: {actual} != {expected_sha}")
    with Image.open(path) as img:
        width, height = img.size
        fmt = img.format
    if fmt != "WEBP":
        raise ValueError(f"not WebP: {path.name} format={fmt}")
    return {"bytes": len(data), "width": width, "height": height}


def backfill(dry_run: bool = False) -> dict[str, Any]:
    config.load_dotenv()
    admission = load_admission()
    names = load_names()
    cdn = load_cdn_map()

    albums: list[Path] = sorted(p for p in config.ARCHIVE_RELEASE.glob("Q*.json") if p.name != "release-manifest.json")
    stats = {"albums": 0, "photos": 0, "sources": 0, "candidates": 0,
             "missing_files": 0, "sha_mismatch": 0, "not_admitted": 0, "rights": {}}
    errors: list[dict[str, str]] = []
    album_rows: list[dict[str, Any]] = []

    for album_path in albums:
        album = json.loads(album_path.read_text(encoding="utf-8"))
        qid = album["qid"]
        photos: list[dict[str, Any]] = []
        for item in album.get("items", []):
            sha = item["sha256"]
            if (qid, sha) not in admission:
                stats["not_admitted"] += 1
                errors.append({"qid": qid, "sha": sha, "reason": "not in release-manifest admission"})
                continue
            webp = config.PUBLIC_MEDIA / qid / f"{sha}.webp"
            if not webp.exists():
                stats["missing_files"] += 1
                errors.append({"qid": qid, "sha": sha, "reason": "webp missing under public media"})
                continue
            try:
                size = verify_webp(webp, sha)
            except ValueError as exc:
                stats["sha_mismatch"] += 1
                errors.append({"qid": qid, "sha": sha, "reason": str(exc)})
                continue

            missing = [k for k in ("author", "license", "licenseUrl", "commonsPage") if not item.get(k)]
            source_fields = {
                "author": item.get("author"),
                "license": item.get("license"),
                "license_url": item.get("licenseUrl"),
                "commons_page": item.get("commonsPage"),
                "source_url": item.get("sourceUrl"),
                "upload_time": None,  # static backfill did not provide upload time
            }
            photos.append({
                "sha256": sha,
                "title": item.get("title"),
                "caption": item.get("locale") or {},
                "features": item.get("features") or [],
                "score": item.get("score"),
                "width": size["width"],
                "height": size["height"],
                "bytes": size["bytes"],
                "storage_backend": "git-static-export",
                "storage_key": f"{config.RELEASE}/campus/{qid}/{sha}.webp",
                "cdn_url": cdn.get((qid, sha)),
                "source_fields": source_fields,
                "rights_status": item.get("rightsStatus") or _rights(item),
                "evidence": {
                    "backfillSource": f"archives/campus-release/{qid}.json",
                    "staticManifest": f"public/media/{config.RELEASE}/campus/{qid}.json",
                    "bytesVerified": True,
                    "dimensionsVerified": True,
                    "missingFields": missing,
                    "note": "Historical static backfill; uploadTime and reviewer/reviewedAt not provided by static records.",
                },
                "item": item,
            })

        rights_values = [p["rights_status"] for p in photos]
        album_rights = "licensed" if rights_values and all(r == "licensed" for r in rights_values) else "pending-rights"
        stats["rights"][album_rights] = stats["rights"].get(album_rights, 0) + len(photos)
        album_rows.append({
            "qid": qid,
            "names": names.get(qid, {}),
            "school_name": album.get("schoolName"),
            "publish_status": "published" if photos else "empty",
            "rights_status": album_rights,
            "photos": photos,
        })
        stats["albums"] += 1
        stats["photos"] += len(photos)

    if dry_run:
        return {"run_id": RUN_ID, "dry_run": True, "stats": stats, "errors": errors, "albums": album_rows}

    started = time.time()
    with db.connect("rw") as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO campus.collection_runs
                   (run_id, trigger_kind, scope, qids, limit_count, max_concurrency, status,
                    stats, params, evidence, started_at)
                   VALUES (%s,'backfill','qids',%s,NULL,1,'succeeded',%s,%s,%s,now())
                   ON CONFLICT (run_id) DO UPDATE SET status='succeeded', stats=excluded.stats,
                     finished_at=now(), duration_ms=EXTRACT(EPOCH FROM (now()-excluded.started_at))*1000""",
                (RUN_ID, json.dumps([a["qid"] for a in album_rows]), json.dumps(stats),
                 json.dumps({"dry_run": False}), json.dumps({"source": "release-manifest + static media"})),
            )

            for album in album_rows:
                cur.execute(
                    """INSERT INTO campus.albums (qid, names, school_name, publish_status, rights_status,
                         latest_run_id, generated_at)
                       VALUES (%s,%s,%s,%s,%s,%s,now())
                       ON CONFLICT (qid) DO UPDATE SET names=excluded.names, school_name=excluded.school_name,
                         publish_status=excluded.publish_status, rights_status=excluded.rights_status,
                         latest_run_id=excluded.latest_run_id, generated_at=now()""",
                    (album["qid"], json.dumps(album["names"]), album["school_name"],
                     album["publish_status"], album["rights_status"], RUN_ID),
                )
                cur.execute("SELECT album_id FROM campus.albums WHERE qid=%s", (album["qid"],))
                album_id = cur.fetchone()[0]

                for photo in album["photos"]:
                    sf = photo["source_fields"]
                    cur.execute(
                        """INSERT INTO campus.photos
                           (album_id, qid, sha256, original_format, processed_format, width, height, bytes,
                            storage_backend, storage_key, cdn_url, caption, features, score,
                            rights_status, publish_status, title, commons_page, source_url, author,
                            license, license_url, run_id, evidence)
                           VALUES (%s,%s,%s,%s,'webp',%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'published',%s,%s,%s,%s,%s,%s,%s,%s)
                           ON CONFLICT (sha256) DO UPDATE SET album_id=excluded.album_id, qid=excluded.qid,
                             width=excluded.width, height=excluded.height, bytes=excluded.bytes,
                             storage_backend=excluded.storage_backend, storage_key=excluded.storage_key,
                             cdn_url=excluded.cdn_url, caption=excluded.caption, features=excluded.features,
                             score=excluded.score, rights_status=excluded.rights_status,
                             title=excluded.title, commons_page=excluded.commons_page,
                             source_url=excluded.source_url, author=excluded.author, license=excluded.license,
                             license_url=excluded.license_url, run_id=excluded.run_id, evidence=excluded.evidence""",
                        (album_id, album["qid"], photo["sha256"], photo["item"].get("originalHash"),
                         photo["width"], photo["height"], photo["bytes"], photo["storage_backend"],
                         photo["storage_key"], photo["cdn_url"], json.dumps(photo["caption"]),
                         json.dumps(photo["features"]), json.dumps(photo["score"]), photo["rights_status"],
                         photo["title"], sf["commons_page"], sf["source_url"], sf["author"], sf["license"],
                         sf["license_url"], RUN_ID, json.dumps(photo["evidence"])),
                    )
                    cur.execute("SELECT photo_id FROM campus.photos WHERE sha256=%s", (photo["sha256"],))
                    photo_id = cur.fetchone()[0]

                    cur.execute(
                        """SELECT 1 FROM campus.sources
                           WHERE photo_id=%s AND provider='commons-wikimedia' AND source_url=%s""",
                        (photo_id, sf["commons_page"]),
                    )
                    if not cur.fetchone():
                        cur.execute(
                            """INSERT INTO campus.sources
                               (photo_id, provider, source_url, commons_page, author, license, license_url,
                                upload_time, original_url, metadata, note)
                               VALUES (%s,'commons-wikimedia',%s,%s,%s,%s,%s,NULL,%s,%s,%s)""",
                            (photo_id, sf["commons_page"], sf["commons_page"], sf["author"], sf["license"],
                             sf["license_url"], sf["source_url"],
                             json.dumps({"originalHash": photo["item"].get("originalHash"),
                                         "inputHash": photo["item"].get("inputHash")}),
                             "Static backfill: uploadTime not provided by source record."),
                        )
                        stats["sources"] += 1

                    cur.execute(
                        """INSERT INTO campus.candidates
                           (run_id, qid, provider, source_url, title, metadata, decision, decision_reason,
                            sha256, selected_at)
                           VALUES (%s,%s,'commons-wikimedia',%s,%s,%s,'selected',%s,%s,now())
                           ON CONFLICT (run_id, qid, source_url) DO NOTHING""",
                        (RUN_ID, album["qid"], sf["commons_page"], photo["title"],
                         json.dumps({"caption": photo["caption"], "license": sf["license"]}),
                         ADMISSION_REASON, photo["sha256"]),
                    )
                    stats["candidates"] += 1

                cur.execute(
                    """SELECT 1 FROM campus.status_events
                       WHERE run_id=%s AND qid=%s AND entity_type='album' AND entity_id=%s""",
                    (RUN_ID, album["qid"], album["qid"]),
                )
                if not cur.fetchone():
                    cur.execute(
                        """INSERT INTO campus.status_events (run_id, qid, entity_type, entity_id, from_status,
                             to_status, message, evidence)
                           VALUES (%s,%s,'album',%s,NULL,'published',%s,%s)""",
                        (RUN_ID, album["qid"], album["qid"], f"Backfilled {len(album['photos'])} photo(s).",
                         json.dumps({"rights": album["rights_status"]})),
                    )

            cur.execute(
                """UPDATE campus.collection_runs SET finished_at=now(),
                     duration_ms=EXTRACT(EPOCH FROM (now()-started_at))*1000, stats=%s
                   WHERE run_id=%s""",
                (json.dumps(stats), RUN_ID),
            )

    return {"run_id": RUN_ID, "dry_run": False, "stats": stats, "errors": errors,
            "duration_ms": round((time.time() - started) * 1000, 1)}


def main(argv: list[str]) -> int:
    dry_run = "--dry-run" in argv
    result = backfill(dry_run=dry_run)
    out = Path(argv[argv.index("--report") + 1]) if "--report" in argv else None
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
