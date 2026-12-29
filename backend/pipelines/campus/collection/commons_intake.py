"""Commons candidate intake for the campus gallery collection queue.

`fetch` queries the Wikimedia Commons official API for each school category,
caches the raw response under `<root>/api/`, filters JPEG/PNG/WEBP and checks
author/license consistency, then writes:

  - `<root>/<qid>-links.json` : plain title array for 227 `vision.discover_school`
  - `<root>/manifest.json`     : per-school `links` object array for `campus_queue`

`import` reads `<root>/discovery.json` (per-school selected indices) and merges
the chosen entries into the manifest without re-discovering or downloading.
Existing `<root>/<qid>-<序号>.source` files are reused by later download stages.

The HTTP callable is injectable so tests run fully offline. Production uses
`requests` serially with throttling and per-school failure isolation. This module
never writes production monitoring, storage or an external service.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import time
from pathlib import Path
from urllib.parse import quote

CAMPUS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(CAMPUS_DIR))

import collector  # noqa: E402
import vision  # noqa: E402

API_URL = 'https://commons.wikimedia.org/w/api.php'
TAG_RE = re.compile(r'<[^>]+>')
USER_AGENT = 'UniRank/1.0 (campus-queue)'


def clean_html(value) -> str:
    if value is None:
        return ''
    text = TAG_RE.sub(' ', str(value))
    return html.unescape(' '.join(text.split())).strip()


def _meta(extmetadata: dict, key: str) -> str:
    node = (extmetadata or {}).get(key)
    return clean_html(node.get('value', '')) if isinstance(node, dict) else ''


def _source_page(title: str) -> str:
    file_name = title.split(':', 1)[-1] if ':' in title else title
    return 'https://commons.wikimedia.org/wiki/File:' + quote(file_name)


def _categories(extmetadata: dict, page: dict) -> list[str]:
    raw = _meta(extmetadata, 'Categories')
    names = [clean_html(c) for c in raw.split('|') if clean_html(c)]
    names += [clean_html(c) for c in page.get('categories', [])]
    seen: set[str] = set()
    ordered: list[str] = []
    for name in names:
        if name and name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def parse_file(page: dict) -> dict | None:
    """Validate one Commons page; return an intake entry or None when rejected."""
    title = page.get('title', '')
    infos = page.get('imageinfo') or []
    if not infos:
        return None
    info = infos[0]
    mime = info.get('mime') or collector.mime_from_title(title)
    if mime not in collector.ALLOWED_MIME:
        return None
    extmetadata = info.get('extmetadata') or {}
    license_url = collector.normalize_license_url(_meta(extmetadata, 'LicenseUrl'))
    original_url = info.get('url') or ''
    image_url = info.get('thumburl') or original_url
    # The description URL is the HTML file page, never the bytes source.
    source_page = info.get('descriptionurl') or _source_page(title)
    # Bytes URL must live on an image host; an HTML page URL is rejected.
    if not image_url or not collector.allowed_host(image_url):
        return None
    entry = {
        'title': title,
        'source': source_page,
        'originalUrl': original_url,
        'author': _meta(extmetadata, 'Artist'),
        'license': _meta(extmetadata, 'LicenseShortName'),
        'licenseUrl': license_url,
        'url': image_url,
        'thumb': info.get('thumburl') or '',
        'description': _meta(extmetadata, 'ImageDescription'),
        'categories': _categories(extmetadata, page),
        'mime': mime,
        'sha1': info.get('sha1', ''),
        'width': info.get('width'),
        'height': info.get('height'),
    }
    if not collector.license_consistent(entry):
        return None
    return entry


def parse_response(raw: dict, limit: int) -> list[dict]:
    pages = (raw.get('query') or {}).get('pages') or {}
    entries: list[dict] = []
    seen_titles: set[str] = set()
    for page in pages.values():
        entry = parse_file(page)
        if not entry or entry['title'] in seen_titles:
            continue
        seen_titles.add(entry['title'])
        entries.append(entry)
        if len(entries) >= limit:
            break
    return entries


def default_api_fetcher(category: str) -> dict:
    import requests
    params = {
        'action': 'query',
        'generator': 'categorymembers',
        'gcmtitle': f'Category:{category}',
        'gcmtype': 'file',
        'gcmlimit': '20',
        'prop': 'imageinfo',
        'iiprop': 'url|size|mime|extmetadata|sha1',
        'iiurlwidth': '1280',
        'format': 'json',
    }
    response = requests.get(API_URL, params=params, headers={'User-Agent': USER_AGENT},
                            timeout=45, allow_redirects=False)
    response.raise_for_status()
    return response.json()


def fetch_school(school: dict, root: Path, fetcher, limit: int) -> list[dict]:
    """Fetch (or reuse cached) raw API response and parse candidates for one school."""
    qid = school['qid']
    api_dir = root / 'api'
    api_dir.mkdir(parents=True, exist_ok=True)
    cache_path = api_dir / f'{qid}-files.json'
    if cache_path.exists():
        raw = json.loads(cache_path.read_text(encoding='utf-8'))
    else:
        raw = fetcher(school['commonsCategory'])
        cache_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding='utf-8')
    entries = parse_response(raw, limit)
    (root / f'{qid}-links.json').write_text(
        json.dumps([e['title'] for e in entries], ensure_ascii=False, indent=2),
        encoding='utf-8')
    return entries


def _load_manifest(root: Path) -> dict[str, dict]:
    path = root / 'manifest.json'
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, list):
        return {s['qid']: s for s in data}
    return dict(data)


def _save_manifest(root: Path, by_qid: dict[str, dict]) -> None:
    path = root / 'manifest.json'
    path.write_text(json.dumps(list(by_qid.values()), ensure_ascii=False, indent=2),
                    encoding='utf-8')


def run_fetch(schools: list[dict], root: Path, fetcher, limit: int, qids: list[str] | None,
              gap: float = 1.0) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    by_qid = _load_manifest(root)
    selected = [s for s in schools if not qids or s['qid'] in qids]
    ok: dict[str, int] = {}
    errors: dict[str, str] = {}
    for school in selected:
        try:
            entries = fetch_school(school, root, fetcher, limit)
            by_qid[school['qid']] = {
                'qid': school['qid'],
                'name': school['name'],
                'commonsCategory': school['commonsCategory'],
                'links': entries,
            }
            ok[school['qid']] = len(entries)
        except Exception as err:  # failure isolation: continue with other schools
            errors[school['qid']] = f'{type(err).__name__}: {err}'
        time.sleep(gap)
    _save_manifest(root, by_qid)
    return {'ok': ok, 'errors': errors}


def _links_hash(titles: list[str]) -> str:
    return hashlib.sha256(json.dumps(titles, sort_keys=True).encode()).hexdigest()


def _candidate(qid: str, index: int, entry: dict) -> dict:
    return {
        'qid': qid,
        'id': index,
        'title': entry.get('title', ''),
        'source': entry.get('source', ''),
        'author': entry.get('author', ''),
        'license': entry.get('license', ''),
        'licenseUrl': entry.get('licenseUrl', ''),
        'url': entry.get('url', ''),
        'description': entry.get('description', ''),
        'categories': entry.get('categories', []),
        'originalHash': None,
        'hash': None,
        'inputHash': None,
        'features': [],
        'caption': None,
        'rating': None,
        'licenseValid': collector.license_consistent(entry),
        'hard': False,
        'status': 'discovered',
        'audited': False,
        'published': False,
        'error': None,
    }


def _reuse_source(root: Path, store: collector.CandidateStore, row: dict) -> str:
    """Derive cached `.source` originals into derivatives; return new status."""
    source_path = root / f"{row['qid']}-{row['id']}.source"
    if not source_path.exists():
        return row['status']
    try:
        data = source_path.read_bytes()
        webp, jpeg = collector.derive_bytes(data)
    except Exception as err:  # keep candidate; record derivation failure
        row['error'] = type(err).__name__
        store.merge_intake(row)
        return row['status']
    derivatives = root / 'derivatives'
    derivatives.mkdir(parents=True, exist_ok=True)
    original_hash = collector.digest(data)
    webp_hash = collector.digest(webp)
    jpeg_hash = collector.digest(jpeg)
    (derivatives / f'{webp_hash}.webp').write_bytes(webp)
    (derivatives / f'{jpeg_hash}.jpg').write_bytes(jpeg)
    row.update({
        'originalHash': original_hash,
        'hash': webp_hash,
        'inputHash': jpeg_hash,
        'error': None,
        'status': 'derived',
    })
    return 'derived'


def run_import(root: Path, discovery_path: Path, limit: int, qids: list[str] | None) -> dict:
    """Import selected discovery entries into the CandidateStore without re-fetching.

    Discovery shape per school: ``{indices:[...], linksHash, promptHash, categories}``.
    Indices map onto the original manifest table; the title-table hash is checked
    against the cached `linksHash` exactly like `vision.discover_school`. Existing
    processed results are preserved; cached `.source` originals are reused.
    """
    if not discovery_path.exists():
        raise FileNotFoundError(f'Discovery file not found: {discovery_path}')
    discovery = json.loads(discovery_path.read_text(encoding='utf-8'))
    by_qid = _load_manifest(root)
    store = collector.CandidateStore(root)
    imported: dict[str, int] = {}
    skipped: dict[str, str] = {}

    for qid, spec in discovery.items():
        if qids and qid not in qids:
            continue
        school = by_qid.get(qid)
        if not school:
            skipped[qid] = 'no-manifest-entry'
            continue
        links = school.setdefault('links', [])
        titles = [e.get('title', '') for e in links]
        spec = spec if isinstance(spec, dict) else {'indices': spec or []}
        if not vision.verified_selection(spec, qid, school.get('name', qid), titles):
            skipped[qid] = 'unconfirmed-discovery'
            continue
        if spec.get('linksHash') and spec['linksHash'] != _links_hash(titles):
            skipped[qid] = 'links-hash-mismatch'
            continue
        indices = spec.get('indices', [])[:limit]
        added = 0
        for index in indices:
            if not isinstance(index, int) or index < 0 or index >= len(links):
                skipped[qid] = f'index-out-of-range:{index}'
                continue
            row = store.merge_intake(_candidate(qid, index, links[index]))
            _reuse_source(root, store, row)
            store.merge_intake(row)
            added += 1
        imported[qid] = added
    return {'imported': imported, 'skipped': skipped}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Commons campus candidate intake')
    parser.add_argument('command', choices=('fetch', 'import'))
    parser.add_argument('--manifest', help='External schools JSON array (fetch)')
    parser.add_argument('--root', required=True, help='Data directory')
    parser.add_argument('--qid', action='append', help='Repeatable QID filter')
    parser.add_argument('--limit', type=int, default=10, help='Max candidates per school')
    parser.add_argument('--discovery', help='Discovery JSON path (import)')
    args = parser.parse_args(argv)

    root = Path(args.root)
    if args.command == 'fetch':
        if not args.manifest:
            parser.error('--manifest is required for fetch')
        schools = json.loads(Path(args.manifest).read_text(encoding='utf-8'))
        summary = run_fetch(schools, root, default_api_fetcher, args.limit, args.qid)
    else:
        discovery_path = Path(args.discovery) if args.discovery else root / 'discovery.json'
        summary = run_import(root, discovery_path, args.limit, args.qid)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
