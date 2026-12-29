"""Archived budget and interruption contracts with synthetic receipts only."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.agents.research.budget_reconcile import plan, reconcile
from backend.agents.research.budget_review import skill_trace
from backend.agents.research.reconciliation import inspect
from backend.agents.research.status import flush
from backend.agents.research.store import Store, digest
from backend.agents.research.tools import Fault


class Archived(TestCase):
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

    def test_skill_recovery_precedes_sources(self):
        error = dict(tool="skill", state=dict(status="error"))
        ok = dict(
            tool="skill",
            state=dict(
                status="completed",
                input=dict(name="unirank-research"),
                output='<skill_content name="unirank-research">\n# UniRank Research',
            ),
        )
        fetch = dict(tool="research_fetch")
        self.assertEqual(skill_trace([error, ok, fetch]), dict(attempts=2, errors=1, loaded_before_read=True))
        self.assertFalse(skill_trace([error, fetch, ok])["loaded_before_read"])
        self.assertFalse(skill_trace([error, fetch])["loaded_before_read"])


class Interruptions(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store = Store(self.root, {})
        self.enterContext(closing(self.store.db))
        self.spec = dict(role="ranking-research", qid="Q1")

    def test_interrupted_dispatch_fenced_even_after_expiry(self):
        with patch("backend.agents.research.store.time.time", return_value=100):
            key, token, _ = self.store.claim(self.spec, lease=5)
            self.store.dispatch(key, token)
            with self.assertRaisesRegex(Fault, "busy"):
                self.store.claim(self.spec)
            self.assertFalse(inspect(self.root))
        _, token2, held = self.store.claim(self.spec)
        self.assertIsNone(token2)
        self.assertEqual(held["reason"], "dispatch-interrupted")
        with self.assertRaisesRegex(Fault, "lease-lost"):
            self.store.finish(key, token, dict(state="verified"))
        self.assertEqual(len(inspect(self.root)), 1)

    def test_isolated_outbox_deduplicates_and_does_not_ship(self):
        for _ in range(2):
            with self.store.write():
                self.store.event("usage", "unpublished", tokens=4)
        with patch.dict("os.environ", STATUS_ENABLED="0"), patch("subprocess.run") as send:
            self.assertEqual(flush(self.store), {"state": "disabled"})
            send.assert_not_called()
        rows = self.store.db.execute("SELECT payload FROM outbox").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertNotIn("unpublished", rows[0][0])
