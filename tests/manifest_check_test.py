"""Offline tests for the campus-album-v1 deliverable manifest validator."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

CAMPUS_DIR = Path(__file__).resolve().parents[1] / 'backend/pipelines/campus/collection'
sys.path.insert(0, str(CAMPUS_DIR))

import manifest_check as check  # noqa: E402

HASH = 'd81f7b345c6ba940e5735e08b39a8d7b1518735b51ca88a9546eee26e0e91e01'


def item(qid: str, reviewed: bool = True) -> dict:
    return {
        'qid': qid,
        'sha256': HASH,
        'key': f'{qid}/{HASH}.webp',
        'commonsPage': 'https://commons.wikimedia.org/wiki/File:Hall.jpg',
        'author': 'Tester',
        'license': 'CC BY-SA 4.0',
        'licenseUrl': 'https://creativecommons.org/licenses/by-sa/4.0',
        'title': 'Hall.jpg',
        'reviewed': reviewed,
        'status': 'reviewed',
        'affiliationVerified': True,
        'storageVerified': True,
        'cdnVerified': True,
    }


def manifest(qid: str, items: list[dict]) -> dict:
    return {'version': check.SCHEMA_VERSION, 'qid': qid, 'count': len(items),
            'items': items}


def receipts(qid: str, image_hash: str) -> dict[str, set]:
    return {stage: {(qid, image_hash)} for stage in ('audit', 'intake', 'cdn')}


class ManifestCheckTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, qid: str, data: dict) -> Path:
        path = self.root / f'{qid}.json'
        path.write_text(json.dumps(data), encoding='utf-8')
        return path

    def test_formal_manifest_passes_with_all_receipts(self):
        path = self._write('Q13371', manifest('Q13371', [item('Q13371')]))
        report = check.validate_school_manifest(path, receipts('Q13371', HASH))
        self.assertTrue(report['ok'], report['errors'])
        self.assertEqual(report['items'], 1)

    def test_rejects_missing_q_prefix(self):
        path = self._write('13371', manifest('13371', [item('13371')]))
        report = check.validate_school_manifest(path, receipts('13371', HASH))
        self.assertFalse(report['ok'])
        self.assertTrue(any('Q<digits>.json' in e for e in report['errors']))

    def test_rejects_top_level_qid_mismatch(self):
        path = self.root / 'Q13371.json'
        path.write_text(json.dumps(manifest('Q99999', [item('Q99999')])),
                        encoding='utf-8')
        report = check.validate_school_manifest(path, receipts('Q99999', HASH))
        self.assertFalse(report['ok'])
        self.assertTrue(any('top-level qid' in e for e in report['errors']))

    def test_rejects_item_qid_mismatch_and_bad_hash(self):
        path = self._write('Q13371', manifest('Q13371', [item('QB')]))
        report = check.validate_school_manifest(path, receipts('QB', HASH))
        self.assertFalse(report['ok'])
        self.assertTrue(any('qid' in e for e in report['errors']))

        bad = item('Q13372')
        bad['sha256'] = 'not-a-hash'
        bad['key'] = 'Q13372/not-a-hash.webp'
        path2 = self._write('Q13372', manifest('Q13372', [bad]))
        report2 = check.validate_school_manifest(path2, receipts('Q13372', 'not-a-hash'))
        self.assertFalse(report2['ok'])
        self.assertTrue(any('sha256' in e for e in report2['errors']))

    def test_formal_rejects_missing_receipt_but_preview_allows_pending(self):
        path = self._write('Q13371', manifest('Q13371', [item('Q13371')]))
        formal = check.validate_school_manifest(path, {})
        self.assertFalse(formal['ok'])
        self.assertTrue(any('audit receipt' in e for e in formal['errors']))

        preview = check.validate_school_manifest(path, {}, preview=True)
        self.assertTrue(preview['ok'], preview['errors'])

    def test_rejects_storage_key_mismatch_and_non_webp_suffix(self):
        bad = item('Q13371')
        bad['key'] = 'Q13371/other.webp'
        path = self._write('Q13371', manifest('Q13371', [bad]))
        report = check.validate_school_manifest(path, receipts('Q13371', HASH))
        self.assertFalse(report['ok'])
        self.assertTrue(any('storage key' in e for e in report['errors']))

        fake = item('Q13371')
        fake['key'] = 'Q13371/' + HASH + '.jpg'
        path2 = self._write('Q13371', manifest('Q13371', [fake]))
        report2 = check.validate_school_manifest(path2, receipts('Q13371', HASH))
        self.assertFalse(report2['ok'])
        self.assertTrue(any('not .webp' in e for e in report2['errors']))

    def test_rejects_unreviewed_in_formal_mode(self):
        path = self._write('Q13371', manifest('Q13371', [item('Q13371', reviewed=False)]))
        report = check.validate_school_manifest(path, receipts('Q13371', HASH))
        self.assertFalse(report['ok'])
        self.assertTrue(any('reviewed is not true' in e for e in report['errors']))

    def test_rejects_duplicate_item_pair(self):
        path = self._write('Q13371', manifest('Q13371', [item('Q13371'), item('Q13371')]))
        report = check.validate_school_manifest(path, receipts('Q13371', HASH))
        self.assertFalse(report['ok'])
        self.assertTrue(any('duplicate' in e for e in report['errors']))

    def test_count_mismatch_is_rejected(self):
        data = manifest('Q13371', [item('Q13371')])
        data['count'] = 2
        path = self._write('Q13371', data)
        report = check.validate_school_manifest(path, receipts('Q13371', HASH))
        self.assertFalse(report['ok'])
        self.assertTrue(any('count' in e for e in report['errors']))

    def test_legacy_array_only_eligible_for_q13371(self):
        self.assertTrue(check.legacy_array_eligible_q13371(
            [{'qid': 'Q13371'}, {'title': 'x.jpg'}], 'Q13371'))
        self.assertFalse(check.legacy_array_eligible_q13371([{'qid': 'QB'}], 'QB'))
        self.assertFalse(check.legacy_array_eligible_q13371(
            [{'qid': 'Q99999'}], 'Q13371'))

    def test_rejects_bad_filename_shape(self):
        for name in ('Q013371.json', 'Q13371.txt', 'Q13371.JSON', 'q13371.json'):
            path = self.root / name
            stem = name.split('.')[0]
            path.write_text(json.dumps({'version': check.SCHEMA_VERSION, 'qid': stem,
                                        'count': 0, 'items': []}), encoding='utf-8')
            report = check.validate_school_manifest(path, {}, preview=True)
            self.assertFalse(report['ok'], name)

    def test_load_receipt_set_last_record_wins(self):
        path = self.root / 'audit.jsonl'
        path.write_text(
            json.dumps({'qid': 'Q13371', 'sha256': HASH, 'decision': 'approved'}) + '\n' +
            json.dumps({'qid': 'Q13371', 'sha256': HASH, 'decision': 'rejected'}) + '\n',
            encoding='utf-8')
        self.assertEqual(check.load_receipt_set(path), set())

    def test_load_receipt_set_reads_jsonl_statuses(self):
        path = self.root / 'audit.jsonl'
        path.write_text(
            json.dumps({'qid': 'Q13371', 'sha256': HASH, 'decision': 'approved'}) + '\n' +
            json.dumps({'qid': 'QB', 'hash': 'x', 'status': 'rejected'}) + '\n',
            encoding='utf-8')
        loaded = check.load_receipt_set(path)
        self.assertEqual(loaded, {('Q13371', HASH)})


if __name__ == '__main__':
    unittest.main()
