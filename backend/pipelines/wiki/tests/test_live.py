"""No LAN or model calls. The integration evidence is recorded separately."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from backend.pipelines.wiki.adapters import AdapterError, CachedWikipediaAdapter, Http220Adapter, RateLimited, RateLimiter
from backend.pipelines.wiki.live_tags import classify, load_snapshot, structured, summarize
from backend.pipelines.wiki.model import extract_facts, session_answer
from backend.pipelines.wiki.tags import load_dictionary
from backend.pipelines.wiki.validate import ROOT


def response(data):
    r = io.BytesIO(json.dumps(data).encode())
    r.headers = {"X-Cache": "HIT"}
    r.status = 200
    return r


class Gate(unittest.TestCase):
    def setUp(self):
        self.gate = Http220Adapter(pins={"Q1": {"zh": 99}}, limiter=RateLimiter(0, 1))
        self.gate.opener = Mock()
        self.mapping = {"qid": "Q1", "sitelinks": {"zhwiki": "北/大"}, "claims": {"P463": []}}
        self.page = dict(lang="zh", title="北/大", pageid=5, revid=99, content_format="wikitext",
                         timestamp="2021-01-02T03:04:05Z", content="| Student = 10（2020年）",
                         fetched_at="2026-12-18T08:00:00+00:00")

    def test_gate_pins_and_cache_no_metadata_fetch(self):
        self.gate.opener.open.side_effect = [response(self.mapping), response(self.page)]
        with tempfile.TemporaryDirectory() as tmp:
            source = CachedWikipediaAdapter(self.gate, tmp)
            self.assertNotIn("claims", source.get_wikidata("Q1"))
            page = source.get_wikipedia("zh", "北/大")
            self.assertEqual(page.retrieved_at, "2026-12-18T08:00:00Z")
            self.assertEqual(page.revision_timestamp, self.page["timestamp"])
            self.assertTrue(source.get_wikipedia("zh", "北/大").from_cache)
            self.assertEqual(self.gate.requests[-1], ["/wiki/zh/title/%E5%8C%97%2F%E5%A4%A7?revision=99", 200, "HIT"])
            self.assertEqual(self.gate.opener.open.call_count, 2)
            path = next(Path(tmp).glob("wikipedia/zh/*.json"))
            path.write_text(path.read_text(encoding="utf-8").replace("10（", "20（"), encoding="utf-8")
            with self.assertRaises(AdapterError):
                source.get_wikipedia("zh", "北/大")

    def test_reject_wrong_gate_and_revision(self):
        with self.assertRaises(AdapterError):
            Http220Adapter(base_url="https://en.wikipedia.org")
        self.gate.opener.open.side_effect = [response(self.mapping), response(dict(self.page, revid=98))]
        self.gate.get_wikidata("Q1")
        with self.assertRaises(AdapterError):
            self.gate.get_wikipedia("zh", "北/大")

    @patch("backend.pipelines.wiki.adapters.time.sleep")
    def test_one_retry_then_defer_queue(self, sleep):
        self.gate.opener.open.side_effect = [
            HTTPError("gate", 429, "", {"Retry-After": str(n)}, None) for n in [2, 90]]
        for qid in ("Q1", "Q2"):
            with self.assertRaises(RateLimited):
                self.gate.get_wikidata(qid)
        sleep.assert_called_once_with(2)
        self.assertEqual(self.gate.opener.open.call_count, 2)
        self.assertEqual(self.gate.limiter.events, 2)


class Model(unittest.TestCase):
    def test_export_requires_same_prompt_session_model_and_answer(self):
        user = dict(info=dict(role="user", sessionID="s", id="p"), parts=[dict(type="text", text="input")])
        assistant = dict(info=dict(role="assistant", sessionID="s", parentID="p", finish="stop",
                                   providerID="newapi", modelID="qwen4-35b-a3b"),
                         parts=[dict(type="reasoning", text="ignored"), dict(type="text", text='{"facts":[]}')])
        def read():
            return session_answer(json.dumps(dict(messages=[user, assistant])), "s", "input")
        self.assertEqual(read(), {"facts": []})
        for key, bad in [("sessionID", "other"), ("providerID", "other"), ("finish", "length")]:
            with patch.dict(assistant["info"], {key: bad}), self.assertRaises(AdapterError):
                read()
        assistant["parts"].pop()
        with self.assertRaises(AdapterError):
            read()

    @patch("backend.pipelines.wiki.model.local_call")
    def test_invalid_row_dropped_without_losing_valid_selection(self, call):
        blocks = [dict(body="| students = 1,200 (2021)", language="en",
                       revision_id=44, title="Example", evidence_id="e1")]
        call.return_value = (dict(facts=[dict(row=99, year=2021, value=999),
                                         dict(row=0, year=2021, value=1200)]),
                             {})
        with tempfile.TemporaryDirectory() as tmp:
            result = extract_facts("Q1", blocks, tmp, False)
            self.assertEqual([f["value"] for f in result["facts"]], [1200])

    @patch("backend.pipelines.wiki.model.local_call")
    def test_offline_and_numeric_verification(self, call):
        blocks = [dict(body="| students = 1,200 (2021)\n| faculty = 30<ref>2023</ref>", language="en",
                       revision_id=44, title="Example", evidence_id="e1")]
        call.return_value = (dict(facts=[dict(row=0, year=2021, value=1200),
                                         dict(row=1, year=2023, value=30)]), {})
        with tempfile.TemporaryDirectory() as tmp:
            result = extract_facts("Q1", blocks, tmp, False)
            self.assertEqual([f["value"] for f in result["facts"]], [1200])
            self.assertEqual(result, extract_facts("Q1", blocks, tmp, True))
            with self.assertRaises(AdapterError):
                extract_facts("Q2", blocks, tmp, True)
            call.assert_called_once()


class Labels(unittest.TestCase):
    def test_snapshot_gate_and_claim_subject(self):
        path = ROOT / "live/snapshot.json"
        snapshot = load_snapshot(path)
        ivy, p985, p211 = load_dictionary(ROOT / "fixtures/tags/label-dictionary.json")["labels"]
        self.assertTrue(structured(snapshot, "Q13371", ivy)["asserted"])
        self.assertFalse(structured(snapshot, "Q49108", ivy)["asserted"])
        self.assertFalse(structured(snapshot, "Q1234", ivy)["snapshot_verified"])
        self.assertNotEqual(structured(snapshot, "Q16952", p985)["claims"],
                            structured(snapshot, "Q16952", p211)["claims"])
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "snapshot.json"
            bad.write_text(json.dumps(dict(snapshot, scan_complete=False)))
            with self.assertRaises(AdapterError):
                load_snapshot(bad)

    def test_no_inference_from_mentions(self):
        for quote in ["Unlike the Ivy League universities, MIT has ...",
                      "Example University is not a member of the Ivy League.",
                      "Example University campus is a member of the Ivy League.",
                      "Other University is a member of the Ivy League."]:
            row = dict(text=quote, subject="Example University", label="ivy_league")
            self.assertNotEqual(classify(row, "positive"), "positive")
        self.assertEqual(classify(dict(text="MIT and eight Ivy League universities were named.",
                                       subject="MIT", label="ivy_league"), "negative"), "mention")
        self.assertEqual(summarize([dict(status="positive"), dict(status="negative")]), "conflict")
        self.assertEqual(summarize([dict(status="mention")]), "unknown")
