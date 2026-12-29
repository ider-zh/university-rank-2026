"""Item 108. Only synthetic events enter the isolated local receiver."""
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from backend.pipelines.wiki.validate import REPORTS
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from jsonschema import Draft7Validator

try:
    from backend.status import metrics
except ImportError:
    metrics = None


BASE = {"v", "module", "kind", "id", "at"}
FIELDS = {
    "heartbeat": {"active": 1, "backlog": 0},
    "task": {"ok": True},
    "usage": {"tokens": 7},
    "output": {"action": "added", "count": 2},
}
ROOT = Path(__file__).resolve().parents[1]


def digest(key):
    return hashlib.sha256(str(key).encode("utf-8")).hexdigest()


def validator():
    schema = Path(metrics.__file__).resolve().parents[2] / "contracts/status-v1.json"
    return Draft7Validator(json.loads(schema.read_bytes()))


def examples():
    for kind, fields in FIELDS.items():
        yield kind, fields
    yield "output", {"action": "updated"}


@unittest.skipIf(metrics is None, "set PYTHONPATH to Jack status v1")
class PrivacyTests(unittest.TestCase):
    def test_exact_fields_digest_and_retries(self):
        from backend.pipelines.wiki.pilot.status import wire
        schema = validator()
        key = "synthetic/校名/PRIVATE-EXAMPLE"
        for kind, fields in examples():
            with self.subTest(kind=kind, batch="count" in fields):
                e = metrics.event("wiki", kind, key, at=123, **fields)
                self.assertEqual(set(e), BASE | set(fields))
                schema.validate(e)
                self.assertEqual(e["id"], digest(key))
                self.assertRegex(e["id"], r"^[a-f0-9]{64}$")
                raw = wire(e, 123)
                self.assertNotIn(b"PRIVATE-EXAMPLE", raw)
                self.assertLessEqual(len(raw), 1024)
                self.assertEqual(raw, wire(metrics.event("wiki", kind, key, at=123, **fields), 124))
                self.assertNotEqual(e["id"], metrics.event("wiki", kind, key+"2", **fields)["id"])

    def test_reject_sensitive_fields_and_values(self):
        from backend.pipelines.wiki.pilot.status import wire
        private = "synthetic-private-content"
        for kind, fields in examples():
            e = metrics.event("wiki", kind, "example", at=123, **fields)
            for key in ("qid", "title", "session_id", "user", "url", "host", "api_key",
                        "authorization", "prompt", "response", "body", "quote", "error", "path"):
                with self.subTest(kind=kind, key=key), self.assertRaises(ValueError):
                    wire(dict(e, **{key: private}), 123)
            for key in set(fields) | {"v", "at", "id", "kind", "module"}:
                with self.subTest(kind=kind, key=key), self.assertRaises((ValueError, KeyError)):
                    wire(dict(e, **{key: private}), 123)
            for bad in (private, "a"*63, "a"*65, "A"*64, "g"*64, "a"*63+"\n"):
                with self.assertRaises(ValueError):
                    wire(dict(e, id=bad), 123)
            for key in fields:
                if key == "count":
                    continue
                with self.assertRaises((ValueError, KeyError)):
                    wire({k: v for k, v in e.items() if k != key}, 123)
            with self.assertRaises(ValueError):
                wire(dict(e, module="pipeline"), 123)

    def test_receiver_byte_boundary(self):
        from backend.pipelines.wiki.pilot.status import wire
        # JSON trailing spaces isolate the byte cap from field validation.
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, STATUS_DB=str(Path(tmp)/"events.db"), HOME=tmp, USERPROFILE=tmp, PYTHONUTF8="1", STATUS_ENABLED="0")
            env.pop("STATUS_SSH", None)
            for kind, fields in FIELDS.items():
                raw = wire(metrics.event("wiki", kind, "boundary", at=123, **fields), 123)
                for size in (1025, 1024):
                    with self.subTest(kind=kind, size=size):
                        proc = subprocess.run([sys.executable, "-B", metrics.__file__], input=raw.ljust(size),
                                              capture_output=True, env=env, timeout=10)
                        if size == 1024:
                            self.assertEqual(proc.returncode, 0)
                            self.assertEqual(proc.stdout.strip(), b"accepted")
                        else:
                            self.assertNotEqual(proc.returncode, 0)
                            self.assertEqual(proc.stdout, b"")

    def test_sender_byte_boundary(self):
        from backend.pipelines.wiki.pilot.status import wire
        # The strict v1 fields cannot naturally fill 1024 bytes. Simulate serializer padding.
        for kind, fields in FIELDS.items():
            e = metrics.event("wiki", kind, "boundary", at=123, **fields)
            raw = wire(e, 123).decode()
            with patch("backend.pipelines.wiki.pilot.status.json") as serializer:
                serializer.dumps.return_value = raw.ljust(1024)
                self.assertEqual(len(wire(e, 123)), 1024)
                serializer.dumps.return_value = raw.ljust(1025)
                with self.assertRaises(ValueError):
                    wire(e, 123)


def retained_summary(outbox, receipts):
    """Read the sealed pilot locally. Never send events or return payloads or IDs."""
    from backend.pipelines.wiki.pilot.status import wire
    from backend.pipelines.wiki.pilot.receipts import summarize
    report = REPORTS/"pilot-31"
    batch = json.loads((report/"proof.json").read_bytes())["manifest"]["run_id"]
    counts = json.loads((report/"status-summary.json").read_bytes())
    calls = json.loads((report/"bindings.json").read_bytes())["calls"]
    roster = json.loads((ROOT/"pilot/roster.json").read_bytes())
    expected = {}
    for row in roster:
        for task in ("facts", "tags"):
            expected["task", digest(f"{batch}:{row['qid']}:{task}")] = dict(ok=True)
    for c in calls:
        if not c.get("historical"):
            expected["usage", digest(c["call_id"])] = dict(
                at=c["ended_ms"]//1000, tokens=c["tokens"]["input"]+c["tokens"]["output"])
    for at in counts["heartbeat_times"]:
        expected["heartbeat", digest(at)] = dict(at=at)

    lines = outbox.read_bytes().splitlines()
    events = [json.loads(line) for line in lines]
    samples = outbox.with_name("heartbeat.jsonl").read_bytes().splitlines()
    if (any(len(line) > 1024 for line in samples)
            or [json.loads(line) for line in samples] != [e for e in events if e["kind"] == "heartbeat"]):
        raise ValueError("heartbeat sample mismatch")
    days = {datetime.fromtimestamp(e["at"], timezone(timedelta(hours=8))).date().isoformat()
            for e in events if e["kind"] == "output"}
    for day in days:
        for partition, count in counts["changes"].items():
            expected["output", digest(f"{day}:{batch}:{partition}:added")] = dict(action="added", count=count)
    schema = validator()
    now = int(time.time())
    for line, e in zip(lines, events):
        kind = e["kind"]
        if (len(line) > 1024 or wire(e, now) != line or not schema.is_valid(e)
                or set(e) != BASE | set(FIELDS[kind])):
            raise ValueError("invalid event")
        match = expected.pop((kind, e["id"]))
        if any(e[k] != v for k, v in match.items()):
            raise ValueError("event source mismatch")
    if expected or Counter(e["kind"] for e in events) != counts["events"]:
        raise ValueError("incomplete event set")
    summary = summarize(events, receipts)
    if summary != json.loads((report/"receipts.json").read_bytes()):
        raise ValueError("receipt mismatch")
    return {"checked": len(lines), "max_bytes": max(map(len, lines)), "receipts": summary}


@unittest.skipUnless(os.getenv("WIKI_AUDIT_OUTBOX"), "optional private local outbox")
class RetainedTests(unittest.TestCase):
    def test_retained_pilot_privacy(self):
        try:
            result = retained_summary(Path(os.environ["WIKI_AUDIT_OUTBOX"]),
                                      Path(os.environ["UNIRANK_DATA_ROOT"])/"wiki-receipts")
        except Exception:
            # Suppress all payloads, local paths and identifiers even on failure.
            raise AssertionError("local privacy audit failed") from None
        print(json.dumps(result, sort_keys=True))
