import sys
import unittest
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import tempfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend/status"))
import workflows as w
import serve

class Monitor(unittest.TestCase):
    def test_task_privacy(self):
        job=dict(school="private",result="done",secret="test",kind="script",target="url")
        out=serve.workflow(dict(state="idle",at=500,recent=[job]*6,tokens=90),500,{})
        self.assertEqual(out["recent"],[{"result":"done"}]*3)
        self.assertIsNone(out["tokens"])
        self.assertEqual(serve.public_task(job,{"private":["城市","City"]})["school"]["en"],"City")

    def test_stale(self):
        for now in (621,490):
            self.assertEqual(serve.workflow(dict(state="running",at=500,active=1),now,{}),{"state":"stale"})

    def test_meter(self):
        call=dict(call_id="a",ended_ms=90000000,tokens=dict(input=12,output=4))
        self.assertEqual(w.usage([call,call],90001)["tokens"],16)
        with self.assertRaises(ValueError):
            w.usage([call,dict(call,ended_ms=1000)],90001)
        self.assertEqual(w.history([0,7200,89999,90000],90001),[1]+[0]*21+[1,1])

    def test_batch(self):
        jobs=[w.task(str(i),i,"done") for i in range(5)]+[w.task("x",6,"blocked"),w.task("y",7,"queued")]
        row=w.batch(jobs,8)
        self.assertEqual([x["at"] for x in row["recent"]],[6,4,3])
        self.assertEqual((row["failed"],row["backlog"]),(1,1))

    def test_discovery(self):
        release="catalog-test"
        now=1000
        rows={"Q1":dict(status="active",attemptedAt=999500,lastSuccess=999500,nextRetry=2000000),
              "Q2":dict(status="quarantined",attemptedAt=900000,nextRetry=2000000),
              "Q3":dict(status="deferred",attemptedAt=1000000,nextRetry=1000),
              "Q4":dict(status="deferred",attemptedAt=1000000,nextRetry=5000000,leaseUntil=1000000*1000),
              "Q5":{}, "Q6":{}}
        with tempfile.TemporaryDirectory() as tmp:
            db=sqlite3.connect(Path(tmp)/"discovery.sqlite")
            db.execute("CREATE TABLE discovery(release TEXT,qid TEXT,data TEXT)")
            db.executemany("INSERT INTO discovery VALUES(?,?,?)",
                [(release,q,json.dumps(d)) for q,d in rows.items()])
            db.commit()
            db.close()
            ro=lambda p: closing(sqlite3.connect(Path(p).resolve().as_uri()+"?mode=ro",uri=True))
            out=w.discovery(now,ro,Path(tmp),{"translator":dict(running=1)})
            stopped=w.discovery(now,ro,Path(tmp),{"translator":dict(running=0)})["state"]
        self.assertEqual((out["total"],out["completed"],out["failed"]),(6,4,1))
        self.assertEqual(out["enqueued"],6)
        self.assertEqual([x["school"] for x in out["recent"]],["Q1","Q2"])
        self.assertEqual([x["result"] for x in out["recent"]],["done","failed"])
        self.assertEqual([x["school"] for x in out["current"]],["Q4"])
        self.assertEqual([x["school"] for x in out["queued"]],["Q3"])
        self.assertEqual((out["backlog"],out["retries"]),(1,3))
        self.assertIsNone(out["tokens"])
        self.assertEqual(out["state"],"running")
        self.assertEqual(stopped,"stopped")

    def test_catalog_pool(self):
        release="catalog-test"
        with tempfile.TemporaryDirectory() as home:
            self.assertIsNone(w.catalog_pool(release,Path(home)))
            path=Path(home)/"project/unirank-news/public/data"/release
            path.mkdir(parents=True)
            (path/"manifest.json").write_bytes(json.dumps(
                {"release":release,"selection":{"qualityPassedCount":9696}}).encode())
            self.assertEqual(w.catalog_pool(release,Path(home)),9696)

    def test_discovery_pool(self):
        release="catalog-test"
        now=1000
        with tempfile.TemporaryDirectory() as tmp:
            db=sqlite3.connect(Path(tmp)/"discovery.sqlite")
            db.execute("CREATE TABLE discovery(release TEXT,qid TEXT,data TEXT)")
            db.executemany("INSERT INTO discovery VALUES(?,?,?)",
                [(release,q,json.dumps(dict(status="active",attemptedAt=900000,nextRetry=2000000)))
                 for q in ("Q1","Q2","Q3")])
            db.commit()
            db.close()
            ro=lambda p: closing(sqlite3.connect(Path(p).resolve().as_uri()+"?mode=ro",uri=True))
            out=w.discovery(now,ro,Path(tmp),{"translator":dict(running=1)},pool=9696)
        self.assertEqual((out["total"],out["enqueued"],out["completed"]),(9696,3,3))

    def test_discovery_projection(self):
        row=dict(state="queued",at=900,active=0,backlog=1,total=9696,completed=973,failed=433,
                 retries=913,enqueued=1000,tokens=None,current=[],queued=[dict(school="Q1")],recent=[])
        out=serve.workflow(row,1000,{})
        self.assertEqual((out["state"],out["retries"],out["completed"]),( "queued",913,973))
        self.assertEqual((out["total"],out["enqueued"]),(9696,1000))
        self.assertIsNone(out["tokens"])

if __name__=="__main__":
    unittest.main()
