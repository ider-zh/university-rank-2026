"""Offline regression for the same-revision profile supplement upgrade.

Synthetic fixtures only: no network, no model, no real roster. Covers

* a whitelist request only names the missing fields and drops out-of-scope
  model selections (the full/first-run prompt is unchanged);
* a version bump under identical qid/languages/revisions/primary language keeps
  the verified old candidates, asks the model for missing fields only, and
  never reports them again as new output;
* no missing field means no profile call at all;
* a revision bump still takes the normal full extraction path.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from backend.pipelines.wiki.fields import EXTRACTION_VERSION, FIELD_BY_KEY, FIELD_KEYS
from backend.pipelines.wiki.importer import import_ranking
from backend.pipelines.wiki.pipeline import BASE_VERSION, rid
from backend.pipelines.wiki.production import _profile_supplement, build_context, run_school
from backend.pipelines.wiki.profile_model import FixtureProfileExtractor, extract_profile_fields
from backend.pipelines.wiki.profile_store import ProfileStore

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures" / "production"

BLOCKS = [
    {"language": "en", "title": "Example University", "evidence_id": "evi.en", "revision_id": 10,
     "body": ("The university was founded in 1901 as a public research university.\n"
              "The university has campuses in North and South.")},
]


class SelectionScopeTests(unittest.TestCase):
    SELECTIONS = [
        {"row": 0, "field": "history.founded", "value": 1901, "year": 1901, "currency": None},
        {"row": 1, "field": "campus.list", "value": ["North"], "year": None, "currency": None},
    ]

    def _run(self, fields):
        seen = {}

        def fake_select(kind, instruction, qid, blocks, rows, cache, replay):
            seen["instruction"] = instruction
            return list(self.SELECTIONS)

        with mock.patch("backend.pipelines.wiki.profile_model.select", side_effect=fake_select):
            result = extract_profile_fields("Q1", BLOCKS, None, False, fields=fields)
        return result, seen["instruction"]

    def test_whitelist_request_only_names_and_keeps_missing_fields(self):
        result, instruction = self._run(["history.founded"])
        self.assertEqual([c["field"] for c in result["candidates"]], ["history.founded"])
        self.assertEqual(result["gaps"], [])
        self.assertIn("history.founded", instruction)
        self.assertNotIn("campus.list", instruction)  # not sent to the model

    def test_out_of_scope_selection_is_dropped_not_bound(self):
        result, _ = self._run(["history.founded"])
        self.assertNotIn("campus.list", [c["field"] for c in result["candidates"]])
        self.assertEqual(len(result["candidates"]), 1)

    def test_full_mode_prompt_still_lists_every_field(self):
        result, instruction = self._run(None)
        for key in FIELD_KEYS:
            self.assertIn(key, instruction)
        self.assertEqual({c["field"] for c in result["candidates"]},
                         {"history.founded", "campus.list"})


class SupplementPlanTests(unittest.TestCase):
    def setUp(self):
        self.prior = Path(tempfile.mkdtemp()) / "Q1001" / "old"
        self.prior.mkdir(parents=True)
        row = self._row("history.founded", 1901)
        (self.prior / "candidates").mkdir()
        (self.prior / "candidates" / "profile-candidates.jsonl").write_text(
            json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")

    def _row(self, field, value):
        defn = FIELD_BY_KEY[field]
        excerpt = BLOCKS[0]["body"].splitlines()[0]
        return {"kind": "ProfileCandidate", "schema_version": BASE_VERSION,
                "id": rid("prf", "Q1001", field, excerpt), "entity_id": "uni.Q1001",
                "qid": "Q1001", "field": field, "field_label": defn.label, "value": value,
                "subject": "Q1001", "year": None, "scope": defn.scope, "currency": None,
                "excerpt": excerpt, "language": "en", "source_languages": ["en"],
                "revision_id": 10, "evidence_ids": ["evi.en"],
                "evidence_state": "single_source", "review_state": "confirmed",
                "definition_version": "profile-v1", "extraction_version": EXTRACTION_VERSION,
                "method": "reported", "dimensions": {}}

    def _meta(self, revisions, primary):
        (self.prior / "run-meta.json").write_text(json.dumps(
            {"qid": "Q1001", "status": "complete", "validation": {"ok": True},
             "revisions": revisions, "primary_language": primary}), encoding="utf-8")

    def test_same_revision_returns_kept_and_missing(self):
        self._meta({"en": 10}, None)
        plan = _profile_supplement(self.prior, {"revisions": {"en": 10}, "primary": None}, BLOCKS)
        self.assertIsNotNone(plan)
        kept, missing = plan
        self.assertEqual([c["field"] for c in kept], ["history.founded"])
        self.assertNotIn("history.founded", missing)
        self.assertEqual(missing, [k for k in FIELD_KEYS if k != "history.founded"])

    def test_revision_or_primary_change_is_a_normal_extraction(self):
        self._meta({"en": 10}, "zh")
        self.assertIsNone(_profile_supplement(
            self.prior, {"revisions": {"en": 10}, "primary": "en"}, BLOCKS))
        self.assertIsNone(_profile_supplement(
            self.prior, {"revisions": {"en": 11}, "primary": "zh"}, BLOCKS))

    def test_no_prior_run_is_a_normal_extraction(self):
        self.assertIsNone(_profile_supplement(None, {"revisions": {"en": 10}, "primary": None},
                                             BLOCKS))


def make_args(batch: Path, **over) -> argparse.Namespace:
    ns = argparse.Namespace(
        batch=str(batch), owner="test-227", lease_seconds=600.0, max_attempts=3,
        dictionary=str(ROOT / "fixtures" / "tags" / "label-dictionary.json"),
        baseline=None, projection=None, adapter="fixture",
        fixture=str(FIXTURES / "responses.json"), base_url=None,
        facts_extractor="fixture", profile_extractor="fixture", status=False,
    )
    for key, value in over.items():
        setattr(ns, key, value)
    return ns


class RecordingFixture(FixtureProfileExtractor):
    """Fixture twin that records the field whitelist of each profile request."""

    def __init__(self, version: str = "fixture-profile-v2"):
        self.version = version
        self.calls: list[list[str] | None] = []

    def extract_profile(self, qid, blocks, fields=None):
        self.calls.append(None if fields is None else list(fields))
        return super().extract_profile(qid, blocks, fields)


class RunSchoolSupplementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.batch = self.tmp / "batch"
        self.entry = import_ranking(FIXTURES / "ranking.json")[0]  # Q1001

    def _run(self, ctx):
        ctx.queue.enqueue([self.entry.as_item()], EXTRACTION_VERSION)
        msg = ctx.queue.claim("test-227", 600.0)
        return run_school(ctx, msg)

    def _first_run(self):
        ctx = build_context(make_args(self.batch))
        try:
            result = self._run(ctx)
        finally:
            ctx.close()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["profile_mode"], "full")
        school = self.batch / "schools" / "Q1001" / result["fingerprint"]
        return school, ProfileStore(school).load_candidates()

    def _upgrade(self, recording: RecordingFixture):
        ctx = build_context(make_args(self.batch))
        ctx.profile = recording  # only the version moved -> a new fingerprint
        try:
            return self._run(ctx), ctx
        finally:
            ctx.close()

    def _candidate_outputs(self, ctx):
        return [e for e in ctx.emitter.events
                if e["kind"] == "output" and e["id"].startswith("candidates:")]

    def test_version_bump_asks_only_for_missing_fields_and_keeps_old_rows(self):
        school, prior = self._first_run()
        prior_fields = {row["field"] for row in prior}
        missing = [key for key in FIELD_KEYS if key not in prior_fields]
        self.assertTrue(missing)

        recording = RecordingFixture()
        result, ctx = self._upgrade(recording)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["profile_mode"], "supplement")
        self.assertEqual(recording.calls, [missing])  # missing names only, no full list

        current = ProfileStore(self.batch / "schools" / "Q1001"
                               / result["fingerprint"]).load_candidates()
        self.assertEqual({row["field"] for row in current}, prior_fields)  # nothing invented
        by_field = {row["field"]: row for row in current}
        for row in prior:  # old values survive, evidence re-bound to this run
            self.assertEqual(by_field[row["field"]], row)
        self.assertEqual(self._candidate_outputs(ctx), [])  # no duplicate "added/updated"

    def test_no_missing_field_never_calls_the_profile_model(self):
        school, prior = self._first_run()
        extra = list(prior)
        records = [json.loads(line) for line in
                   (school / "records.jsonl").read_text(encoding="utf-8").splitlines()]
        evidence = next(r for r in records
                        if r["kind"] == "Evidence" and r["language"] == "en")
        excerpt = "The university was founded in 1891 as a public research university."
        present = {row["field"] for row in prior}
        for key in FIELD_KEYS:
            if key in present:
                continue
            defn = FIELD_BY_KEY[key]
            value = {"budget.amount": {"amount": 1000000, "currency": "USD", "year": 2024},
                     "endowment.amount": {"amount": 1000000, "currency": "USD", "year": 2024},
                     "history.founded": 1891,
                     "history.description": "Example Public University",
                     "nature.type": "public"}.get(key, ["Example"])
            extra.append({
                "kind": "ProfileCandidate", "schema_version": BASE_VERSION,
                "id": rid("prf", "Q1001", key, excerpt), "entity_id": "uni.Q1001",
                "qid": "Q1001", "field": key, "field_label": defn.label, "value": value,
                "subject": "Q1001", "year": None, "scope": defn.scope, "currency": None,
                "excerpt": excerpt, "language": "en", "source_languages": ["en"],
                "revision_id": evidence["revision_id"], "evidence_ids": [evidence["id"]],
                "evidence_state": "single_source", "review_state": "confirmed",
                "definition_version": "profile-v1",
                "extraction_version": EXTRACTION_VERSION,
                "method": "reported", "dimensions": {},
            })
        path = school / "candidates" / "profile-candidates.jsonl"
        path.write_text("".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n"
                                for row in extra), encoding="utf-8")
        self.assertEqual({row["field"] for row in ProfileStore(school).load_candidates()},
                         set(FIELD_KEYS))

        recording = RecordingFixture()
        result, ctx = self._upgrade(recording)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["profile_mode"], "reuse")
        self.assertEqual(recording.calls, [])  # no model request at all
        self.assertEqual(result["calls"], 0)   # no new cache/usage either
        current = ProfileStore(self.batch / "schools" / "Q1001"
                               / result["fingerprint"]).load_candidates()
        self.assertEqual(len(current), len(FIELD_KEYS))
        self.assertEqual(self._candidate_outputs(ctx), [])

    def test_revision_bump_still_extracts_every_field(self):
        self._first_run()
        bumped = json.loads((FIXTURES / "responses.json").read_text(encoding="utf-8"))
        bumped["wikipedia"]["zh|示例公立大学"]["revision_id"] = 3100099
        fixture = self.tmp / "bumped.json"
        fixture.write_text(json.dumps(bumped), encoding="utf-8")

        recording = RecordingFixture(version="fixture-profile-v1")
        ctx = build_context(make_args(self.batch, fixture=str(fixture)))
        ctx.profile = recording
        try:
            result = self._run(ctx)
        finally:
            ctx.close()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["profile_mode"], "full")
        self.assertEqual(recording.calls, [None])


if __name__ == "__main__":
    unittest.main()
