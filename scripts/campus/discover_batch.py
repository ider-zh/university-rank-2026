"""Read-only batch discovery runner for 227.

Runs `vision.discover_school` per school using the real title table in
`<root>/<qid>-links.json`, reusing the `state/discovery.json` breakpoint cache.
Before each task the shared slot pool is checked; when the active task count
reaches the limit the runner pauses rather than starting another job.

This command does not modify any external service or read local credentials.
The discovery callable is injectable so tests run fully offline.
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
import time
from pathlib import Path

CAMPUS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(CAMPUS_DIR))

import vision  # noqa: E402

SLOT_LIMIT = 6
SLOT_PAUSE = 0.25
SLOT_DEADLINE = 300


def active_slot_count() -> int:
    """Count active (non-waiting, non-expired) leases in the shared pool; 0 if absent.

    Expired leases are skipped so news backlog keeps priority instead of an
    stale record blocking the campus runner.
    """
    pool = Path(os.getenv('UNIRANK_POOL',
                          Path.home() / 'project/unirank-news/backend/news/data/inference.sqlite'))
    if not pool.exists():
        return 0
    db = sqlite3.connect(pool, timeout=5)
    try:
        now_ms = time.time_ns() // 1_000_000
        db.execute('DELETE FROM slots WHERE expires <= ?', (now_ms,))
        return db.execute(
            "SELECT count(*) FROM slots WHERE kind != 'waiting' AND expires > ?",
            (now_ms,)).fetchone()[0]
    finally:
        db.close()


def wait_for_slot(limit: int = SLOT_LIMIT, pause: float = SLOT_PAUSE,
                  deadline: float = SLOT_DEADLINE) -> None:
    """Pause while the shared pool is at or above the active task limit."""
    start = time.monotonic()
    while active_slot_count() >= limit:
        if time.monotonic() - start >= deadline:
            raise vision.InvalidResult('pool_timeout')
        time.sleep(pause)


def _load_links(root: Path, qid: str) -> list[str]:
    path = root / f'{qid}-links.json'
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding='utf-8'))


def run_batch(schools: list[dict], root: Path, qids: list[str] | None,
              discover=None, waiter=wait_for_slot) -> dict[str, list[int]]:
    """Discover selected indices per school; reuse the discovery breakpoint cache."""
    cache = vision.load_discovery_cache()
    links_map = {s['qid']: _load_links(root, s['qid']) for s in schools}

    def default_discover(qid: str, spec: dict, catalog_dir: Path,
                         links: dict[str, list[str]], cache: dict) -> tuple[set[int], dict]:
        return vision.discover_school(qid, spec, catalog_dir, links_map=links, cache=cache)

    discover = discover or default_discover
    selected: dict[str, list[int]] = {}
    for school in schools:
        qid = school['qid']
        if qids and qid not in qids:
            continue
        if not links_map.get(qid):
            continue
        waiter()
        indices, _cached = discover(qid, school, root, links_map, cache)
        selected[qid] = sorted(indices)
    vision.save_discovery_cache(cache)
    return selected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Batch read-only campus discovery')
    parser.add_argument('--manifest', required=True, help='External schools JSON array')
    parser.add_argument('--root', required=True, help='Data directory with links.json and discovery.json')
    parser.add_argument('--qid', action='append', help='Repeatable QID filter')
    args = parser.parse_args(argv)

    root = Path(args.root)
    schools = json.loads(Path(args.manifest).read_text(encoding='utf-8'))
    selected = run_batch(schools, root, args.qid)
    print(json.dumps({'selected': selected}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
