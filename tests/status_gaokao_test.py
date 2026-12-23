"""Offline tests for the gaokao status integration (v1, 3402663 contract).

Run: python -m unittest discover -s tests -p 'status*_test.py' -v
All fixtures are local; the reporter runs in dry-run mode unless a test opts
into shipping, and the 1024-byte / accepted / duplicate / verified receiver
boundaries are exercised via subprocesses pointed at a temporary HOME.
"""

import datetime
import hashlib
from contextlib import closing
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
from gaokao import status, runner, tasks  # noqa: E402

MODULE = "gaokao"
NOW = 1_000_000_000  # a fixed past second, far below the local clock


def dumps(item):
    return json.dumps(item, separators=(',', ':'), ensure_ascii=True)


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
            (status.record_output("r:q", 1, "added", at=NOW),
             {"v", "module", "kind", "id", "at", "action"}),
            (status.aggregated_output("b", "all", "added", 5, commit_s=NOW),
             {"v", "module", "kind", "id", "at", "action", "count"}),
        ]
        for e, fields in cases:
            self.assertEqual(set(e), fields)
            self.assertEqual(e["v"], 1)
            self.assertEqual(e["module"], MODULE)
            self.assertIsInstance(e["at"], int)
            metrics.validate(e, NOW)  # must not raise

    def test_id_is_lowercase_sha256_of_stable_id(self):
        e = status.task_event("gaokao-cn-20261219", "layer-coverage", True, at=NOW)
        self.assertEqual(e["id"], hashlib.sha256(
            b"gaokao-cn-20261219:layer-coverage").hexdigest())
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
        with closing(sqlite3.connect(":memory:")) as conn:
            self.assertEqual(metrics.record(conn, e, now=NOW), 1)
        for bad in (NOW + 1, 0, "100", 100.5):
            with self.assertRaises(ValueError):
                metrics.validate({**e, "at": bad}, NOW)

    def test_kind_value_domains(self):
        for bad in (-1, 10**9 + 1, "1", 1.5):
            with self.assertRaises(ValueError):
                metrics.validate(status.heartbeat_event(active=bad, backlog=0, now=NOW), NOW)
            with self.assertRaises(ValueError):
                metrics.validate(status.usage_event("c", bad, at=NOW), NOW)
        for bad in (1, 0, "true", None):
            with self.assertRaises(ValueError):
                metrics.validate({**status.task_event("b", "t", True, at=NOW),
                                  "ok": bad}, NOW)
        with self.assertRaises(ValueError):
            metrics.validate(status.record_output("r", 1, "deleted", at=NOW), NOW)

    def test_output_count_boundaries(self):
        for bad in (0, -1, 1_000_001, "5", 1.5):
            with self.assertRaises(ValueError):
                metrics.validate(status.aggregated_output("b", "all", "added", bad,
                                                          commit_s=NOW), NOW)
        for good in (1, 1_000_000):
            metrics.validate(status.aggregated_output("b", "all", "added", good,
                                                      commit_s=NOW), NOW)

    def test_at_not_future_helper(self):
        self.assertTrue(status.at_not_future(NOW))
        self.assertTrue(status.at_not_future(int(time.time())))
        self.assertFalse(status.at_not_future(int(time.time()) + 1000))
        self.assertFalse(status.at_not_future("100"))
        self.assertFalse(status.at_not_future(0))


class DedupAndDayTests(unittest.TestCase):
    def test_same_stable_id_same_id_and_no_double_count(self):
        e1 = status.task_event("b", "t", True, at=NOW)
        e2 = status.task_event("b", "t", False, at=NOW + 5)
        self.assertEqual(e1["id"], e2["id"])
        with closing(sqlite3.connect(":memory:")) as conn:
            self.assertEqual(metrics.record(conn, e1, now=NOW + 100), 1)
            self.assertEqual(metrics.record(conn, e1, now=NOW + 100), 0)
            self.assertEqual(metrics.record(conn, e2, now=NOW + 100), 0)

    def test_aggregated_output_retry_idempotent(self):
        a = status.aggregated_output("b", "all", "added", 5, commit_s=NOW)
        b = status.aggregated_output("b", "all", "added", 5, commit_s=NOW)
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(a["count"], 5)
        with closing(sqlite3.connect(":memory:")) as conn:
            self.assertEqual(metrics.record(conn, a, now=NOW + 100), 1)
            self.assertEqual(metrics.record(conn, b, now=NOW + 100), 0)

    def test_beijing_cross_day_cut(self):
        before = utc_ts(2026, 11, 2, 15, 59, 59)
        boundary = utc_ts(2026, 11, 2, 16, 0, 0)
        self.assertEqual(status.beijing_day(before), "2026-11-02")
        self.assertEqual(status.beijing_day(boundary), "2026-11-03")

    def test_aggregated_output_cross_day_split(self):
        day1 = utc_ts(2026, 11, 2, 15, 59, 59)   # Beijing 2026-11-02
        day2 = utc_ts(2026, 11, 2, 16, 0, 0)     # Beijing 2026-11-03
        e1 = status.aggregated_output("b", "all", "added", 5, commit_s=day1)
        e2 = status.aggregated_output("b", "all", "added", 7, commit_s=day2)
        self.assertNotEqual(e1["id"], e2["id"])
        self.assertEqual(status.beijing_day(e1["at"]), "2026-11-02")
        self.assertEqual(status.beijing_day(e2["at"]), "2026-11-03")


class OutputAggregationTests(unittest.TestCase):
    def test_17496_all_added_is_a_single_event(self):
        events = tasks.bulk_outputs(commit_s=NOW, count=17496)
        self.assertEqual(len(events), 1)  # not 17496 row-by-row events
        e = events[0]
        self.assertEqual(e["kind"], "output")
        self.assertEqual(e["action"], "added")
        self.assertEqual(e["count"], 17496)
        self.assertEqual(e["at"], NOW)
        self.assertLessEqual(len(dumps(e).encode("utf-8")), 1024)
        self.assertEqual(set(e), {"v", "module", "kind", "id", "at", "action", "count"})

    def test_mixed_update_emits_added_and_updated(self):
        events = tasks.mixed_outputs(commit_s=NOW)
        self.assertEqual(len(events), 2)
        by_action = {e["action"]: e["count"] for e in events}
        self.assertEqual(by_action, {"added": 3, "updated": 2})  # replay deduped

    def test_replay_same_batch_reuses_ids(self):
        a = tasks.bulk_outputs(commit_s=NOW, count=17496)
        b = tasks.bulk_outputs(commit_s=NOW, count=17496)
        self.assertEqual(a[0]["id"], b[0]["id"])
        with closing(sqlite3.connect(":memory:")) as conn:
            self.assertEqual(metrics.record(conn, a[0], now=NOW + 100), 1)
            self.assertEqual(metrics.record(conn, b[0], now=NOW + 100), 0)

    def test_empty_batch_skips_output(self):
        self.assertEqual(status.aggregate_outputs([], "b", "all", commit_s=NOW), [])
        self.assertEqual(status.aggregate_outputs(
            [{"record_id": "r", "version": 1, "action": "deleted", "at": NOW}],
            "b", "all", commit_s=NOW), [])

    def test_cross_day_batch_splits(self):
        day1 = utc_ts(2026, 11, 2, 15, 59, 59)
        day2 = utc_ts(2026, 11, 2, 16, 0, 0)
        changes = [
            {"record_id": "a", "version": 1, "action": "added", "at": day1},
            {"record_id": "b", "version": 1, "action": "added", "at": day2},
        ]
        events = status.aggregate_outputs(changes, "b", "p", commit_s=day2)
        self.assertEqual(len(events), 2)
        self.assertEqual({status.beijing_day(e["at"]) for e in events},
                         {"2026-11-02", "2026-11-03"})

    def test_per_record_output_stable_id_is_record_plus_version(self):
        e1 = status.record_output("gaokao-row-1", 1, "added", at=NOW)
        e2 = status.record_output("gaokao-row-1", 2, "updated", at=NOW)
        self.assertNotEqual(e1["id"], e2["id"])  # change version disambiguates
        self.assertNotIn("count", e1)
        for e in (e1, e2):
            metrics.validate(e, NOW)


class ReporterBehaviorTests(unittest.TestCase):
    def test_encode_rejects_over_1024_bytes(self):
        rep = status.Reporter(min_interval=0.0)
        item = {"v": 1, "module": MODULE, "kind": "task",
                "id": "a" * 64, "at": NOW, "ok": True, "detail": "x" * 2000}
        with self.assertRaises(ValueError):
            rep.send(item)

    def test_rate_limit_at_most_one_per_interval(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "events.jsonl")
            rep = status.Reporter(dry_run_path=path, min_interval=0.2)
            start = time.monotonic()
            for i in range(4):
                rep.send(status.task_event("b", f"t{i}", True, at=NOW))
            self.assertTrue(rep.wait_idle(timeout=5))
            self.assertGreaterEqual(time.monotonic() - start, 0.55)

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
        self.assertEqual((sent["id"], sent["at"]), (item["id"], item["at"]))
        self.assertGreater(rep._backoff, 0)

    def test_runner_result_unaffected_by_report_failure(self):
        with mock.patch.object(status.subprocess, "run",
                               side_effect=RuntimeError("down")):
            with mock.patch.dict(os.environ, {"STATUS_ENABLED": "1",
                                              "STATUS_SSH": "collector-alias"}):
                rep = status.Reporter(min_interval=0.0)
                r = runner.Runner(rep, heartbeat_interval=30)
                res = r.run([runner.Task("coverage", "b", func=lambda: True)])
                self.assertTrue(rep.wait_idle(timeout=5))
        self.assertEqual(res, [{"task": "b:coverage", "ok": True}])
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
            r1 = self._run_receiver(data, [], tmp)
            self.assertEqual((r1.returncode, r1.stdout.strip()), (0, "accepted"))
            r2 = self._run_receiver(data, [], tmp)
            self.assertEqual((r2.returncode, r2.stdout.strip()), (0, "duplicate"))
            r3 = self._run_receiver(data, ["--verify"], tmp)
            self.assertEqual((r3.returncode, r3.stdout.strip()), (0, "verified"))
            tampered = dict(e, at=NOW + 1)
            r4 = self._run_receiver(dumps(tampered), ["--verify"], tmp)
            self.assertNotEqual(r4.returncode, 0)
            conn = sqlite3.connect(Path(tmp) / ".local/share/unirank-status/events.db")
            try:
                self.assertEqual(conn.execute("SELECT count(*) FROM events").fetchone()[0], 1)
            finally:
                conn.close()

    def test_receiver_rejects_over_1024_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".local/share/unirank-status").mkdir(parents=True)
            bad = self._run_receiver("x" * 1025, [], tmp)
            self.assertNotEqual(bad.returncode, 0)


class SensitiveInfoTests(unittest.TestCase):
    def test_events_leak_no_identity_or_credentials(self):
        events = [
            status.heartbeat_event(now=NOW),
            status.task_event("b", "t", True, at=NOW),
            status.usage_event("c", 42, at=NOW),
            tasks.bulk_outputs(commit_s=NOW, count=17496)[0],
            tasks.mixed_outputs(commit_s=NOW)[0],
            status.record_output("gaokao-row-1", 1, "added", at=NOW),
        ]
        # "tokens" is a contract field name, not a credential; excluded here.
        forbidden = ("Harvard", "166027", "Q13371", "school", "province",
                     "ssh", "password", "secret", "prompt", "completion",
                     "192.168", "collector-alias")
        for e in events:
            data = dumps(e)
            for word in forbidden:
                self.assertNotIn(word, data)

    def test_env_credentials_never_in_events(self):
        with mock.patch.dict(os.environ, {"STATUS_SSH": "collector-alias-xyz"}):
            e = status.task_event("b", "t", True, at=NOW)
            self.assertNotIn("collector-alias-xyz", dumps(e))


class GaokaoTaskTests(unittest.TestCase):
    def test_registered_task_stable_ids(self):
        built = tasks.build_tasks()
        self.assertEqual([t.stable_id for t in built], [
            "gaokao-cn-20261219:layer-coverage",
            "gaokao-cn-20261219:build-2025",
            "gaokao-cn-20261219:build-lines",
            "gaokao-cn-20261219:group-audit",
            "gaokao-cn-20261219:verify-lines",
        ])


if __name__ == "__main__":
    unittest.main(verbosity=2)
