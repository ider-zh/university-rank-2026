"""Offline tests for the pipeline status integration (v1, 3402663 contract).

Run: python -m unittest discover -s tests -p 'status*_test.py' -v
All fixtures are local; the reporter runs in dry-run mode unless a test opts
into shipping, and the 1024-byte / accepted / duplicate / verified receiver
boundaries are exercised via subprocesses pointed at a temporary HOME.
"""

import datetime
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from backend.status import metrics  # noqa: E402
from pipeline import status, runner, tasks  # noqa: E402

MODULE = "pipeline"
NOW = 1_000_000_000  # a fixed past second, far below the local clock


def dumps(item):
    return json.dumps(item, separators=(",", ":"), ensure_ascii=True)


def utc_ts(y, m, d, hh, mm, ss):
    return int(datetime.datetime(y, m, d, hh, mm, ss,
                                 tzinfo=datetime.timezone.utc).timestamp())


class EventShapeTests(unittest.TestCase):
    def test_event_exact_field_set_per_kind(self):
        cases = [
            (status.heartbeat_event(active=1, backlog=2, now=NOW),
             {"v", "module", "kind", "id", "at", "active", "backlog"}),
            (status.task_event("b", "t", True, at=NOW),
             {"v", "module", "kind", "id", "at", "ok"}),
            (status.usage_event("c", 75, at=NOW),
             {"v", "module", "kind", "id", "at", "tokens"}),
            (status.output_event("r:q", "added", at=NOW),
             {"v", "module", "kind", "id", "at", "action"}),
            (status.output_event("r:q", "updated", at=NOW, count=17),
             {"v", "module", "kind", "id", "at", "action", "count"}),
        ]
        for e, fields in cases:
            self.assertEqual(set(e), fields)
            self.assertEqual(e["v"], 1)
            self.assertEqual(e["module"], MODULE)
            self.assertIsInstance(e["at"], int)
            metrics.validate(e, NOW)  # must not raise

    def test_id_is_lowercase_sha256_of_stable_id(self):
        import hashlib
        e = status.task_event("us-edu-item105-ipeds", "import", True, at=NOW)
        self.assertEqual(e["id"], hashlib.sha256(
            b"us-edu-item105-ipeds:import").hexdigest())
        self.assertEqual(len(e["id"]), 64)
        self.assertTrue(set(e["id"]) <= set("0123456789abcdef"))

    def test_unknown_field_rejected(self):
        e = dict(status.task_event("b", "t", True, at=NOW), detail="extra")
        with self.assertRaises(ValueError):
            metrics.validate(e, NOW)

    def test_mixed_kind_field_rejected(self):
        with self.assertRaises(ValueError):
            metrics.validate({**status.heartbeat_event(now=NOW), "tokens": 1}, NOW)
        with self.assertRaises(ValueError):
            metrics.validate({**status.task_event("b", "t", True, at=NOW),
                              "action": "added"}, NOW)

    def test_wrong_version_or_module_rejected(self):
        e = status.task_event("b", "t", True, at=NOW)
        with self.assertRaises(ValueError):
            metrics.validate({**e, "v": 2}, NOW)
        with self.assertRaises(ValueError):
            metrics.validate({**e, "module": "news"}, NOW)  # snapshot mode


class AtAndDomainTests(unittest.TestCase):
    def test_at_must_be_int_and_not_future(self):
        e = status.task_event("b", "t", True, at=NOW)
        with sqlite3.connect(":memory:") as conn:
            self.assertEqual(metrics.record(conn, e, now=NOW), 1)
        with self.assertRaises(ValueError):
            metrics.validate({**e, "at": NOW + 1}, NOW)
        with self.assertRaises(ValueError):
            metrics.validate({**e, "at": 0}, NOW)
        with self.assertRaises(ValueError):
            metrics.validate({**e, "at": "100"}, NOW)
        with self.assertRaises(ValueError):
            metrics.validate({**e, "at": 100.5}, NOW)

    def test_kind_value_domains(self):
        for bad in (-1, 10**9 + 1, "1", 1.5):
            with self.assertRaises(ValueError):
                metrics.validate(status.heartbeat_event(active=bad, backlog=0, now=NOW), NOW)
            with self.assertRaises(ValueError):
                metrics.validate(status.heartbeat_event(active=0, backlog=bad, now=NOW), NOW)
        for bad in (1, 0, "true", None):
            with self.assertRaises(ValueError):
                metrics.validate({**status.task_event("b", "t", True, at=NOW),
                                  "ok": bad}, NOW)
        for bad in (-1, 10**9 + 1, "5"):
            with self.assertRaises(ValueError):
                metrics.validate(status.usage_event("c", bad, at=NOW), NOW)
        with self.assertRaises(ValueError):
            metrics.validate(status.output_event("r:q", "deleted", at=NOW), NOW)
        metrics.validate(status.output_event("r:q", "updated", at=NOW), NOW)

    def test_output_count_boundaries(self):
        # count is optional and must be an int in 1..1000000 when present.
        for bad in (0, -1, 1_000_001, "5", 1.5):
            with self.assertRaises(ValueError):
                metrics.validate(status.output_event("r:q", "added", at=NOW, count=bad), NOW)
        for good in (1, 1_000_000):
            metrics.validate(status.output_event("r:q", "added", at=NOW, count=good), NOW)


class DedupAndDayTests(unittest.TestCase):
    def test_same_stable_id_same_id_and_no_double_count(self):
        e1 = status.task_event("us-edu-item105-ipeds", "import", True, at=NOW)
        e2 = status.task_event("us-edu-item105-ipeds", "import", False, at=NOW + 5)
        self.assertEqual(e1["id"], e2["id"])
        with sqlite3.connect(":memory:") as conn:
            self.assertEqual(metrics.record(conn, e1, now=NOW + 100), 1)
            self.assertEqual(metrics.record(conn, e1, now=NOW + 100), 0)
            self.assertEqual(metrics.record(conn, e2, now=NOW + 100), 0)

    def test_aggregated_output_retry_idempotent(self):
        a = status.aggregated_output("us-edu-item105-ipeds", "all", "added", 350, commit_s=NOW)
        b = status.aggregated_output("us-edu-item105-ipeds", "all", "added", 350, commit_s=NOW)
        self.assertEqual(a["id"], b["id"])  # same day:batch:partition:action
        self.assertEqual(a["count"], 350)
        with sqlite3.connect(":memory:") as conn:
            self.assertEqual(metrics.record(conn, a, now=NOW + 100), 1)
            self.assertEqual(metrics.record(conn, b, now=NOW + 100), 0)

    def test_beijing_cross_day_cut(self):
        before = utc_ts(2026, 11, 2, 15, 59, 59)
        boundary = utc_ts(2026, 11, 2, 16, 0, 0)
        self.assertEqual(status.beijing_day(before), "2026-11-02")
        self.assertEqual(status.beijing_day(boundary), "2026-11-03")
        self.assertNotEqual(status.beijing_day(before), status.beijing_day(boundary))

    def test_aggregated_output_cross_day_split(self):
        # same batch/partition/action committed on two different Beijing days
        # must produce two distinct stable ids (never mixed into one event).
        day1 = utc_ts(2026, 11, 2, 15, 59, 59)   # Beijing 2026-11-02
        day2 = utc_ts(2026, 11, 2, 16, 0, 0)     # Beijing 2026-11-03
        e1 = status.aggregated_output("b", "p", "added", 5, commit_s=day1)
        e2 = status.aggregated_output("b", "p", "added", 7, commit_s=day2)
        self.assertNotEqual(e1["id"], e2["id"])
        # day prefixes differ and match the commit second's Beijing day
        self.assertEqual(status.beijing_day(e1["at"]), "2026-11-02")
        self.assertEqual(status.beijing_day(e2["at"]), "2026-11-03")
        self.assertEqual(e1["at"], day1)
        self.assertEqual(e2["at"], day2)


class ReporterBehaviorTests(unittest.TestCase):
    def test_encode_rejects_over_1024_bytes(self):
        rep = status.Reporter(min_interval=0.0)
        item = {"v": 1, "module": MODULE, "kind": "task",
                "id": "a" * 64, "at": NOW, "ok": True, "detail": "x" * 2000}
        with self.assertRaises(ValueError):
            rep.send(item)

    def test_at_not_future(self):
        self.assertTrue(status.at_not_future(NOW))
        self.assertTrue(status.at_not_future(int(time.time())))
        self.assertFalse(status.at_not_future(int(time.time()) + 1000))
        self.assertFalse(status.at_not_future("100"))
        self.assertFalse(status.at_not_future(0))

    def test_rate_limit_at_most_one_per_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "events.jsonl")
            rep = status.Reporter(dry_run_path=path, min_interval=0.2)
            start = time.monotonic()
            for i in range(4):
                rep.send(status.task_event("b", f"t{i}", True, at=NOW))
            self.assertTrue(rep.wait_idle(timeout=5))
            elapsed = time.monotonic() - start
            # 4 sends serialised with >=0.2s gaps -> >=0.6s wall time
            self.assertGreaterEqual(elapsed, 0.55)

    def test_heartbeat_priority_over_normal(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "events.jsonl")
            rep = status.Reporter(dry_run_path=path, min_interval=0.5)
            rep.send(status.task_event("b", "t", True, at=NOW),
                     priority=status.PRIO_NORMAL)
            rep.send(status.heartbeat_event(now=NOW),
                     priority=status.PRIO_HEARTBEAT)
            self.assertTrue(rep.wait_idle(timeout=5))
            lines = [json.loads(l) for l in Path(path).read_text().splitlines()]
            self.assertEqual([e["kind"] for e in lines][0], "heartbeat")

    def test_shipping_failure_keeps_event_and_backs_off(self):
        captured = {}

        def fake_run(args, **kwargs):
            captured["input"] = kwargs.get("input")
            raise RuntimeError("ssh down")

        rep = status.Reporter(min_interval=0.0)
        with mock.patch.object(status.subprocess, "run", side_effect=fake_run):
            with mock.patch.dict(os.environ, {"STATUS_ENABLED": "1",
                                              "STATUS_SSH": "collector-alias"}):
                item = status.task_event("b", "t", True, at=NOW)
                rep.send(item)
                self.assertTrue(rep.wait_idle(timeout=5))
        self.assertEqual(rep.errors, 1)
        self.assertEqual(rep.shipped, 0)
        sent = json.loads(captured["input"])
        self.assertEqual(sent["id"], item["id"])
        self.assertEqual(sent["at"], item["at"])
        self.assertGreater(rep._backoff, 0)  # exponential backoff engaged

    def test_runner_result_unaffected_by_report_failure(self):
        with mock.patch.object(status.subprocess, "run",
                               side_effect=RuntimeError("down")):
            with mock.patch.dict(os.environ, {"STATUS_ENABLED": "1",
                                              "STATUS_SSH": "collector-alias"}):
                rep = status.Reporter(min_interval=0.0)
                r = runner.Runner(rep, heartbeat_interval=30)
                res = r.run([runner.Task("import", "b", func=lambda: True)])
                self.assertTrue(rep.wait_idle(timeout=5))
        self.assertEqual(res, [{"task": "b:import", "ok": True}])
        self.assertGreater(rep.errors, 0)


class ReceiverBoundaryTests(unittest.TestCase):
    """Exercise the vendored metrics.py __main__ via subprocess (isolated HOME)."""

    def _run_receiver(self, payload, args, home):
        env = dict(os.environ, USERPROFILE="", HOMEDRIVE="", HOMEPATH="", HOME="")
        env.update(USERPROFILE=home, HOME=home)
        return subprocess.run([sys.executable, str(ROOT / "backend/status/metrics.py")] + args,
                              input=payload, text=True, env=env,
                              capture_output=True, timeout=30)

    def test_accepted_duplicate_verified_and_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".local/share/unirank-status").mkdir(parents=True)
            e = status.heartbeat_event(now=NOW)
            data = dumps(e)
            # first write -> accepted
            r1 = self._run_receiver(data, [], tmp)
            self.assertEqual(r1.returncode, 0, r1.stderr or r1.stdout)
            self.assertEqual(r1.stdout.strip(), "accepted")
            # same event again -> duplicate
            r2 = self._run_receiver(data, [], tmp)
            self.assertEqual(r2.stdout.strip(), "duplicate")
            # --verify the identical JSON -> verified
            r3 = self._run_receiver(data, ["--verify"], tmp)
            self.assertEqual(r3.returncode, 0, r3.stderr or r3.stdout)
            self.assertEqual(r3.stdout.strip(), "verified")
            # --verify with a same-id but different-content event -> rejected
            tampered = dict(e, at=NOW + 1)
            r4 = self._run_receiver(dumps(tampered), ["--verify"], tmp)
            self.assertNotEqual(r4.returncode, 0)

    def test_receiver_rejects_over_1024_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".local/share/unirank-status").mkdir(parents=True)
            bad = self._run_receiver("x" * 1025, [], tmp)
            self.assertNotEqual(bad.returncode, 0)


class SensitiveInfoTests(unittest.TestCase):
    def test_output_event_leaks_no_identity_or_credentials(self):
        # aggregated stable id is hashed away; no QID/UNITID/name appears.
        e = status.aggregated_output("us-edu-item105-ipeds", "all", "added", 350, commit_s=NOW)
        data = dumps(e)
        for forbidden in ("Harvard", "166027", "Q13371", "Q1024426", "ssh", "token",
                          "password", "secret", "prompt", "completion",
                          "collector-alias"):
            self.assertNotIn(forbidden, data)
        self.assertEqual(set(e), {"v", "module", "kind", "id", "at", "action", "count"})

    def test_usage_event_carries_only_tokens(self):
        e = status.usage_event("c", 42, at=NOW)
        self.assertEqual(set(e), {"v", "module", "kind", "id", "at", "tokens"})
        for forbidden in ("prompt", "input", "output", "text"):
            self.assertNotIn(forbidden, dumps(e))

    def test_env_credentials_never_in_events(self):
        with mock.patch.dict(os.environ, {"STATUS_SSH": "collector-alias-xyz"}):
            e = status.task_event("b", "t", True, at=NOW)
            self.assertNotIn("collector-alias-xyz", dumps(e))


class PipelineBatchTests(unittest.TestCase):
    def test_ipeds_output_is_single_aggregated_event(self):
        t = runner.Task("import", tasks.IPEDS, func=lambda: True)
        outs = tasks.ipeds_outputs(t, commit_s=NOW)
        self.assertEqual(len(outs), 1)  # aggregated, not 350 row-by-row
        e = outs[0]
        self.assertEqual(e["kind"], "output")
        self.assertEqual(e["action"], "added")
        self.assertEqual(e["count"], 350)
        self.assertEqual(e["at"], NOW)
        self.assertLessEqual(len(dumps(e).encode("utf-8")), 1024)
        self.assertEqual(set(e), {"v", "module", "kind", "id", "at", "action", "count"})

    def test_empty_batch_skips_output(self):
        # non-import tasks carry no output events; an empty record set yields
        # no aggregated event (the guard returns [] before building one).
        t = runner.Task("validate", tasks.IPEDS, func=lambda: True)
        self.assertEqual(tasks.ipeds_outputs(t, commit_s=NOW), [])
        # building an aggregated event for zero records is never performed:
        # ipeds_outputs only builds when it has at least one generated Q file.
        self.assertEqual(tasks.ipeds_outputs(runner.Task("import", "no-such-batch",
                                                         func=lambda: True),
                                             commit_s=NOW), [])

    def test_task_stable_ids_for_registered_tasks(self):
        built = tasks.build_tasks()
        self.assertEqual([t.stable_id for t in built], [
            "us-edu-item105-ipeds:download",
            "us-edu-item105-ipeds:import",
            "us-edu-item105-ipeds:reconcile",
            "us-edu-item105-ipeds:validate",
            "us-edu-20261102:import",
            "us-edu-20261102:validate",
            "us-edu-admissions-20261102:download",
            "us-edu-admissions-20261102:import",
            "us-edu-admissions-20261102:reconcile",
            "us-edu-admissions-20261102:validate",
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
