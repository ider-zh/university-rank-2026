"""Offline tests for the formal campus-album-v1 reconciliation entry."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

CAMPUS_DIR = Path(__file__).resolve().parents[1] / 'backend/pipelines/campus/collection'
sys.path.insert(0, str(CAMPUS_DIR))

import reconcile  # noqa: E402

HASH = 'd81f7b345c6ba940e5735e08b39a8d7b1518735b51ca88a9546eee26e0e91e01'
HASH2 = '0' + 'a' * 63
BYTES = 1234


def item(sha: str, bytes_: int = BYTES) -> dict:
    return {
        'qid': 'Q13371', 'sha256': sha, 'key': f'Q13371/{sha}.webp',
        'commonsPage': 'https://commons.wikimedia.org/wiki/File:Hall.jpg',
        'license': 'CC BY-SA 4.0',
        'licenseUrl': 'https://creativecommons.org/licenses/by-sa/4.0',
        'author': 'Tester', 'title': 'Hall.jpg', 'reviewed': True, 'bytes': bytes_,
    }


def manifest(items: list[dict]) -> dict:
    return {'version': 'campus-album-v1', 'qid': 'Q13371',
            'count': len(items), 'items': items}


def intake_record(sha: str, action: str, run_id: str = 'run-1',
                  status: str = 'success', qid: str = 'Q13371',
                  key: str | None = None, bytes_: int = BYTES) -> dict:
    return {
        'stage': 'intake', 'qid': qid, 'sha256': sha, 'hash': sha,
        'key': key or f'Q13371/{sha}.webp', 'runId': run_id,
        'status': status, 'bytes': bytes_, 'action': action,
    }


def cdn_record(sha: str, run_id: str = 'run-1', status: str = 'success',
               action: str = 'created') -> dict:
    return {
        'stage': 'cdn', 'qid': 'Q13371', 'sha256': sha, 'hash': sha,
        'key': f'Q13371/{sha}.webp', 'runId': run_id,
        'status': status, 'bytes': BYTES, 'action': action,
    }


def reuse_record(sha: str, run_id: str = 'run-1') -> dict:
    return {
        'stage': 'reuse', 'qid': 'Q13371', 'sha256': sha, 'hash': sha,
        'key': f'Q13371/{sha}.webp', 'runId': run_id,
        'status': 'success', 'bytes': BYTES, 'action': 'reused',
    }


class ReconcileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.manifest_path = self.root / 'Q13371.json'
        self.manifest_path.write_text(json.dumps(manifest([item(HASH)])), encoding='utf-8')
        self.receipts = self.root / 'receipts' / 'Q13371'
        self.receipts.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, stage: str, records: list[dict]) -> None:
        (self.receipts / f'{stage}.jsonl').write_text(
            ''.join(json.dumps(r) + '\n' for r in records), encoding='utf-8')

    def _reconcile(self, reuse_path: Path | None = None) -> dict:
        return reconcile.reconcile(self.manifest_path, self.root / 'receipts', reuse_path)

    def test_full_success_created(self):
        self._write('intake', [intake_record(HASH, 'created')])
        self._write('cdn', [cdn_record(HASH)])
        report = self._reconcile()
        self.assertTrue(report['ok'], report['errors'])
        self.assertTrue(report['storageVerified'])
        self.assertTrue(report['cdnVerified'])
        self.assertEqual(report['created'], 1)
        self.assertEqual(report['reused'], 0)
        self.assertEqual(report['runId'], 'run-1')

    def test_reused_action_and_reuse_subset(self):
        self._write('intake', [intake_record(HASH, 'reused')])
        self._write('cdn', [cdn_record(HASH, action='reused')])
        reuse = self.root / 'reuse.jsonl'
        reuse.write_text(json.dumps(reuse_record(HASH)) + '\n', encoding='utf-8')
        report = self._reconcile(reuse)
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['created'], 0)
        self.assertEqual(report['reused'], 1)

    def test_missing_intake_fails_closed(self):
        self._write('cdn', [cdn_record(HASH)])
        report = self._reconcile()
        self.assertFalse(report['ok'])
        self.assertFalse(report['storageVerified'])
        self.assertFalse(report['cdnVerified'])
        self.assertEqual(report['created'], 0)
        self.assertEqual(report['reused'], 0)
        self.assertTrue(any('missing intake' in e for e in report['errors']))

    def test_cdn_run_id_different_from_intake_fails(self):
        self._write('intake', [intake_record(HASH, 'created', run_id='run-1')])
        self._write('cdn', [cdn_record(HASH, run_id='run-2')])
        report = self._reconcile()
        self.assertFalse(report['ok'])
        self.assertTrue(any('runId' in e for e in report['errors']))

    def test_second_item_run_id_batch_fails(self):
        self.manifest_path.write_text(
            json.dumps(manifest([item(HASH), item(HASH2)])), encoding='utf-8')
        self._write('intake', [intake_record(HASH, 'created', 'run-1'),
                               intake_record(HASH2, 'created', 'run-2')])
        self._write('cdn', [cdn_record(HASH, 'run-1'), cdn_record(HASH2, 'run-2')])
        report = self._reconcile()
        self.assertFalse(report['ok'])
        self.assertTrue(any('global runId' in e for e in report['errors']))

    def test_reuse_run_id_mismatch_fails(self):
        self._write('intake', [intake_record(HASH, 'reused', run_id='run-1')])
        self._write('cdn', [cdn_record(HASH, action='reused')])
        reuse = self.root / 'reuse.jsonl'
        reuse.write_text(json.dumps(reuse_record(HASH, run_id='run-2')) + '\n', encoding='utf-8')
        report = self._reconcile(reuse)
        self.assertFalse(report['ok'])

    def test_cdn_missing_action_fails(self):
        cdn = cdn_record(HASH)
        del cdn['action']
        self._write('intake', [intake_record(HASH, 'created')])
        self._write('cdn', [cdn])
        report = self._reconcile()
        self.assertFalse(report['ok'])

    def test_cdn_action_mismatch_intake_fails(self):
        self._write('intake', [intake_record(HASH, 'reused')])
        self._write('cdn', [cdn_record(HASH, action='created')])
        report = self._reconcile()
        self.assertFalse(report['ok'])
        self.assertTrue(any('cdn action mismatch' in e for e in report['errors']))

    def test_intake_created_reused_conflict_fails(self):
        self._write('intake', [intake_record(HASH, 'created'),
                               intake_record(HASH, 'reused')])
        self._write('cdn', [cdn_record(HASH)])
        report = self._reconcile()
        self.assertFalse(report['ok'])
        self.assertTrue(any('conflicting' in e for e in report['errors']))

    def test_manifest_filename_qid_count_mismatch_fail(self):
        # Bad filename shape.
        bad = self.root / 'Q013371.json'
        bad.write_text(json.dumps(manifest([item(HASH)])), encoding='utf-8')
        report = reconcile.reconcile(bad, self.root / 'receipts')
        self.assertFalse(report['ok'])

        # Item qid mismatch.
        self.manifest_path.write_text(
            json.dumps(manifest([dict(item(HASH), qid='QB')])), encoding='utf-8')
        report = self._reconcile()
        self.assertFalse(report['ok'])

        # Count mismatch.
        data = manifest([item(HASH)])
        data['count'] = 2
        self.manifest_path.write_text(json.dumps(data), encoding='utf-8')
        report = self._reconcile()
        self.assertFalse(report['ok'])

    def test_bytes_mismatch_fails(self):
        self._write('intake', [intake_record(HASH, 'created', bytes_=9999)])
        self._write('cdn', [cdn_record(HASH)])
        report = self._reconcile()
        self.assertFalse(report['ok'])
        self.assertTrue(any('bytes' in e for e in report['errors']))

    def test_wrong_stage_and_qid_fail(self):
        bad = intake_record(HASH, 'created', qid='QB')
        bad['stage'] = 'cdn'
        self._write('intake', [bad])
        self._write('cdn', [cdn_record(HASH)])
        report = self._reconcile()
        self.assertFalse(report['ok'])

    def test_non_success_status_rejected(self):
        self._write('intake', [intake_record(HASH, 'created', status='done')])
        self._write('cdn', [cdn_record(HASH, status='ok')])
        report = self._reconcile()
        self.assertFalse(report['ok'])

    def test_duplicate_identical_row_counted_once(self):
        self._write('intake', [intake_record(HASH, 'created'), intake_record(HASH, 'created')])
        self._write('cdn', [cdn_record(HASH)])
        report = self._reconcile()
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['created'], 1)
        self.assertEqual(report['runId'], 'run-1')

    def test_reuse_jsonl_extra_entry_fails(self):
        self._write('intake', [intake_record(HASH, 'created')])
        self._write('cdn', [cdn_record(HASH)])
        reuse = self.root / 'reuse.jsonl'
        reuse.write_text(json.dumps(reuse_record(HASH)) + '\n', encoding='utf-8')
        report = self._reconcile(reuse)
        self.assertFalse(report['ok'])
        self.assertTrue(any('not an intake reused' in e for e in report['errors']))

    def test_wrong_key_fails(self):
        self._write('intake', [intake_record(HASH, 'created', key='QB/other.webp')])
        self._write('cdn', [cdn_record(HASH)])
        report = self._reconcile()
        self.assertFalse(report['ok'])
        self.assertTrue(any('key' in e for e in report['errors']))


if __name__ == '__main__':
    unittest.main()
