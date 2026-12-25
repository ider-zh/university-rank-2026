"""No production database, model, or network request is used."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock

from backend.research.qualify import qualify, LIVE, NEWS
from backend.research.reconciliation import inspect, reconcile, UNKNOWN
from backend.research.status import flush
from backend.research.store import Store, digest, encode
from backend.research.tools import Fault, ModelTimeout, Registry
from backend.research.workflow import run


class Reconciliation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root, {"Q263932": {"浙江中医药大学"}})
        self.addCleanup(self.store.db.close)
        self.spec = dict(role="budget", phase="model-gate-v1", receipt=LIVE, news=NEWS)

    def create_pending(self, spec=None):
        key, token, _ = self.store.claim(spec or self.spec)
        self.store.dispatch(key, token)
        result = self.store.finish(key, token, dict(state="error", reason="timeout-after-step-start"))
        self.assertEqual(result["state"], UNKNOWN)
        self.assertIn("dispatch_at", result)
        return key

    def events(self, kind):
        return [json.loads(r[0]) for r in self.store.db.execute(
            "SELECT payload FROM outbox WHERE kind=?", (kind,))]

    def test_timeout_held_without_retry_or_final_metric(self):
        key = self.create_pending()
        with patch("backend.research.qualify.model_extract") as call:
            repeat = qualify(self.store, self.root / "unused")
            call.assert_not_called()
        self.assertFalse(repeat["reused"])
        self.assertEqual(repeat["state"], UNKNOWN)
        self.assertEqual(self.events("task"), [])
        self.assertEqual(self.events("usage"), [])
        self.store.heartbeat()
        self.assertEqual(self.events("heartbeat")[0]["backlog"], 1)
        self.assertEqual(inspect(self.root)[0]["task"], key)
        self.assertEqual(inspect(self.root)[0]["attempts"], 1)

    def test_redacted_headers_and_exact_matching(self):
        error = ModelTimeout(b'{"type":"step_start","sessionID":"session-1234","requestID":"request-1234"}\n'
                             b'{"part":{"text":"sensitive","requestID":"ignored-value"}}\npartial', 90.42)
        key, token, _ = self.store.claim(self.spec)
        self.store.dispatch(key, token)
        self.store.finish(key, token, dict(state="error", reason=str(error), diagnostics=error.diagnostics))
        report = inspect(self.root)[0]
        self.assertEqual(report["diagnostics"]["request_sha256"], digest(b"request-1234"))
        self.assertNotIn("sensitive", encode(report))
        self.assertNotIn("session-1234", encode(report))
        self.assertNotIn("request-1234", encode(report))
        with self.assertRaisesRegex(Fault, "request-mismatch"):
            reconcile(self.store, dict(task=key, request_sha256="a"*64, evidence_sha256="b"*64,
                                       conclusion="closed_without_result", link="exact"))

    def test_interrupted_dispatch_fenced_even_after_expiry(self):
        with patch("backend.research.store.time.time", return_value=100):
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

    def test_legacy_row_and_wrong_outbox_event_preserved_but_not_sent(self):
        key, _, _ = self.store.claim(self.spec)
        original = dict(state="error", reason="runtime-unavailable", elapsed_s=93.933)
        with self.store.write():
            self.store.db.execute("UPDATE tasks SET expires=0,token=NULL,result=? WHERE id=?",
                                  (encode(original), key))
            self.store.event("task", key, ok=False)
        before = digest(self.store.path.read_bytes())
        self.assertEqual(inspect(self.root)[0]["state"], UNKNOWN)
        self.assertEqual(before, digest(self.store.path.read_bytes()))
        with patch.dict(os.environ, STATUS_ENABLED="1", STATUS_SSH="fixture"), \
                patch("backend.research.status.subprocess.run") as send:
            self.assertEqual(flush(self.store)["sent"], 0)
            send.assert_not_called()
        self.assertEqual(len(self.events("task")), 1)
        self.assertEqual(self.store.claim(self.spec)[2]["state"], UNKNOWN)
        self.assertEqual(json.loads(self.store.db.execute("SELECT result FROM tasks").fetchone()[0]), original)

    def test_explicit_closure_is_idempotent_and_cannot_create_facts(self):
        key = self.create_pending()
        receipt = dict(task=key, request_sha256="a"*64, evidence_sha256="b"*64,
                       conclusion="closed_without_result", link="exact")
        for bad in [dict(receipt, link="timing"), dict(receipt, conclusion="verified"),
                    dict(receipt, request_sha256="raw"), dict(receipt, retry=True)]:
            with self.assertRaises(Fault):
                reconcile(self.store, bad)
        self.assertEqual(len(inspect(self.root)), 1)
        self.assertFalse(reconcile(self.store, receipt)["reused"])
        self.assertTrue(reconcile(self.store, receipt)["reused"])
        self.assertEqual(inspect(self.root), [])
        self.assertEqual(self.store.claim(self.spec)[2]["state"], "error")
        self.assertEqual([r["ok"] for r in self.events("task")], [False])
        self.assertEqual(self.events("output"), [])
        other = self.create_pending({"role": "budget", "batch": "two"})
        with self.assertRaisesRegex(Fault, "duplicate-request"):
            reconcile(self.store, dict(receipt, task=other))

    def test_review_timeout_retains_official_fact_without_retry(self):
        plan = json.loads(Path("backend/research/zcmu.json").read_bytes())
        pdf = self.root / "mock.pdf"
        pdf.write_bytes(b"fixture")
        plan["sha256"] = digest(pdf.read_bytes())
        review = Mock(side_effect=Fault("timeout-no-step-start"))
        tools = Registry("budget", review=review,
                         pdf=lambda *_: dict(value="123.45", pages=[1, 2], locator="unit test"))
        for _ in range(2):
            result = run(self.store, plan, "one", offline=pdf, runtime=True, tools=tools)
            self.assertEqual(result["state"], UNKNOWN)
            self.assertEqual(result["budget_total"], "verified")
        self.assertEqual(review.call_count, 1)
        self.assertEqual(len(list(self.store.facts(plan["qid"]))), 1)
        self.assertFalse(self.events("task"))
