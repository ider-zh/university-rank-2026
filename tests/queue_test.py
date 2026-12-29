"""Isolated tests for the campus collection queue.

No network, OpenCode binary, gateway or production service is contacted. The
vision call and downloader are mocked; state lives in a temp directory.
"""
import json
import sys
import tempfile
import time
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

CAMPUS_DIR = Path(__file__).resolve().parents[1] / 'backend/pipelines/campus/collection'
sys.path.insert(0, str(CAMPUS_DIR))

import collector  # noqa: E402
import campus_queue as queue  # noqa: E402
import vision  # noqa: E402


def jpeg_bytes() -> bytes:
    image = Image.new('RGB', (24, 16), (120, 60, 40))
    buffer = BytesIO()
    image.save(buffer, format='JPEG', quality=88)
    return buffer.getvalue()


def make_link(index: int, valid: bool = True, hard: bool = False) -> dict:
    license_name = 'CC BY-SA 4.0' if valid else 'CC BY 2.0'
    license_url = ('https://creativecommons.org/licenses/by-sa/4.0' if valid
                   else 'https://creativecommons.org/licenses/by/2.0')
    return {
        'title': f'Campus view {index}.jpg',
        'source': f'https://commons.wikimedia.org/wiki/File:Campus_{index}.jpg',
        'author': 'Tester',
        'license': license_name,
        'licenseUrl': license_url,
        'url': f'https://upload.wikimedia.org/wikipedia/commons/thumb/x/Campus_{index}.jpg',
        'hard': hard,
    }


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / 'state'
        self.cache = self.state / 'derivatives'
        self.cache.mkdir(parents=True, exist_ok=True)
        self.store = collector.CandidateStore(self.state)
        vision.STATE_DIR = self.state
        vision.DIRECT_INTERVAL = 0.0

        self.jpeg = jpeg_bytes()
        self.calls = {'cli': 0, 'direct': 0, 'fetch': 0}
        self.schools = [
            {'qid': 'QA', 'name': 'School A', 'commonsCategory': 'Campus of School A',
             'links': [make_link(0), make_link(1, valid=False)]},
            {'qid': 'QB', 'name': 'School B', 'commonsCategory': 'Campus of School B',
             'links': [make_link(0, hard=True), make_link(1)]},
        ]

        def fake_vision(route, path=None, text=vision.prompt, links=None, qid=None):
            if route == 'direct':
                self.calls['direct'] += 1
                return {'route': route, 'qid': qid, 'result': {
                    'image': True, 'zh': '中', 'en': 'EN', 'ja': 'JA',
                    'theme': 20, 'technical': 20, 'composition': 15,
                    'evidence': ['hall', 'interior', 'warm']}}
            self.calls['cli'] += 1
            if links is not None:
                return {'route': '1.19.6', 'qid': qid, 'result': {'indices': [0], 'categories': ['Yard']}}
            return {'route': route, 'qid': qid, 'result': {
                'objects': 'hall', 'colors': 'warm', 'campusEvidence': 'Yard', 'confidence': 0.8}}

        self.vision_call = fake_vision

        def fake_fetcher(url: str) -> bytes:
            self.calls['fetch'] += 1
            return self.jpeg

        self.fetcher = fake_fetcher
        self.throttle = queue.make_throttle(0)

    def tearDown(self):
        self.tmp.cleanup()

    def write_stage_receipts(self, qid: str, h: str, stages: list[str]) -> None:
        for stage in stages:
            if stage == 'audit':
                record = {'qid': qid, 'sha256': h, 'decision': 'approved',
                          'affiliationVerified': True, 'licenseVerified': True}
            else:
                record = {'qid': qid, 'sha256': h, 'status': 'success'}
            path = self.state / collector.RECEIPT_FILES[stage]
            path.write_text(json.dumps(record) + '\n', encoding='utf-8')

    def run_pipeline(self, schools):
        for school in schools:
            queue.run_discover(school, self.store, self.vision_call, None)
            queue.run_download(school, self.store, self.fetcher, self.throttle, self.cache)
            queue.run_derive(school, self.store, self.cache)
            queue.run_score(school, self.store, self.vision_call, self.cache)

    def test_two_schools_scored_and_gate_blocks_until_receipt(self):
        self.run_pipeline(self.schools)
        rows = self.store.all()
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r['status'] == 'scored' for r in rows))
        self.assertEqual(self.calls['direct'], 1)
        # QB selected sample is flagged hard, so it goes through OpenCode review.
        self.assertEqual(self.calls['cli'], 3)  # 2 discovery + 1 review
        self.assertEqual(self.calls['fetch'], 2)

        # No receipts: the eligible view stays empty; no publish file is written.
        receipts = queue.load_receipts(self.state)
        self.assertEqual(queue.run_publish(self.store, receipts), {})
        self.assertEqual(self.store.publishable(receipts), {})
        self.assertFalse((self.state / 'publish').exists())

        # Audit + intake + CDN + publish receipts for QA by webp hash.
        qa = next(r for r in rows if r['qid'] == 'QA')
        self.write_stage_receipts(qa['qid'], qa['hash'],
                                  ['audit', 'intake', 'cdn', 'publish'])
        receipts = queue.load_receipts(self.state)
        self.assertEqual(queue.run_audit(self.store, receipts), 1)
        manifests = queue.run_publish(self.store, receipts)
        self.assertEqual(manifests, {'QA': 1})
        published = self.store.publishable(receipts)
        self.assertNotIn('QB', published)
        qa_entry = published['QA'][0]
        self.assertEqual(qa_entry['reviewed'], True)
        self.assertEqual(qa_entry['author'], 'Tester')

    def test_missing_upstream_receipt_does_not_count_downstream(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        # Audit present, but no intake / CDN / publish receipt.
        self.write_stage_receipts(qa['qid'], qa['hash'], ['audit'])
        receipts = queue.load_receipts(self.state)
        self.assertEqual(queue.run_publish(self.store, receipts), {})
        stats = self.store.stats(receipts)
        self.assertEqual(stats['stages']['audited'], 1)
        self.assertEqual(stats['stages']['intaked'], 0)
        self.assertEqual(stats['stages']['cdn'], 0)
        self.assertEqual(stats['stages']['published'], 0)

    def test_second_run_makes_zero_model_or_fetch_calls(self):
        self.run_pipeline(self.schools)
        before = dict(self.calls)
        self.run_pipeline(self.schools)
        self.assertEqual(self.calls, before)

    def test_license_and_host_validation_recorded(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        self.assertTrue(qa['licenseValid'])
        # Candidate storage is internal; bad-license table entries are not exported.
        self.assertFalse(any(r['licenseValid'] is False for r in self.store.all()))

    def test_stats_are_idempotent(self):
        self.run_pipeline(self.schools)
        first = self.store.stats()
        second = self.store.stats()
        self.assertEqual(first, second)
        self.assertEqual(first['candidates'], 2)
        self.assertEqual(first['stages']['scored'], 2)

    def test_failed_rerun_retries_only_error_candidates(self):
        school = self.schools[0]
        attempts = {'n': 0}

        def flaky_fetcher(url: str) -> bytes:
            attempts['n'] += 1
            if attempts['n'] == 1:
                raise RuntimeError('transient')
            return self.jpeg

        queue.run_discover(school, self.store, self.vision_call, None)
        queue.run_download(school, self.store, flaky_fetcher, self.throttle, self.cache)
        row = self.store.load(school['qid'])[0]
        self.assertEqual(row['status'], 'discovered')
        self.assertEqual(row['error'], 'RuntimeError')

        # --failed retries the error row and clears it; healthy rows stay untouched.
        queue.run_download(school, self.store, flaky_fetcher, self.throttle, self.cache, failed=True)
        row = self.store.load(school['qid'])[0]
        self.assertEqual(row['status'], 'downloaded')
        self.assertIsNone(row['error'])
        self.assertEqual(attempts['n'], 2)

    def test_derive_large_image_respects_bounds(self):
        big = Image.new('RGB', (3000, 2000), (10, 20, 30))
        buf = BytesIO()
        big.save(buf, format='JPEG', quality=88)
        webp, jpeg = collector.derive_bytes(buf.getvalue())
        with Image.open(BytesIO(webp)) as im:
            self.assertLessEqual(im.width, collector.WEBP_SIZE[0])
            self.assertLessEqual(im.height, collector.WEBP_SIZE[1])
            self.assertAlmostEqual(im.width / im.height, 3000 / 2000, places=3)
        with Image.open(BytesIO(jpeg)) as im:
            self.assertLessEqual(im.width, collector.JPEG_SIZE[0])
            self.assertLessEqual(im.height, collector.JPEG_SIZE[1])

    def test_source_allowed_rejects_http_bad_host_and_bad_license(self):
        base = {'author': 'A', 'license': 'CC BY-SA 4.0',
                'licenseUrl': 'https://creativecommons.org/licenses/by-sa/4.0',
                'source': 'https://commons.wikimedia.org/wiki/File:X.jpg'}
        https = dict(base, url='https://upload.wikimedia.org/wikipedia/commons/x/X.jpg')
        self.assertTrue(queue.source_allowed(https)[0])
        http = dict(base, url='http://upload.wikimedia.org/wikipedia/commons/x/X.jpg')
        self.assertEqual(queue.source_allowed(http), (False, 'https_required'))
        foreign = dict(base, url='https://example.com/x.jpg')
        self.assertEqual(queue.source_allowed(foreign), (False, 'restricted_host'))
        bad_license = dict(base, url=https['url'], license='All Rights Reserved',
                          licenseUrl='')
        self.assertEqual(queue.source_allowed(bad_license), (False, 'license_invalid'))

    def test_publish_requires_caption_features_regular_score(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        self.write_stage_receipts(qa['qid'], qa['hash'], ['audit', 'intake', 'cdn', 'publish'])
        receipts = queue.load_receipts(self.state)
        manifests = queue.run_publish(self.store, receipts)
        self.assertEqual(manifests, {'QA': 1})

        # Drop caption -> receipts alone must not export the entry.
        qa['caption'] = ['中', 'EN']
        self.store.upsert(qa)
        manifests = queue.run_publish(self.store, receipts)
        self.assertEqual(manifests, {})

    def test_revoked_receipt_removes_eligible_entry(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        self.write_stage_receipts(qa['qid'], qa['hash'], ['audit', 'intake', 'cdn', 'publish'])
        receipts = queue.load_receipts(self.state)
        queue.run_publish(self.store, receipts)
        self.assertEqual(queue.run_publish(self.store, receipts), {'QA': 1})

        # Audit receipt withdrawn: the entry must no longer be eligible.
        (self.state / collector.RECEIPT_FILES['audit']).unlink()
        receipts = queue.load_receipts(self.state)
        self.assertEqual(queue.run_publish(self.store, receipts), {})

    def test_rate_limited_records_next_run_and_cools_host(self):
        school = self.schools[0]
        queue.run_discover(school, self.store, self.vision_call, None)
        second = dict(self.store.load(school['qid'])[0])
        second['url'] = 'https://thumb.wikimedia.org/wikipedia/commons/y/Second.jpg'
        second['id'] = 1
        self.store.upsert(second)

        third = dict(second)
        third['url'] = 'https://upload.wikimedia.org/wikipedia/commons/z/Third.jpg'
        third['id'] = 2
        self.store.upsert(third)

        calls = {'n': 0}

        def limited_fetcher(url: str) -> bytes:
            calls['n'] += 1
            if calls['n'] == 1:
                raise queue.RateLimited(1.0)
            return self.jpeg

        queue.run_download(school, self.store, limited_fetcher, self.throttle, self.cache)
        rows = self.store.load(school['qid'])
        limited = next(r for r in rows if r['url'].endswith('Campus_0.jpg'))
        self.assertEqual(limited['error'], 'rate_limited')
        self.assertGreater(limited['nextRunAt'], time.time())
        done = next(r for r in rows if r['url'].endswith('Second.jpg'))
        self.assertEqual(done['status'], 'downloaded')
        cooled = next(r for r in rows if r['url'].endswith('Third.jpg'))
        self.assertEqual(cooled['status'], 'discovered')
        self.assertEqual(calls['n'], 2)

    def test_future_next_run_is_skipped_in_same_batch(self):
        school = self.schools[0]
        queue.run_discover(school, self.store, self.vision_call, None)
        row = self.store.load(school['qid'])[0]
        row['nextRunAt'] = time.time() + 3600
        self.store.upsert(row)

        calls = {'n': 0}

        def counting_fetcher(url: str) -> bytes:
            calls['n'] += 1
            return self.jpeg

        queue.run_download(school, self.store, counting_fetcher, self.throttle, self.cache)
        self.assertEqual(calls['n'], 0)

    def test_merge_intake_preserves_audit_fields(self):
        school = self.schools[0]
        queue.run_discover(school, self.store, self.vision_call, None)
        row = self.store.load(school['qid'])[0]
        row.update({'cacheSource': 'api:QA-files.json', 'cacheSourceUrl': 'https://api/x',
                    'nextRunAt': time.time() + 60, 'features': ['hall']})
        self.store.upsert(row)
        fresh = collector.CandidateStore(self.state).load(school['qid'])[0]
        self.assertEqual(fresh['cacheSource'], 'api:QA-files.json')
        self.assertEqual(fresh['cacheSourceUrl'], 'https://api/x')
        self.assertAlmostEqual(fresh['nextRunAt'], row['nextRunAt'], places=3)
        self.assertEqual(fresh['features'], ['hall'])

    def test_audit_later_rejection_overrides_approval(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        receipts = {'audit': [
            {'qid': 'QA', 'sha256': qa['hash'], 'decision': 'approved',
             'affiliationVerified': True, 'licenseVerified': True},
            {'qid': 'QA', 'sha256': qa['hash'], 'decision': 'rejected'},
        ]}
        flags = self.store._stage_flags(qa, receipts)
        self.assertFalse(flags['audit'])
        self.assertFalse(flags['intake'])
        self.assertFalse(flags['cdn'])
        self.assertFalse(flags['publish'])

    def test_intake_counts_only_after_audit(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        receipts = {'intake': [{'qid': 'QA', 'sha256': qa['hash'], 'status': 'success'}]}
        flags = self.store._stage_flags(qa, receipts)
        self.assertFalse(flags['audit'])
        self.assertFalse(flags['intake'])
        self.assertEqual(self.store.stats(receipts)['stages']['intaked'], 0)

    def test_cdn_counts_only_after_intake(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        receipts = {
            'audit': [{'qid': 'QA', 'sha256': qa['hash'], 'decision': 'approved',
                       'affiliationVerified': True, 'licenseVerified': True}],
            'cdn': [{'qid': 'QA', 'sha256': qa['hash'], 'status': 'success'}],
        }
        flags = self.store._stage_flags(qa, receipts)
        self.assertTrue(flags['audit'])
        self.assertFalse(flags['intake'])
        self.assertFalse(flags['cdn'])

    def test_string_false_affiliation_is_rejected(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        receipts = {'audit': [{'qid': 'QA', 'sha256': qa['hash'], 'decision': 'approved',
                               'affiliationVerified': 'false',
                               'licenseVerified': True}]}
        self.assertFalse(self.store._stage_flags(qa, receipts)['audit'])

    def test_duplicate_receipts_count_once(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        receipts = {'audit': [
            {'qid': 'QA', 'sha256': qa['hash'], 'decision': 'approved',
             'affiliationVerified': True, 'licenseVerified': True},
            {'qid': 'QA', 'sha256': qa['hash'], 'decision': 'approved',
             'affiliationVerified': True, 'licenseVerified': True},
        ]}
        self.assertEqual(self.store.stats(receipts)['stages']['audited'], 1)

    def test_publishable_rejects_bad_license_row(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        self.write_stage_receipts(qa['qid'], qa['hash'], ['audit', 'intake', 'cdn', 'publish'])
        receipts = queue.load_receipts(self.state)
        self.assertEqual(self.store.publishable(receipts)['QA'][0]['license'],
                         'CC BY-SA 4.0')
        # Break the original row's license; receipts alone must not export it.
        qa['license'] = 'All Rights Reserved'
        qa['licenseUrl'] = ''
        self.store.upsert(qa)
        self.assertEqual(self.store.publishable(receipts), {})

    def test_score_duplicate_content_hash_reuses_result(self):
        school = self.schools[0]
        queue.run_discover(school, self.store, self.vision_call, None)
        input_hash = collector.digest(self.jpeg)
        (self.cache / f'{input_hash}.jpg').write_bytes(self.jpeg)
        a = self.store.load(school['qid'])[0]
        a.update({'status': 'derived', 'inputHash': input_hash, 'originalHash': 'o1', 'hash': 'h1'})
        b = dict(a)
        b['id'] = 1
        b['url'] = 'https://upload.wikimedia.org/wikipedia/commons/x/B.jpg'
        b['hash'] = 'h2'
        self.store.upsert(a)
        self.store.upsert(b)

        calls = {'direct': 0}

        def scoring_vision(route, path=None, text=vision.prompt, links=None, qid=None):
            calls['direct'] += 1
            return {'route': route, 'qid': qid, 'result': {
                'image': True, 'zh': '中', 'en': 'EN', 'ja': 'JA',
                'theme': 20, 'technical': 20, 'composition': 15, 'evidence': ['x']}}

        out = queue.run_score(school, self.store, scoring_vision, self.cache)
        self.assertEqual(calls['direct'], 1)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[1]['rating'], out[0]['rating'])

    def test_score_persistent_cache_reuses_same_hash_route(self):
        school = self.schools[0]
        queue.run_discover(school, self.store, self.vision_call, None)
        jpeg = self.jpeg
        input_hash = collector.digest(jpeg)
        (self.cache / f'{input_hash}.jpg').write_bytes(jpeg)
        a = self.store.load(school['qid'])[0]
        a.update({'status': 'derived', 'inputHash': input_hash, 'originalHash': 'o1', 'hash': 'h1'})
        b = dict(a)
        b['id'] = 1
        b['url'] = 'https://upload.wikimedia.org/wikipedia/commons/x/B.jpg'
        b['hash'] = 'h2'
        self.store.upsert(a)
        self.store.upsert(b)

        calls = {'direct': 0}

        def scoring_vision(route, path=None, text=vision.prompt, links=None, qid=None):
            calls['direct'] += 1
            return {'route': route, 'qid': qid, 'result': {
                'image': True, 'zh': '中', 'en': 'EN', 'ja': 'JA',
                'theme': 20, 'technical': 20, 'composition': 15, 'evidence': ['x']}}

        queue.run_score(school, self.store, scoring_vision, self.cache)
        self.assertEqual(calls['direct'], 1)
        # Second batch reloads the persisted cache; no extra model call.
        queue.run_score(school, self.store, scoring_vision, self.cache)
        self.assertEqual(calls['direct'], 1)

    def test_score_does_not_mix_review_and_direct_routes(self):
        school = self.schools[0]
        queue.run_discover(school, self.store, self.vision_call, None)
        jpeg = self.jpeg
        input_hash = collector.digest(jpeg)
        (self.cache / f'{input_hash}.jpg').write_bytes(jpeg)
        direct = self.store.load(school['qid'])[0]
        direct.update({'status': 'derived', 'hard': False, 'inputHash': input_hash,
                       'originalHash': 'o1', 'hash': 'h1'})
        review = dict(direct)
        review['id'] = 1
        review['hard'] = True
        review['url'] = 'https://upload.wikimedia.org/wikipedia/commons/x/R.jpg'
        review['hash'] = 'h2'
        self.store.upsert(direct)
        self.store.upsert(review)

        calls = {'direct': 0, 'cli': 0}

        def scoring_vision(route, path=None, text=vision.prompt, links=None, qid=None):
            calls['cli' if route != 'direct' else 'direct'] += 1
            return {'route': route, 'qid': qid, 'result': {
                'image': True, 'zh': '中', 'en': 'EN', 'ja': 'JA',
                'theme': 20, 'technical': 20, 'composition': 15, 'evidence': ['x']}}

        queue.run_score(school, self.store, scoring_vision, self.cache)
        self.assertEqual(calls['direct'], 1)
        self.assertEqual(calls['cli'], 1)

    def test_score_cache_hash_mismatch_skips_without_model_call(self):
        school = self.schools[0]
        queue.run_discover(school, self.store, self.vision_call, None)
        wrong = self.jpeg
        input_hash = 'deadbeef' * 8
        row = self.store.load(school['qid'])[0]
        row.update({'status': 'derived', 'inputHash': input_hash,
                    'originalHash': 'o1', 'hash': 'h1'})
        self.store.upsert(row)
        # Persisted cache entry, but the on-disk JPEG does not match the hash.
        cache = {f'{input_hash}|direct': {'rating': 80, 'caption': ['中'], 'features': ['x']}}
        (self.store.root / 'score-cache.json').write_text(
            json.dumps(cache), encoding='utf-8')
        (self.cache / f'{input_hash}.jpg').write_bytes(wrong)

        calls = {'direct': 0}

        def scoring_vision(route, path=None, text=vision.prompt, links=None, qid=None):
            calls['direct'] += 1
            return {}

        out = queue.run_score(school, self.store, scoring_vision, self.cache)
        self.assertEqual(calls['direct'], 0)
        self.assertEqual(out, [])
        stored = self.store.load(school['qid'])[0]
        self.assertEqual(stored['error'], 'cache_hash_mismatch')

    def test_record_direct_rating_only_writes_valid_success(self):
        good = {'route': 'direct', 'started': 1700000000, 'ms': 12, 'sha256': 'h',
                'result': {'image': True, 'zh': '中'}}
        queue._record_direct_rating(self.state, 'direct', good)
        self.assertTrue((self.state / 'ratings.jsonl').exists())
        lines = (self.state / 'ratings.jsonl').read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(lines), 1)

        queue._record_direct_rating(self.state, 'direct',
                                     {'error': 'boom', 'started': 1, 'ms': 2,
                                      'sha256': 'h', 'result': {}})
        queue._record_direct_rating(self.state, '1.19.6', good)
        queue._record_direct_rating(self.state, 'direct', {'started': 1, 'ms': 2})
        self.assertEqual((self.state / 'ratings.jsonl').read_text(encoding='utf-8')
                          .splitlines().__len__(), 1)

    def test_score_missing_jpeg_rejected_without_model_call(self):
        school = self.schools[0]
        queue.run_discover(school, self.store, self.vision_call, None)
        input_hash = collector.digest(self.jpeg)
        row = self.store.load(school['qid'])[0]
        row.update({'status': 'derived', 'inputHash': input_hash,
                    'originalHash': 'o1', 'hash': 'h1'})
        self.store.upsert(row)
        # No on-disk JPEG at all; model must not be called.
        self.assertFalse((self.cache / f'{input_hash}.jpg').exists())

        calls = {'direct': 0}

        def scoring_vision(route, path=None, text=vision.prompt, links=None, qid=None):
            calls['direct'] += 1
            return {}

        out = queue.run_score(school, self.store, scoring_vision, self.cache)
        self.assertEqual(calls['direct'], 0)
        self.assertEqual(out, [])
        self.assertEqual(self.store.load(school['qid'])[0]['error'], 'missing_jpeg')

    def test_internal_stats_ignore_runid_bearing_receipts(self):
        self.run_pipeline(self.schools)
        qa = next(r for r in self.store.all() if r['qid'] == 'QA')
        receipts = {
            'audit': [{'qid': 'QA', 'sha256': qa['hash'], 'decision': 'approved',
                       'affiliationVerified': True, 'licenseVerified': True,
                       'runId': 'formal-run-1'}],
            'intake': [{'qid': 'QA', 'sha256': qa['hash'], 'status': 'success',
                        'runId': 'formal-run-1'}],
        }
        stats = self.store.stats(receipts)
        self.assertEqual(stats['stages']['audited'], 0)
        self.assertEqual(stats['stages']['intaked'], 0)

    def test_jpeg_match_rejects_hash_mismatch(self):
        jpeg = self.jpeg
        (self.cache / 'real.jpg').write_bytes(jpeg)
        self.assertFalse(queue._jpeg_matches(self.cache / 'real.jpg', 'deadbeef'))
        self.assertTrue(queue._jpeg_matches(
            self.cache / 'real.jpg', collector.digest(jpeg)))

    def test_per_school_receipt_dir_rejects_wrong_school(self):
        wrong = self.state / 'QB'
        wrong.mkdir(parents=True, exist_ok=True)
        (wrong / 'intake.jsonl').write_text(
            json.dumps({'qid': 'QA', 'sha256': 'h', 'status': 'success'}) + '\n',
            encoding='utf-8')
        receipts = collector.load_receipt_files(self.state)
        self.assertEqual(receipts['intake'], [])

    def test_manifest_rejects_missing_school_fields(self):
        bad = Path(self.tmp.name) / 'bad.json'
        bad.write_text(json.dumps([{'qid': 'QX'}]), encoding='utf-8')
        with self.assertRaises(ValueError):
            queue.load_manifest(bad)


if __name__ == '__main__':
    unittest.main()
