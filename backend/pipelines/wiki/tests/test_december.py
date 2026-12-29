import json
from backend.pipelines.wiki.validate import REPORTS, ROOT
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from backend.pipelines.wiki.pilot.audit import text_receipt
from backend.pipelines.wiki.pilot.december import replay
from backend.pipelines.wiki.adapters import AdapterError
from backend.pipelines.wiki.live_tags import classify, load_snapshot
from backend.pipelines.wiki.model import provenance


class DecemberTests(unittest.TestCase):
    def test_scope_and_pinned_snapshot(self):
        src = ROOT / "pilot/snapshot-20261207.json"
        data = load_snapshot(src)
        self.assertFalse(data["publication_allowed"])
        self.assertEqual(len(data["entities"]), 34)
        self.assertEqual(data["snapshot_id"], "20261207")
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"changed.json"
            data["entities"]["Q16952"]["lastrevid"] += 1
            path.write_text(json.dumps(data))
            with self.assertRaises(AdapterError):
                load_snapshot(path)

    def test_second_subject(self):
        for comma in ("，", ","):
            row = dict(label="project_211", language="zh", subject="中国科学技术大学",
                       text="中国科学技术大学"+comma+"北京大学是原211工程重点建设大学。")
            self.assertNotEqual(classify(row, "positive"), "positive")
            row["text"] = "中国科学技术大学是原211工程重点建设大学。"
            self.assertEqual(classify(row, "positive"), "positive")

    def test_verified_export_is_not_synthetic_cli_text(self):
        u = dict(info=dict(role="user", sessionID="s", id="u"), parts=[dict(type="text", text="p")])
        a = dict(info=dict(role="assistant", sessionID="s", parentID="u", id="a", finish="stop",
                           providerID="newapi", modelID="qwen4-35b-a3b"),
                 parts=[dict(type="text", text='{"facts":[]}')])
        raw = json.dumps(dict(messages=[u,a]))
        answer, events, meta = provenance(raw, "p", "s", [{"type":"step_start"}])
        self.assertEqual(answer, {"facts":[]})
        self.assertEqual(events, ["step_start"])
        self.assertEqual(text_receipt(meta), {"cli_text_seen":False, "export_text_verified":True})
        with self.assertRaises(ValueError):
            text_receipt(meta, True)
        for bad in ("", "wrong"):
            with self.assertRaises(AdapterError):
                provenance(raw, "p", "s", [dict(type="text", part=dict(text=bad))])

    @unittest.skipUnless((REPORTS / "pilot-31").exists(), "sealed pilot data required")
    def test_replay(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp)
            replay(out)
            first = {p.name:p.read_bytes() for p in out.iterdir()}
            replay(out)
            self.assertEqual(first, {p.name:p.read_bytes() for p in out.iterdir()})
            rows = json.loads(first["text-receipts.json"])["calls"]
            self.assertEqual(len(rows), 42)
            self.assertEqual(sum(not r["cli_text_seen"] for r in rows), 14)
