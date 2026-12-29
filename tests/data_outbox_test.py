import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from backend.pipelines import outbox
from backend.status.metrics import event


class DeliveryTest(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        env = mock.patch.dict(os.environ, STATUS_ENABLED="1", STATUS_OUTBOX=directory.name)
        env.start()
        self.addCleanup(env.stop)
        self.item = event("gaokao", "output", "batch:province", at=1735747199,
                          action="added", count=12)

    def test_replay_over_beijing_midnight(self):
        self.assertTrue(outbox.enqueue(self.item))
        path, = (self.root / "pending").iterdir()
        original = path.read_bytes()
        self.assertTrue(original.endswith(b"\n"))
        self.assertEqual(json.loads(original), self.item)
        retry = {**self.item, "at": self.item["at"] + 1}
        self.assertTrue(outbox.enqueue(retry))
        self.assertFalse(outbox.enqueue({**retry, "count": 3}))
        self.assertEqual(path.read_bytes(), original)
        ack = self.root / "ack" / path.name
        ack.parent.mkdir()
        ack.write_text(json.dumps(dict(status="accepted", sha256="0" * 64)))
        self.assertFalse(outbox.enqueue(retry))
        self.assertTrue(path.exists())
        ack.write_text(json.dumps(dict(status="duplicate", sha256=hashlib.sha256(original).hexdigest())))
        self.assertTrue(outbox.enqueue(retry))
        self.assertTrue(outbox.enqueue(retry))
        self.assertFalse(path.exists())
        self.assertEqual((self.root / "sent" / path.name).read_bytes(), original)

    def test_no_invalid_or_disabled_send(self):
        self.assertFalse(outbox.enqueue({**self.item, "count": 0}))
        with mock.patch.dict(os.environ, STATUS_ENABLED="0"):
            self.assertFalse(outbox.enqueue(self.item))
        self.assertFalse(list(self.root.iterdir()))
        (self.root / "pending").touch()
        self.assertFalse(outbox.enqueue(self.item))
