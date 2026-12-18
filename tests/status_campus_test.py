import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend' / 'status'))
import campus


def record(sha, result, started, ms=0):
    return {'sha256': sha, 'result': result, 'started': started, 'ms': ms}


class CampusSnapshot(unittest.TestCase):
    def test_midnight_rollover(self):
        midnight = 86400 - 28800
        self.assertEqual(campus.midnight(midnight), midnight)

    def test_inventory_baseline_adds_and_updates(self):
        now = int(datetime.datetime.fromisoformat('2026-12-18T12:00:00+08:00').timestamp())
        old = record('a' * 64, {'v': 1}, '2026-12-17T08:00:00+0800')
        newer = record('a' * 64, {'v': 2}, '2026-12-18T09:00:00+0800')
        other = record('b' * 64, {'v': 1}, '2026-12-18T09:05:00+0800')
        first = campus.inventory([old], now)
        self.assertEqual((first['total'], first['added'], first['updated']), (1, 0, 0))
        second = campus.inventory([old, newer, other], now)
        self.assertEqual((second['total'], second['added'], second['updated']), (2, 1, 1))
        replay = campus.inventory([old, newer, other], now)
        self.assertEqual((replay['added'], replay['updated']), (1, 1))

    def test_collect_missing_logs_are_empty(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = campus.collect(directory, now=int(datetime.datetime(2026, 12, 18, 12).timestamp()))
            self.assertEqual(snapshot['total'], 0)
            self.assertIsNone(snapshot['start'])
            self.assertIsNone(snapshot['last'])

    def test_collect_reads_jsonl_logs(self):
        with tempfile.TemporaryDirectory() as directory:
            logs = [
                ('ratings.jsonl', record('c' * 64, {'theme': 20}, '2026-12-18T10:00:00+0800')),
                ('verified.jsonl', record('d' * 64, {'objects': 'wall'}, '2026-12-18T10:05:00+0800')),
            ]
            for name, item in logs:
                (Path(directory) / name).write_text(json.dumps(item) + '\n', encoding='utf-8')
            snapshot = campus.collect(directory, now=int(datetime.datetime(2026, 12, 18, 12).timestamp()))
            self.assertEqual(snapshot['total'], 2)
            self.assertEqual(snapshot['added'], 2)

    def test_collect_skips_records_without_hash_or_result(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'gallery.jsonl').write_text(
                json.dumps({'sha256': None, 'result': {'x': 1}, 'started': '2026-12-18T10:00:00+0800'}) + '\n'
                + json.dumps({'sha256': 'e' * 64, 'result': None, 'started': '2026-12-18T10:01:00+0800'}) + '\n',
                encoding='utf-8')
            snapshot = campus.collect(directory, now=int(datetime.datetime(2026, 12, 18, 12).timestamp()))
            self.assertEqual(snapshot['total'], 0)


if __name__ == '__main__':
    unittest.main()
