from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

import httpx

from backend.harness.gateway import MODEL
from backend.harness.jobs import lookup, run_model, settle
from backend.pipelines.wiki import model
from backend.pipelines.wiki.adapters import AdapterError
from backend.pipelines.wiki.global_rank import engine, lifecycle, seed


class DispatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        seed.create_schema(self.db)
        self.db.execute("insert into jobs(qid,seq,pool,site,state) values('Q1',1,'main',1,'running')")
        self.db.commit()
        self.sent = []
        self.enterContext(
            patch.dict(
                os.environ,
                UNIRANK_DATA_ROOT=str(self.root),
                UNIRANK_MODEL_INDEX=str(self.root / "index.sqlite"),
                UNIRANK_MODEL_INDEX_ID="",
                UNIRANK_WIKI_LIVE="0",
            )
        )
        self.enterContext(patch.object(engine, "ensure_capacity"))
        self.enterContext(patch("backend.harness.jobs.run_model", side_effect=self.run_turn))

    def run_turn(self, root, request, **kwargs):
        receipt = run_model(root, request, mock=self.respond)
        if (
            getattr(self, "auto_settle", True)
            and receipt["state"] == "completed"
            and not receipt["settled"]
        ):
            settle(root, receipt["key"], [receipt["requestIds"][0] + "|2|12|4|7|1|ok"])
            return lookup(root, receipt["key"])
        return receipt

    def respond(self, request):
        body = json.loads(request.content)
        prompt = body["messages"][-1]["content"]
        (kind,) = [k for k in ("facts", "profile", "tags") if 'Return {"' + k + '":' in prompt]
        self.sent.append(kind)
        value = [{"row": 0, "value": 1200, "year": 2021}] if kind == "facts" else []
        return httpx.Response(
            200,
            headers={"x-oneapi-request-id": "mock-" + str(len(self.sent))},
            json=dict(
                model=MODEL,
                id="chatcmpl-test",
                created=1,
                object="chat.completion",
                usage=dict(prompt_tokens=12, completion_tokens=4, total_tokens=16),
                choices=[
                    dict(
                        index=0,
                        finish_reason="stop",
                        message=dict(role="assistant", content=json.dumps({kind: value})),
                    )
                ],
            ),
        )

    def test_global_frozen_no_english_replay_and_drift(self):
        body = "| students = 1,200 (2021)\n| established = 1910\n例大学是原211工程重点建设大学，位于中国某市的城区。"
        record = dict(
            lang="zh",
            title="例大学",
            pageid=88,
            revid=44,
            content_format="wikitext",
            content=body,
            timestamp="2022-01-01T00:00:00Z",
            fetched_at="2026-12-18T08:00:00Z",
        )
        school = dict(qid="Q1", country="CN", links={"zh": "例大学"})
        with patch.object(
            engine.Http220Adapter,
            "_get",
            side_effect=[dict(qid="Q1", sitelinks={"zhwiki": "例大学"}), record],
        ) as fetch:
            self.auto_settle = False
            for index, kind in enumerate(("facts", "profile", "tags"), 1):
                for _ in range(2):
                    with self.assertRaises(model.SettlementPending) as pending:
                        engine.extract(self.db, school, self.root)
                    self.assertEqual(len(self.sent), index)
                    self.assertFalse(list((self.root / "work/Q1").glob("*/run-meta.json")))
                root = model.ledger("wiki-global")
                receipt = lookup(root, pending.exception.key)
                self.assertEqual(self.sent[-1], kind)
                self.assertFalse(receipt["settled"])
                settle(root, receipt["key"], [receipt["requestIds"][0] + "|2|12|4|7|1|ok"])
            self.assertGreater(engine.extract(self.db, school, self.root), 0)
            self.assertGreater(engine.extract(self.db, school, self.root), 0)
            self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self.sent, ["facts", "profile", "tags"])
        self.assertEqual(
            self.db.execute("select count(*) from calls where status='verified'").fetchone()[0], 3
        )
        root = self.root / "work/Q1"
        for f in (root / "cache/facts").glob("*.json"):
            self.assertNotIn("cli_events", json.loads(f.read_bytes()))
        cached = next((root / "cache/wikipedia/zh").glob("*.json"))
        cached.write_bytes(cached.read_bytes().replace(b"1,200", b"1,201"))
        with self.assertRaises(ValueError):
            engine.extract(self.db, school, self.root)
        self.assertEqual(len(self.sent), 3)

    def test_legacy_unconfirmed_and_lifecycle_gate(self):
        selection = model.Selection("facts", "Q1", [["en", "Example", 11, "a" * 64]], "test", "a" * 64)
        dispatch = engine.GlobalDispatch(
            self.db,
            dict(
                qid="Q1",
                fingerprint="abc",
                pages=[dict(lang="en", title="Example", revision=11, sha="a" * 64)],
            ),
        )
        self.db.execute(
            "insert into calls(key,qid,fp,kind,status) values(?,'Q1','abc','facts','reserved')",
            (selection.key,),
        )
        for _ in range(2):
            with self.assertRaises(engine.Paid):
                dispatch(selection)
        self.assertFalse(self.sent)
        lifecycle.make_schema(self.db)
        self.db.execute("insert into life133_plan values('Q1','2000-01-01','review','held')")
        self.db.execute("update jobs set state='queued'")
        self.assertEqual(self.db.execute("select state from jobs").fetchone(), ("held",))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("update jobs set state='running'")

    def test_duplicate_event_verifies_saved_payload(self):
        from backend.pipelines.wiki.status_events import LocalProdSender
        from backend.status.metrics import event

        path = self.root / "status.db"
        with patch.dict(os.environ, STATUS_DB=str(path)):
            sender = LocalProdSender(self.root / "outbox.jsonl")
            for module in ("wiki", "profiles"):
                raw = json.dumps(event(module, "task", "synthetic", at=100, ok=True)).encode()
                self.assertEqual(sender._deliver_raw(raw), "accepted_verified")
                self.assertEqual(sender._deliver_raw(raw), "duplicate_verified")
                changed = json.dumps(event(module, "task", "synthetic", at=100, ok=False)).encode()
                self.assertEqual(sender._deliver_raw(changed), "unconfirmed")
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("select count(*) from events").fetchone()[0], 2)

    def test_replay_usage_after_receiver_commit(self):
        from backend.harness.accounting import index, initialize, queue_usage
        from backend.harness.receipts import now
        from backend.pipelines.wiki.status_events import flush_usage

        status = self.root / "status.db"
        identity = initialize(self.root)["indexId"]
        with patch.dict(
            os.environ, STATUS_ENABLED="1", STATUS_DB=str(status), UNIRANK_MODEL_INDEX_ID=identity
        ):
            with index(self.root / "index.sqlite") as db:
                queue_usage(db, "wiki", "a" * 64, dict(finished=now(), bill=dict(input=12, output=4)))
            self.assertEqual(flush_usage()["sent"], 1)
            with index(self.root / "index.sqlite") as db:
                db.execute("update outbox set delivered=0")
            self.assertEqual(flush_usage()["sent"], 1)
            self.assertEqual(flush_usage()["sent"], 0)
            with closing(sqlite3.connect(status)) as db:
                (row,) = db.execute(
                    "select data from events where module='wiki' and kind='usage'"
                ).fetchall()
                self.assertEqual(json.loads(row[0])["tokens"], 16)

    def test_revision_reuse_and_meter(self):
        blocks = [
            dict(
                body="| students = 1,200 (2021)",
                language="en",
                title="Example",
                revision_id=44,
                evidence_id="e1",
            )
        ]
        cache = self.root / "cache"
        self.auto_settle = False
        for _ in range(2):
            with self.assertRaisesRegex(AdapterError, "settlement") as pending:
                model.extract_facts("Q1", blocks, cache, False)
        self.assertEqual(self.sent, ["facts"])
        self.assertFalse(list(cache.rglob("*.json")))
        root = model.ledger("wiki-refresh")
        key = pending.exception.key
        self.assertFalse(lookup(root, key)["settled"])
        record = hashlib.sha256(b"mock-1").hexdigest() + "|2|12|4|7|1|ok"
        self.assertFalse(settle(root, key, [record])["reused"])
        self.assertTrue(settle(root, key, [record])["reused"])
        for replay in (False, True):
            self.assertEqual(model.extract_facts("Q1", blocks, cache, replay)["facts"][0]["value"], 1200)
        saved = next((cache / "facts").glob("*.json"))
        data = json.loads(saved.read_bytes())
        self.assertTrue(data["provenance"]["settled"])
        self.assertEqual(key, data["provenance"]["call_id"])
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.root / "empty.db")):
            with self.assertRaises(AdapterError):
                model.extract_facts("Q1", blocks, cache, True)
        data["provenance"]["call_id"] = "b" * 64
        saved.write_text(json.dumps(data))
        with self.assertRaises(AdapterError):
            model.extract_facts("Q1", blocks, cache, True)
        self.auto_settle = True
        saved.unlink()
        model.extract_facts("Q1", blocks, cache, False)
        self.assertEqual(len(self.sent), 1)
        blocks[0]["revision_id"] = 45
        model.extract_facts("Q1", blocks, cache, False)
        self.assertEqual(len(self.sent), 2)

    def test_timeout_does_not_dispatch_again(self):
        blocks = [
            dict(
                body="| students = 1,200 (2021)",
                language="en",
                title="Example",
                revision_id=44,
                evidence_id="e1",
            )
        ]
        with patch.object(self, "respond", side_effect=httpx.ReadTimeout("timeout")) as calls:
            for _ in range(2):
                with self.assertRaisesRegex(AdapterError, "gateway.timeout"):
                    model.extract_facts("Q1", blocks, self.root / "cache", False)
            calls.assert_called_once()

    def test_global_consumer_isolates_missing_and_caps_unbilled_retries(self):
        from backend.pipelines.wiki.adapters import MissingPage
        from backend.pipelines.wiki.global_rank import worker

        lifecycle.make_schema(self.db)
        body = json.dumps(dict(qid="Q1", links={"en": "Example"}, prior=False))
        self.db.execute("insert into inputs values('Q1',?)", (body,))
        events = Mock()
        with (
            patch.object(worker, "load_ok", return_value=True),
            patch.object(worker, "extract") as extract,
        ):
            for exc, expected in [
                (AdapterError("transport"), "queued"),
                (AdapterError("transport"), "queued"),
                (AdapterError("transport"), "failed"),
                (MissingPage("absent"), "no_page"),
            ]:
                extract.side_effect = exc
                self.db.execute("update jobs set state='queued',next=0")
                worker.put(self.db, "pause", 0)
                self.db.commit()
                worker.consume(self.db, self.root, True, events)
                self.assertEqual(self.db.execute("select state from jobs").fetchone(), (expected,))
        self.assertEqual(events.emit.call_count, 2)
        self.assertFalse(self.sent)
