import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.agents.profiles.generate import _digit_set
from backend.agents.profiles.recover import RecoverySession, affected, reserve
from backend.agents.profiles.revision import quote_fix
from backend.agents.profiles.sanitize import invariant_tokens
from backend.agents.profiles.session import ProfileSession, TurnResult


class RecoveryTests(unittest.TestCase):
    def test_wan(self):
        v = invariant_tokens("2022年学生数4万4,000人 1億1630万ポンド")
        self.assertEqual(v["numbers"], ["116300000", "2022", "44000"])
        self.assertEqual(v["years"], ["2022"])
        self.assertEqual(invariant_tokens("1万1899年")["years"], ["1899"])
        self.assertNotIn("44000", invariant_tokens("4万4,001人")["numbers"])

    def test_units(self):
        self.assertEqual(_digit_set("2000 10 1.0 2,500"), {"2000", "10", "1", "2500"})

    def test_short_quote(self):
        src = "| accreditation = HLC"
        for text, claim, expected in [
            (src, "Accredited by HLC", src),
            (src, "Founded HLC", "HLC"),
            (src + "\n" + src, "Accredited by HLC", "HLC"),
        ]:
            self.assertEqual(quote_fix("en", {"wikitext": text}, "HLC", claim), expected)

    def test_no_repeat(self):
        with tempfile.TemporaryDirectory() as temp:
            p = Path(temp) / "dispatch.json"
            reserve(p, {"n": 1})
            with self.assertRaises(FileExistsError):
                reserve(p, {"n": 2})
            self.assertEqual(json.loads(p.read_bytes()), {"n": 1})

    def test_target(self):
        self.assertEqual(
            affected({"issues": [{"where": "translate.zh.infobox"}, {"field": "locales.ja"}]}),
            {"ja", "zh"},
        )

    def test_fresh_session_for_archived_draft(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(ProfileSession, "turn") as turn:
            turn.return_value = TurnResult("ses_new", {}, "{}", [], {})
            s = RecoverySession(Path(temp), "Q123", {"stage": "validation"})

            def translate(loc):
                s.continue_turn(
                    "ses_archived",
                    "<locked_facts>\n" + json.dumps({"target_locale": loc}) + "\n</locked_facts>",
                )

            translate("zh")
            self.assertEqual(turn.call_args.args[1], "ses_archived")
            translate("ja")
            self.assertEqual(turn.call_args.args[1], "ses_archived")
            with self.assertRaises(FileExistsError):
                translate("zh")
            self.assertEqual(turn.call_count, 2)

    def test_adjacent_literal_quote(self):
        from backend.agents.profiles.revision import adjacent_quote

        group = [
            {"key": "undergrad", "value_md": "4,561 (Fall 2025)"},
            {"key": "postgrad", "value_md": "7,255 (Fall 2025)"},
        ]
        box = {"fields": group}
        literal = json.dumps(group)[1:-1]
        claim = "Undergraduate enrollment was 4,561 and postgraduate enrollment 7,255 in Fall 2025."

        def fixed(claim, boxes=[box]):
            return adjacent_quote({"infoboxes": boxes}, literal, claim)

        self.assertEqual(fixed(claim), "4,561 (Fall 2025)\n7,255 (Fall 2025)")
        self.assertEqual(fixed(claim.replace("2025", "2024")), literal)
        self.assertEqual(fixed(claim, [box, box]), literal)
        self.assertEqual(
            fixed("Postgraduate enrollment was 4,561 and undergraduate enrollment 7,255 in Fall 2025."),
            literal,
        )

    def test_thousands_separator(self):
        self.assertEqual(_digit_set("14'072 14’072 14,072"), {"14072"})
        self.assertNotEqual(_digit_set("14'072"), _digit_set("14,702"))
        self.assertNotEqual(_digit_set("2,800"), _digit_set("28"))
