"""One-off historical import of the 693 hero-reuse CSV into the campus schema.

Decision A path (per `main-divergence-hero-693.md`): the reuse CSV is treated as
a backfill/import run instead of a build-time bypass. Each row maps to an
album, photo, source, and candidate row in the `campus` schema.

Rules honored:
  - No bytes are downloaded; the record only stores provenance and paths.
  - No reviewer / reviewedAt / affiliation is fabricated. CSV license, author,
    and source URL are carried verbatim; absent uploadTime / originalURL stay
    NULL and are recorded in `evidence`.
  - Idempotent: re-running inserts missing rows and never duplicates.

BLOCKER (2026-12-20, held for owner decision): the init migration's
`photos.storage_backend` CHECK only allows `git-static-export`, `seaweed`,
`local-cache`, `unknown`. The requested provenance `hero-build-hardlink` is not
an allowed value, so `--apply` is intentionally not run this round. The dry-run
report marks every row blocked on this CHECK and lists the allowed alternative
(`git-static-export`, with hardlink provenance kept in evidence). Do not alter
the migration to force the value without owner sign-off.
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config, db

RUN_ID = "hero-reuse-import-20261220"
CSV_PATH = config.REPO_ROOT / "scripts" / "campus" / "reuse-693.csv"
ALLOWED_BACKENDS = {"git-static-export", "seaweed", "local-cache", "unknown"}
PROPOSED_BACKEND = "hero-build-hardlink"

_QID_RE = re.compile(r"^Q[1-9]\d*$")
_SHA_RE = re.compile(r"^[a-f0-9]{64}$")


def _licensed(author: str | None, license_name: str | None,
              source: str | None, license_url: str | None) -> bool:
    if not author or not author.strip() or not license_name or not source:
        return False
    if not source.startswith("https://commons.wikimedia.org/wiki/File:"):
        return False
    prefix = license_url or ""
    return (prefix.startswith("https://creativecommons.org/licenses/by/") or
            prefix.startswith("https://creativecommons.org/licenses/by-sa/") or
            prefix == "https://creativecommons.org/publicdomain/zero/1.0")


def parse_rows() -> list[dict[str, str]]:
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def classify(row: dict[str, str]) -> dict[str, Any]:
    """Validate one CSV row and return the mapped record plus any blocker."""
    reasons: list[str] = []
    qid = (row.get("qid") or "").strip()
    sha = (row.get("sha256") or "").strip()
    if not _QID_RE.match(qid):
        reasons.append("invalid qid")
    if not _SHA_RE.match(sha):
        reasons.append("invalid sha256")

    def _int(field: str) -> int | None:
        raw = (row.get(field) or "").strip()
        try:
            value = int(raw)
            return value if value > 0 else None
        except ValueError:
            return None

    width, height, bytes_ = _int("width"), _int("height"), _int("bytes")
    if width is None:
        reasons.append("invalid width")
    if height is None:
        reasons.append("invalid height")
    if bytes_ is None:
        reasons.append("invalid bytes")

    title = (row.get("title") or "").strip()
    name_zh = (row.get("name_zh") or "").strip()
    name_en = (row.get("name_en") or "").strip()
    commons_page = (row.get("commonsPage") or "").strip()
    author = (row.get("author") or "").strip()
    license_name = (row.get("license") or "").strip()
    license_url = (row.get("licenseUrl") or "").strip()

    if not (name_zh or name_en or title):
        reasons.append("caption triple empty")
    if not commons_page.startswith(("http://", "https://")):
        reasons.append("source URL not http(s)")
    if not author:
        reasons.append("author missing")

    # The requested provenance is rejected by the storage_backend CHECK.
    if PROPOSED_BACKEND not in ALLOWED_BACKENDS:
        reasons.append(f"storage_backend '{PROPOSED_BACKEND}' not in CHECK {sorted(ALLOWED_BACKENDS)}")

    rights = "licensed" if _licensed(author, license_name, commons_page, license_url) else "pending-rights"
    hero = (row.get("hero") or "").strip()
    campus_key = f"{config.RELEASE}/campus/{qid}/{sha}.webp"

    record = {
        "qid": qid,
        "sha256": sha,
        "album": {
            "names": {"zh": name_zh or None, "en": name_en or None, "ja": None},
            "school_name": name_en or None,
            "publish_status": "published",
            "rights_status": rights,
        },
        "photo": {
            "sha256": sha,
            "width": width,
            "height": height,
            "bytes": bytes_,
            "storage_backend": PROPOSED_BACKEND,
            "storage_key": {"hero": hero, "campus": campus_key},
            "caption": {"zh": name_zh or None, "en": title or None, "ja": None},
            "features": [],
            "rights_status": rights,
            "publish_status": "published",
            "title": title,
            "commons_page": commons_page,
            "source_url": commons_page,
            "author": author,
            "license": license_name,
            "license_url": license_url,
            "evidence": {
                "source": "reuse-693.csv",
                "hero": hero,
                "identityEvidencePresent": row.get("identityEvidencePresent"),
                "titlePageMatch": row.get("titlePageMatch"),
                "uploadTime": None,
                "originalURL": None,
                "note": "hero-build hardlink provenance; bytes not downloaded by this import",
            },
        },
        "source": {
            "provider": "commons-reuse-csv",
            "source_url": commons_page,
            "commons_page": commons_page,
            "author": author,
            "license": license_name,
            "license_url": license_url,
            "upload_time": None,
            "original_url": None,
            "metadata": {"sha256": sha, "hero": hero},
            "note": "imported from reuse-693.csv hero-reuse run",
        },
        "candidate": {
            "provider": "commons-reuse-csv",
            "source_url": commons_page,
            "title": title,
            "metadata": {"sha256": sha, "hero": hero, "from": "reuse-693.csv"},
            "decision": "selected",
            "decision_reason": "hero reuse historical import",
            "sha256": sha,
        },
    }
    return {"record": record, "blocked": reasons, "ok": not reasons}


def plan(rows: list[dict[str, str]]) -> dict[str, Any]:
    planned: list[dict[str, Any]] = []
    reason_counts: dict[str, int] = {}
    would_insert = skipped = blocked = 0
    for row in rows:
        result = classify(row)
        planned.append(result)
        for reason in result["blocked"]:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        if result["ok"]:
            would_insert += 1
        else:
            blocked += 1
            if any("missing" in r or "invalid" in r or "empty" in r or "http" in r for r in result["blocked"]):
                skipped += 1
    overlap = [r["record"]["qid"] for r in planned
               if r["record"]["qid"] in {"Q49088"}]
    sample = [{"qid": r["record"]["qid"], "sha256": r["record"]["sha256"],
               "ok": r["ok"], "blocked": r["blocked"]} for r in planned[:5]]
    return {
        "run_id": RUN_ID,
        "trigger_kind": "backfill",
        "total": len(rows),
        "would_insert": would_insert,
        "blocked": blocked,
        "skipped": skipped,
        "reason_counts": reason_counts,
        "blocked_backend": PROPOSED_BACKEND,
        "allowed_backends": sorted(ALLOWED_BACKENDS),
        "overlap_with_discovery_albums": overlap,
        "sample": sample,
    }


def apply(rows: list[dict[str, str]]) -> dict[str, Any]:  # pragma: no cover - held for decision
    """Insert mapped rows idempotently. Not invoked this round."""
    raise NotImplementedError(
        "apply held for owner decision: storage_backend CHECK conflicts with "
        "hero-build-hardlink; do not run until the migration and provenance are agreed."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import 693 hero-reuse CSV into campus DB")
    parser.add_argument("--dry-run", action="store_true", help="Plan only; do not write")
    parser.add_argument("--apply", action="store_true", help="Write mapped rows (held)")
    parser.add_argument("--report", default=None, help="Write JSON report to this path")
    args = parser.parse_args(argv)

    config.load_dotenv()
    rows = parse_rows()
    if args.apply and not args.dry_run:
        report = apply(rows)
    else:
        report = plan(rows)

    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
