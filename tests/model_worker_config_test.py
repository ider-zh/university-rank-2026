from pathlib import Path
import unittest


INFRA = Path(__file__).resolve().parents[1] / "infra"


class ModelWorkerConfigTest(unittest.TestCase):
    def test_worker_templates_require_explicit_index_and_opt_in(self):
        for domain in ("news", "campus"):
            with self.subTest(domain=domain):
                template = (INFRA / domain / "worker.env.example").read_text(encoding="utf-8")
                settings = dict(line.split("=", 1) for line in template.splitlines()
                                if line and not line.startswith("#"))
                self.assertEqual(settings["UNIRANK_HARNESS_LIVE"], "0")
                self.assertEqual(settings["UNIRANK_MODEL_INDEX"], "")
                self.assertEqual(settings["UNIRANK_MODEL_INDEX_ID"], "")
                for unit in (INFRA / domain).glob("*.service"):
                    self.assertNotIn("--action init", unit.read_text(encoding="utf-8"))

    def test_flush_requires_existing_pinned_index(self):
        unit = (INFRA / "news/unirank-news-flush.service").read_text(encoding="utf-8")
        self.assertIn('ExecStartPre=/usr/bin/test -f "${UNIRANK_MODEL_INDEX}"', unit)
        self.assertIn('ExecStartPre=/usr/bin/test -n "${UNIRANK_MODEL_INDEX_ID}"', unit)
        self.assertIn("--action flush", unit)
