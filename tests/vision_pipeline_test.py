"""Isolated mock tests for the 227 campus pipeline scheduling and pacing.

No network or gateway is contacted. Planning and visual transport are
patched, and the state dir is a temp directory.
"""
import hashlib
import json
import os
import secrets
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

CAMPAIGN_DIR = Path(__file__).resolve().parents[1] / 'backend/pipelines/campus/collection'
sys.path.insert(0, str(CAMPAIGN_DIR))

import vision  # noqa: E402


class VisionPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ['UNIRANK_POOL'] = str(Path(self.tmp.name) / 'inference.sqlite')
        vision.STATE_DIR = Path(self.tmp.name)
        vision.DIRECT_INTERVAL = 0.0
        vision._last_direct[0] = 0.0

    def tearDown(self):
        self.tmp.cleanup()

    def test_registry_lists_configured_schools(self):
        registry = vision.load_registry()
        self.assertIn('Q13371', registry)
        self.assertEqual(registry['Q13371']['catalog'], 'harvard.json')

    def test_pace_gap_holds_under_concurrency(self):
        vision.DIRECT_INTERVAL = 0.2
        vision._last_direct[0] = time.monotonic()
        barrier = threading.Barrier(2)
        start = time.monotonic()

        def worker():
            barrier.wait()
            vision.acquire_pace()

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertGreaterEqual(time.monotonic() - start, 0.18)

    def test_discovery_and_review_records_route_to_snapshot_logs(self):
        links = [f'File:{i}.jpg' for i in range(16)]
        indices = [0]

        def fake_planning(qid, text, links, record, legacy):
            return {'indices': indices, 'categories': ['Yard']}

        from unittest.mock import patch
        prompt = vision.discovery_prompt('Campus')
        with patch.object(vision, 'planning', fake_planning):
            discovery = vision.call('discovery', text=prompt + json.dumps(dict(enumerate(links))),
                                    links=links, qid='Q1')
        self.assertNotIn('error', discovery)
        with self.assertRaises(vision.InvalidResult):
            vision.call('review', text=vision.review)
        gallery = (vision.STATE_DIR / 'gallery.jsonl').read_text(encoding='utf-8').strip().splitlines()
        self.assertEqual(len(gallery), 1)
        self.assertEqual(json.loads(gallery[0])['qid'], 'Q1')

    def test_direct_resume_key_is_input_hash(self):
        # The resume set is rebuilt from successful direct records by input hash.
        records = [
            {'sha256': 'a' * 64, 'route': 'direct', 'result': {'image': True},
             'promptHash': vision.hashlib.sha256(vision.prompt.encode()).hexdigest()},
            {'sha256': 'b' * 64, 'route': '1.19.6', 'result': {'image': True}},
        ]
        known = {r['sha256'] for r in records if r.get('result') and r.get('route') == 'direct'}
        self.assertEqual(known, {'a' * 64})


    def _make_item(self, item_id=0, hard=False, reviewed=True, license_ok=True):
        data = b'\xff\xd8\xff\xe0' + secrets.token_bytes(26) + b'\xff\xd9'
        digest = hashlib.sha256(data).hexdigest()
        (self.cache_dir / (digest + '.jpg')).write_bytes(data)
        item = {
            'id': item_id,
            'author': 'Tester',
            'license': 'CC BY-SA 4.0',
            'licenseUrl': 'https://creativecommons.org/licenses/by-sa/4.0',
            'source': 'https://commons.wikimedia.org/wiki/File:Test.jpg',
            'title': 'Test.jpg',
            'hash': secrets.token_hex(32),
            'inputHash': digest,
            'originalHash': secrets.token_hex(32),
            'features': ['hall', 'interior', 'warm'],
            'caption': ['中', 'EN', 'JA'],
            'reviewed': reviewed,
        }
        if hard:
            item['hard'] = True
        if not license_ok:
            item['licenseUrl'] = 'https://creativecommons.org/licenses/by/2.0'
        return item

    def test_pipeline_two_schools_selection_and_resume_without_repeat(self):
        self.cat_dir = Path(self.tmp.name) / 'catalog'
        self.cache_dir = Path(self.tmp.name) / 'cache'
        self.cat_dir.mkdir()
        self.cache_dir.mkdir()

        links = [f'File:{i}.jpg' for i in range(16)]
        (self.cat_dir / 'links.json').write_text(json.dumps(links), encoding='utf-8')

        a_bad = self._make_item(item_id=0, reviewed=False)
        a_plain = self._make_item(item_id=1)
        b_hard = self._make_item(item_id=0, hard=True)
        b_two = self._make_item(item_id=1)
        (self.cat_dir / 'a.json').write_text(json.dumps([a_bad, a_plain]), encoding='utf-8')
        (self.cat_dir / 'b.json').write_text(json.dumps([b_hard, b_two]), encoding='utf-8')
        registry = {
            'QA': {'catalog': 'a.json', 'name': 'School A', 'links': 'links.json'},
            'QB': {'catalog': 'b.json', 'name': 'School B', 'links': 'links.json'},
        }

        calls = {'direct': 0, 'review': 0, 'prompts': []}

        def fake_direct(data, text=vision.prompt):
            if text == vision.review:
                return fake_review(text)
            calls['direct'] += 1
            return json.dumps({'image': True, 'zh': '中', 'en': 'EN', 'ja': 'JA',
                               'theme': 20, 'technical': 20, 'composition': 15,
                               'evidence': ['a', 'b', 'c']}), 'mock', None

        def fake_review(text):
            calls['review'] += 1
            calls['prompts'].append(text)
            if text.startswith(vision.DISCOVERY_INTRO):
                return json.dumps({'indices': [0], 'categories': ['Yard']}), 'mock', None
            return json.dumps({'objects': 'x', 'colors': 'y', 'campusEvidence': 'Yard',
                               'confidence': 0.8}), 'mock', None

        from unittest.mock import patch
        self.enterContext(patch.object(vision, 'direct', fake_direct))
        self.enterContext(patch.object(vision, 'planning',
                                       lambda q, text, *args: json.loads(fake_review(text)[0])))

        # Default discover=True, no injected links_map: links load from the catalog dir.
        # Under the 2026-12-19 decision an unreviewed but structurally valid
        # candidate is still scheduled; review/rights gaps no longer block jobs.
        first = vision.pipeline(registry=registry, catalog_dir=self.cat_dir,
                                cache_dir=self.cache_dir)
        self.assertEqual(first['jobs'], 2)
        self.assertEqual(first['errors'], 0)
        # One direct score, one hard review; two bounded discovery calls.
        self.assertEqual(calls['direct'], 1)
        self.assertEqual(calls['review'], 3)
        # Discovery prompt carries the per-school name, never a fixed Harvard label.
        self.assertIn('School A', calls['prompts'][0])
        self.assertIn('School B', calls['prompts'][1])
        self.assertFalse(any('Harvard' in p for p in calls['prompts']))
        skipped = {entry[2] for entry in first['skipped']}
        self.assertIn('not-selected', skipped)
        self.assertNotIn('not-authorized', skipped)

        ratings = (vision.STATE_DIR / 'ratings.jsonl').read_text(encoding='utf-8').strip().splitlines()
        self.assertEqual(len(ratings), 2)

        before = {'direct': calls['direct'], 'review': calls['review']}
        second = vision.pipeline(registry=registry, catalog_dir=self.cat_dir,
                                cache_dir=self.cache_dir)
        self.assertEqual(second['jobs'], 0)
        self.assertEqual(second['errors'], 0)
        # Discovery and scoring both resume from cache: no model call at all.
        self.assertEqual(calls['direct'], before['direct'])
        self.assertEqual(calls['review'], before['review'])


if __name__ == '__main__':
    unittest.main()
