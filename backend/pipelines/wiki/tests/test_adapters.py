"""Adapter-level tests: cache keying, rate-limit backoff, model pin."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.pipelines.wiki.adapters import (
    CachedWikipediaAdapter,
    Fixture220Adapter,
    RateLimiter,
    RateLimited,
    cache_key,
)

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "220" / "responses.json"


class AdapterTests(unittest.TestCase):
    def test_cache_key_binds_oldid(self):
        self.assertNotEqual(cache_key("en", "Harvard University", 1),
                            cache_key("en", "Harvard University", 2))

    def test_cache_hit_skips_inner_fetch(self):
        with tempfile.TemporaryDirectory() as tmp:
            inner = Fixture220Adapter(FIXTURE)
            cached = CachedWikipediaAdapter(inner, Path(tmp) / "cache", RateLimiter(0.0))
            first = cached.get_wikipedia("en", "Harvard University")
            second = cached.get_wikipedia("en", "Harvard University")
            self.assertFalse(first.from_cache)
            self.assertTrue(second.from_cache)
            self.assertEqual(first.body_sha256, second.body_sha256)
            self.assertEqual(cached.cache_hits, 1)
            self.assertEqual(cached.cache_misses, 1)

    def test_rate_limit_backoff_is_single_and_bounded(self):
        limiter = RateLimiter(min_interval=0.0, max_retries=1)
        with patch("backend.pipelines.wiki.adapters.time.sleep") as sleep:
            self.assertTrue(limiter.backoff(0.25))
            sleep.assert_called_once_with(0.25)
            self.assertEqual(limiter.events, 1)
            self.assertFalse(limiter.backoff(999))
            self.assertEqual(limiter.events, 2)

    def test_no_backoff_when_disabled(self):
        limiter = RateLimiter(min_interval=0.0, max_retries=0)
        with patch("backend.pipelines.wiki.adapters.time.sleep") as sleep:
            self.assertFalse(limiter.backoff(1.0))
            sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
