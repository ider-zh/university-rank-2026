"""Offline tests for the read-only batch discovery runner."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

CAMPUS_DIR = Path(__file__).resolve().parents[1] / 'backend/pipelines/campus/collection'
sys.path.insert(0, str(CAMPUS_DIR))

import discover_batch  # noqa: E402
import vision  # noqa: E402


class DiscoverBatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        vision.STATE_DIR = self.root
        os.environ['UNIRANK_POOL'] = str(self.root / 'missing-pool.sqlite')

    def tearDown(self):
        self.tmp.cleanup()

    def _links(self, qid: str, titles: list[str]) -> None:
        (self.root / f'{qid}-links.json').write_text(
            json.dumps(titles), encoding='utf-8')

    def test_run_batch_uses_title_tables_and_waits_per_school(self):
        schools = [
            {'qid': 'QA', 'name': 'School A'},
            {'qid': 'QB', 'name': 'School B'},
        ]
        self._links('QA', ['File:One.jpg'])
        self._links('QB', ['File:Two.jpg'])

        calls: list[str] = []
        waits = {'n': 0}

        def mock_discover(qid, spec, catalog_dir, links_map, cache):
            calls.append(qid)
            self.assertEqual(links_map[qid], ['File:One.jpg'] if qid == 'QA' else ['File:Two.jpg'])
            cache[qid] = {'linksHash': 'h', 'promptHash': 'p', 'indices': [0]}
            return {0}, cache[qid]

        def waiter() -> None:
            waits['n'] += 1

        selected = discover_batch.run_batch(schools, self.root, None,
                                           discover=mock_discover, waiter=waiter)
        self.assertEqual(selected, {'QA': [0], 'QB': [0]})
        self.assertEqual(calls, ['QA', 'QB'])
        self.assertEqual(waits['n'], 2)

        # Discovery breakpoint cache is persisted locally.
        saved = json.loads((self.root / 'discovery.json').read_text(encoding='utf-8'))
        self.assertIn('QA', saved)

    def test_qid_filter_and_empty_links_are_skipped(self):
        schools = [
            {'qid': 'QA', 'name': 'School A'},
            {'qid': 'QB', 'name': 'School B'},
        ]
        self._links('QA', ['File:One.jpg'])
        calls: list[str] = []

        def mock_discover(qid, spec, catalog_dir, links_map, cache):
            calls.append(qid)
            return {0}, {}

        selected = discover_batch.run_batch(schools, self.root, ['QA'],
                                           discover=mock_discover, waiter=lambda: None)
        self.assertEqual(selected, {'QA': [0]})
        self.assertEqual(calls, ['QA'])

    def test_active_slot_count_is_zero_without_pool(self):
        self.assertEqual(discover_batch.active_slot_count(), 0)

    def test_active_slot_count_skips_expired_leases(self):
        import sqlite3
        import time
        pool = self.root / 'pool.sqlite'
        os.environ['UNIRANK_POOL'] = str(pool)
        now_ms = time.time_ns() // 1_000_000
        db = sqlite3.connect(pool)
        db.execute('CREATE TABLE slots (token TEXT PRIMARY KEY, kind TEXT, expires INTEGER)')
        db.execute('INSERT INTO slots VALUES (?, ?, ?)', ('expired', 'vision', now_ms - 1000))
        db.execute('INSERT INTO slots VALUES (?, ?, ?)', ('live', 'vision', now_ms + 10000))
        db.execute('INSERT INTO slots VALUES (?, ?, ?)', ('waiting', 'waiting', now_ms + 5000))
        db.commit()
        db.close()
        self.assertEqual(discover_batch.active_slot_count(), 1)


if __name__ == '__main__':
    unittest.main()
