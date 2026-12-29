import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import acceptance_tool as at
from profile_samples import RELEASE, profile_directories


class AttributionTest(unittest.TestCase):
    def test_report_requires_the_exact_profile_bytes(self):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, UNIRANK_QA_ROOT=str(root)))
        from selftest import attribute_real_three as report

        profile = dict(at.synthetic_profile(True), release=RELEASE)
        qid = profile["qid"]
        profiles, evidence = profile_directories()
        for folder in (profiles, evidence, root / "baseline"):
            folder.mkdir(parents=True)
        path = profiles / f"{qid}.json"
        raw = json.dumps(profile).encode()
        path.write_bytes(raw)
        record = dict(qid=qid, release=RELEASE, public_sha256=hashlib.sha256(raw).hexdigest())
        (evidence / path.name).write_bytes(json.dumps(record).encode())
        baseline = at.synthetic_baseline()
        (root / "baseline/baseline.json").write_bytes(json.dumps(baseline).encode())
        out = root / "result.md"
        self.enterContext(patch.multiple(report, THREE=[qid], QA_DIR=str(root), OUT=str(out)))
        self.enterContext(patch.object(report, "load_pre_fix_baseline", return_value=baseline))
        self.enterContext(patch.object(report, "load_tool_from_commit", return_value=at))

        self.assertEqual(report.main(), 0)
        text = out.read_text(encoding="utf8")
        out.unlink()
        path.write_bytes(raw + b"\n")
        with self.assertRaisesRegex(ValueError, "differs from frozen evidence"):
            report.main()
        self.assertFalse(out.exists())
        self.assertIn(record["public_sha256"], text)
        self.assertNotIn("SHA 与 227 state 缓存一致", text)
