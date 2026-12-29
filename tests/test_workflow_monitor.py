from unittest.mock import patch
import unittest
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import tempfile
from backend.status import collect, serve, workflows as w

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
        self.assertEqual(serve.workflow(dict(state="queued",at=621,coverageAt=500,backlog=99),621,{}),
                         {"state":"stale"})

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
            path=Path(home)/"public/data"/release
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

    @patch("backend.ranking.rosters.monitor.union")
    def test_discovery_four_tables(self, union):
        release="catalog-four"
        base=1797907122460
        now=base//1000+1
        ids = ("Q1542386","Q3183295","Q491511","Q10387830","Q1605513","Q604629","Q500154")
        labels = {}
        with tempfile.TemporaryDirectory() as tmp:
            db=sqlite3.connect(Path(tmp)/"discovery.sqlite")
            db.executescript("""
              CREATE TABLE discovery_roster(qid TEXT,en TEXT,zh TEXT);
              CREATE TABLE discovery_coverage(id INTEGER,release TEXT,updatedAt INTEGER,total INTEGER,
                attempted INTEGER,active INTEGER,ready INTEGER,deferred INTEGER,running INTEGER);
              CREATE TABLE discovery_events(id INTEGER,qid TEXT,startedAt INTEGER,finishedAt INTEGER,
                status TEXT,phase TEXT,leaseUntil INTEGER,calls INTEGER,inputTokens INTEGER,outputTokens INTEGER);
              CREATE TABLE discovery_queue(position INTEGER,qid TEXT);
              CREATE TABLE discovery(release TEXT,qid TEXT,data TEXT);
            """)
            roster = list(ids)+["Q%d"%i for i in range(1,9697-len(ids))]
            union.return_value = set(roster)
            db.executemany("INSERT INTO discovery_roster VALUES(?,?,?)",
                           [(q,"College "+str(i),"示范大学"+str(i)) for i,q in enumerate(roster)])
            db.execute("INSERT INTO discovery_coverage VALUES(1,?,?,9696,976,93,8692,916,1)",
                       (release,base))
            db.executemany("INSERT INTO discovery_events VALUES(?,?,?,?,?,?,?,?,?,?)",[
                (1,"Q604629",base-579,base-71,"quarantined","evidence",0,1,52,10),
                (2,"Q1605513",base-50,base-38,"quarantined","evidence",0,1,52,10),
                (3,"Q10387830",base-28,base-12,"quarantined","evidence",0,1,52,10),
                (4,"Q500154",base-42,None,"running","inspect",base+600000,0,None,None)])
            db.executemany("INSERT INTO discovery_queue VALUES(?,?)",
                           [(1,"Q1542386"),(2,"Q3183295"),(3,"Q491511")])
            # Legacy table deliberately stale and wrong; it must be ignored.
            db.execute("INSERT INTO discovery VALUES(?,?,?)",
                       (release,"Q1",json.dumps(dict(status="active",attemptedAt=base))))
            db.commit(); db.close()
            out=w.discovery(now,collect.readonly,Path(tmp),{"translator":dict(running=1)},labels=labels)
            expired=w.discovery((base+600000)//1000+10,collect.readonly,Path(tmp),
                                {"translator":dict(running=1)})
            path = Path(tmp)/"snapshot.json"
            collect.save_snapshot(path,{"workflows":{"discovery":dict(out,at=now)}},labels)
            public=serve.response(path,now)["workflows"]["discovery"]
            path.with_name("news-labels.json").write_text('{"Q1542386":["forged","forged"]}')
            self.assertNotIn("school",serve.response(path,now)["workflows"]["discovery"]["queued"][0])
        self.assertEqual(out["total"],9696)
        self.assertEqual((out["completed"],out["sources"],out["backlog"],out["retries"]),
                         (976,93,8692,916))
        self.assertEqual((out["failed"],out["active"]),(3,1))
        self.assertEqual([x["school"] for x in out["queued"]],
                         ["Q1542386","Q3183295","Q491511"])
        self.assertEqual([x["school"] for x in out["recent"]],
                         ["Q10387830","Q1605513","Q604629"])
        self.assertEqual(out["current"][0]["school"],"Q500154")
        self.assertEqual(sum(n for n in out["tokenHours"] if n is not None),186)
        self.assertEqual(out["state"],"running")
        self.assertEqual((expired["active"],expired["current"],expired["state"]),(0,[],"queued"))
        self.assertEqual([x["school"]["en"] for x in public["queued"]],
                         ["College 0","College 1","College 2"])
        self.assertEqual((public["calls"], public["meteredCalls"]),(3,3))
        self.assertNotRegex(json.dumps(public),r"Q[0-9]+")
        self.assertEqual(public["tokens"],186)
        self.assertEqual(public["sources"],93)

    @patch("backend.ranking.rosters.monitor.union", return_value={"Q1","Q2","Q3","Q4"})
    def test_discovery_unknown_usage_and_event_order(self, union):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = 180000
            end = now*1000
            with closing(sqlite3.connect(root/"discovery.sqlite")) as db:
                db.executescript("""
                  PRAGMA journal_mode=WAL;
                  CREATE TABLE discovery_coverage(id,updatedAt,total,attempted,active,ready,deferred);
                  INSERT INTO discovery_coverage VALUES(1,180000000,4,3,1,1,1);
                  CREATE TABLE discovery_roster(qid PRIMARY KEY,en,zh);
                  INSERT INTO discovery_roster VALUES('Q1','One','甲'),('Q2','Two','乙'),('Q3','Three','丙'),('Q4','Four','丁');
                  CREATE TABLE discovery_queue(position,qid);
                  INSERT INTO discovery_queue VALUES(1,'Q4');
                  CREATE TABLE discovery_events(id,qid,startedAt,finishedAt,status,leaseUntil,calls,inputTokens,outputTokens);
                """)
                db.executemany("INSERT INTO discovery_events VALUES(?,?,?,?,?,?,?,?,?)",[
                    (2,'Q2',end-80,end-30,'quarantined',0,1,12,None),
                    (3,'Q3',end-85,end-30,'deferred',0,2,None,None),
                    (1,'Q1',end-5,end-2,'active',0,0,None,None),
                    (4,'Q4',end-1,None,'running',end,1,500,500),
                    (5,'Q1',0,end-25*3600000,'active',0,99,999,999)])
                db.commit()
                def sample():
                    raw=w.discovery(now,collect.readonly,root,{"translator":{"running":1}})
                    return raw,serve.workflow(dict(raw,at=now),now,{})
                flow,public = sample()
                self.assertEqual([x["school"] for x in flow["recent"]],["Q1","Q3","Q2"])
                self.assertEqual((public["active"],public["calls"],public["meteredCalls"]),(0,3,0))
                self.assertIsNone(public["tokens"])
                self.assertEqual(public["tokenHours"],[None]*24)
                db.execute("UPDATE discovery_events SET outputTokens=8 WHERE id=2")
                db.commit()
                _,public=sample()
                self.assertEqual((public["calls"],public["meteredCalls"],public["tokens"]),(3,1,20))
                db.execute("UPDATE discovery_events SET inputTokens=0,outputTokens=0 WHERE id=2")
                db.commit()
                self.assertEqual(sample()[1]["tokens"],0)
                with collect.readonly(root/"discovery.sqlite") as ro:
                    self.assertTrue(ro.in_transaction)
                    self.assertEqual(ro.execute("PRAGMA query_only").fetchone()[0],1)
                    with self.assertRaises(sqlite3.OperationalError):
                        ro.execute("DELETE FROM discovery_events")
                    # Another connection publishes while the reader holds its original snapshot.
                    ro.execute("SELECT total FROM discovery_coverage").fetchone()
                    db.execute("UPDATE discovery_queue SET qid='Q3'")
                    db.commit()
                    self.assertEqual(w.discovery_four(now,ro,{"translator":{"running":1}})["queued"][0]["school"],"Q4")
                self.assertEqual(sample()[0]["queued"][0]["school"],"Q3")
                db.execute("UPDATE discovery_coverage SET total=999")
                db.commit()
                with self.assertRaises(ValueError):
                    sample()

    def test_name_allowlist(self):
        item = dict(school="Q99",raw="private",result="running")
        for invalid in ("Q99","大学 Q99","https://example.org","<script>","user@host","api_key=private","x\u202ey"):
            self.assertEqual(serve.public_task(item,{"Q99":[invalid,invalid]}),{"result":"running"})
        self.assertEqual(serve.public_task(item,{"Q99":["Q99","Example University"]})["school"],
                         {"zh":"Example University","en":"Example University"})

    def test_public_lease_expiry_between_samples(self):
        row=dict(at=901,coverageAt=901,state="running",active=1,backlog=2,
                 current=[dict(school="Q1",result="running",until=903000)])
        before=serve.workflow(row,902,{})
        after=serve.workflow(row,903,{})
        self.assertEqual(before["current"],[{"result":"running"}])
        self.assertEqual((after["state"],after["active"],after["current"]),("queued",0,[]))

    def test_discovery_projection(self):
        row=dict(state="queued",at=900,active=0,backlog=1,total=9696,completed=973,failed=433,
                 retries=913,enqueued=1000,tokens=None,current=[],queued=[dict(school="Q1")],recent=[])
        out=serve.workflow(row,1000,{})
        self.assertEqual((out["state"],out["retries"],out["completed"]),( "queued",913,973))
        self.assertEqual((out["total"],out["enqueued"]),(9696,1000))
        self.assertIsNone(out["tokens"])

if __name__=="__main__":
    unittest.main()
