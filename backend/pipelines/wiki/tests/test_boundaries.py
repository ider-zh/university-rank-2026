"""Regression cases for the two independent selection and tag failure paths."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from backend.pipelines.wiki import live_tags, model, profile_model as profile
from backend.pipelines.wiki.adapters import AdapterError
from backend.pipelines.wiki.reply import InvalidReply, strict_object
from backend.pipelines.wiki.fields import EXTRACTION_VERSION
from backend.pipelines.wiki.importer import import_ranking
from backend.pipelines.wiki.production import build_context, run_school
from backend.pipelines.wiki.tests.test_production_round3 import FIXTURES, make_args


def page(text):
    return dict(
        title="Test University",
        revision_id=19,
        language="en",
        evidence_id="ev.en",
        body=text,
        body_format="wikitext",
    )


class TestProfileSelection(unittest.TestCase):
    def setUp(self):
        self.blocks = [
            page("Test University was founded in 1896.\nTest University budget USD 12,450.75 (2021).")
        ]
        self.rows = profile._profile_rows(self.blocks)
        self.money = dict(row=1, field="budget.amount", value=12450.75, currency="USD", year=2021)
        self.year = dict(row=0, field="history.founded", value=1896)

    def test_empty_and_ambiguous_do_not_displace_a_good_hit(self):
        choices = [
            dict(self.money, value=[]),
            dict(self.year, value=[1559, 1896, 2018]),
            self.year,
            self.money,
        ]
        result = profile.assemble_selections("Q1", self.blocks, self.rows, choices)
        got = {hit["field"]: hit for hit in result["candidates"]}
        self.assertEqual(got["history.founded"]["value"], 1896)
        self.assertEqual(got["budget.amount"]["value"]["amount"], 12450.75)
        self.assertEqual(len(got), 2)
        empty = profile.assemble_selections("Q1", self.blocks, self.rows, choices[:2])
        self.assertFalse(empty["candidates"])
        self.assertTrue({"budget.amount", "history.founded"} <= {x["field"] for x in empty["gaps"]})

    def test_bad_value_and_row_types(self):
        for field, values in (
            ("money", [float("inf"), float("nan"), {}, "USD", "12", None, True, [12450.75], [], ""]),
            ("year", [False, 1896.0, [1896], "", "18965", {}, None]),
            ("list", [[], [True], ["ok", ""], {"a": 1}]),
        ):
            for v in values:
                with self.subTest(field=field, value=v):
                    self.assertIsNotNone(profile.value_issue(field, v))
        for bad in (
            None,
            [],
            {"field": []},
            {"row": True},
            {"row": -1},
            {"row": 2},
            {"currency": []},
            {"currency": "US"},
            {"year": True},
            {"year": 2021.0},
            {"year": 122021},
            {"field": "free.text"},
        ):
            sel = dict(self.money, **bad) if isinstance(bad, dict) else bad
            self.assertIsNone(profile._selection_to_raw(sel, self.rows))
        self.assertIsNone(profile._selection_to_raw(self.money, self.rows, ["history.founded"]))

    def test_amount_needs_one_exact_number_in_one_quote(self):
        for n in (12450, 12450.76, 450, 502021, 1245075):
            self.assertIsNone(profile._selection_to_raw(dict(self.money, value=n), self.rows))
        self.assertFalse(profile._grounded(123456, None, None, "12 campuses, 3,456 students"))
        for exponent in ("1e5", "1E+5", "1.25e-5"):
            with self.subTest(exponent=exponent):
                self.assertFalse(profile._grounded(5, None, None, exponent))
                self.assertFalse(profile._grounded(-5, None, None, exponent))
        self.assertFalse(profile._grounded(1.2021, 2021, "USD", "USD 1.2021"))
        self.assertIsNone(
            profile._selection_to_raw(
                dict(self.year, value="1896"), [dict(self.rows[0], text="1.1896 dollars")]
            )
        )
        self.assertIsNone(profile._selection_to_raw(dict(self.money, value=2021), self.rows))
        twice = [dict(self.rows[0], text="Budget in 2021 was USD 2,021.00")]
        self.assertIsNotNone(profile._selection_to_raw(dict(self.money, row=0, value=2021), twice))
        self.assertFalse(profile._grounded(4200, 2020, None, "4200 USD, code 120209"))
        self.assertTrue(profile._grounded(1234.5, 2020, "USD", "USD 1,234.50 in 2020"))
        self.assertIsNone(
            profile._selection_to_raw(
                dict(self.year, value="1896"), [dict(self.rows[0], text="18965 people")]
            )
        )

    def test_prompt_preserved_for_scoped_call(self):
        with patch.object(profile, "select", return_value=[self.year, self.money]) as choose:
            payload = profile.extract_profile_fields("Q1", self.blocks, None, True, ["budget.amount"])
        self.assertEqual(choose.call_args.args[1], profile.profile_instruction(["budget.amount"]))
        self.assertEqual([x["field"] for x in payload["candidates"]], ["budget.amount"])


class TestFactEligibility(unittest.TestCase):
    def test_impossible_rows_never_become_facts(self):
        for body in (
            "",
            "| students = 1234",
            "| students = 2022",
            "| students = 1,234 <ref>2010</ref>",
            "| students = 12.5 (2020)",
            "| faculty = 19 (2021, 2022)",
            "| faculty = 2,33 (2022)",
        ):
            with patch.object(model, "select", return_value=[]) as choose:
                self.assertEqual(model.extract_facts("Q1", [page(body)], None, False)["facts"], [])
                choose.assert_called_once()
                for row in choose.call_args.args[4]:
                    self.assertIsNone(model.fact_year(row["text"]))

    def test_mixed_input_keeps_row_ids_and_ignores_non_integer_counts(self):
        blocks = [page("| students = 143\n| faculty = 1,340 (2021)\n| students = 1 (2020)")]
        output = [
            dict(row=0, value=143, year=2021),
            dict(row=1, value=1340, year=2021),
            dict(row=2, value=True, year=2020),
            dict(row=2, value=1, year=2020.0),
        ]
        with patch.object(model, "select", return_value=output) as choose:
            facts = model.extract_facts("Q1", blocks, None, True)["facts"]
        self.assertEqual([x["row"] for x in choose.call_args.args[4]], [0, 1, 2])
        self.assertEqual([(x["metric"], x["value"]) for x in facts], [("faculty.headcount", 1340)])


class TestTurnBoundary(unittest.TestCase):
    def test_single_object_no_silent_repair(self):
        self.assertEqual(strict_object(' \x60\x60\x60json\n{"facts":[]}\n\x60\x60\x60 '), {"facts": []})
        for text in (
            '{"ok":1}{"ok":2}',
            "junk {}",
            "{} junk",
            "[]",
            "",
            None,
            '{"a":1,"a":2}',
            '{"a":NaN}',
            '{"n":1e999}',
            '{"v":"\\ud800"}',
            '{"a":}',
            '{"a":1,}',
            "\x60\x60\x60json\n{}",
        ):
            with self.subTest(text=text), self.assertRaises(InvalidReply):
                strict_object(text)

    def test_invalid_answer_preserves_hold_across_queue_attempts(self):
        blocks = [page("| students = 32 (2023)")]
        with TemporaryDirectory() as td, patch.object(model, "local_call") as send:
            send.return_value = ({"command": "do not run"}, {})
            for _ in range(3):
                with self.assertRaises(model.UnverifiedTurn):
                    model.extract_facts("Q1", blocks, td, False)
            self.assertEqual(send.call_count, 1)
            folder = Path(td) / "facts"
            (marker,) = folder.glob("*.hold")
            self.assertNotIn("command", marker.read_text())
            self.assertNotIn("students", marker.read_text())
            self.assertFalse(list(folder.glob("*.json")))
            with self.assertRaises(AdapterError):
                model.extract_facts("Q1", blocks, td, True)
            send.return_value = ({"facts": []}, {})
            model.extract_facts("Q2", blocks, td, False)
            self.assertEqual(send.call_count, 2)

    def test_timeout_kept_out_of_selection_cache(self):
        with (
            TemporaryDirectory() as td,
            patch.object(model, "local_call", side_effect=model.UnverifiedTurn("timeout")) as send,
        ):
            for _ in range(2):
                with self.assertRaises(model.UnverifiedTurn):
                    model.extract_facts("Q1", [page("| students = 100 (2023)")], td, False)
            send.assert_called_once()

    def test_preflight_problem_does_not_poison_a_prompt(self):
        with (
            TemporaryDirectory() as td,
            patch.object(model, "local_call", side_effect=AdapterError("bad local config")),
        ):
            with self.assertRaises(AdapterError):
                model.extract_facts("Q1", [page("| students = 100 (2023)")], td, False)
            self.assertFalse(list(Path(td).rglob("*.hold")))


class TestTagBoundary(unittest.TestCase):
    def test_duplicate_and_non_string_verdicts(self):
        row = dict(row=0, language="en", label="ivy", text="Test University")
        yes = dict(row=0, verdict="positive")
        for choices in (
            [yes, yes],
            [yes, dict(row=0, verdict="negative")],
            [dict(row=0, verdict=[])],
            [dict(row=0, verdict="not-a-verdict")],
        ):
            with (
                patch.object(live_tags, "candidates", return_value=[row]),
                patch.object(live_tags, "select", return_value=choices),
                self.assertRaises(AdapterError),
            ):
                live_tags.wikipedia("Q1", [page(row["text"])], [], None, True)

    def test_real_driver_keeps_failed_tag_separate_and_never_acks(self):
        with TemporaryDirectory() as td:
            ctx = build_context(make_args(Path(td) / "batch"))
            try:
                item = import_ranking(FIXTURES / "ranking.json")[0]
                ctx.queue.enqueue([item.as_item()], EXTRACTION_VERSION)
                msg = ctx.queue.claim("test-227", 600)
                with patch(
                    "backend.pipelines.wiki.production._run_tags", side_effect=AdapterError("bad tag")
                ):
                    result = run_school(ctx, msg)
                self.assertFalse(result["ok"])
                row = ctx.queue.get(item.qid)
                self.assertEqual(row.last_error, "tag validation failed")
                self.assertEqual(row.attempts, 1)
            finally:
                ctx.close()
