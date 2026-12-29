"""Regression checks using the local pilot projection, never production."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sqlite3
from types import SimpleNamespace

from jsonschema import Draft7Validator
from backend.pipelines.wiki.pilot.audit import bind_quote
from backend.pipelines.wiki.pilot.extract import PROPS
from backend.pipelines.wiki.live_tags import load_snapshot
from backend.pipelines.wiki.tags import aggregate
from backend.pipelines.wiki.validate import ROOT

try:
    from backend.status import metrics
except ImportError:
    metrics = None


class PilotTests(unittest.TestCase):
    def test_registry_and_snapshot(self):
        directory = ROOT/"pilot"
        snapshot = load_snapshot(directory/"snapshot.json")
        data = json.loads((directory/"roster.json").read_text(encoding="utf-8"))
        props = json.loads((directory/"pageprops.json").read_text())
        self.assertEqual(hashlib.sha256(json.dumps(props, sort_keys=True).encode()).hexdigest(), PROPS)
        self.assertEqual(len(data), 31)
        self.assertEqual(len({x["qid"] for x in data if x["cohort"] == "item95"}), 30)
        for row in data:
            qid = row["qid"]
            self.assertEqual(row["title"], snapshot["entities"][qid]["sitelinks"]["enwiki"])
            self.assertEqual(len(props["en"]["pages"][qid]), 1)
        self.assertEqual([c["object"] for c in snapshot["entities"]["Q4881210"]["claims"]], ["Q1970502"])

    def test_quote_offset_and_unknown(self):
        page = dict(language="zh", page_id=1, revision_id=2, body_sha256="a"*64, body="大学原句")
        for quote, offset in [("", 0), ("原句", 1), ("原句", -2), ("错误", 2)]:
            with self.assertRaises(ValueError):
                bind_quote(page, quote, offset, {})
        ref = bind_quote(page, "原句", 2, dict(call_id="x", retrieval="cli_text_checked"))
        self.assertEqual(ref["offset"], 2)

    def test_f74df60_schema_and_conflict(self):
        schema = (ROOT/"schemas/tag-output.schema.json").read_text(encoding="utf-8")
        self.assertEqual(hashlib.sha256(schema.encode()).hexdigest(),
                         "9c67ae6131fd0e0906df996cb747d5d3a0a904727b52b7bba3aaeec0e45be09f")
        record = dict(qid="Q1", label="ivy_league", stable_id="label:ivy_league:v1", relation_type="test",
                      period_from="1954", period_to=None, fixture=True, evidence_origin="synthetic",
                      wikidata={"asserted": True})
        for order in [["positive", "negative"], ["negative", "positive"]]:
            [result] = aggregate([dict(record, wikipedia={"status": s}) for s in order])
            self.assertEqual(result["decision"], "conflict")
            self.assertEqual(result["evidence_state"], "review")
            self.assertEqual(result["period"], {"start": "1954", "end": None, "verified": False})
            self.assertNotIn("outcome", result)
            self.assertNotIn("evidence_status", result)


@unittest.skipIf(metrics is None, "set PYTHONPATH to Jack status contract 3402663")
class StatusTests(unittest.TestCase):
    def test_successor_batch_changes(self):
        from backend.pipelines.wiki.pilot.outbox import changes_since
        with tempfile.TemporaryDirectory() as temp, patch.dict("os.environ", {"WIKI_PREVIOUS_BATCH": "prior"}):
            root, prior = Path(temp)/"new", Path(temp)/"prior"
            with self.assertRaises(FileNotFoundError):
                changes_since(root, "run-next")
            for folder in (root, prior):
                (folder/"run").mkdir(parents=True)
                (folder/"result").mkdir()
                (folder/"run/records.jsonl").write_text(json.dumps(dict(
                    kind="Observation", id="x", recorded_at=folder.name, value=1)))
                (folder/"result/tag-records.jsonl").write_text(json.dumps(dict(record_id="y", decision="unknown")))
            def sha(path):
                return hashlib.sha256((prior/path).read_bytes()).hexdigest()
            (prior/"result/proof.json").write_text(json.dumps(dict(
                validated=dict(ok=True), offline_replay=True, tag_sha256=sha("result/tag-records.jsonl"),
                manifest=dict(run_id="run-prior", records_sha256=sha("run/records.jsonl")))))
            self.assertEqual(changes_since(root, "run-next"), [])
            (root/"result/tag-records.jsonl").write_text('{"record_id":"y","decision":"supported"}')
            [change] = changes_since(root, "run-next")
            self.assertEqual(change[:3], ("candidate-tags", "y", "updated"))
            (prior/"run/records.jsonl").write_text("")
            with self.assertRaises(ValueError):
                changes_since(root, "run-next")

    def test_isolation(self):
        from backend.pipelines.wiki.pilot.isolation import test
        test()

    def test_day_split_retry_and_real_counts(self):
        from backend.pipelines.wiki.pilot.outbox import outputs, usage
        from backend.pipelines.wiki.pilot.status import wire
        a, b = 16*3600-1, 16*3600
        changes = [("facts", "1", "added", a), ("facts", "1", "added", a),
                   ("facts", "2", "added", b), ("facts", "3", "added", b+1)]
        items = list(outputs("batch", changes))
        self.assertEqual([e["count"] for e in items], [1, 2])
        self.assertNotEqual(items[0]["id"], items[1]["id"])
        self.assertEqual(list(outputs("batch", [])), [])
        with sqlite3.connect(":memory:") as db:
            for expected in (1, 0):
                for e in items:
                    self.assertEqual(metrics.record(db, e, now=b+2), expected)
            self.assertEqual(db.execute("select sum(json_extract(data,'$.count')) from events").fetchone()[0], 3)
        for count in [0, 1000001, True]:
            with self.assertRaises(ValueError):
                wire(dict(items[0], count=count), b+2)
        self.assertIsNone(usage({"tokens": {}}))
        self.assertIsNone(usage({"tokens": dict(input=1,output=3), "historical": True}))
        self.assertEqual(usage(dict(tokens=dict(input=3,output=4,reasoning=10), call_id="x", ended_ms=7000))["tokens"], 7)

    def test_wire(self):
        from backend.pipelines.wiki.pilot.status import wire
        schema = json.loads((Path(metrics.__file__).resolve().parents[2]/"contracts/status-v1.json").read_text())
        for kind, data in [("heartbeat", dict(active=1, backlog=2)), ("task",dict(ok=False)),
                           ("usage", dict(tokens=7)), ("output",dict(count=700, action="updated"))]:
            e = metrics.event("wiki",kind,"private identifier",at=100,**data)
            Draft7Validator(schema).validate(e)
            raw = wire(e, 100)
            self.assertLessEqual(len(raw), 1024)
            self.assertNotIn(b"private identifier",raw)
            for bad in (dict(e,detail="sensitive"), dict(e,id="private identifier"),dict(e,at=101)):
                with self.assertRaises(ValueError):
                    wire(bad,100)

    def test_transport_enables_only_verified_receipts(self):
        from backend.pipelines.wiki.pilot.status import send
        e = metrics.event("wiki","task","test",ok=True)
        def offline(*args, **kw):
            raise OSError
        with patch.dict("os.environ",{"STATUS_ENABLED":"0","STATUS_SSH":"test"}):
            self.assertEqual(send(e,offline),"disabled")
        with patch.dict("os.environ",{"STATUS_ENABLED":"1","STATUS_SSH":"test"}):
            self.assertEqual(send(e,offline),"unconfirmed")
            self.assertEqual(send(metrics.event("wiki","heartbeat",1,at=1,active=0,backlog=0),offline),"expired")
            for final, result in [(b"", "unconfirmed"), (b"verified", "accepted_verified")]:
                bodies = []
                def response(cmd, input, **kw):
                    bodies.append(input)
                    return SimpleNamespace(returncode=0,stdout=final if cmd[-1].endswith("--verify") else b"accepted")
                self.assertEqual(send(e,response), result)
                self.assertEqual(bodies[0],bodies[1])
