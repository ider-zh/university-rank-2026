"""Independent validation for the Jack-converted `campus-album-v1` deliverable.

The formal converter (owned by Jack) produces this schema; this module only
runs extra local checks on top of Jack's own schema validation. A per-school
deliverable is `<QID>.json`::

    {
      "version": "campus-album-v1",
      "qid": "Q13371",
      "count": 1,
      "items": [
        {
          "qid": "Q13371",
          "sha256": "<full 64-char sha256>",
          "key": "Q13371/<sha256>.webp",
          "commonsPage": "https://commons.wikimedia.org/wiki/File:...",
          "license": "CC BY-SA 4.0",
          "licenseUrl": "https://creativecommons.org/licenses/by-sa/4.0",
          "author": "...",
          "title": "...",
          "reviewed": true,
          "status": "reviewed",
          "affiliationVerified": true,
          "storageVerified": true,
          "cdnVerified": true
        }
      ]
    }

Checks: filename stem and top-level/items qid agree; the QID carries a `Q`
prefix; the storage key is required and strictly matches `QID/<sha256>.webp`
with a real `.webp` suffix; Commons page, author and license URL agree;
duplicate `(qid, sha256)` pairs are rejected. Formal manifests additionally
require the verified flags and matching audit / intake / CDN success receipts.
A preview may stay pending review and carries no receipts.

The old top-level array converter is removed. A legacy array is only accepted
for the explicit `Q13371` entry, after every row's school has been checked for
a wrong-qid; conversion itself is the Jack converter's job.

This module reads only local JSON and receipts; it never touches network,
credentials, production monitoring or an external service.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

CAMPUS_DIR = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(CAMPUS_DIR))
import collector  # noqa: E402

SCHEMA_VERSION = 'campus-album-v1'
HEX64 = re.compile(r'^[a-f0-9]{64}$')
QID_RE = re.compile(r'^Q[1-9][0-9]*$')
FILENAME_RE = re.compile(r'^Q[1-9][0-9]*\.json$')
LEGACY_QID = 'Q13371'
RECEIPT_STATUSES = {'approved', 'success', 'ok', 'done', 'verified'}


def storage_key(qid: str, image_hash: str) -> str:
    return f'{qid}/{image_hash}.webp'


def load_receipt_set(path: Path) -> set[tuple[str, str]]:
    """Read a local JSONL receipt file; last record in file order wins.

    A later rejection/revocation overrides an earlier approval. Returns the
    set of keys whose final record is a success status.
    """
    if not path.exists():
        return set()
    final: dict[tuple[str, str], bool] = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        qid = record.get('qid')
        digest_value = record.get('sha256') or record.get('hash')
        if not qid or not digest_value:
            continue
        status = str(record.get('decision', record.get('status', ''))).lower()
        final[(qid, digest_value)] = status in RECEIPT_STATUSES
    return {key for key, ok in final.items() if ok}


def _license_consistent(item: dict) -> bool:
    """Check author, Commons page and license URL agreement against the v1 fields."""
    if not str(item.get('author', '')).strip():
        return False
    if not collector.SOURCE_RE.match(str(item.get('commonsPage', ''))):
        return False
    path = collector.license_path(item.get('license', ''))
    if path is None:
        return False
    license_url = collector.normalize_license_url(item.get('licenseUrl', ''))
    return license_url in (
        'https://creativecommons.org/' + path,
        'https://creativecommons.org/' + path + '/',
        'https://creativecommons.org/' + path + '/deed.en',
    )


def _check_item(item: dict, qid: str, index: int, receipts: dict[str, set],
                preview: bool, errors: list[str], seen: set[tuple[str, str]]) -> None:
    prefix = f'items[{index}]'
    if item.get('qid') != qid:
        errors.append(f'{prefix}: qid {item.get("qid")!r} does not match {qid}')
    image_hash = str(item.get('sha256', ''))
    if not HEX64.match(image_hash):
        errors.append(f'{prefix}: sha256 is not a 64-char sha256')
        return
    pair = (qid, image_hash)
    if pair in seen:
        errors.append(f'{prefix}: duplicate item for {qid} {image_hash}')
        return
    seen.add(pair)

    key = item.get('key')
    if not key:
        errors.append(f'{prefix}: missing storage key')
    elif not key.endswith('.webp'):
        errors.append(f'{prefix}: key suffix is not .webp: {key!r}')
    elif key != storage_key(qid, image_hash):
        errors.append(f'{prefix}: storage key {key!r} does not match '
                      f'{storage_key(qid, image_hash)}')

    if not str(item.get('title', '')).strip():
        errors.append(f'{prefix}: missing title')
    if not _license_consistent(item):
        errors.append(f'{prefix}: author, Commons page or license URL inconsistent')

    if preview:
        return
    if item.get('reviewed') is not True:
        errors.append(f'{prefix}: reviewed is not true')
    if item.get('status') != 'reviewed':
        errors.append(f'{prefix}: status is not "reviewed"')
    if item.get('affiliationVerified') is not True:
        errors.append(f'{prefix}: affiliationVerified is not true')
    if item.get('storageVerified') is not True:
        errors.append(f'{prefix}: storageVerified is not true')
    if item.get('cdnVerified') is not True:
        errors.append(f'{prefix}: cdnVerified is not true')
    for stage in ('audit', 'intake', 'cdn'):
        if pair not in receipts.get(stage, set()):
            errors.append(f'{prefix}: missing {stage} receipt')


def validate_school_manifest(path: Path, receipts: dict[str, set] | None = None,
                             preview: bool = False) -> dict:
    """Validate one `<QID>.json` deliverable. Returns a report dict."""
    path = Path(path)
    qid = path.stem
    errors: list[str] = []
    if not FILENAME_RE.match(path.name) or not QID_RE.match(qid):
        errors.append(f'filename {path.name!r} must match Q<digits>.json')
        return {'ok': False, 'qid': qid, 'items': 0, 'errors': errors}

    raw = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(raw, dict):
        errors.append('manifest must be an object')
        return {'ok': False, 'qid': qid, 'items': 0, 'errors': errors}
    if raw.get('version') != SCHEMA_VERSION:
        errors.append(f'version is not {SCHEMA_VERSION!r}')
    if raw.get('qid') != qid:
        errors.append(f'top-level qid {raw.get("qid")!r} does not match filename {qid}')

    items = raw.get('items')
    if not isinstance(items, list):
        errors.append('items must be an array')
        return {'ok': False, 'qid': qid, 'items': 0, 'errors': errors}
    if isinstance(raw.get('count'), int) and raw['count'] != len(items):
        errors.append(f'count {raw["count"]} does not match items length {len(items)}')

    receipts = receipts or {}
    seen: set[tuple[str, str]] = set()
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(f'items[{index}]: not an object')
            continue
        _check_item(item, qid, index, receipts, preview, errors, seen)

    return {'ok': not errors, 'qid': qid, 'items': len(items), 'errors': errors}


def legacy_array_eligible_q13371(rows: list[dict], target_qid: str) -> bool:
    """Only the explicit Q13371 legacy array may be accepted, school checked.

    Returns True when the target is Q13371 and every row carries the same qid
    (or no conflicting qid). A wrong-school row rejects the whole legacy array.
    The actual v1 wrapping is performed by the Jack converter, not here.
    """
    if target_qid != LEGACY_QID:
        return False
    if not isinstance(rows, list):
        return False
    for row in rows:
        row_qid = row.get('qid')
        if row_qid and row_qid != target_qid:
            return False
    return True
