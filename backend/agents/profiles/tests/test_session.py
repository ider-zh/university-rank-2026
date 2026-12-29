import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from backend.harness.gateway import MODEL
from backend.harness.jobs import lookup, run_model, settle

from backend.agents.profiles.pipeline import SchoolPipeline
from backend.agents.profiles.session import ProfileSession, SessionError
from backend.agents.profiles.tests.test_pipeline import (
    EN,
    ZH,
    FakeSources,
    draft_answer,
    page,
    roster,
    translation,
)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(
            patch.dict(
                os.environ,
                UNIRANK_DATA_ROOT=str(self.root),
                UNIRANK_MODEL_INDEX=str(self.root / "index.sqlite"),
                UNIRANK_MODEL_INDEX_ID="",
                UNIRANK_PROFILES_LIVE="0",
            )
        )
        self.enterContext(patch("backend.harness.jobs.run_model", side_effect=self.run_turn))
        self.prompts = []
        self.answers = [draft_answer(), translation("en"), translation("ja")]
        self.pipe = SchoolPipeline(
            roster(),
            state_dir=self.root / "state",
            public_root=self.root / "public",
            evidence_root=self.root / "evidence",
            session_factory=ProfileSession,
            primary_overrides={"Q16955": "zh"},
        )
        self.pipe.sources = FakeSources(
            {"zh": page("zh", ZH, 95795559), "en": page("en", EN, 12345)}, {"zh": "清华大学", "en": "T"}
        )

    def run_turn(self, root, request, **kwargs):
        receipt = run_model(root, request, mock=self.respond)
        self.last = receipt
        if (
            getattr(self, "auto_settle", True)
            and receipt["state"] == "completed"
            and not receipt["settled"]
        ):
            self.confirm()
            return lookup(root, receipt["key"])
        return receipt

    def confirm(self):
        row = self.last["requestIds"][0] + "|2|12|4|7|1|ok"
        settle(self.root / "harness/profiles", self.last["key"], [row])

    def test_wait_for_each_language_before_export(self):
        self.auto_settle = False
        qid = "Q16955"
        for count in (1, 2, 3):
            for _ in range(2):
                result = self.pipe.run_school(qid)
                self.assertEqual(result["status"], "awaiting_settlement", result)
                self.assertEqual(len(self.prompts), count)
                self.assertFalse(self.pipe.public_path(qid).exists())
                self.assertFalse(self.pipe.evidence_path(qid).exists())
            self.confirm()
        self.assertEqual(self.pipe.run_school(qid)["status"], "exported")
        self.assertTrue(self.pipe.run_school(qid)["skipped"])
        self.assertEqual(len(self.prompts), 3)

    def test_translation_requires_same_confirmed_school_revision_and_source(self):
        self.auto_settle = False
        session = ProfileSession()
        session.bind("Q1", "zh", {"zh": 1}, "a" * 64)
        with self.assertRaisesRegex(SessionError, "settlement"):
            session.start("draft", "title")
        sid = self.last["key"]
        prompt = '<locked_facts>\n{"target_locale":"en"}\n</locked_facts>'
        with self.assertRaises(SessionError):
            session.continue_turn(sid, prompt)
        self.confirm()
        for school, rev, evidence in [("Q2", 1, "a"), ("Q1", 2, "a"), ("Q1", 1, "b")]:
            session.bind(school, "zh", {"zh": rev}, evidence * 64)
            with self.assertRaises(SessionError):
                session.continue_turn(sid, prompt)
        self.assertEqual(len(self.prompts), 1)

    def respond(self, request):
        self.prompts.append(json.loads(request.content)["messages"])
        message = dict(role="assistant", content=json.dumps(self.answers.pop(0), ensure_ascii=False))
        return httpx.Response(
            200,
            headers={"x-oneapi-request-id": f"mock-{len(self.prompts)}"},
            json=dict(
                model=MODEL,
                id="chatcmpl-test",
                created=1,
                object="chat.completion",
                usage=dict(prompt_tokens=12, completion_tokens=4, total_tokens=16),
                choices=[dict(index=0, finish_reason="stop", message=message)],
            ),
        )

    def test_resume_language_from_confirmed_answer(self):
        qid = "Q16955"
        result = self.pipe.run_school(qid)
        self.assertEqual(result["status"], "exported", result)
        first = self.pipe.public_path(qid).read_bytes()
        evidence = json.loads(self.pipe.evidence_path(qid).read_bytes())
        self.assertEqual(set(evidence["turns"]), {"draft", "translate-en", "translate-ja"})
        self.assertEqual({m["locale"] for m in evidence["turns"].values()}, {"zh", "en", "ja"})
        self.assertEqual(len(self.prompts), 3)
        self.assertTrue(self.pipe.run_school(qid)["skipped"])
        (self.pipe.school_dir(qid) / "turn-translate-ja.json").unlink()
        self.assertEqual(self.pipe.run_school(qid, force=True)["status"], "exported")
        self.assertEqual(self.pipe.public_path(qid).read_bytes(), first)
        self.assertEqual(len(self.prompts), 3)

    def test_repair_requires_billed_same_language_parent(self):
        session = ProfileSession()
        session.bind("Q1", "zh", {"zh": 1}, "a" * 64)
        self.auto_settle = False
        with self.assertRaises(SessionError):
            session.start("draft", "test")
        key = self.last["key"]
        session.repair = True
        with self.assertRaises(SessionError):
            session.start("fix", "test")
        row = hashlib.sha256(b"mock-1").hexdigest() + "|2|12|4|7|1|ok"
        settle(self.root / "harness/profiles", key, [row])
        self.auto_settle = True
        repair = session.start("fix", "test")
        self.assertEqual(repair.meta["previous"], key)
        self.assertEqual(self.prompts[-1][-3]["content"], "draft")
        self.assertEqual(session.start("fix", "test").meta["call_id"], repair.meta["call_id"])
        self.assertEqual(len(self.prompts), 2)

    def test_legacy_failed_is_frozen_on_repeat(self):
        folder = self.pipe.school_dir("Q16955")
        folder.mkdir(parents=True, exist_ok=True)
        prior = json.dumps({"qid": "Q16955", "status": "failed"})
        (folder / "status.json").write_text(prior)
        for _ in range(2):
            result = self.pipe.run_school("Q16955")
            self.assertEqual(result["error"], "legacy execution unknown")
            self.assertEqual((folder / "status.json").read_text(), prior)
        self.assertFalse(self.prompts)

    def test_cache_corruption_never_triggers_dispatch(self):
        qid = "Q16955"
        self.assertEqual(self.pipe.run_school(qid)["status"], "exported")
        path = self.pipe.school_dir(qid) / "turn-translate-en.json"
        cache = json.loads(path.read_bytes())
        cache["answer"] = {}
        path.write_text(json.dumps(cache))
        self.assertEqual(self.pipe.run_school(qid, force=True)["error"], "turn receipt mismatch")
        self.assertEqual(len(self.prompts), 3)

    def test_pinned_source_never_falls_forward(self):
        from backend.agents.profiles.sources import CachedSources, MissingPage, SourceError

        client = CachedSources(self.root, replay=True)
        links = self.root / "wikidata/Q1.json"
        links.parent.mkdir()
        links.write_text(json.dumps(dict(id="Q1", sitelinks=dict(enwiki=dict(title="Test")))))
        self.assertEqual(client.sitelinks("Q1"), {"en": "Test"})
        page = client._path("en", "Test", 42)
        page.parent.mkdir(parents=True)
        data = dict(qid="Q1", title="Test", language="en", revision_id=42, page_id=3, wikitext="test")
        page.write_text(json.dumps(data))
        self.assertEqual(client.get("Q1", "en").revision_id, 42)
        with self.assertRaises(MissingPage):
            client.get("Q1", "en", revision=41)
        for bad in ({"language": "ja"}, {"qid": "Q2"}, {"body_sha256": "b" * 64}, {"revision_id": 41}):
            page.write_text(json.dumps(dict(data, **bad)))
            with self.assertRaises(SourceError):
                client.get("Q1", "en", revision=42)

    @unittest.skipUnless(os.name == "posix", "queue uses flock")
    def test_publisher_rejects_simulated_evidence(self):
        from backend.agents.profiles.queue134 import validate

        qid = "Q16955"
        self.assertEqual(self.pipe.run_school(qid)["status"], "exported")
        with self.assertRaisesRegex(ValueError, "simulated evidence"):
            validate(self.pipe, qid)

    def test_cached_billing_flag_cannot_replace_ledger(self):
        qid = "Q16955"
        self.assertEqual(self.pipe.run_school(qid)["status"], "exported")
        self.pipe.replay = True
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.root / "empty.db")):
            with self.assertRaises(SessionError):
                self.pipe.run_school(qid)
            self.assertNotEqual(self.pipe.run_school(qid, force=True)["status"], "exported")
        self.assertEqual(len(self.prompts), 3)

    def test_recovery_reservation_waits_for_settlement(self):
        from backend.agents.profiles.recover import RecoverySession

        session = ProfileSession()
        session.bind("Q1", "zh", {"zh": 1}, "a" * 64)
        session.start("draft", "original")
        self.auto_settle = False

        def restart():
            retry = RecoverySession(
                self.root / "retry", "Q1", {"status": "blocked", "stage": "validation"}
            )
            retry.bind("Q1", "zh", {"zh": 1}, "a" * 64)
            return retry.start("draft", "original")

        with self.assertRaises(SessionError):
            restart()
        with self.assertRaises(SessionError):
            restart()
        self.assertEqual(len(self.prompts), 2)
        self.confirm()
        self.assertTrue(restart().meta["settled"])
        self.assertEqual(len(self.prompts), 2)
