"""Offline expansion guards and independent, precision-aware review."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.research import budget_batch as batch
from backend.research.budget_review import balance, audit, extract_answer, TOTAL, skill_trace
from backend.research.budget_sources import HEAD
from backend.research.store import Store
from backend.research.tools import Fault


class Wave(TestCase):
    def test_portable_ledger(self):
        import json
        from backend.research.budget_report import DIRECTORY, verify

        totals = verify(DIRECTORY)
        self.assertEqual(totals["sessions"], 50)
        self.assertEqual(totals["web_new"], 6)
        self.assertEqual(totals["evidence_reused"], 75)
        proof = json.loads((DIRECTORY / "integrity.json").read_bytes())
        for key in ("zcmu", "original_six"):
            self.assertEqual(proof[key]["before"], proof[key]["after"])
        self.assertEqual(proof["gateway"]["matched_after_replay"], totals["requests"])
        self.assertEqual(proof["preflight_checks"], 44)

    def test_skill_recovery_precedes_sources(self):
        error = dict(tool="skill", state=dict(status="error"))
        ok = dict(
            tool="skill",
            state=dict(
                status="completed",
                input=dict(name="unirank-research"),
                output='<skill_content name="unirank-research">\n# UniRank Research',
            ),
        )
        fetch = dict(tool="research_fetch")
        self.assertEqual(skill_trace([error, ok, fetch]), dict(attempts=2, errors=1, loaded_before_read=True))
        self.assertFalse(skill_trace([error, fetch, ok])["loaded_before_read"])
        self.assertFalse(skill_trace([error, fetch])["loaded_before_read"])

    def test_gate_cannot_replay_incomplete_tasks(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder), {})
            try:
                with self.assertRaisesRegex(Fault, "incomplete-replay"):
                    batch.replay(store, batch.plan())
                self.assertEqual(store.db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
            finally:
                store.db.close()

    def test_preflight_requires_content_and_location(self):
        from backend.research.budget_driver import check_skill
        import json

        work = Path.cwd()
        location = work / ".agents/skills/unirank-research/SKILL.md"
        item = dict(
            name="unirank-research",
            location=str(location),
            content=location.read_text(encoding="utf8").split("\n---\n", 1)[1],
        )
        self.assertEqual(len(check_skill(work, json.dumps([item]))), 64)
        for bad in (dict(item, location="other"), dict(item, content="")):
            with self.assertRaisesRegex(RuntimeError, "skill-load"):
                check_skill(work, json.dumps([bad]))

    def test_untrusted_answer_is_not_evidence(self):
        for text in (
            '{"预算总收入":"待核"}',
            '{"预算总收入":"1"}{"预算总收入":"2"}',
            '{"不可发布":"ignored"}',
            '{"预算总收入":"-2"}',
        ):
            self.assertEqual(extract_answer(text), {})

    def test_accuracy(self):
        self.assertEqual(balance("138.08", "96.79", "41.3")["judgment"], "rounding-possible")
        self.assertEqual(balance("138.08", "96.79", "41.30")["judgment"], "rounding-possible")
        self.assertEqual(balance("138.08", "96.79", "41.31")["judgment"], "outside-rounding")
        self.assertEqual(balance("2.30", "2.2", "0.1")["judgment"], "equal")

    def test_source_and_proposal_independent(self):
        proposal = extract_answer('{"预算总收入":"9.87","来源":"untrusted"}')
        self.assertEqual(proposal, {TOTAL: "9.87"})
        loc = dict(cells=["甲大学", "1", "2", "3", "9.88"], header=HEAD)
        source = dict(unit="亿元", grade="secondary", locator=loc, rows={TOTAL: "9.88"})
        detail = dict(
            name="甲大学",
            year=2025,
            review=dict(sources=[source]),
            execution=dict(proposed=proposal, state="completed"),
        )
        self.assertEqual(audit(detail)["issues"], ["model-difference"])
        self.assertEqual(audit(detail)["checked"], {TOTAL: "9.88"})
        loc["cells"][4] = "9.87"
        with self.assertRaisesRegex(Fault, "audit-extraction"):
            audit(detail)

    def test_preflight_is_recoverable(self):
        with (
            TemporaryDirectory() as folder,
            patch.object(batch, "ROOT", Path(folder)),
            patch.object(batch, "BASE", Path(folder)),
            patch.object(batch.os, "getloadavg", create=True, return_value=(0, 0, 0)),
            patch.object(batch, "archived", return_value={"state": "ok"}),
            patch.object(batch, "prepare", side_effect=RuntimeError("rg-check")),
        ):
            store = Store(Path(folder), {})
            try:
                item = batch.plan()[6]
                with self.assertRaisesRegex(RuntimeError, "rg-check"):
                    batch.run_one(store, item, extension=True)
                self.assertEqual(next(batch.preview(store, [item]))["state"], "ready")
                self.assertEqual(store.db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
                with self.assertRaisesRegex(Fault, "historical-dispatch-denied"):
                    batch.run_one(store, batch.plan()[0])
            finally:
                store.db.close()
