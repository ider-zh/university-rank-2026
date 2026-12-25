"""Offline regression tests. No model requests and no network access."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from backend.research.qualify import qualify
from backend.research.store import Store
from backend.research.tools import completion, Fault


class ModelGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root / "target", {"Q263932": {"浙江中医药大学"}})
        self.addCleanup(self.store.db.close)

    def test_no_in_place_qualification(self):
        with self.assertRaisesRegex(Fault, "separate-workspace"):
            qualify(self.store, self.store.root)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_no_retry_or_candidate_on_unavailable_receipt(self):
        with patch("backend.research.qualify.model_extract") as call:
            first = qualify(self.store, self.root / "missing")
            second = qualify(self.store, self.root / "missing")
            call.assert_not_called()
        self.assertEqual(first["state"], "error")
        self.assertEqual(second["candidates"], [])
        self.assertTrue(second["reused"])
        self.assertEqual(self.store.db.execute("SELECT attempts FROM tasks").fetchone()[0], 1)
        self.assertFalse(self.store.memory("Q263932"))

    def test_reject_local_provider_before_process(self):
        cfg = self.root / "fixture.json"
        cfg.write_text(json.dumps({"provider": {"newapi": {
            "options": {"baseURL": "http://127.0.0.1/v1"}, "models": {"qwen4-35b-a3b": {}},
            "npm": "@ai-sdk/openai-compatible"}}}))
        with patch.dict(os.environ, RESEARCH_PROVIDER_FILE=str(cfg), RESEARCH_MODEL="newapi/qwen4-35b-a3b"), \
                patch("subprocess.run") as call:
            with self.assertRaisesRegex(Fault, "provider-not-approved"):
                completion("test", audit=True)
            call.assert_not_called()

    def test_timeout_phases_do_not_disclose_partial_output(self):
        cfg = self.root / "fixture.json"
        cfg.write_text("{}")
        with patch.dict(os.environ, RESEARCH_PROVIDER_FILE=str(cfg), RESEARCH_MODEL="example/test"):
            for partial, reason in ((None, "timeout-no-step-start"),
                                    (b'{"type":"step_start"}\nprivate', "timeout-after-step-start")):
                with patch("subprocess.run", side_effect=subprocess.TimeoutExpired("test", 90, output=partial)) as call:
                    with self.assertRaises(Fault) as raised:
                        completion("test")
                    self.assertEqual(str(raised.exception), reason)
                    self.assertEqual(call.call_count, 1)

    def test_unverifiable_cli_result_is_rejected(self):
        cfg = self.root / "provider.json"
        cfg.write_text(json.dumps({"provider": {"newapi": {
            "options": {"baseURL": "http://192.168.1.220/v1"}, "models": {"qwen4-35b-a3b": {}},
            "npm": "@ai-sdk/openai-compatible"}}}))
        fake = subprocess.CompletedProcess([], 0, stdout=b'{"type":"step_finish"}')
        with patch.dict(os.environ, RESEARCH_PROVIDER_FILE=str(cfg), RESEARCH_MODEL="newapi/qwen4-35b-a3b"), \
                patch("subprocess.run", return_value=fake):
            with self.assertRaisesRegex(Fault, "session-missing"):
                completion("test", audit=True)
