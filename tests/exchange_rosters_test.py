import gzip
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(os.name == "posix" and shutil.which("rsync"), "requires Linux roster host")
class RosterInstallation(unittest.TestCase):
    def test_verified_roster_is_pinned_across_failure_and_retry(self):
        from backend.ranking.rosters import roster_client as rc
        from infra.exchange.bundle import transfer
        from infra.exchange.rosters import freeze_rosters, roster_receiver

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        source, sender, receiver = base / "snapshot", base / "ranking", base / "online"
        root = receiver / "rosters"
        (source / "inputs").mkdir(parents=True)
        ids = ["Q1"]
        files = {
            "seeds.gz": gzip.compress(b'{"qid":"Q1","aliases":["One"]}\n', mtime=0),
            "inputs/approved.json": b'{"universities":[{"id":"Q1"}]}',
            "refresh.json": b'["Q1"]',
        }

        def prepare(n):
            for filename, content in files.items():
                (source / filename).write_bytes(content)
            period = dict(file="seeds.gz", count=1, qidDigest=rc.membership(ids), refreshFile="refresh.json",
                          refreshDigest=rc.membership(ids), refreshCount=1)
            manifest = dict(schema="unirank-rosters-v1", approvedDigest=rc.membership(ids),
                            university_seeds={"2000-01-01": period},
                            files={name: rc.digest(data) for name, data in files.items()})
            raw = json.dumps(manifest, sort_keys=True).encode()
            (source / "manifest.json").write_bytes(raw)
            pin = rc.digest(raw)
            batch = freeze_rosters(sender, source, pin, commit="2" * 40, upstream="3" * 64,
                                   created="2026-12-01T12:00:00+00:00", first=n, last=n, rows=1, withdrawal=0)
            return pin, batch.id

        first, key = prepare(1)
        reader = roster_receiver(receiver, root, first)
        reader.initialize("reader")
        transfer(sender, receiver, key)
        reader.receive(key, 1)
        self.assertFalse((root / "current").exists())
        reader.activate(first, reader.state())
        self.assertEqual(rc.research_catalog(root), {"Q1": {"One"}})
        self.assertEqual((root / "current/inputs/approved.json").read_bytes(), files["inputs/approved.json"])

        files["seeds.gz"] = gzip.compress(b'{"qid":"Q1","aliases":["New"]}\n', mtime=0)
        second, key = prepare(2)
        transfer(sender, receiver, key)
        with self.assertRaises(ValueError):
            reader.receive(key, 1)
        reader = roster_receiver(receiver, root, second)
        (receiver / "exchange/incoming" / key / "payload/seeds.gz").write_bytes(b"partial")
        with self.assertRaises(ValueError):
            reader.receive(key, 1)
        self.assertEqual(rc.research_catalog(root), {"Q1": {"One"}})
        self.assertEqual(transfer(sender, receiver, key), ["payload/seeds.gz"])
        reader.receive(key, 1)
        self.assertEqual(rc.read_bundle(root)[0].name, first)
        reader.activate(second, reader.state())
        self.assertEqual(rc.research_catalog(root), {"Q1": {"New"}})

        files["refresh.json"] = b'["Q2"]'
        bad, key = prepare(3)
        transfer(sender, receiver, key)
        with self.assertRaises(ValueError):
            roster_receiver(receiver, root, bad).receive(key, 1)
        self.assertEqual(rc.read_bundle(root)[0].name, second)
        self.assertEqual(reader.state().sequence, 2)
