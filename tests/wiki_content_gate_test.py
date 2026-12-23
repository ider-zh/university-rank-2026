"""Unit tests for the 220 wiki content gate (no network required)."""

import concurrent.futures
import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import wiki_content_gate as gate  # noqa: E402


class AclTest(unittest.TestCase):
    def test_only_configured_client_allowed(self):
        g = gate.Gate({"allowed_clients": ["192.168.1.227"]})
        self.assertTrue(g.client_allowed("192.168.1.227"))
        self.assertFalse(g.client_allowed("192.168.1.230"))
        self.assertFalse(g.client_allowed("10.0.0.1"))
        self.assertFalse(g.client_allowed("not-an-ip"))

    def test_cidr_allowed(self):
        g = gate.Gate({"allowed_clients": ["192.168.1.224/28"]})
        self.assertTrue(g.client_allowed("192.168.1.227"))
        self.assertFalse(g.client_allowed("192.168.1.220"))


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


class CacheTest(unittest.TestCase):
    def test_persistent_cache_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            g = gate.Gate({"cache_dir": tmp})
            key = gate.Gate.cache_key("wikipedia", {"lang": "en", "title": "T"})
            record = {"status": 200, "body": "正文", "cached_at": 1.0}
            g._write_cache(key, record)
            self.assertEqual(g._read_cache(key)["body"], "正文")


class RefreshTest(unittest.TestCase):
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
        with tempfile.TemporaryDirectory() as tmp:
            g = gate.Gate({"cache_dir": tmp, "soft_ttl_seconds": 0})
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
        with tempfile.TemporaryDirectory() as tmp:
            g = gate.Gate({"cache_dir": tmp})
            counter = {"n": 0}
            lock = threading.Lock()
            payload = self._payload

            def fake(self, url, domain, extra_headers=None):
                with lock:
                    counter["n"] += 1
                time.sleep(0.2)
                return 200, {}, payload(), None

            g._http_get = fake.__get__(g, gate.Gate)
            params = {"lang": "en", "title": "Harvard University"}
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                results = list(ex.map(lambda _: g.get_content(params), range(8)))
            self.assertEqual([r[0] for r in results], [200] * 8)
            self.assertEqual(counter["n"], 1)
            self.assertTrue(any(r[2] == "HIT" for r in results))


if __name__ == "__main__":
    unittest.main(verbosity=2)
