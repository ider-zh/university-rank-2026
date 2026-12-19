"""Pure state, derivative and manifest helpers for the campus collection queue.

No network, model calls or production side effects live here. Fetchers and vision
runners are injected by the CLI so the queue can run fully offline in tests.

Internal processing lifecycle:
  discovered -> downloaded -> derived -> scored

Audit / intake / CDN / publish stages are decided by independent local receipt
JSONL files; this store never marks a candidate audited or published on its own.
A candidate may be scored internally before human audit. The eligible view is
derived from verifiable receipts only; the queue writes no publication manifest.
"""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps

ALLOWED_HOSTS = ('upload.wikimedia.org', 'thumb.wikimedia.org', 'commons.wikimedia.org')
HEX64 = re.compile(r'^[a-f0-9]{64}$')
SOURCE_RE = re.compile(r'^https://commons\.wikimedia\.org/wiki/File:[^\s]+$')
SUFFIX_MIME = {
    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
    '.png': 'image/png', '.webp': 'image/webp',
}
ALLOWED_MIME = set(SUFFIX_MIME.values())


def normalize_license_url(url: str) -> str:
    """Accept legacy CC license http URLs and normalize them to https."""
    return (url or '').strip().replace('http://creativecommons.org',
                                       'https://creativecommons.org')


def mime_from_title(title: str) -> str | None:
    return SUFFIX_MIME.get(Path(title).suffix.lower())

# Mirrors the derivative sizing used by prepare.py: WebP for the gallery, JPEG
# for the vision input. Small and low-scoring images are retained.
WEBP_SIZE = (1920, 1440)
JPEG_SIZE = (768, 768)
WEBP_QUALITY = 87
JPEG_QUALITY = 88
MAX_DOWNLOAD_BYTES = 25 * 1024 * 1024


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def allowed_host(url: str) -> bool:
    try:
        host = urlsplit(url).netloc
    except ValueError:
        return False
    return host in ALLOWED_HOSTS


def license_path(license_name: str) -> str | None:
    match = re.match(r'^(CC BY|CC BY-SA) ([1-4]\.0|2\.5)$', license_name or '')
    if license_name == 'CC0':
        return 'publicdomain/zero/1.0'
    if match:
        return 'licenses/' + ('by' if match[1] == 'CC BY' else 'by-sa') + '/' + match[2]
    return None


def license_consistent(item: dict) -> bool:
    """Check author, Commons source page and license URL agreement (no reviewed flag)."""
    if not str(item.get('author', '')).strip():
        return False
    if not SOURCE_RE.match(str(item.get('source', ''))):
        return False
    path = license_path(item.get('license', ''))
    if path is None:
        return False
    license_url = normalize_license_url(item.get('licenseUrl', ''))
    return license_url in (
        'https://creativecommons.org/' + path,
        'https://creativecommons.org/' + path + '/',
        'https://creativecommons.org/' + path + '/deed.en',
    )


def caption_complete(caption) -> bool:
    """True when the trilingual caption has non-empty zh/en/ja parts."""
    return (isinstance(caption, (list, tuple)) and len(caption) >= 3
            and all(str(part).strip() for part in caption[:3]))


def has_regular_score(rating: dict) -> bool:
    """True for a regular direct scoring result with the three sub-scores."""
    return isinstance(rating, dict) and all(k in rating for k in ('theme', 'technical', 'composition'))


def derive_bytes(data: bytes) -> tuple[bytes, bytes]:
    """Return (WebP gallery bytes, JPEG vision-input bytes) for the original image.

    Each derivative scales its own working copy so the thumbnail bounds are
    applied to the bytes actually saved (the previous copy was discarded).
    """
    with Image.open(BytesIO(data), formats=['JPEG', 'PNG', 'WEBP']) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
    webp_image = image.copy()
    webp_image.thumbnail(WEBP_SIZE, Image.Resampling.LANCZOS)
    webp = BytesIO()
    webp_image.save(webp, format='WEBP', quality=WEBP_QUALITY)
    jpeg_image = image.copy()
    jpeg_image.thumbnail(JPEG_SIZE, Image.Resampling.LANCZOS)
    jpeg = BytesIO()
    jpeg_image.save(jpeg, format='JPEG', quality=JPEG_QUALITY)
    return webp.getvalue(), jpeg.getvalue()


AUDIT_OK = {'approved', 'success', 'ok', 'done', 'verified'}
# Independent local JSONL receipts per stage; the queue never writes these.
RECEIPT_FILES = {
    'audit': 'audit-receipts.jsonl',
    'intake': 'intake-receipts.jsonl',
    'cdn': 'cdn-receipts.jsonl',
    'publish': 'publish-receipts.jsonl',
}
STATUS_ORDER = ['discovered', 'downloaded', 'derived', 'scored', 'audited']


def _record_status(record: dict) -> str:
    return str(record.get('decision', record.get('status', ''))).lower()


def _audit_predicate(record: dict) -> bool:
    """Audit passes only with explicit, strict affiliation and license approval."""
    if _record_status(record) not in AUDIT_OK:
        return False
    return record.get('affiliationVerified') is True and record.get('licenseVerified') is True


def _success_predicate(record: dict) -> bool:
    """Intake / CDN / publish receipts accept only an explicit `success`."""
    return _record_status(record) == 'success'


RECEIPT_PREDICATES = {
    'audit': _audit_predicate,
    'intake': _success_predicate,
    'cdn': _success_predicate,
    'publish': _success_predicate,
}


def reconcile_receipts(records: list[dict] | None,
                       predicate) -> dict[tuple[str, str], bool]:
    """Reconcile receipts by `(qid, hash)`; the last record in file order wins.

    A later rejection or revocation overrides an earlier approval. Entries
    missing qid/hash are ignored.
    """
    final: dict[tuple[str, str], bool] = {}
    for record in records or []:
        qid = record.get('qid')
        digest_value = record.get('sha256') or record.get('hash')
        if not qid or not digest_value:
            continue
        final[(qid, digest_value)] = bool(predicate(record))
    return final


def load_receipt_files(state_dir: Path) -> dict[str, list[dict]]:
    """Read global and per-school receipt JSONL, rejecting wrong-school entries.

    Global: `<root>/<stage>-receipts.jsonl`. Per-school: `<root>/<QID>/<stage>.jsonl`.
    An entry in a per-school directory whose qid differs from the directory name
    is rejected. Receipts are read-only; this queue never writes them.
    """
    out: dict[str, list[dict]] = {stage: [] for stage in RECEIPT_FILES}
    state_dir = Path(state_dir)
    if not state_dir.exists():
        return out

    def _read(path: Path) -> list[dict]:
        records = []
        for line in path.read_text(encoding='utf-8').splitlines():
            if line.strip():
                records.append(json.loads(line))
        return records

    for stage, filename in RECEIPT_FILES.items():
        global_path = state_dir / filename
        if global_path.exists():
            out[stage].extend(_read(global_path))

    for child in state_dir.iterdir():
        if not child.is_dir() or child.name == 'candidates':
            continue
        for stage in RECEIPT_FILES:
            per_school = child / f'{stage}.jsonl'
            if not per_school.exists():
                continue
            for record in _read(per_school):
                if record.get('qid') and record['qid'] != child.name:
                    continue  # reject a directory wrong-school entry
                out[stage].append(record)
    return out


class CandidateStore:
    """JSON-backed internal candidate list. Only the candidates dir is local state."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.candidates_dir = self.root / 'candidates'
        self.candidates_dir.mkdir(parents=True, exist_ok=True)

    def _path(self, qid: str) -> Path:
        return self.candidates_dir / f'{qid}.json'

    def load(self, qid: str) -> list[dict]:
        path = self._path(qid)
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding='utf-8'))

    def save(self, qid: str, candidates: list[dict]) -> None:
        path = self._path(qid)
        tmp = path.with_suffix('.json.tmp')
        tmp.write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding='utf-8')
        tmp.replace(path)

    def upsert(self, candidate: dict) -> dict:
        rows = self.load(candidate['qid'])
        key = candidate['url']
        for index, row in enumerate(rows):
            if row['url'] == key:
                rows[index] = {**row, **candidate}
                self.save(candidate['qid'], rows)
                return rows[index]
        rows.append(candidate)
        self.save(candidate['qid'], rows)
        return candidate

    def merge_intake(self, candidate: dict) -> dict:
        """Merge intake metadata without losing existing audit state.

        Every existing non-empty audit field (cacheSource, cacheSourceUrl,
        nextRunAt, hashes, rating, caption, features, flags) is preserved;
        the processing status may advance but never regresses.
        """
        def rank(value: str | None) -> int:
            return STATUS_ORDER.index(value) if value in STATUS_ORDER else -1

        rows = self.load(candidate['qid'])
        key = candidate['url']
        for index, row in enumerate(rows):
            if row['url'] == key:
                merged = dict(candidate)
                for kept, value in row.items():
                    if value not in (None, [], ''):
                        merged[kept] = value
                if rank(candidate.get('status')) > rank(row.get('status')):
                    merged['status'] = candidate['status']
                else:
                    merged['status'] = row['status']
                rows[index] = merged
                self.save(candidate['qid'], rows)
                return rows[index]
        rows.append(candidate)
        self.save(candidate['qid'], rows)
        return candidate

    def all(self) -> list[dict]:
        rows = []
        for path in self.candidates_dir.glob('*.json'):
            rows.extend(json.loads(path.read_text(encoding='utf-8')))
        return rows

    def _stage_flags(self, row: dict, receipts: dict[str, list]) -> dict[str, bool]:
        key = (row['qid'], row['hash'])
        # Internal audit counters never consume runId-bearing formal receipts.
        internal = {stage: [r for r in (records or []) if not r.get('runId')]
                    for stage, records in receipts.items()}
        reconciled = {
            stage: reconcile_receipts(internal.get(stage), predicate)
            for stage, predicate in RECEIPT_PREDICATES.items()
        }
        audit_ok = reconciled['audit'].get(key, False)
        # A downstream stage counts only when every upstream stage passed.
        intake_ok = audit_ok and reconciled['intake'].get(key, False)
        cdn_ok = intake_ok and reconciled['cdn'].get(key, False)
        publish_ok = cdn_ok and reconciled['publish'].get(key, False)
        return {'audit': audit_ok, 'intake': intake_ok, 'cdn': cdn_ok, 'publish': publish_ok}

    def publishable(self, receipts: dict[str, list]) -> dict[str, list[dict]]:
        """Eligible entries view, computed from verifiable receipts only.

        A downstream stage counts only when every upstream stage is present:
        audit (affiliation + license verified) -> intake -> CDN -> publish.
        Entries also need a regular direct score, complete trilingual caption
        and features; duplicates by school image hash are merged. This is a
        read-only view; the queue does not write any publication manifest.
        """
        output: dict[str, list[dict]] = {}
        seen: set[tuple[str, str]] = set()
        for row in self.all():
            flags = self._stage_flags(row, receipts)
            if not all(flags.values()):
                continue
            if not license_consistent(row):
                continue
            if not row.get('rating') or not has_regular_score(row['rating']):
                continue
            if not caption_complete(row.get('caption')):
                continue
            if not row.get('features'):
                continue
            key = (row['qid'], row['hash'])
            if key in seen:
                continue
            seen.add(key)
            entry = {
                'qid': row['qid'],
                'key': f"{row['qid']}/{row['hash']}.webp",
                'id': row['id'],
                'author': row['author'],
                'license': row['license'],
                'licenseUrl': row['licenseUrl'],
                'source': row['source'],
                'title': row['title'],
                'url': row['url'],
                'originalHash': row['originalHash'],
                'hash': row['hash'],
                'inputHash': row['inputHash'],
                'features': row.get('features', []),
                'caption': row.get('caption'),
                'reviewed': True,
                'rating': row['rating'],
            }
            output.setdefault(row['qid'], []).append(entry)
        return output

    def stats(self, receipts: dict[str, list] | None = None) -> dict:
        receipts = receipts or {}
        rows = self.all()
        stage_counts = {
            'discovered': 0, 'downloaded': 0, 'derived': 0,
            'scored': 0, 'audited': 0, 'intaked': 0, 'cdn': 0, 'published': 0,
        }
        for row in rows:
            status = row.get('status')
            if status in ('discovered', 'downloaded', 'derived', 'scored'):
                stage_counts[status] += 1
        flags = [self._stage_flags(row, receipts) for row in rows]
        audit = {(r['qid'], r['hash']) for r, f in zip(rows, flags) if f['audit']}
        intake = {(r['qid'], r['hash']) for r, f in zip(rows, flags) if f['intake']}
        cdn = {(r['qid'], r['hash']) for r, f in zip(rows, flags) if f['cdn']}
        published = {(r['qid'], r['hash']) for r, f in zip(rows, flags)
                     if f['audit'] and f['intake'] and f['cdn'] and f['publish']}
        stage_counts['audited'] = len(audit)
        stage_counts['intaked'] = len(intake)
        stage_counts['cdn'] = len(cdn)
        stage_counts['published'] = len(published)
        return {'candidates': len(rows), 'stages': stage_counts}
