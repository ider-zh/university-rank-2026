"""Formal read-only reconciliation for the campus-album-v1 deliverable.

This entry reconciles a Jack-converted, schema-validated `<QID>.json` manifest
against read-only receipts under `<receipts>/<QID>/`:

  - `intake.jsonl` : storage receipts (action `created` / `reused`)
  - `cdn.jsonl`    : edge delivery receipts
  - `reuse.jsonl`  : subset of the intake `reused` actions (`stage=reuse`)

Every receipt line carries: `stage`, `qid`, `sha256`, `hash`, `key`, `runId`,
`status`, `bytes`, `action`. The reconciliation fails closed on any missing,
mixed-batch, partial, contradictory or wrong-school record. Across the whole
intake + CDN + reuse batch the global runId set must contain exactly one value.
Duplicate identical rows are counted once.

This module only reads local JSON/JSONL. It never writes a publish manifest,
fills an audit flag, writes receipts or reaches the network. It is kept
separate from the queue's internal independent audit statistics; runId-bearing
formal receipts are not mixed into those batch counters.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

CAMPUS_DIR = Path(__file__).resolve().parent
import sys
sys.path.insert(0, str(CAMPUS_DIR))

QID_RE = re.compile(r'^Q[1-9][0-9]*$')
FILENAME_RE = re.compile(r'^Q[1-9][0-9]*\.json$')
HEX64 = re.compile(r'^[a-f0-9]{64}$')
REQUIRED_FIELDS = ('stage', 'qid', 'sha256', 'hash', 'key', 'runId', 'status', 'bytes', 'action')
INTAKE_ACTIONS = {'created', 'reused'}
STAGE_FILES = {'intake': 'intake.jsonl', 'cdn': 'cdn.jsonl'}


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    records: list[dict] = []
    for line in path.read_text(encoding='utf-8').splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records


def _positive_int(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _validate_record(record: dict, stage: str, qid: str,
                     items: dict[str, dict], errors: list[str],
                     action: str | None = None) -> dict | None:
    """Validate one receipt record; return a normalized match or None."""
    for field in REQUIRED_FIELDS:
        if field not in record:
            errors.append(f'{stage}: missing field {field}')
            return None

    if record['stage'] != stage:
        errors.append(f"{stage}: stage {record['stage']!r} does not match file {stage}")
        return None
    if record['qid'] != qid:
        errors.append(f"{stage}: qid {record['qid']!r} does not match {qid}")
        return None

    sha256 = record['sha256']
    hash_value = record['hash']
    if not isinstance(sha256, str) or not HEX64.match(sha256) or not isinstance(hash_value, str) \
            or sha256 != hash_value:
        errors.append(f"{stage}: hash/sha256 mismatch for {record.get('qid')!r}")
        return None
    if sha256 not in items:
        errors.append(f'{stage}: receipt hash {sha256} not in manifest')
        return None

    expected_key = f'{qid}/{sha256}.webp'
    if record['key'] != expected_key:
        errors.append(f"{stage}: key {record['key']!r} does not match {expected_key}")
        return None

    run_id = record['runId']
    if not isinstance(run_id, str) or not run_id.strip():
        errors.append(f'{stage}: empty runId for {sha256}')
        return None

    if record['status'] != 'success':
        errors.append(f"{stage}: status {record['status']!r} is not success for {sha256}")
        return None

    item = items[sha256]
    item_bytes = _positive_int(item.get('bytes'))
    record_bytes = _positive_int(record.get('bytes'))
    if item_bytes is None:
        errors.append(f'{stage}: manifest item {sha256} bytes is not a positive integer')
        return None
    if record_bytes != item_bytes:
        errors.append(
            f'{stage}: bytes {record_bytes} != manifest bytes {item_bytes} for {sha256}')
        return None

    record_action = record.get('action')
    if action is not None and record_action != action:
        errors.append(f"{stage}: action {record_action!r} != {action!r}")
        return None
    if stage == 'reuse':
        if record_action != 'reused':
            errors.append(f"{stage}: action {record_action!r} must be reused")
            return None
    elif record_action not in INTAKE_ACTIONS:
        errors.append(f"{stage}: action {record_action!r} must be created/reused")
        return None

    return {'sha256': sha256, 'runId': run_id, 'action': record_action}


def _index_receipts(stage: str, records: list[dict], qid: str,
                    items: dict[str, dict], errors: list[str],
                    action: str | None = None) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    seen: set[tuple[str, str, str | None]] = set()
    for record in records:
        normalized = _validate_record(record, stage, qid, items, errors, action)
        if normalized is None:
            continue
        signature = (normalized['sha256'], normalized['runId'], normalized['action'])
        if signature in seen:
            continue  # identical duplicate row, counted once
        seen.add(signature)
        grouped.setdefault(normalized['sha256'], []).append(normalized)
    return grouped


def _check_manifest(manifest_path: Path, errors: list[str]) -> tuple[str, dict[str, dict], int] | None:
    if not FILENAME_RE.match(manifest_path.name):
        errors.append(f'filename {manifest_path.name!r} must match Q<digits>.json')
        return None
    qid = manifest_path.stem

    raw = json.loads(manifest_path.read_text(encoding='utf-8'))
    if not isinstance(raw, dict):
        errors.append('manifest must be an object')
        return None
    if raw.get('version') != 'campus-album-v1':
        errors.append('version is not campus-album-v1')
    if raw.get('qid') != qid:
        errors.append(f"top-level qid {raw.get('qid')!r} does not match filename {qid}")

    count = raw.get('count')
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        errors.append('count must be a positive integer')
        return None

    items_list = raw.get('items')
    if not isinstance(items_list, list):
        errors.append('items must be an array')
        return None
    if count != len(items_list):
        errors.append(f'count {count} does not match items length {len(items_list)}')

    items: dict[str, dict] = {}
    seen_hash: set[str] = set()
    for index, item in enumerate(items_list):
        if not isinstance(item, dict):
            errors.append(f'items[{index}]: not an object')
            continue
        if item.get('qid') != qid:
            errors.append(f"items[{index}]: qid {item.get('qid')!r} != {qid}")
        sha256 = item.get('sha256')
        if not isinstance(sha256, str) or not HEX64.match(sha256):
            errors.append(f'items[{index}]: sha256 invalid')
            continue
        if sha256 in seen_hash:
            errors.append(f'items[{index}]: duplicate sha256 {sha256}')
            continue
        seen_hash.add(sha256)
        if item.get('key') != f'{qid}/{sha256}.webp':
            errors.append(f'items[{index}]: key does not match {qid}/{sha256}.webp')
        items[sha256] = item
    return qid, items, len(items_list)


def reconcile(manifest_path: Path, receipts_root: Path,
              reuse_path: Path | None = None) -> dict:
    """Reconcile a v1 manifest against receipts; fail closed on any mismatch."""
    manifest_path = Path(manifest_path)
    receipts_root = Path(receipts_root)
    errors: list[str] = []

    manifest = _check_manifest(manifest_path, errors)
    if manifest is None:
        return {'ok': False, 'qid': manifest_path.stem, 'count': 0,
                'storageVerified': False, 'cdnVerified': False,
                'created': 0, 'reused': 0, 'runId': None, 'errors': errors}
    qid, items, count = manifest

    school_dir = receipts_root / qid
    intake_records = _read_jsonl(school_dir / STAGE_FILES['intake'])
    cdn_records = _read_jsonl(school_dir / STAGE_FILES['cdn'])
    reuse_records = _read_jsonl(reuse_path) if reuse_path else []

    intake = _index_receipts('intake', intake_records, qid, items, errors)
    cdn = _index_receipts('cdn', cdn_records, qid, items, errors)
    reuse = _index_receipts('reuse', reuse_records, qid, items, errors, action='reused')

    # Same intake item must not carry both created and reused.
    for sha, entries in intake.items():
        actions = {e['action'] for e in entries}
        if 'created' in actions and 'reused' in actions:
            errors.append(f'intake: conflicting created/reused for {sha}')

    # reuse.jsonl must be a subset of intake reused items.
    intake_reused = {sha for sha, entries in intake.items()
                     if any(e['action'] == 'reused' for e in entries)}
    for sha in reuse:
        if sha not in intake_reused:
            errors.append(f'reuse: {sha} is not an intake reused item')

    # CDN action for the same hash must match the intake action exactly.
    for sha, cdn_entries in cdn.items():
        if sha not in intake:
            continue
        intake_actions = {e['action'] for e in intake[sha]}
        cdn_actions = {e['action'] for e in cdn_entries}
        if cdn_actions != intake_actions:
            errors.append(
                f'cdn action mismatch for {sha}: {sorted(cdn_actions)} != '
                f'intake {sorted(intake_actions)}')

    # One batch shares a single runId across intake + CDN + reuse.
    all_run_ids = {e['runId'] for entries in (*intake.values(), *cdn.values(),
                                               *reuse.values()) for e in entries}
    if len(all_run_ids) > 1:
        errors.append(f'global runId set {sorted(all_run_ids)} is not a single batch')

    missing_intake = [sha for sha in items if sha not in intake]
    missing_cdn = [sha for sha in items if sha not in cdn]
    if missing_intake:
        errors.append(f'missing intake receipts: {sorted(missing_intake)}')
    if missing_cdn:
        errors.append(f'missing cdn receipts: {sorted(missing_cdn)}')

    ok = not errors
    if ok:
        created = sum(1 for entries in intake.values()
                      for e in entries if e['action'] == 'created')
        reused = sum(1 for entries in intake.values()
                     for e in entries if e['action'] == 'reused')
        run_id = next(iter(all_run_ids))
        return {
            'ok': True, 'qid': qid, 'count': count,
            'storageVerified': True, 'cdnVerified': True,
            'created': created, 'reused': reused, 'runId': run_id, 'errors': [],
        }

    # Any failure closes the whole batch: no partial success counts.
    return {
        'ok': False, 'qid': qid, 'count': count,
        'storageVerified': False, 'cdnVerified': False,
        'created': 0, 'reused': 0, 'runId': None, 'errors': errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Formal campus-album-v1 reconciliation')
    parser.add_argument('--manifest', required=True, help='Schema-validated <QID>.json')
    parser.add_argument('--receipts', required=True, help='Read-only receipts root')
    parser.add_argument('--reuse', help='Optional reuse.jsonl subset of intake reused')
    args = parser.parse_args(argv)

    report = reconcile(Path(args.manifest), Path(args.receipts),
                       Path(args.reuse) if args.reuse else None)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
