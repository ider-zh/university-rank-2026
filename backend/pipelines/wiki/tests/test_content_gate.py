"""Unit tests for the 220 wiki content gate (no network required)."""

import concurrent.futures
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from backend.pipelines.wiki import wiki_content_gate as gate


class GateTest(unittest.TestCase):
    def make_gate(self, **config):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        return gate.Gate({"cache_dir": root / "cache", "log_file": root / "gate.log", **config})


class AclTest(GateTest):
    def test_only_configured_client_allowed(self):
        g = self.make_gate(allowed_clients=["192.0.2.227"])
        self.assertTrue(g.client_allowed("192.0.2.227"))
        self.assertFalse(g.client_allowed("192.0.2.230"))
        self.assertFalse(g.client_allowed("10.0.0.1"))
        self.assertFalse(g.client_allowed("not-an-ip"))

    def test_cidr_allowed(self):
        g = self.make_gate(allowed_clients=["192.0.2.224/28"])
        self.assertTrue(g.client_allowed("192.0.2.227"))
        self.assertFalse(g.client_allowed("192.0.2.220"))


class KeyTest(unittest.TestCase):
    def test_key_is_stable_and_namespaced(self):
        a = gate.Gate.cache_key("wikipedia", {"lang": "en", "title": "Harvard University"})
        b = gate.Gate.cache_key("wikipedia", {"title": "Harvard University", "lang": "en"})
        self.assertEqual(a, b)
        self.assertEqual(len(a), 64)
        c = gate.Gate.cache_key("wikidata-sitelinks", {"lang": "en", "title": "Harvard University"})
        self.assertNotEqual(a, c)


class RegexTest(unittest.TestCase):
    def test_languages(self):
        for lang in ("en", "zh", "fr", "zh-yue", "pt-br"):
            self.assertIsNotNone(gate.LANG_RE.match(lang), lang)
        for bad in ("../evil", "en.wikipedia.org", "EN", "a/b"):
            self.assertIsNone(gate.LANG_RE.match(bad), bad)

    def test_qid_pageid_rev(self):
        self.assertIsNotNone(gate.QID_RE.match("Q42"))
        self.assertIsNone(gate.QID_RE.match("Q-1"))
        self.assertIsNotNone(gate.PAGEID_RE.match("12345"))
        self.assertIsNotNone(gate.REV_RE.match("987654321"))


class ParseTest(unittest.TestCase):
    def test_wikipedia_wikitext(self):
        raw = {
            "query": {
                "pages": [
                    {
                        "pageid": 123,
                        "title": "Harvard University",
                        "revisions": [
                            {
                                "revid": 999,
                                "timestamp": "2026-01-01T00:00:00Z",
                                "slots": {"main": {"content": "'''Harvard''' is ..."}},
                            }
                        ],
                    }
                ]
            }
        }
        parsed = gate.Gate._parse_body("wikipedia", json.dumps(raw).encode())
        self.assertEqual(parsed["title"], "Harvard University")
        self.assertEqual(parsed["body"], "'''Harvard''' is ...")
        self.assertEqual(parsed["revid"], 999)

    def test_missing_page_is_negative(self):
        raw = {"query": {"pages": [{"missing": "", "title": "NoSuchPage"}]}}
        self.assertIsNone(gate.Gate._parse_body("wikipedia", json.dumps(raw).encode()))

    def test_sitelinks_only_site_title_mapping(self):
        raw = {
            "entities": {
                "Q42": {
                    "labels": {"en": {"value": "SECRET_LABEL"}},
                    "descriptions": {"en": {"value": "SECRET_DESCRIPTION"}},
                    "sitelinks": {
                        "enwiki": {"site": "enwiki", "title": "Harvard University"},
                        "zhwiki": {"site": "zhwiki", "title": "哈佛大学"},
                    },
                }
            }
        }
        parsed = gate.Gate._parse_body("sitelinks", json.dumps(raw).encode())
        self.assertEqual(parsed["sitelinks"]["zhwiki"], "哈佛大学")
        self.assertEqual(set(parsed.keys()), {"sitelinks"})
        self.assertNotIn("SECRET_LABEL", json.dumps(parsed))


class BucketTest(unittest.TestCase):
    def test_token_bucket_limits(self):
        bucket = gate.Bucket(rate=2.0, burst=1)
        self.assertEqual(bucket.take(), 0.0)
        wait = bucket.take()
        self.assertGreater(wait, 0.0)
        self.assertLessEqual(wait, 0.6)


class CacheTest(GateTest):
    def test_default_storage_requires_external_root(self):
        with patch.dict(os.environ, UNIRANK_DATA_ROOT=""):
            with self.assertRaisesRegex(ValueError, "UNIRANK_DATA_ROOT"):
                gate.Gate({})
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, UNIRANK_DATA_ROOT=tmp):
            g = gate.Gate({})
            key = g.cache_key("wikipedia", {"lang": "en", "title": "T"})
            g._write_cache(key, {"body": "sample"})
            self.assertTrue((Path(tmp) / "wiki-gate" / "cache" / key[:2] / (key + ".json")).is_file())
            self.assertEqual(Path(g.cfg["log_file"]), Path(tmp) / "wiki-gate" / "gate.log")
            custom = gate.Gate({"cache_dir": "articles", "log_file": "logs/test.log"})
            self.assertEqual(Path(custom.cfg["cache_dir"]), Path(tmp) / "articles")
            self.assertEqual(Path(custom.cfg["log_file"]), Path(tmp) / "logs" / "test.log")
            with self.assertRaises(ValueError):
                gate.Gate({"cache_dir": "../outside"})

    def test_failed_publish_cleans_up_and_releases_key(self):
        g = self.make_gate()
        g._http_get = Mock(return_value=(404, {}, b"", None))
        with patch.object(os, "replace", side_effect=OSError("publish failed")):
            with self.assertRaises(OSError):
                g.get_sitelinks("Q42")
        self.assertFalse(any(p.is_file() for p in Path(g.cfg["cache_dir"]).rglob("*")))
        self.assertEqual(g.get_sitelinks("Q42")[0], 404)
        self.assertEqual(g.get_sitelinks("Q42")[2], "NEG")
        self.assertEqual(g._http_get.call_count, 2)

    def test_persistent_cache_roundtrip(self):
        g = self.make_gate()
        key = gate.Gate.cache_key("wikipedia", {"lang": "en", "title": "T"})
        record = {"status": 200, "body": "正文", "cached_at": 1.0}
        g._write_cache(key, record)
        self.assertEqual(g._read_cache(key)["body"], "正文")


class RefreshTest(GateTest):
    def _payload(self, content="body-v1"):
        return json.dumps(
            {
                "query": {
                    "pages": [
                        {
                            "pageid": 1,
                            "title": "Harvard University",
                            "revisions": [
                                {"revid": 2, "timestamp": "2026-01-01T00:00:00Z",
                                 "slots": {"main": {"content": content}}}
                            ],
                        }
                    ]
                }
            }
        ).encode("utf-8")

    def test_etag_304_revalidates_and_reuses_body(self):
        g = self.make_gate(soft_ttl_seconds=0)
        calls = []
        payload = self._payload

        def fake(self, url, domain, extra_headers=None):
            calls.append(extra_headers or {})
            if len(calls) == 1:
                return 200, {"etag": '"v1"'}, payload(), None
            return 304, {"etag": '"v1"'}, b"", None

        g._http_get = fake.__get__(g, gate.Gate)
        params = {"lang": "en", "title": "Harvard University"}
        s1, p1, x1 = g.get_content(params)
        self.assertEqual((s1, x1), (200, "MISS"))
        s2, p2, x2 = g.get_content(params)
        self.assertEqual((s2, x2), (200, "REVALIDATED"))
        self.assertEqual(p2["content"], p1["content"])
        self.assertEqual(calls[1].get("If-None-Match"), '"v1"')

    def test_singleflight_coalesces_concurrent_fetches(self):
        g = self.make_gate()
        start = threading.Barrier(8, timeout=10)
        g._http_get = Mock(return_value=(200, {}, self._payload(), None))
        params = {"lang": "en", "title": "Harvard University"}

        def request(_):
            start.wait()
            return g.get_content(params)

        with patch.object(os, "replace", wraps=os.replace) as publish:
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                results = list(ex.map(request, range(8)))
        self.assertEqual([r[0] for r in results], [200] * 8)
        self.assertEqual([r[1]["content"] for r in results], ["body-v1"] * 8)
        self.assertCountEqual([r[2] for r in results], ["MISS"] + ["HIT"] * 7)
        g._http_get.assert_called_once()
        publish.assert_called_once()

    def test_request_preempted_before_join_uses_completed_fetch(self):
        g = self.make_gate()
        raw = json.dumps({"entities": {"Q42": {"sitelinks": {"enwiki": {"title": "Example"}}}}})
        g._http_get = Mock(return_value=(200, {}, raw.encode(), None))
        paused = threading.Event()
        resume = threading.Event()
        lock = g.inflight_lock

        def enter():
            if not paused.is_set():
                paused.set()
                self.assertTrue(resume.wait(10))
            lock.acquire()

        with patch.object(g, "inflight_lock") as controlled:
            controlled.__enter__.side_effect = enter
            controlled.__exit__.side_effect = lambda *_: lock.release()
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as ex:
                queued = ex.submit(g.get_sitelinks, "Q42")
                try:
                    self.assertTrue(paused.wait(10))
                    first = g.get_sitelinks("Q42")
                finally:
                    resume.set()
                second = queued.result()
        g._http_get.assert_called_once()
        self.assertEqual((first[0], first[2]), (200, "MISS"))
        self.assertEqual((second[0], second[2]), (200, "HIT"))
        self.assertEqual(second[1]["sitelinks"], {"enwiki": "Example"})


if __name__ == "__main__":
    unittest.main(verbosity=2)
