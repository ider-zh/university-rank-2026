import http.client
import json
import os
import subprocess
import sys
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from backend.status import collect, metrics, serve, sources, upstream
from unittest.mock import patch


class Status(unittest.TestCase):
    def test_rollover_replay_and_updates(self):
        midnight = 86400-28800
        self.assertEqual(collect.midnight(midnight),midnight)
        with closing(sqlite3.connect(":memory:")) as db:
            def changes(t,*rows):
                return collect.inventory(db,rows,t)
            a=(b"a",b"1")
            self.assertEqual(changes(midnight-2,a)["added"],0)
            self.assertEqual(changes(midnight-1,a,(b"b",b"1"))["added"],1)
            row=changes(midnight,(b"a",b"2"),(b"a",b"2"))
            self.assertEqual((row["added"],row["updated"]),(0,1))
            self.assertEqual(changes(midnight+1,(b"a",b"2"))["updated"],1)

    def test_gateway_midnight(self):
        with patch.object(upstream,"run",return_value="15|55000|57000|5|4|11\n16|57600|57600|1|1|12"), \
             patch.object(upstream.time,"time",return_value=57601):
            row=upstream.usage()
            self.assertEqual([row[k] for k in ("d0","total","tasks","h1")],[12,23,1,11])
            self.assertNotIn("h2",row)

    def test_events(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, STATUS_DB=str(Path(d)/"events.db")):
            p=Path(d)/"events.db"
            with closing(sqlite3.connect(p)) as db, db:
                for i,(k,ts,values) in enumerate([
                    ("heartbeat",57601,dict(active=2,backlog=4)),
                    ("task",57599,dict(ok=False)), ("task",57601,dict(ok=True)),
                    ("output",57601,dict(action="added",count=17496))]):
                    e=metrics.event("wiki",k,i,at=ts,**values)
                    self.assertEqual(metrics.record(db,e,57601),1)
                    self.assertEqual(metrics.record(db,e,57601),0)
                for extra in [dict(count=0),dict(detail="x"),dict(at=57602),dict(module="other")]:
                    with self.assertRaises((ValueError,KeyError)):
                        metrics.record(db,{**e,**extra},57601)
            row=collect.module("wiki",57602)
            self.assertEqual((row["tasks"],row["ok"],row["added"]),(1,1,17496))
            self.assertIsNone(row["tokens"])
            with collect.readonly(p) as src:
                with self.assertRaises(sqlite3.OperationalError):
                    src.execute("DELETE FROM events")
            self.assertEqual(collect.module("pipeline",57602)["state"],"pending")

    def test_expiry_redaction(self):
        self.assertEqual(serve.project("news",None,100),{"state":"missing"})
        item=dict(at=57599,total=444,private=1)
        self.assertEqual(serve.project("news",item,57600),dict(state="stale",at=57599))
        self.assertNotIn("private",serve.project("news",item,57599))
        item=dict(at=58000,heartbeat=57700,backlog=8,tasks=3)
        r=serve.project("wiki",item,58001)
        self.assertEqual(r["state"],"stale")
        self.assertNotIn("backlog",r)
        self.assertNotIn("total",serve.project("model",dict(at=1,total=5),122))
        with self.assertRaises(ValueError):
            sources.checked("catalog",dict(at=1,last=1,schools=1,facts=2,other=3))

    def test_cli_conflicting_retry_cannot_acknowledge_another_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            def send(item, *args):
                return subprocess.run([sys.executable, "-B", "-m", "backend.status.metrics", *args],
                                      input=json.dumps(item), capture_output=True, text=True,
                                      env=dict(os.environ, STATUS_DB=str(Path(tmp)/"events.db")))

            event = metrics.event("graph", "output", "partition", at=57600, action="added", count=3)
            self.assertEqual(send(event).stdout.strip(), "accepted")
            for conflict in [dict(event, count=4), dict(event, at=57601)]:
                invalid = send(conflict)
                self.assertNotEqual(invalid.returncode, 0)
                self.assertEqual(invalid.stdout, "")
            self.assertEqual(send(event).stdout.strip(), "duplicate")
            self.assertEqual(send(event, "--verify").stdout.strip(), "verified")

    def test_http(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"fixture.json"
            p.write_text('{"other":"sensitive","news":{"total":"sensitive"}}')
            class Handler(serve.ReadOnly):
                snapshot=p
            with serve.ThreadingHTTPServer(("localhost",0),Handler) as server:
                thread=threading.Thread(target=server.serve_forever,daemon=True)
                thread.start()
                try:
                    for method,status in [("POST",405),("PUT",405),("DELETE",405),("GET",200),("HEAD",200)]:
                        client=http.client.HTTPConnection(*server.server_address)
                        client.request(method,"/api/v1/operations")
                        res=client.getresponse()
                        self.assertEqual(res.status,status)
                        self.assertEqual(res.getheader("X-Robots-Tag"),"noindex, nofollow")
                        self.assertNotIn(b"sensitive",res.read())
                        client.close()
                finally:
                    server.shutdown()
                    thread.join()
