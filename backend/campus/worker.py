"""Unified campus discovery worker.

Every school goes through a collection_run -> run_item -> candidate decision ->
download/process -> source/photo record flow. The worker never writes a final
manifest directly: manifests are exported from the DB (see export_manifest.py).

CLI:
    python -m backend.campus.worker --qids Q49088 --limit 6 --max-concurrency 1
    python -m backend.campus.worker --scope core --dry-run
    python -m backend.campus.worker --run-id discovery-20261219-Q49088 --resume

Scope:
    core     - the 30 backfilled schools (DB albums)
    catalog  - eligible schools in the site ranking snapshot (bounded by --limit)
    all      - same snapshot in this MVP; the 24k external dataset is not scanned
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any

import requests
from PIL import Image, ImageOps

from . import config, db, discover

WEBP_MAX = (1440, 960)
WEBP_QUALITY = 78


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_ranking() -> list[dict[str, Any]]:
    ranking = json.loads(
        (config.REPO_ROOT / "public" / "data" / config.RELEASE / "ranking.json").read_text(encoding="utf-8")
    )
    return ranking["universities"]


def resolve_qids(scope: str, explicit: list[str]) -> list[str]:
    if explicit:
        return explicit
    if scope == "core":
        with db.connect("ro") as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT qid FROM campus.albums ORDER BY qid")
                return [row[0] for row in cur.fetchall()]
    universities = load_ranking()
    return [u["id"] for u in universities if u.get("eligibility", {}).get("status") == "eligible"]


def process_image(raw: bytes) -> dict[str, Any]:
    """Decode, normalize orientation, downscale inside bounds, encode WebP."""
    original_hash = _digest(raw)
    with Image.open(BytesIO(raw)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    image.thumbnail(WEBP_MAX, Image.Resampling.LANCZOS)
    buffer = BytesIO()
    image.save(buffer, format="WEBP", quality=WEBP_QUALITY)
    webp = buffer.getvalue()
    return {
        "webp": webp,
        "sha256": _digest(webp),
        "original_hash": original_hash,
        "width": image.width,
        "height": image.height,
        "bytes": len(webp),
    }


def _licensed_predicate(author: str | None, license_name: str | None,
                        source: str | None, license_url: str | None) -> bool:
    if not author or not source or not license_name:
        return False
    if not source.startswith("https://commons.wikimedia.org/wiki/File:"):
        return False
    prefix = license_url or ""
    accepted = (
        prefix.startswith("https://creativecommons.org/licenses/by/")
        or prefix.startswith("https://creativecommons.org/licenses/by-sa/")
        or prefix == "https://creativecommons.org/publicdomain/zero/1.0"
    )
    return accepted


def _upsert_album(conn, qid: str, names: dict[str, str], school_name: str) -> int:
    with conn.cursor() as cur:
        cur.execute(
            """INSERT INTO campus.albums (qid, names, school_name, publish_status, rights_status, latest_run_id)
               VALUES (%s,%s,%s,'draft','unknown',%s)
               ON CONFLICT (qid) DO UPDATE SET names=excluded.names, school_name=excluded.school_name""",
            (qid, json.dumps(names), school_name, None),
        )
        cur.execute("SELECT album_id FROM campus.albums WHERE qid=%s", (qid,))
        return cur.fetchone()[0]


def process_qid(qid: str, names: dict[str, str], school_name: str,
                per_qid_limit: int, session: requests.Session, dry_run: bool,
                run_id: str) -> dict[str, Any]:
    detail: dict[str, Any] = {"candidates": 0, "selected": 0, "rejected": 0, "duplicate": 0,
                              "failed": 0, "photos": [], "rejections": []}
    discovery_errors: list[str] = []
    try:
        candidates = discover.discover_candidates(qid, school_name, limit=20, session=session,
                                                  errors=discovery_errors)
    except requests.RequestException as exc:
        detail["error"] = f"discovery request failed: {exc}"
        return {"qid": qid, "status": "failed", "detail": detail}
    if discovery_errors:
        detail["discovery_errors"] = discovery_errors

    selected: list[discover.Candidate] = []
    with db.connect("rw") as conn:
        album_id = _upsert_album(conn, qid, names, school_name)
        existing = set()
        with conn.cursor() as cur:
            cur.execute("SELECT sha256 FROM campus.photos WHERE qid=%s", (qid,))
            existing = {row[0] for row in cur.fetchall()}

        for candidate in candidates:
            decision, reason = discover.decide(candidate)
            detail["candidates"] += 1
            with conn.cursor() as cur:
                cur.execute(
                    """INSERT INTO campus.candidates
                       (run_id, qid, provider, source_url, title, metadata, decision, decision_reason,
                        sha256, http_status, error, selected_at)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,NULL,NULL,NULL,
                         CASE WHEN %s='selected' THEN now() ELSE NULL END)
                       ON CONFLICT (run_id, qid, source_url) DO UPDATE SET
                         decision=excluded.decision, decision_reason=excluded.decision_reason,
                         sha256=excluded.sha256, http_status=excluded.http_status, error=excluded.error""",
                    (run_id, qid, candidate.provider, candidate.source_url, candidate.title,
                     json.dumps(candidate.metadata), decision, reason, decision),
                )
            if decision == "rejected":
                detail["rejected"] += 1
                detail["rejections"].append({"source": candidate.source_url, "reason": reason})
                continue
            selected.append(candidate)
            if len(selected) >= per_qid_limit:
                break

        for candidate in selected:
            if dry_run:
                detail["selected"] += 1
                continue
            try:
                resp = session.get(candidate.url, timeout=config.HTTP_TIMEOUT, stream=True)
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP {resp.status_code}")
                raw = bytearray()
                for chunk in resp.iter_content(65536):
                    raw.extend(chunk)
                    if len(raw) > config.HTTP_MAX_BYTES:
                        raise ValueError("download safety limit exceeded")
                processed = process_image(bytes(raw))
                if processed["sha256"] in existing:
                    detail["duplicate"] += 1
                    continue
                rights = "licensed" if _licensed_predicate(
                    candidate.author, candidate.license, candidate.source_url, candidate.license_url
                ) else "pending-rights"
                publish_status = "publishable" if rights == "licensed" else "rights_pending"

                cache_dir = config.REPO_ROOT / "archives" / "campus" / qid
                cache_dir.mkdir(parents=True, exist_ok=True)
                (cache_dir / f"{processed['sha256']}.webp").write_bytes(processed["webp"])

                clean_title = re.sub(r"^File:\s*", "", candidate.title or "").replace("_", " ").strip()
                caption = {"zh": names.get("zh") or school_name, "en": clean_title, "ja": None}
                with conn.cursor() as cur:
                    cur.execute(
                        """INSERT INTO campus.photos
                           (album_id, qid, sha256, original_format, processed_format, width, height, bytes,
                            storage_backend, storage_key, cdn_url, caption, features, score,
                            rights_status, publish_status, title, commons_page, source_url, author,
                            license, license_url, run_id, evidence)
                           VALUES (%s,%s,%s,%s,'webp',%s,%s,%s,'local-cache',%s,NULL,%s,%s,NULL,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                           ON CONFLICT (sha256) DO UPDATE SET album_id=excluded.album_id,
                             width=excluded.width, height=excluded.height, bytes=excluded.bytes,
                             rights_status=excluded.rights_status, publish_status=excluded.publish_status,
                             evidence=excluded.evidence""",
                        (album_id, qid, processed["sha256"], "jpeg", processed["width"], processed["height"],
                         processed["bytes"], f"{config.RELEASE}/campus/{qid}/{processed['sha256']}.webp",
                         json.dumps(caption), json.dumps([]), rights, publish_status, candidate.title,
                         candidate.source_url, candidate.url, candidate.author, candidate.license,
                         candidate.license_url, run_id,
                         json.dumps({"originalHash": processed["original_hash"],
                                     "uploadTime": candidate.upload_time,
                                     "source": "commons discovery run"})),
                    )
                    cur.execute("SELECT photo_id FROM campus.photos WHERE sha256=%s",
                                (processed["sha256"],))
                    photo_id = cur.fetchone()[0]
                    cur.execute(
                        """SELECT 1 FROM campus.sources WHERE photo_id=%s AND source_url=%s""",
                        (photo_id, candidate.source_url),
                    )
                    if not cur.fetchone():
                        cur.execute(
                            """INSERT INTO campus.sources
                               (photo_id, provider, source_url, commons_page, author, license, license_url,
                                upload_time, original_url, metadata, note)
                               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                            (photo_id, candidate.provider, candidate.source_url, candidate.source_url,
                             candidate.author, candidate.license, candidate.license_url,
                             candidate.upload_time, candidate.url,
                             json.dumps({"originalHash": processed["original_hash"]}), None),
                        )
                existing.add(processed["sha256"])
                detail["selected"] += 1
                detail["photos"].append({"sha256": processed["sha256"], "width": processed["width"],
                                         "height": processed["height"], "bytes": processed["bytes"],
                                         "title": candidate.title})
            except Exception as exc:  # per-photo failure recorded, run continues
                detail["failed"] += 1
                detail["rejections"].append({"source": candidate.source_url, "reason": f"processing failed: {exc}"})
                with conn.cursor() as cur:
                    cur.execute(
                        """UPDATE campus.candidates SET decision='failed', decision_reason=%s, error=%s
                           WHERE run_id=%s AND qid=%s AND source_url=%s""",
                        (f"processing failed: {exc}", str(exc), run_id, qid, candidate.source_url),
                    )

    # The RW connection from the processing block above is closed by its
    # context manager; open a fresh one for the final album status update.
    with db.connect("rw") as status_conn:
        with status_conn.cursor() as cur:
            cur.execute(
                """UPDATE campus.albums SET latest_run_id=%s,
                     publish_status = CASE WHEN EXISTS (SELECT 1 FROM campus.photos WHERE album_id=%s)
                                           THEN 'published' ELSE publish_status END,
                     rights_status = CASE
                         WHEN EXISTS (SELECT 1 FROM campus.photos WHERE album_id=%s AND rights_status='pending-rights')
                             THEN 'pending-rights'
                         WHEN EXISTS (SELECT 1 FROM campus.photos WHERE album_id=%s) THEN 'licensed'
                         ELSE rights_status END
                   WHERE album_id=%s""",
                (run_id, album_id, album_id, album_id, album_id))

    if detail["selected"] == 0 and detail["duplicate"] == 0:
        status = "no_candidate" if detail["rejected"] > 0 else "failed"
    elif detail["failed"] > 0:
        status = "succeeded"
    else:
        status = "succeeded"
    return {"qid": qid, "status": status, "detail": detail}


def run(args: argparse.Namespace) -> dict[str, Any]:
    config.load_dotenv()
    qids = resolve_qids(args.scope, args.qids)
    if args.limit:
        qids = qids[:args.limit]
    run_id = args.run_id or f"discovery-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
    started = time.time()

    with db.connect("rw") as conn:
        with conn.cursor() as cur:
            cur.execute(
                """INSERT INTO campus.collection_runs
                   (run_id, trigger_kind, scope, qids, limit_count, max_concurrency, status, stats,
                    params, evidence, started_at)
                   VALUES (%s,%s,%s,%s,%s,%s,'running',%s,%s,%s,now())
                   ON CONFLICT (run_id) DO UPDATE SET status='running', params=excluded.params,
                     evidence=excluded.evidence""",
                (run_id, args.trigger, args.scope, json.dumps(qids), args.per_qid_limit,
                 args.max_concurrency, json.dumps({"candidates": 0, "selected": 0}),
                 json.dumps({"dry_run": args.dry_run}),
                 json.dumps({"cli": "backend.campus.worker"})),
            )
            for qid in qids:
                cur.execute(
                    """INSERT INTO campus.run_items (run_id, qid, status, attempts, detail)
                       VALUES (%s,%s,'pending',0,%s)
                       ON CONFLICT (run_id, qid) DO UPDATE SET status=
                         CASE WHEN campus.run_items.status IN ('succeeded','no_candidate')
                              THEN campus.run_items.status ELSE 'pending' END""",
                    (run_id, qid, json.dumps({})),
                )

    session = requests.Session()
    session.headers.update({"User-Agent": config.HTTP_UA})
    results: list[dict[str, Any]] = []

    def work(qid: str) -> dict[str, Any]:
        names = next((u.get("names", {}) for u in load_ranking() if u["id"] == qid), {})
        school_name = names.get("en") or qid
        result = process_qid(qid, names, school_name, args.per_qid_limit, session, args.dry_run, run_id)
        with db.connect("rw") as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """UPDATE campus.run_items SET status=%s, attempts=attempts+1, detail=%s,
                         finished_at=now() WHERE run_id=%s AND qid=%s""",
                    (result["status"], json.dumps(result["detail"]), run_id, qid),
                )
        return result

    with ThreadPoolExecutor(max_workers=args.max_concurrency) as pool:
        futures = {pool.submit(work, qid): qid for qid in qids}
        for future in as_completed(futures):
            results.append(future.result())

    succeeded = sum(r["status"] == "succeeded" for r in results)
    no_candidate = sum(r["status"] == "no_candidate" for r in results)
    failed = sum(r["status"] == "failed" for r in results)
    if failed == len(results):
        run_status = "failed"
    elif succeeded == len(results):
        run_status = "succeeded"
    else:
        run_status = "partial"

    totals = {"candidates": sum(r["detail"]["candidates"] for r in results),
              "selected": sum(r["detail"]["selected"] for r in results),
              "rejected": sum(r["detail"]["rejected"] for r in results),
              "duplicate": sum(r["detail"]["duplicate"] for r in results),
              "failed": sum(r["detail"]["failed"] for r in results)}

    with db.connect("rw") as conn:
        with conn.cursor() as cur:
            cur.execute(
                """UPDATE campus.collection_runs SET status=%s, stats=%s, finished_at=now(),
                     duration_ms=EXTRACT(EPOCH FROM (now()-started_at))*1000 WHERE run_id=%s""",
                (run_status, json.dumps({**totals, "items": len(results), "no_candidate": no_candidate}),
                 run_id),
            )

    return {"run_id": run_id, "status": run_status, "totals": totals, "results": results,
            "duration_ms": round((time.time() - started) * 1000, 1)}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Unified campus discovery worker")
    parser.add_argument("--qids", default="", help="Comma-separated QIDs; overrides --scope")
    parser.add_argument("--scope", choices=["core", "catalog", "all"], default="core")
    parser.add_argument("--limit", type=int, default=0, help="Cap number of QIDs processed")
    parser.add_argument("--per-qid-limit", type=int, default=6, help="Max selected photos per school")
    parser.add_argument("--max-concurrency", type=int, default=1)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--run-id", default=None, help="Reuse/resume an existing run id")
    parser.add_argument("--trigger", choices=["manual", "timer", "retry"], default="manual")
    parser.add_argument("--report", default=None, help="Write JSON report to this path")
    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv)
    args.qids = [q.strip() for q in args.qids.split(",") if q.strip()]
    result = run(args)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
