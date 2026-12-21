import sys
import unittest
from pathlib import Path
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

if __name__=="__main__":
    unittest.main()
