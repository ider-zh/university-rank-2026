import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.status import metrics
from infra.exchange.bundle import digest, encode, transfer
from infra.exchange.status import accept_status, confirm_status, freeze_status, status_receiver


class OfflineStatus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.sender, self.receiver = base / "sender", base / "receiver"
        self.outbox = self.sender / "status"
        self.pending = self.outbox / "pending"
        self.pending.mkdir(parents=True)
        self.root = self.receiver / "sealed"
        self.db = self.receiver / "isolated.sqlite"
        self.reader = status_receiver(self.receiver, self.root, "pipeline")
        self.reader.initialize("collector")
        self.items = [metrics.event("pipeline", "heartbeat", "sample", at=1735747199, active=1, backlog=2),
                      metrics.event("pipeline", "task", "sample", at=1735747200, ok=True),
                      metrics.event("pipeline", "output", "sample", at=1735747200, action="added", count=3),
                      metrics.event("pipeline", "usage", "sample", at=1735747200, tokens=4)]
        for item in self.items:
            self.file(item).write_bytes(encode(item) + b"\n")
        self.batch = self.freeze()
        if shutil.which("rsync"):
            transfer(self.sender, self.receiver, self.batch.id)
        else:
            shutil.copytree(self.sender / "exchange/outgoing" / self.batch.id,
                            self.receiver / "exchange/incoming" / self.batch.id)
        self.reply = self.sender / "exchange/incoming" / (self.batch.id + ".status.json")
        self.reply.parent.mkdir(parents=True)

    def file(self, item):
        return self.pending / f"pipeline.{item['kind']}.{item['id']}.json"

    def freeze(self):
        return freeze_status(self.sender, self.outbox, "pipeline", first=1, last=1, version="batch-1",
                             withdrawal=0, commit="1" * 40, upstream="2" * 64, created="2025-01-02T00:00:01+08:00")

    def replay(self):
        return accept_status(self.receiver, self.root, "pipeline", self.batch.id, 1, self.db)

    def confirm(self):
        confirm_status(self.sender, self.outbox, self.batch.id)

    def test_partial_history_and_ack_recovery(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            metrics.record(db, self.items[0])
        result = json.loads(self.replay().read_bytes())
        self.assertEqual(result["events"][self.file(self.items[0]).name]["status"], "duplicate")
        self.assertEqual(result["events"][self.file(self.items[1]).name]["status"], "accepted")
        with self.assertRaises(FileNotFoundError):
            self.confirm()
        shutil.copyfile(self.replay(), self.reply)
        self.confirm()
        self.confirm()
        self.assertIsNone(self.freeze())
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 4)
        for source in self.pending.iterdir():
            ack = json.loads((self.outbox / "ack" / source.name).read_bytes())
            self.assertEqual(ack, dict(status="duplicate", sha256=digest(source.read_bytes())))

    def test_wrong_digest_or_incomplete_receipt_never_confirms(self):
        raw = self.replay().read_bytes()
        for mode in ("missing", "digest", "batch", "rejected"):
            record = json.loads(raw)
            events = record["events"]
            name = sorted(events)[-1]
            if mode == "missing":
                del events[name]
            elif mode == "digest":
                events[name]["sha256"] = digest((self.pending / name).read_bytes().rstrip())
            elif mode == "batch":
                record["receipt"]["batch"] = "0" * 64
            else:
                events[name]["status"] = "rejected"
            self.reply.write_bytes(encode(record))
            with self.assertRaises(ValueError):
                self.confirm()
            self.assertFalse((self.outbox / "ack").exists())

    def test_same_key_changed_payload_or_time_rolls_back_batch(self):
        for i, changes in enumerate((dict(tokens=99), dict(at=1735747201))):
            self.db = self.root / f"history{i}.sqlite"
            with closing(sqlite3.connect(self.db)) as db, db:
                metrics.record(db, self.items[-1] | changes)
            with self.assertRaises(ValueError):
                self.replay()
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0], 1)
            self.assertEqual(self.reader.state().sequence, 0)
            self.assertFalse((self.receiver / "exchange/ack").exists())

    def test_offline_replay_after_database_restore(self):
        self.replay()
        self.db = self.root / "restored.sqlite"
        self.replay()
        with closing(sqlite3.connect(self.db)) as db:
            recovered = [json.loads(raw) for raw, in db.execute("SELECT data FROM events")]
        self.assertCountEqual(recovered, self.items)
        self.assertEqual(self.reader.state().sequence, 1)
