"""Isolated offline tests for the Commons intake entry.

No network, model or production service is contacted; the API callable is mocked
and state lives in a temp directory.
"""
import json
import sys
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from PIL import Image

CAMPUS_DIR = Path(__file__).resolve().parents[1] / 'backend/pipelines/campus/collection'
sys.path.insert(0, str(CAMPUS_DIR))

import collector  # noqa: E402
import commons_intake as intake  # noqa: E402


def jpeg_bytes() -> bytes:
    image = Image.new('RGB', (24, 16), (120, 60, 40))
    buffer = BytesIO()
    image.save(buffer, format='JPEG', quality=88)
    return buffer.getvalue()


def raw_response() -> dict:
    return {'query': {'pages': {
        '1': {
            'title': 'File:Memorial Hall.jpg',
            'imageinfo': [{
                'mime': 'image/jpeg',
                'url': 'https://upload.wikimedia.org/wikipedia/commons/x/Memorial_Hall.jpg',
                'thumburl': 'https://thumb.wikimedia.org/wikipedia/commons/x/Memorial_Hall.jpg',
                'descriptionurl': 'https://commons.wikimedia.org/wiki/File:Memorial_Hall.jpg',
                'width': 2000, 'height': 1500, 'sha1': 'abc',
                'extmetadata': {
                    'Artist': {'value': '<a href="/wiki/User:X">Tester</a>'},
                    'LicenseShortName': {'value': 'CC BY-SA 4.0'},
                    'LicenseUrl': {'value': 'https://creativecommons.org/licenses/by-sa/4.0'},
                    'ImageDescription': {'value': '<p>Campus hall</p>'},
                    'Categories': {'value': 'Harvard Yard|Memorial Hall'},
                },
            }],
        },
        '2': {
            'title': 'File:Bad License.png',
            'imageinfo': [{
                'mime': 'image/png',
                'url': 'https://upload.wikimedia.org/x/Bad.png',
                'extmetadata': {
                    'Artist': {'value': 'X'},
                    'LicenseShortName': {'value': 'All Rights Reserved'},
                    'LicenseUrl': {'value': ''},
                },
            }],
        },
        '3': {
            'title': 'File:Animated.gif',
            'imageinfo': [{'mime': 'image/gif'}],
        },
    }}}


SCHOOL = {'qid': 'QA', 'name': 'School A', 'commonsCategory': 'Campus of School A'}


class CommonsIntakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_fetch_filters_validates_and_writes_links_and_manifest(self):
        calls = {'n': 0}

        def mock_fetcher(category: str) -> dict:
            calls['n'] += 1
            return raw_response()

        summary = intake.run_fetch([SCHOOL], self.root, mock_fetcher, 10, None, gap=0)
        self.assertEqual(summary['ok'], {'QA': 1})
        self.assertEqual(summary['errors'], {})

        titles = json.loads((self.root / 'QA-links.json').read_text(encoding='utf-8'))
        self.assertEqual(titles, ['File:Memorial Hall.jpg'])

        manifest = json.loads((self.root / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(len(manifest), 1)
        entry = manifest[0]['links'][0]
        self.assertEqual(entry['author'], 'Tester')
        self.assertEqual(entry['description'], 'Campus hall')
        # source is the HTML description page; bytes URL is the thumb/original.
        self.assertEqual(entry['source'],
                         'https://commons.wikimedia.org/wiki/File:Memorial_Hall.jpg')
        self.assertEqual(entry['originalUrl'],
                         'https://upload.wikimedia.org/wikipedia/commons/x/Memorial_Hall.jpg')
        self.assertEqual(entry['url'],
                         'https://thumb.wikimedia.org/wikipedia/commons/x/Memorial_Hall.jpg')
        self.assertIn('Memorial Hall', entry['categories'])
        self.assertEqual(entry['license'], 'CC BY-SA 4.0')

        # Raw response cached; a second fetch must not call the API again.
        intake.run_fetch([SCHOOL], self.root, mock_fetcher, 10, None, gap=0)
        self.assertEqual(calls['n'], 1)

    def test_import_uses_indices_object_and_links_hash(self):
        def mock_fetcher(category: str) -> dict:
            return raw_response()

        intake.run_fetch([SCHOOL], self.root, mock_fetcher, 10, None, gap=0)
        titles = ['File:Memorial Hall.jpg']
        links_hash = intake._links_hash(titles)
        discovery = {'QA': {'indices': [0], 'linksHash': links_hash,
                            'promptHash': 'p', 'categories': ['Yard']}}
        (self.root / 'discovery.json').write_text(
            json.dumps(discovery), encoding='utf-8')
        summary = intake.run_import(self.root, self.root / 'discovery.json', 10, None)
        self.assertEqual(summary['imported'], {'QA': 1})
        self.assertEqual(summary['skipped'], {})

        rows = json.loads((self.root / 'candidates' / 'QA.json').read_text(encoding='utf-8'))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['qid'], 'QA')
        self.assertEqual(rows[0]['id'], 0)
        self.assertEqual(rows[0]['status'], 'discovered')

    def test_import_rejects_links_hash_mismatch(self):
        def mock_fetcher(category: str) -> dict:
            return raw_response()

        intake.run_fetch([SCHOOL], self.root, mock_fetcher, 10, None, gap=0)
        discovery = {'QA': {'indices': [0], 'linksHash': 'stale', 'promptHash': 'p'}}
        (self.root / 'discovery.json').write_text(
            json.dumps(discovery), encoding='utf-8')
        summary = intake.run_import(self.root, self.root / 'discovery.json', 10, None)
        self.assertEqual(summary['imported'], {})
        self.assertEqual(summary['skipped']['QA'], 'links-hash-mismatch')

    def test_import_reuses_cached_source_and_derives(self):
        def mock_fetcher(category: str) -> dict:
            return raw_response()

        intake.run_fetch([SCHOOL], self.root, mock_fetcher, 10, None, gap=0)
        (self.root / 'QA-0.source').write_bytes(jpeg_bytes())
        titles = ['File:Memorial Hall.jpg']
        discovery = {'QA': {'indices': [0], 'linksHash': intake._links_hash(titles)}}
        (self.root / 'discovery.json').write_text(
            json.dumps(discovery), encoding='utf-8')
        intake.run_import(self.root, self.root / 'discovery.json', 10, None)
        rows = json.loads((self.root / 'candidates' / 'QA.json').read_text(encoding='utf-8'))
        self.assertEqual(rows[0]['status'], 'derived')
        self.assertTrue(rows[0]['hash'])
        derivatives = list((self.root / 'derivatives').glob('*.webp'))
        self.assertTrue(derivatives)

    def test_parse_rejects_unsupported_mime_and_bad_license(self):
        entries = intake.parse_response(raw_response(), 10)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['title'], 'File:Memorial Hall.jpg')


if __name__ == '__main__':
    unittest.main()
