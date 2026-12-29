import json
import os
import sqlite3
import tempfile
import time
from contextlib import closing
from unittest.mock import patch
import unittest
from pathlib import Path

from backend.agents.research.status import flush
from backend.agents.research.store import Store
from backend.status import collect, collection_stats, metrics, research_monitor, serve


class Projection(unittest.TestCase):
    def test_research_outbox_replay_and_heartbeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            receiver = root / "events.db"
            store = Store(root, {})
            with closing(store.db), patch.dict(os.environ, STATUS_ENABLED="0", STATUS_DB=str(receiver)):
                store.heartbeat()
                with store.write():
                    store.event("task", "private-id", ok=False)
                    store.event("usage", "private-id", tokens=11)
                    store.event("output", "private-id", action="added")
                self.assertEqual(flush(store), {"state":"disabled"})
                now = int(time.time())
                with closing(sqlite3.connect(receiver)) as db, db:
                    for (data,) in store.db.execute("SELECT payload FROM outbox"):
                        self.assertNotIn("private-id", data)
                        event = json.loads(data)
                        self.assertEqual(metrics.record(db, event, now), 1)
                        self.assertEqual(metrics.record(db, event, now), 0)
                row = collect.module("research", now)
                view = serve.project("research", dict(row, at=now), now)
                self.assertEqual(view["state"], "ok")
                self.assertEqual([view[k] for k in ("active","backlog","tasks","ok","tokens","added")],
                                 [0,0,1,0,11,1])

    def test_cohort_rollover_and_redaction(self):
        now = 86400 - 28800
        cohort = dict(state="complete", at=now, universe=10, seeds=7, excluded=2, held=1,
                      withSite=5, published=4, refresh=3, private="raw-title")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "snapshot.json"
            path.write_text(json.dumps(dict(workflows=dict(cohorts=cohort))))
            response = serve.response(path, now)
            self.assertEqual(response["cohorts"]["state"], "ok")
            self.assertNotIn("raw-title", json.dumps(response))
            self.assertEqual(serve.response(path, now+121)["cohorts"], {"state":"stale"})
            path.write_text("invalid")
            self.assertEqual(serve.response(path, now)["cohorts"], {"state":"missing"})
        self.assertNotEqual(collection_stats.beijing_day(now-1), collection_stats.beijing_day(now))

    def test_approved_ranking_survives_a_missing_budget_and_detects_corruption(self):
        now = 180000
        counts = dict.fromkeys(serve.RANKING_FIELD_KEYS, 0)
        counts.update(schools=20, metrics=20, total=400, completed=400, noData=400,
                      schoolNotFound=400, completeSchools=20, baselineRetained=60, progressAt=now)
        summary = dict(schema="research.ranking.operations/2",
                       order="f8129d6745b4efa7dad40e664d1ec37679a775d8cf3a39fa10cfb3d55290f99b",
                       selection="4689b8a6be6fd644969994df47c6e53353bdba3c8ad4cfcf5d500521f8b6c0c2",
                       result="a"*64, counts=counts, hours=[[50,400,0,0]])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / "operations.json"
            doc = dict(summary=summary, digest=research_monitor.fingerprint(summary))
            path.write_text(json.dumps(doc))
            ranking = research_monitor.ranking_snapshot(now, path.parent)
            flow = dict(state="missing", at=now, rankingResearch=ranking)
            visible = serve.ledger_response("research", flow, now, {}, serve.workflow)
            self.assertEqual(visible["rankingResearch"]["completed"], 400)
            ranking["private"] = "internal"
            self.assertEqual(serve.ledger_response("research", flow, now, {}, serve.workflow),
                             {"state":"missing"})
            counts["completed"] = 1
            path.write_text(json.dumps(doc))
            with self.assertRaises(ValueError):
                research_monitor.ranking_snapshot(now, path.parent)
