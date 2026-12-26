"""Offline pilot regression. No OpenCode, gateway, archived production data or network."""

import concurrent.futures
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from backend.research.budget_batch import plan, preview, resume, run_one, spec
from backend.research.budget_export import classify, table, verified
from backend.research.budget_sources import HEAD, CNUR, PDF, SCHOOLS, PILOT
from backend.research.reconciliation import UNKNOWN, inspect
from backend.research.store import Store, digest
from backend.research.tools import Fault
from backend.research.budget_reconcile import reconcile
from backend.research.budget_export import excerpts, public_url


def fake_read(job):
    return dict(state="completed", requests=[{"tokens": {"total": 7}}])


class BudgetBatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root, SCHOOLS)
        self.addCleanup(self.store.db.close)
        self.task = spec(PILOT[0], 2025)

    def test_manifest_version_and_scope(self):
        tasks = plan()
        self.assertEqual(len({digest(t) for t in tasks}), 50)
        self.assertEqual(len([t for t in tasks if t["qid"] in PILOT]), 6)
        for key, value in (("year", 2026), ("metric", "current"), ("version", 2), ("qid", PILOT[1])):
            self.assertNotEqual(digest(self.task), digest(dict(self.task, **{key: value})))
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
        self.assertEqual(len(list(preview(self.store, tasks))), 50)
        with self.assertRaises(Fault):
            run_one(self.store, tasks[6], self.fail)
        with self.assertRaises(Fault):
            run_one(self.store, dict(self.task, version=2), self.fail)

    def test_legacy_task_cannot_be_renamed_or_requeued(self):
        legacy = {"role": "budget", "phase": "model-gate-v1"}
        key, token, _ = self.store.claim(legacy)
        self.store.finish(key, token, dict(state="error", reason="runtime-unavailable"))
        before = digest(self.store.path.read_bytes())
        with patch.dict(SCHOOLS, {"Q263932": "别名", "Q1": "浙江中医药大学"}):
            for q in ("Q263932", "Q1"):
                with self.assertRaises(Fault):
                    spec(q, 2026)
        self.assertEqual(inspect(self.root)[0]["state"], UNKNOWN)
        self.assertEqual(digest(self.store.path.read_bytes()), before)

    def test_expiry_before_delivery_and_replay(self):
        with patch("backend.research.store.time.time", return_value=100):
            key, token, _ = self.store.claim(self.task, lease=1)
        with self.assertRaisesRegex(Fault, "lease-lost"):
            self.store.dispatch(key, token)
        send = Mock()
        first = run_one(self.store, self.task, send, fake_read)
        second = run_one(self.store, self.task, send, fake_read)
        self.assertFalse(first["reused"])
        self.assertTrue(second["reused"])
        send.assert_called_once()
        self.assertEqual(
            self.store.db.execute("SELECT count(*) FROM outbox WHERE kind='usage'").fetchone()[0], 1
        )

    def test_expiry_after_delivery(self):
        send = Mock(side_effect=KeyboardInterrupt)
        with (
            self.assertRaises(KeyboardInterrupt),
            patch("backend.research.store.time.time", return_value=100),
        ):
            run_one(self.store, self.task, send, fake_read)
        held = run_one(self.store, self.task, send, fake_read)
        self.assertEqual(held["state"], UNKNOWN)
        self.assertFalse(held["reused"])
        send.assert_called_once()
        self.assertEqual(len(inspect(self.root)), 1)

    def test_uncertain_stops_queue(self):
        send = Mock(side_effect=TimeoutError)
        result = run_one(self.store, self.task, send, fake_read)
        self.assertEqual(result["state"], UNKNOWN)
        self.assertEqual(len(list(resume(self.store, plan()))), 1)
        send.assert_called_once()
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)

    def test_concurrent_connections(self):
        entered, release = threading.Event(), threading.Event()

        def send(*args):
            entered.set()
            release.wait(5)

        def worker():
            other = Store(self.root, SCHOOLS)
            try:
                return run_one(other, self.task, send, fake_read)
            finally:
                other.db.close()

        with concurrent.futures.ThreadPoolExecutor(1) as pool:
            first = pool.submit(worker)
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaisesRegex(Fault, "busy"):
                    run_one(self.store, self.task, self.fail)
            finally:
                release.set()
            self.assertFalse(first.result()["reused"])
        self.assertTrue(run_one(self.store, self.task, self.fail)["reused"])

    def test_table_binding(self):
        row = dict(
            title="教育部直属高校2026年经费预算（单位：亿元）",
            header=HEAD,
            cells=["厦门大学", "138.08", "96.79", "41.3", "128.59"],
        )
        self.assertEqual(table(row, "厦门大学", 2025), {"预算总收入": "128.59"})
        self.assertEqual(table(row, "厦门大学", 2026)["本年度收入"], "96.79")
        review = classify([dict(grade="secondary", unit="亿元", rows=table(row, "厦门大学", 2026))], [])
        self.assertEqual(review["state"], "review")
        self.assertEqual(review["fields"]["预算总收入"]["value"], "138.08")
        for bad in (
            dict(row, title="单位万元"),
            dict(row, header=HEAD[::-1]),
            dict(row, cells=row["cells"][1:]),
        ):
            with self.assertRaises(Fault):
                table(bad, "厦门大学", 2025)
        with self.assertRaises(Fault):
            table(row, "厦门大学嘉庚学院", 2026)
        with self.assertRaises(Fault):
            table(dict(header=CNUR, cells=["1", "厦门大学", "福建", "双一流", "138.08"]), "厦门大学", 2025)

    def test_no_vote_or_imputation(self):
        one = dict(unit="亿元", rows={"预算总收入": "1"})
        two = dict(unit="万元", rows={"预算总收入": "10000"})
        ok = classify([one, two], [])
        self.assertEqual(ok["state"], "candidate")
        self.assertIsNone(ok["fields"]["收支总预算"])
        conflict = classify([one, one, dict(two, rows={"预算总收入": "7"})], [])
        self.assertEqual(conflict["state"], "review")
        self.assertIsNone(conflict["fields"]["预算总收入"])
        scope = classify([one, dict(unit="亿元", rows={"年度预算经费": "2"})], [])
        self.assertEqual(scope["state"], "review")
        self.assertEqual(classify([], [])["state"], "no-results")
        self.assertEqual(classify([], ["network-unreachable"])["state"], "error")
        self.assertEqual(classify([one], ["challenge"])["state"], "candidate")
        with self.assertRaises(Fault):
            classify([dict(one, unit="美元")], [])

    def test_visual_review_requires_matching_pdf(self):
        reviews = json.loads(Path("backend/research/budget_review.json").read_bytes())
        for item in reviews:
            task = spec(item["qid"], item["year"])
            ev = dict(sha256=item["sha256"], url=PDF[item["year"]])
            self.assertEqual(verified(task, ev, item)["rows"], item["rows"])
            for bad in (
                dict(item, year=2024),
                dict(item, unit="亿元"),
                dict(item, name="北京大学医学部"),
                dict(item, sha256="0" * 64),
                dict(item, rows=dict(item["rows"], 收入总计="1")),
            ):
                with self.assertRaises(Fault):
                    verified(task, ev, bad)

    def test_search_boundaries_and_redaction(self):
        page = dict(
            evidence=dict(query="厦门大学2025年预算总收入8亿元", engine="baidu", at="2026-12-26"),
            results=[
                dict(title="预算", url="https://example.org/doc", snippet=s)
                for s in [
                    "浙江大学2025年预算总收入7亿元",
                    "厦门大学2026年预算总收入5亿元",
                    "厦门大学2025年决算3亿元",
                    "厦门大学2025年预算总收入8亿元",
                    "厦门大学2025年预算总收入8亿元左右",
                ]
            ],
        )
        hits = list(excerpts(page, "厦门大学", 2025))
        self.assertEqual(len(hits), 1)
        self.assertFalse(hits[0][0]["original_checked"])
        self.assertEqual(public_url("https://example.org/doc?token=hidden#key"), "https://example.org/doc")
        with self.assertRaises(Fault):
            public_url("https://user:pw@example.org/secret")

    def test_gateway_reconciliation_requires_exact_coverage(self):
        rows, records = [], []
        for i, task in enumerate(plan()[:6]):
            key = digest(i)
            token = dict(total=7, input=2, output=2, reasoning=1, cache=dict(read=2, write=0))
            run = dict(
                state="completed",
                skill=True,
                tools=["skill"],
                calls=[],
                elapsed_s=5,
                requests=[dict(id_sha256=key, tokens=token)],
            )
            rows.append(dict(task, key=digest(task), execution=run, review=dict(state="candidate")))
            records.append(f"{key}|2|4|3|8|1|ok")
        report = reconcile(rows, records)
        self.assertEqual(report["remaining"], 44)
        self.assertEqual(report["totals"]["tokens"], 42)
        self.assertIsNone(report["cost"])
        for bad in (
            records + records[:1],
            records[1:],
            [records[0].replace("|4|", "|5|")] + records[1:],
            [records[0].replace("ok", "error")] + records[1:],
        ):
            with self.assertRaises(Fault):
                reconcile(rows, bad)

    def test_published_pilot_replays_without_network(self):
        directory = Path("reports/research-227-20261226/budget25")
        replay = json.loads((directory / "replay.json").read_bytes())
        self.assertEqual(replay["before"], replay["after"])
        self.assertEqual(len(replay["replay"]), 6)
        self.assertTrue(all(t["new_requests"] == 0 and t["reused"] for t in replay["replay"]))
        rows, gateway = [], []
        for task in replay["plan"]:
            if not task["pilot"]:
                self.assertEqual(task["state"], "ready")
                continue
            row = json.loads((directory / f"{task['qid']}-{task['year']}.json").read_bytes())
            run = row["execution"]
            self.assertEqual(len(run["tools"]), 1 + len(run["calls"]))
            self.assertEqual(row["key"], task["key"])
            self.assertEqual(run["state"], task["state"])
            if not run["skill"]:
                self.assertEqual(row["review"]["state"], "review")
                self.assertTrue(row["review"]["transport_error"])
            for source in row["review"]["sources"]:
                if source["grade"] == "secondary":
                    self.assertEqual(table(source["locator"], row["name"], row["year"]), source["rows"])
                if source["grade"] == "search-unverified":
                    self.assertFalse(source["original_checked"])
            for request in run["requests"]:
                g = request.pop("gateway")
                gateway.append(
                    "|".join(
                        map(
                            str,
                            [
                                request["id_sha256"],
                                2,
                                g["prompt"],
                                g["completion"],
                                g["quota"],
                                g["seconds"],
                                g["status"],
                            ],
                        )
                    )
                )
            rows.append(row)
        self.assertEqual(digest(rows), replay["before"]["export_hash"])
        self.assertEqual(reconcile(rows, gateway), json.loads((directory / "summary.json").read_bytes()))
