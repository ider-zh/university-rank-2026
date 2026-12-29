"""Sustainable campus gallery collection queue.

Driven by an external JSON manifest of schools (`qid`, `name`, `commonsCategory`,
optional offline `links`). The queue does not infer the school list itself.

Stages can be run individually and resume from persistent state:

    python backend/pipelines/campus/collection/campus_queue.py discover --manifest backend/pipelines/campus/collection/schools.json
    python backend/pipelines/campus/collection/campus_queue.py download  --qid Q13371 --limit 16
    python backend/pipelines/campus/collection/campus_queue.py derive
    python backend/pipelines/campus/collection/campus_queue.py score --serial
    python backend/pipelines/campus/collection/campus_queue.py audit
    python backend/pipelines/campus/collection/campus_queue.py publish

    # everything for one school, rerunning only failed candidates
    python backend/pipelines/campus/collection/campus_queue.py all --qid Q13371 --failed

Network fetching, text discovery and image review and the local Qwen gateway are
injected behind small callables; tests run fully offline with mocks. The queue
never writes production monitoring, storage or an external service.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlsplit

CAMPUS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(CAMPUS_DIR))

import collector  # noqa: E402
import vision  # noqa: E402

STATE_DIR = Path(os.getenv('UNIRANK_CAMPUS_DIR', str(Path(os.getenv('UNIRANK_DATA_ROOT', CAMPUS_DIR.parents[3])) / 'archives' / 'campus-queue')))
DEFAULT_MANIFEST = CAMPUS_DIR / 'schools.json'
MIN_FETCH_GAP = float(os.getenv('UNIRANK_QUEUE_FETCH_GAP_S', '1.0'))
USER_AGENT = 'UniRank/1.0 (campus-queue; contact: unirank.local)'

STAGES = ('discover', 'download', 'derive', 'score', 'audit', 'publish')


class RateLimited(Exception):
    """Raised on 429; carries the retry-after delay without blocking the batch."""

    def __init__(self, retry_after: float):
        super().__init__('rate_limited')
        self.retry_after = retry_after


def load_manifest(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f'Schools manifest not found: {path}')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, list):
        raise ValueError('Schools manifest must be a JSON array')
    for school in data:
        if not school.get('qid') or not school.get('name'):
            raise ValueError('Each school needs qid and name')
    return data


def load_receipts(state_dir: Path) -> dict[str, list[dict]]:
    """Read the four independent local receipt JSONL files, read-only.

    Delegates to :func:`collector.load_receipt_files`; global and per-school
    receipt files are reconciled by `(qid, sha256)`, last record wins.
    """
    return collector.load_receipt_files(state_dir)


def select_schools(schools: list[dict], qid: str | None) -> list[dict]:
    if not qid:
        return schools
    return [s for s in schools if s['qid'] == qid]


def https_only(url: str) -> bool:
    try:
        return urlsplit(url).scheme == 'https'
    except ValueError:
        return False


def source_allowed(candidate: dict) -> tuple[bool, str | None]:
    """Return whether a candidate may be downloaded/scored, with a rejection reason."""
    if not https_only(candidate.get('url', '')):
        return False, 'https_required'
    if not collector.allowed_host(candidate['url']):
        return False, 'restricted_host'
    if not collector.license_consistent(candidate):
        return False, 'license_invalid'
    return True, None


def run_discover(school: dict, store: collector.CandidateStore, vision_call, limit: int | None) -> list[dict]:
    """Bounded discovery against the school's offline candidate table.

    Discovery indices are matched to table entries by 0-based id. License and
    author consistency is recorded as an internal flag; nothing is auto-approved.
    """
    links = school.get('links', [])
    if not links or store.load(school['qid']):
        # Persisted candidates resume without another discovery call.
        return []
    prompt = vision.discovery_prompt(school['name']) + json.dumps(dict(enumerate(links)))
    record = vision_call('discovery', text=prompt, links=links, qid=school['qid'])
    if 'error' in record:
        raise RuntimeError(f"Discovery failed for {school['qid']}: {record['error']}")
    if not vision.legacy_text(record) and not vision.confirmed_text(record):
        raise RuntimeError('Unconfirmed discovery')
    indices = record['result']['indices']
    candidates = []
    for index in indices[:limit] if limit else indices:
        entry = links[index]
        candidate = {
            'qid': school['qid'],
            'id': index,
            'title': entry.get('title', ''),
            'source': entry.get('source', ''),
            'author': entry.get('author', ''),
            'license': entry.get('license', ''),
            'licenseUrl': entry.get('licenseUrl', ''),
            'url': entry.get('url', ''),
            'originalHash': None,
            'hash': None,
            'inputHash': None,
            'features': [],
            'caption': None,
            'rating': None,
            'licenseValid': collector.license_consistent(entry),
            'hard': bool(entry.get('hard')),
            'status': 'discovered',
            'audited': False,
            'published': False,
            'error': None,
        }
        candidates.append(store.upsert(candidate))
    return candidates


def run_download(school: dict, store: collector.CandidateStore, fetcher, throttle,
                 cache_dir: Path, failed: bool = False) -> list[dict]:
    candidates = [c for c in store.load(school['qid'])
                  if c['status'] == 'discovered' and (not failed or c.get('error'))]
    fetched = []
    seen_urls: set[str] = set()
    seen_hashes: set[str] = set()
    cooled_hosts: set[str] = set()
    cache_dir.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for candidate in candidates:
        # A 429 that recorded a next-run time is not retried in this batch.
        next_run = candidate.get('nextRunAt')
        if next_run and next_run > now:
            continue
        url = candidate['url']
        if url in seen_urls:
            candidate['error'] = 'duplicate_url'
            store.upsert(candidate)
            continue
        host = urlsplit(url).netloc
        if host in cooled_hosts:
            continue
        allowed, reason = source_allowed(candidate)
        if not allowed:
            candidate['error'] = reason
            store.upsert(candidate)
            continue
        seen_urls.add(url)
        throttle()
        try:
            data = fetcher(url)
        except RateLimited as err:
            # Record the next run time and cool the host for this batch; do not
            # long-sleep blocking other schools.
            candidate['error'] = 'rate_limited'
            candidate['nextRunAt'] = time.time() + err.retry_after
            cooled_hosts.add(host)
            store.upsert(candidate)
            continue
        except Exception as err:  # record and continue; rerunnable with --failed
            candidate['error'] = type(err).__name__
            candidate['nextRunAt'] = None
            store.upsert(candidate)
            continue
        if len(data) > collector.MAX_DOWNLOAD_BYTES:
            candidate['error'] = 'too_large'
            store.upsert(candidate)
            continue
        original_hash = collector.digest(data)
        if original_hash in seen_hashes:
            candidate['error'] = 'duplicate_hash'
            store.upsert(candidate)
            continue
        seen_hashes.add(original_hash)
        (cache_dir / f'{original_hash}.source').write_bytes(data)
        candidate['originalHash'] = original_hash
        candidate['error'] = None
        candidate['status'] = 'downloaded'
        fetched.append(store.upsert(candidate))
    return fetched


def run_derive(school: dict, store: collector.CandidateStore, cache_dir: Path,
               failed: bool = False) -> list[dict]:
    out = []
    cache_dir.mkdir(parents=True, exist_ok=True)
    for candidate in store.load(school['qid']):
        if candidate['status'] != 'downloaded' or (failed and not candidate.get('error')):
            continue
        source = cache_dir / f"{candidate['originalHash']}.source"
        if not source.exists():
            candidate['error'] = 'missing_original'
            store.upsert(candidate)
            continue
        data = source.read_bytes()
        try:
            webp, jpeg = collector.derive_bytes(data)
        except Exception as err:
            candidate['error'] = type(err).__name__
            store.upsert(candidate)
            continue
        candidate['hash'] = collector.digest(webp)
        candidate['inputHash'] = collector.digest(jpeg)
        (cache_dir / f"{candidate['hash']}.webp").write_bytes(webp)
        (cache_dir / f"{candidate['inputHash']}.jpg").write_bytes(jpeg)
        candidate['error'] = None
        candidate['status'] = 'derived'
        out.append(store.upsert(candidate))
    return out


def _score_cache_file(store: collector.CandidateStore) -> Path:
    return store.root / 'score-cache.json'


def _load_score_cache(store: collector.CandidateStore) -> dict:
    path = _score_cache_file(store)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return {}


def _save_score_cache(store: collector.CandidateStore, cache: dict) -> None:
    _score_cache_file(store).write_text(
        json.dumps(cache, ensure_ascii=False), encoding='utf-8')


def _jpeg_matches(sample: Path, input_hash: str) -> bool:
    if not sample.exists():
        return False
    return collector.digest(sample.read_bytes()) == input_hash


def _record_direct_rating(state_dir: Path, route: str, record: dict) -> None:
    """Persist a successful direct raw return to the isolated queue state dir.

    Only the real CLI wrapper records direct results; cached reuse and failed
    calls do not write. Missing required fields or any error are skipped so no
    timestamp/record is fabricated. This is local state only, no event upload.
    """
    if route != 'direct' or 'error' in record:
        return
    if not all(key in record for key in ('started', 'ms', 'sha256', 'result')):
        return
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / 'ratings.jsonl').open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + '\n')


def run_score(school: dict, store: collector.CandidateStore, vision_call, cache_dir: Path,
              failed: bool = False) -> list[dict]:
    out = []
    cache = _load_score_cache(store)
    scored_by_route: dict[str, dict] = {}
    for candidate in store.load(school['qid']):
        if candidate['status'] != 'derived' or (failed and not candidate.get('error')):
            continue
        allowed, reason = source_allowed(candidate)
        if not allowed:
            candidate['error'] = reason
            store.upsert(candidate)
            continue
        sample = cache_dir / f"{candidate['inputHash']}.jpg"
        route = 'review' if candidate['hard'] else 'direct'
        cache_key = f"{candidate['inputHash']}|{route}"

        # Reject a missing JPEG or a JPEG whose real digest does not match the
        # recorded inputHash before any model call (first run or cache reuse).
        if not sample.exists():
            candidate['error'] = 'missing_jpeg'
            store.upsert(candidate)
            continue
        if not _jpeg_matches(sample, candidate['inputHash']):
            candidate['error'] = 'cache_hash_mismatch'
            store.upsert(candidate)
            continue

        # Reuse a prior result only for the same input hash and same route;
        # review and direct records are never mixed.
        prior = scored_by_route.get(cache_key) or cache.get(cache_key)
        if route == 'review' and not prior:
            prior = cache.get(candidate['inputHash']+'|2.6.7') or cache.get(candidate['inputHash']+'|1.19.6')
        if prior is not None:
            candidate['rating'] = prior['rating']
            candidate['caption'] = prior['caption']
            candidate['features'] = prior['features']
            candidate['error'] = None
            candidate['status'] = 'scored'
            scored_by_route[cache_key] = dict(candidate)
            out.append(store.upsert(candidate))
            continue

        text = vision.review if route != 'direct' else vision.prompt
        record = vision_call(route, sample, text=text, qid=school['qid'])
        if 'error' in record:
            candidate['error'] = record['error']
            store.upsert(candidate)
            continue
        result = record['result']
        candidate['rating'] = result
        if route == 'direct':
            candidate['caption'] = [result.get('zh'), result.get('en'), result.get('ja')]
            candidate['features'] = result.get('evidence', [])
        candidate['error'] = None
        candidate['status'] = 'scored'
        scored_by_route[cache_key] = dict(candidate)
        cache[cache_key] = {'rating': result, 'caption': candidate['caption'],
                             'features': candidate['features']}
        out.append(store.upsert(candidate))
    _save_score_cache(store, cache)
    return out


def run_audit(store: collector.CandidateStore, receipts: dict[str, list]) -> int:
    """Count audit-matched rows from receipts; internal state is not mutated.

    An audit receipt counts only when it explicitly verifies both campus
    affiliation and license. Rejected or withdrawn receipts are not matched.
    """
    matched = 0
    for candidate in store.all():
        if store._stage_flags(candidate, receipts)['audit']:
            matched += 1
    return matched


def run_publish(store: collector.CandidateStore, receipts: dict[str, list]) -> dict[str, int]:
    """Return the eligible view only; the queue writes no publication manifest.

    Eligibility is derived entirely from verifiable receipts: audit -> intake
    -> CDN -> publish, each upstream required for the downstream stage. The
    formal campus-album-v1 conversion and export are handled by the separate
    Jack converter; this queue never writes that deliverable itself.
    """
    manifests = store.publishable(receipts)
    return {qid: len(entries) for qid, entries in manifests.items()}


def default_fetcher(url: str) -> bytes:
    """Stream the image with a hard size boundary and compliant UA.

    HTML bodies are rejected as non-image; 429 is reported as RateLimited so the
    batch yields to other schools instead of sleeping in place.
    """
    import requests
    headers = {'User-Agent': USER_AGENT, 'Accept': 'image/jpeg,image/png,image/webp'}
    with requests.get(url, headers=headers, timeout=45, allow_redirects=False,
                       stream=True) as response:
        if response.status_code == 429:
            retry_after = float(response.headers.get('Retry-After', MIN_FETCH_GAP))
            raise RateLimited(retry_after)
        response.raise_for_status()
        content_type = response.headers.get('Content-Type', '').lower()
        if content_type.startswith('text/') or 'html' in content_type:
            raise RuntimeError('html_body')
        body = bytearray()
        for chunk in response.iter_content(65536):
            if not chunk:
                continue
            body.extend(chunk)
            if len(body) > collector.MAX_DOWNLOAD_BYTES:
                raise RuntimeError('too_large')
        return bytes(body)


def make_throttle(gap: float):
    last = [0.0]
    lock = __import__('threading').Lock()

    def throttle():
        with lock:
            wait = gap - (time.monotonic() - last[0])
            if wait > 0:
                time.sleep(wait)
            last[0] = time.monotonic()
    return throttle


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Campus gallery collection queue')
    parser.add_argument('stage', choices=STAGES + ('all',))
    parser.add_argument('--manifest', default=str(DEFAULT_MANIFEST))
    parser.add_argument('--qid')
    parser.add_argument('--limit', type=int)
    parser.add_argument('--serial', action='store_true', help='Single worker (default)')
    parser.add_argument('--failed', action='store_true', help='Rerun candidates carrying an error')
    args = parser.parse_args(argv)

    schools = select_schools(load_manifest(Path(args.manifest)), args.qid)
    store = collector.CandidateStore(STATE_DIR)
    receipts = load_receipts(STATE_DIR)
    cache_dir = STATE_DIR / 'derivatives'
    throttle = make_throttle(MIN_FETCH_GAP)

    def vision_call(route, path=None, text=vision.prompt, links=None, qid=None):
        record = vision.call(route, path=path, text=text, links=links, qid=qid)
        _record_direct_rating(STATE_DIR, route, record)
        return record

    stages = STAGES if args.stage == 'all' else [args.stage]
    for school in schools:
        for stage in stages:
            if stage == 'discover':
                run_discover(school, store, vision_call, args.limit)
            elif stage == 'download':
                run_download(school, store, default_fetcher, throttle, cache_dir, args.failed)
            elif stage == 'derive':
                run_derive(school, store, cache_dir, args.failed)
            elif stage == 'score':
                run_score(school, store, vision_call, cache_dir, args.failed)
            elif stage == 'audit':
                run_audit(store, receipts)
            elif stage == 'publish':
                run_publish(store, receipts)
    print(json.dumps({'stats': store.stats(receipts)}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
