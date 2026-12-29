"""Text-only campus planning against the shared Pydantic AI runner."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from uuid import uuid4

import httpx

from backend.agents.campus import planning
from backend.harness.jobs import lookup, settle
from backend.pipelines.campus import inference
from backend.pipelines.campus.collection import vision


class Planning(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, {
            "UNIRANK_POOL": str(self.root / "slots.db"),
            "UNIRANK_HARNESS_ROOT": str(self.root),
            "UNIRANK_HARNESS_LIVE": "0",
        }))
        self.enterContext(patch.object(vision, "STATE_DIR", self.root))
        self.posts = []
        self.links = ["Library", "Garden"]
        self.prompt = vision.discovery_prompt("Example") + json.dumps(dict(enumerate(self.links)))

    def transport(self, request):
        self.posts.append(json.loads(request.content))
        common = dict(id="chatcmpl-1", model="qwen4-35b-a3b", object="chat.completion.chunk", created=1)
        message = dict(role="assistant", content=json.dumps(self.answer))
        chunks = [
            dict(**common, choices=[dict(index=0, delta=message, finish_reason=None)]),
            dict(**common, choices=[dict(index=0, delta={}, finish_reason="stop")]),
            dict(**common, choices=[], usage=dict(prompt_tokens=10, completion_tokens=4, total_tokens=14)),
        ]
        raw = "".join("data: " + json.dumps(c) + "\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"x-oneapi-request-id": uuid4().hex}, content=raw.encode())

    def test_discovery_waits_for_settlement_and_reuses_cache(self):
        self.answer = dict(indices=[1], categories=["Campus gardens"])
        real = planning.plan_text
        with patch.object(planning, "plan_text", side_effect=lambda *a, **kw: real(*a, mock=self.transport, **kw)):
            spec = {"name": "Example"}
            args = ("Q1", spec, self.root, {"Q1": self.links}, {})
            with self.assertRaises(vision.InvalidResult):
                vision.discover_school(*args)
            record = json.loads((self.root / "gallery.jsonl").read_text())
            self.assertFalse(record["settled"])
            self.assertFalse(args[-1])
            with self.assertRaises(vision.InvalidResult):
                vision.discover_school(*args)
            settle(self.root, record["task"], [record["requestIds"][0]+"|2|10|4|7|1|ok"])
            self.assertEqual(vision.discover_school(*args)[0], {1})
            self.assertEqual(vision.discover_school(*args)[0], {1})
            args[-1]["Q1"]["settled"] = False
            with self.assertRaises(vision.InvalidResult):
                vision.discover_school(*args)
        self.assertEqual(len(self.posts), 1)
        self.assertTrue(self.posts[0]["stream"])
        self.assertNotIn("tools", self.posts[0])

    def test_plan_requires_four_arrays_and_settlement(self):
        self.answer = dict(aliases=["Example"], landmarks=["Library"], scenes=["Campus"], categories=["Libraries"])
        real = planning.plan_text
        with patch.object(planning, "plan_text", side_effect=lambda *a, **kw: real(*a, mock=self.transport, **kw)):
            def invoke():
                return vision.call("plan", text="Plan Wikimedia Commons photo searches for Example", qid="Q5")

            record = invoke()
            self.assertNotIn("result", record)
            settle(self.root, record["task"], [record["requestIds"][0]+"|2|10|4|7|1|ok"])
            self.assertEqual(invoke()["result"], self.answer)
            self.assertEqual(invoke()["result"], self.answer)
        self.assertEqual(len(self.posts), 1)

    def test_text_replay_rejects_unconfirmed_artifacts_and_preserves_legacy(self):
        prompt = "Plan Wikimedia Commons photo searches for Example"
        digest = hashlib.sha256(prompt.encode()).hexdigest()
        path = self.root / "plans" / f"Q6-{digest}.json"
        path.parent.mkdir()
        answer = dict(aliases=["Example"], landmarks=["Library"], scenes=["Campus"], categories=["Libraries"])
        old = dict(qid="Q6", route="1.19.6", model=vision.model, prompt=prompt, promptHash=digest, result=answer)
        path.write_text(json.dumps(old))
        self.assertEqual(inference.invoke(self.root, "Q6", prompt, replay=self.root)["result"], answer)
        for fields in (dict(settled=False, state="completed"), dict(state="execution_unknown"), {}):
            with self.subTest(fields=fields):
                path.write_text(json.dumps(dict(old, route="plan", **fields)))
                with self.assertRaises(ValueError):
                    inference.invoke(self.root, "Q6", prompt, replay=self.root)

    def test_discovery_cannot_import_or_queue_unconfirmed_indices(self):
        from backend.pipelines.campus.collection import campus_queue, commons_intake

        school = dict(qid="Q7", name="Example", links=[{"title": "Garden"}])
        (self.root / "manifest.json").write_text(json.dumps([school]))
        path = self.root / "discovery.json"
        pending = dict(state="completed", settled=False, indices=[0],
                       linksHash=commons_intake._links_hash(["Garden"]))
        path.write_text(json.dumps({"Q7": pending}))
        with self.subTest(source="file"):
            self.assertEqual(commons_intake.run_import(self.root, path, 1, None)["imported"], {})
        store = campus_queue.collector.CandidateStore(self.root / "queue")

        def response(*args, **kwargs):
            return dict(state="completed", settled=False, result=dict(indices=[0]))

        with self.assertRaises(RuntimeError):
            campus_queue.run_discover(school, store, response, None)
        self.assertFalse(store.load("Q7"))

    def test_partial_index_restore_freezes_cached_plans_and_discovery(self):
        db = self.root / "isolated.sqlite"
        self.enterContext(patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(db)))
        before, after = self.root / "before.sqlite", self.root / "after.sqlite"

        def backup(src, dst):
            with closing(sqlite3.connect(src)) as reader, closing(sqlite3.connect(dst)) as writer:
                reader.backup(writer)

        real = planning.plan_text
        self.enterContext(patch.object(planning, "plan_text", side_effect=lambda *a, **kw: real(*a, mock=self.transport, **kw)))
        self.answer = dict(indices=[1], categories=["Garden"])
        school = dict(qid="Q11", name="Example", links=[{"title": t} for t in self.links])
        (self.root / "manifest.json").write_text(json.dumps([school]))
        args = ("Q11", school, self.root, {"Q11": self.links}, {})
        with self.assertRaises(vision.InvalidResult):
            vision.discover_school(*args)
        selection = json.loads((self.root / "gallery.jsonl").read_text())
        prompt = "Plan Wikimedia Commons photo searches for Example"
        self.answer = dict(aliases=["Example"], landmarks=["Library"], scenes=["Campus"], categories=["Libraries"])
        plan = vision.call("plan", text=prompt, qid="Q11")
        backup(db, before)
        for row in (selection, plan):
            settle(self.root, row["task"], [row["requestIds"][0]+"|2|10|4|7|1|ok"])
        backup(db, after)
        self.assertEqual(vision.discover_school(*args)[0], {1})
        plan = vision.call("plan", text=prompt, qid="Q11")
        file = self.root / "plans" / ("Q11-" + plan["promptHash"] + ".json")
        file.parent.mkdir()
        file.write_text(json.dumps(dict(plan, prompt=prompt)))
        from backend.pipelines.campus.collection.commons_intake import run_import

        def replay():
            return inference.invoke(self.root, "Q11", prompt, replay=self.root)["result"]

        backup(before, db)
        self.assertFalse(lookup(self.root, selection["task"])["settled"])
        self.assertNotIn("result", lookup(self.root, plan["task"]))
        with self.assertRaises(RuntimeError):
            real("Q11", prompt, None, {}, mock=self.transport)
        with self.subTest(source="plan"), self.assertRaises(ValueError):
            replay()
        with self.subTest(source="discovery"), self.assertRaises(vision.InvalidResult):
            vision.discover_school(*args)
        with self.subTest(source="intake"):
            self.assertEqual(run_import(self.root, self.root / "discovery.json", 1, None)["imported"], {})
        backup(after, db)
        self.assertEqual(replay(), self.answer)
        self.assertEqual(vision.discover_school(*args)[0], {1})
        self.assertEqual(run_import(self.root, self.root / "discovery.json", 1, None)["imported"], {"Q11": 1})
        self.assertEqual(len(self.posts), 2)

    def test_legacy_and_disabled_tasks_never_dispatch(self):
        record = {}
        with self.assertRaises(ValueError):
            planning.plan_text("Q1", self.prompt, self.links, record)
        self.assertIsNone(lookup(self.root, record["task"]))
        digest = hashlib.sha256(self.prompt.encode()).hexdigest()
        path = self.root / "gallery.jsonl"
        path.write_text(json.dumps(dict(route="2.6.7", qid="Q3", promptHash=digest)))
        prior = planning.legacy_reference(path, "Q3", digest)
        with self.assertRaises(RuntimeError):
            planning.plan_text("Q3", self.prompt, self.links, record, legacy=prior, mock=self.transport)
        with self.assertRaises(RuntimeError):
            planning.plan_text("Q3", self.prompt, self.links, record, mock=self.transport)
        self.assertEqual(lookup(self.root, record["task"])["state"], "execution_unknown")
        self.assertEqual(self.posts, [])

    def test_live_requires_pinned_index_before_dispatch(self):
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.root / "index.sqlite"), UNIRANK_HARNESS_LIVE="1"):
            os.environ.pop("UNIRANK_MODEL_INDEX_ID", None)
            with self.assertRaisesRegex(ValueError, "missing shared index"):
                planning.plan_text("Q9", self.prompt, self.links, {}, mock=self.transport)
        self.assertFalse(self.posts)

    def test_out_of_range_indices_and_timeouts_freeze(self):
        self.answer = dict(indices=[2])
        record = {}
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                planning.plan_text("Q4", self.prompt, self.links, record, mock=self.transport)
        self.assertEqual(len(self.posts), 1)

        def timeout(request):
            self.posts.append(None)
            raise httpx.ReadTimeout("mock timeout")

        for _ in range(2):
            with self.assertRaises(RuntimeError):
                planning.plan_text("Q2", "Plan Wikimedia Commons photo searches", None, record, mock=timeout)
        self.assertEqual(len(self.posts), 2)
        self.assertEqual(record["state"], "execution_unknown")
