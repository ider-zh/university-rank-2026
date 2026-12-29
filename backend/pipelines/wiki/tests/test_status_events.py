"""Wiki v1 status event contract tests (offline local receiver)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from backend.pipelines.wiki.status_events import Emitter, build_event, validate_event


class StatusEventTests(unittest.TestCase):
    def test_heartbeat_event_shape_and_digest(self):
        event = build_event("heartbeat", "hb:1:2", at=1700000000, active=1, backlog=2)
        self.assertEqual(event["v"], 1)
        self.assertEqual(event["module"], "wiki")
        self.assertEqual(len(event["id"]), 64)
        validate_event(event, now=1700000001)

    def test_rejects_extra_and_private_fields(self):
        with self.assertRaises(ValueError):
            build_event("heartbeat", "x", at=1700000000, active=1, backlog=2, qid="Q1")
        with self.assertRaises(ValueError):
            build_event("task", "x", at=1700000000, ok=True, tokens=3)

    def test_output_action_and_count(self):
        event = build_event("output", "o:Q1001", at=1700000000, action="added", count=5)
        self.assertEqual(event["action"], "added")
        validate_event(event, now=1700000001)
        with self.assertRaises(ValueError):
            build_event("output", "o", at=1700000000, action="updated", count=0)

    def test_local_receiver_deduplicates(self):
        tmp = Path(tempfile.mkdtemp())
        emitter = Emitter("local", db_path=tmp / "events.db",
                          event_log_path=tmp / "events.jsonl")
        first = emitter.output("added", 3, "stable:1")
        second = emitter.output("added", 3, "stable:1")
        self.assertEqual(first, "accepted")
        self.assertEqual(second, "duplicate")
        self.assertEqual(emitter.counts["accepted"], 1)
        self.assertTrue((tmp / "events.jsonl").is_file())

    def test_disabled_transport_is_noop(self):
        emitter = Emitter("disabled")
        self.assertEqual(emitter.heartbeat(0, 0), "disabled")
        self.assertEqual(emitter.flush(), {"disabled": 1})


if __name__ == "__main__":
    unittest.main()
