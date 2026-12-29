"""No external HTTP, subprocess or database service required."""

import base64
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import httpx

from backend.harness import accounting, gateway
from backend.harness.jobs import run_model
from backend.agents.research.ranking import acquire, agent, inference, offline, sandbox
from backend.agents.research.ranking.sources import LOOKUPS
from backend.ranking.rosters.roster_client import decode
from backend.agents.research.store import digest, encode

Q, OTHER = (v["qid"] for v in LOOKUPS["entities"][:2])


class Isolated(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.index = self.root / "index.sqlite"
        self.enterContext(patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.index),
                                     UNIRANK_MODEL_INDEX_ID=""))
        self.row = {
            "qid": Q,
            "title": "University of Liberia",
            "language": "en",
            "websites": ["https://ul.edu.lr/"],
        }
        self.plan = {"selectionSha256": LOOKUPS["selectionSha256"], "schools": [self.row]}
        self.packet = {"qid": Q, "scope": "institution", "blocks": [{"text": "Public excerpt"}]}
        self.doc = {"packet": self.packet, "canRead": True, "selection": self.plan["selectionSha256"]}
        self.mock = offline.Gateway(self.packet, {"result": {"qid": Q, "rows": []}})

    def execute(self, mock):
        return inference.execute(
            self.root, self.plan, self.doc, *inference.specification(self.row, self.doc), mock=mock
        )

    def test_meter_and_resume(self):
        answer = self.execute(self.mock)
        self.assertEqual((answer["state"], answer["calls"], len(self.mock.bills)), ("completed", 1, 2))
        self.assertTrue(self.execute(self.mock)["reused"])
        self.assertEqual(len(self.mock.bills), 2)
        with self.assertRaises(ValueError):
            inference.reserve(self.root, self.plan)
        with patch.object(
            inference, "selected", return_value=(None, None, inference.specification(self.row, self.doc)[1])
        ):
            bills = [x.removesuffix("ok") for x in self.mock.bills]
            self.assertEqual(inference.settle(self.root, Q, bills)["quota"], 0)
            with self.assertRaises(ValueError):
                inference.settle(self.root, Q, [x.replace("|100|", "|99|") for x in bills])
            self.assertEqual(inference.reserve(self.root, self.plan), 0)
        self.doc["version"] = "changed"
        with self.assertRaises(ValueError):
            self.execute(self.mock)
        self.doc.pop("version")
        path = self.root / "jobs" / Q / "attempts/0001/manifest.json"
        altered = decode(path.read_bytes())
        altered["environment"]["python"] = "0"
        acquire.save_json(path, altered)
        with self.assertRaises(ValueError):
            self.execute(self.mock)
        self.assertEqual(len(self.mock.bills), 2)

    def test_restore_ledger_after_finish_before_projection(self):
        self.execute(self.mock)
        (self.root / "jobs" / Q / "attempts/0001/receipt.json").unlink()
        (self.root / "runs" / (Q + ".json")).unlink()
        out = self.execute(self.mock)
        self.assertTrue(out["reused"])
        self.assertEqual(out["state"], "completed")
        self.assertEqual(len(self.mock.bills), 2)

    def test_shared_mapping_rejects_foreign_id_before_tool_and_second_post(self):
        from harness_test import TURN, response

        run_model(self.root / "other", TURN, mock=lambda _: response(identifier=f"offline-{Q}-1"))
        result = self.execute(self.mock)
        self.assertEqual(result["state"], "execution_unknown")
        self.assertEqual(result["calls"], 0)
        with self.assertRaises(ValueError):
            inference.close_nonstream(self.root, Q, inference.stored(self.root, Q),
                                      [result["requestIds"][0] + "|2|10|4|7|1|error"])
        self.assertTrue(self.execute(self.mock)["reused"])
        self.assertEqual(len(self.mock.bills), 1)
        with self.assertRaises(ValueError):
            inference.reserve(self.root, self.plan)

    def test_history_binds_sealed_packet_without_crawler_state(self):
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX=""):
            self.execute(self.mock)
        packet = self.root / "packets" / (Q + ".json")
        os.environ["UNIRANK_MODEL_INDEX_ID"] = accounting.initialize(self.root)["indexId"]
        acquire.save_json(packet, self.doc)
        with patch.object(inference, "pin", return_value=self.plan):
            for _ in range(2):
                self.assertEqual(inference.index_history(self.root), {"indexed": 1, "pending": 1})
            acquire.save_json(packet, dict(self.doc, version="changed"))
            with self.assertRaises(ValueError):
                inference.index_history(self.root)
        with closing(sqlite3.connect(self.index)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM requests WHERE details IS NULL").fetchone(), (2,))
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone(), (0,))

    def test_projection_without_shared_proof_cannot_advance_research(self):
        self.execute(self.mock)
        record = inference.stored(self.root, Q)
        acquire.save_json(self.root / "metered" / (Q + ".json"),
                          dict(qid=Q, execution=digest(record), records=self.mock.bills))
        with self.assertRaises(ValueError):
            inference.reserve(self.root, self.plan)
        self.assertEqual(len(self.mock.bills), 2)

    def test_real_settlement_rebuilds_projection_without_rebilling(self):
        os.environ["UNIRANK_MODEL_INDEX_ID"] = accounting.initialize(self.root)["indexId"]
        text, spec = inference.specification(self.row, self.doc)
        acquire.save_json(self.root / "checks/runtime.json",
                          dict(agent.environment(), skill_sha256=inference.SKILL, gateway=0))
        with (patch.object(gateway, "endpoint", return_value=(gateway.OFFLINE, "offline")),
              patch.object(inference, "endpoint", return_value=(gateway.OFFLINE, "offline")),
              patch.object(httpx, "AsyncHTTPTransport", return_value=httpx.MockTransport(self.mock))):
            first = inference.execute(self.root, self.plan, self.doc, text, spec, live=True)
        self.assertEqual(first["state"], "completed")
        with patch.object(inference, "selected", return_value=(self.doc, text, spec)):
            with patch.object(inference, "save_json", side_effect=OSError), self.assertRaises(OSError):
                inference.settle(self.root, Q, self.mock.bills)
            replay = inference.execute(self.root, self.plan, self.doc, text, spec)
            self.assertTrue(replay["reused"])
            self.assertEqual(inference.reserve(self.root, self.plan), 0)
            self.assertEqual(inference.settle(self.root, Q, self.mock.bills)["count"], 2)
        with closing(sqlite3.connect(self.index)) as db:
            events = [decode(r[0]) for r in db.execute("SELECT payload FROM outbox")]
            self.assertEqual([(e["module"], e["tokens"]) for e in events], [("research", 110)] * 2)
            self.assertEqual(len({e["id"] for e in events}), 2)
        with closing(sqlite3.connect(self.root / "model-ledger/research.db")) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox WHERE kind='usage'").fetchone(), (0,))
        self.assertEqual(len(self.mock.bills), 2)

    def modified_reply(self, **changes):
        def reply(request):
            response = self.mock(request)
            return httpx.Response(
                200,
                headers={"x-oneapi-request-id": response.headers["x-oneapi-request-id"]},
                json=dict(response.json(), **changes),
            )

        return reply

    def test_exact_mapped_model_and_replay(self):
        reply = self.modified_reply(model=gateway.MAPPED_MODEL)
        self.assertEqual(self.execute(reply)["state"], "completed")
        self.assertTrue(self.execute(reply)["reused"])
        self.assertEqual(len(self.mock.bills), 2)
        ex = inference.stored(self.root, Q)["execution"]
        self.assertEqual(len(ex["responses"]), 2)
        for i, (diag, request) in enumerate(zip(ex["responses"], ex["requests"], strict=True), 1):
            path = self.root / "jobs" / Q / "attempts/0001" / f"response-{i}.json"
            self.assertEqual(diag, decode(path.read_bytes()))
            self.assertEqual(diag["id_sha256"], request["id_sha256"])
            self.assertEqual(diag["model"], "mapped")
            self.assertIsNone(gateway.response_fault(diag))

    def test_reject_unknown_model_without_preserving_untrusted_name(self):
        out = self.execute(self.modified_reply(model=gateway.MAPPED_MODEL + "-private"))
        self.assertEqual((out["reason"], out["calls"], len(self.mock.bills)), ("model.unexpected-name", 0, 1))
        ex = inference.stored(self.root, Q)["execution"]
        self.assertNotIn("private", encode(ex))
        self.assertEqual(gateway.response_fault(ex["responses"][0]), out["reason"])

    def test_wrong_choice_count_is_distinct(self):
        for choices in ([], [{}, {}], None, {"foo": "private"}):
            shape = gateway.response_shape({"choices": choices, "model": gateway.MAPPED_MODEL})
            self.assertEqual(gateway.response_fault(shape), "model.choice-count")
            self.assertNotIn("private", encode(shape))
        out = self.execute(self.modified_reply(choices=[{}, {}]))
        self.assertEqual((out["reason"], out["calls"], len(self.mock.bills)), ("model.choice-count", 0, 1))

    def test_unknown_and_manual_closure(self):
        calls = []

        def failed(request):
            calls.append(request)
            return httpx.Response(503, headers={"x-oneapi-request-id": "hidden-id"}, text="api_key=private")

        result = self.execute(failed)
        self.assertEqual(result["state"], "execution_unknown")
        self.assertTrue(self.execute(failed)["reused"])
        self.assertEqual(len(calls), 1)
        with self.assertRaises(ValueError):
            inference.reserve(self.root, self.plan)
        prior = inference.stored(self.root, Q)
        self.assertNotIn("hidden-id", encode(prior))
        self.assertNotIn("private", encode(prior))
        receipt = digest(b"hidden-id") + "|2|12|0|4|1|"
        with self.assertRaises(ValueError):
            inference.close_nonstream(self.root, Q, prior, [receipt + "ok"])
        self.assertEqual(inference.close_nonstream(self.root, Q, prior, [receipt + "error"])["quota"], 4)
        self.assertEqual(self.execute(failed)["state"], "error")
        with self.assertRaises(ValueError):
            inference.reserve(self.root, self.plan)
        self.assertEqual(len(calls), 1)

    def test_missing_id_and_timeout_never_retry(self):
        hits = []

        def timeout(_):
            hits.append(1)
            raise httpx.ReadTimeout("token=private")

        self.assertEqual(self.execute(timeout)["state"], "execution_unknown")
        self.assertEqual(hits, [1])
        self.assertNotIn("private", encode(inference.stored(self.root, Q)))
        self.assertEqual(inference.stored(self.root, Q)["execution"]["requestIds"], [None])

    def test_no_shell_or_cross_school_tool(self):
        def foreign(request):
            response = self.mock(request)
            data = response.json()
            call = data["choices"][0]["message"]["tool_calls"][0]["function"]
            call["arguments"] = json.dumps({"qid": OTHER})
            return httpx.Response(200, json=data, headers={"x-oneapi-request-id": "denied"})

        out = self.execute(foreign)
        self.assertEqual((out["state"], out["calls"], len(self.mock.bills)), ("error", 0, 1))
        self.assertFalse((self.root / "jobs" / OTHER).exists())

    def test_invalid_answer_cannot_trigger_correction_request(self):
        self.mock.original = {"result": {"qid": OTHER, "rows": []}}
        out = self.execute(self.mock)
        self.assertEqual(
            (out["state"], out["reason"], len(self.mock.bills)), ("error", "extract.invalid-response", 2)
        )

    def test_skill_and_runtime_pin(self):
        self.assertIn("fetch", agent.skill())
        with patch.object(agent, "version", return_value="0"), self.assertRaises(ValueError):
            self.execute(self.mock)
        with patch.object(agent, "SKILL_PATH", Path(__file__)), self.assertRaises(ValueError):
            self.execute(self.mock)
        self.assertEqual(self.mock.bills, [])
        self.assertEqual(
            {decode(p.read_bytes())["stage"] for p in (self.root / "incident-log").iterdir()},
            {"harness", "skill"},
        )

    def test_archived_versions_never_start_new_attempts(self):
        for options in ({"legacy": True}, {"archived": True}):
            text, spec = inference.specification(self.row, self.doc, **options)
            with self.assertRaisesRegex(ValueError, "replay cannot dispatch"):
                inference.execute(self.root, self.plan, self.doc, text, spec, mock=self.mock)
        self.assertFalse(self.mock.bills)
        self.assertFalse((self.root / "jobs").exists())

    def test_real_web_cache_scope_and_restriction(self):
        hits = []

        def capture(spec):
            hits.append(spec["url"])
            return {
                "state": "ok",
                "status": 200,
                "url": spec["url"],
                "attempts": [],
                "hops": [],
                "data": base64.b64encode(b"<p>public original</p>").decode(),
            }

        route = next(acquire.website_plan(self.row))
        for q in (Q, OTHER):
            row = dict(self.row, qid=q)
            with acquire.web_store(self.root, row) as db:
                for _ in range(2):
                    report = acquire.acquire(self.root, self.plan, db, row, route, capture)
                    self.assertEqual(report["resolution"], "ok")
                    self.assertTrue(
                        (self.root / "jobs" / q / "web-ledger/raw" / report["responseDigest"]).is_file()
                    )
        self.assertEqual(len(hits), 2)
        with acquire.web_store(self.root, self.row) as db:
            for i, s in enumerate(list(acquire.website_plan(self.row))[1:]):
                report = acquire.acquire(
                    self.root, self.plan, db, self.row, s, lambda _: {"state": "rate-limit", "attempts": []}
                )
                self.assertEqual((report["resolution"], report["attempt"]), ("blocked", 1 - i))

    def test_download_sandbox_no_unrestricted_fallback(self):
        url = next(x["url"] for x in LOOKUPS["entities"][2]["sources"] if x["url"].endswith("pdf"))
        row = dict(self.row, qid=LOOKUPS["entities"][2]["qid"], websites=[])
        route = ("pdf", "finance", "download", url, {"language": "en"})
        raw = b"%PDF-1.4\n%%EOF"
        with (
            acquire.web_store(self.root, row) as db,
            patch.object(sandbox.subprocess, "run", side_effect=OSError) as run,
        ):
            report = acquire.acquire(
                self.root,
                self.plan,
                db,
                row,
                route,
                lambda spec: {
                    "state": "ok",
                    "attempts": [],
                    "data": base64.b64encode(raw).decode(),
                    "url": url,
                    "status": 200,
                    "hops": [],
                },
            )
            self.assertEqual(report["code"], "parse.pdf-parse")
            self.assertEqual((db.root / "raw" / digest(raw)).read_bytes(), raw)
            self.assertEqual(run.call_count, 1)
            args, kwargs = run.call_args
            self.assertFalse(kwargs["shell"])
            self.assertIn("--unshare-all", args[0])
            self.assertIn("--clearenv", args[0])
            index = args[0].index("--nproc=128")
            self.assertEqual(args[0][index + 1 : index + 3], ["--", "/usr/bin/pdftotext"])
            self.assertLess(args[0].index("--unshare-all"), index)
            self.assertNotIn(url, args[0])
            self.assertEqual(kwargs["input"], raw)
        with self.assertRaises(ValueError):
            sandbox.parse("sh", ["-c", "exit"])
