"""Unit tests for multi-school verified-attendance alumni text publisher."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from infra.unirank_migration import alumni_text_publish as m


class AlumniTextHarvestTest(unittest.TestCase):
    def test_local_names_filters_to_supported_trilingual(self):
        raw = {"zh-cn": "李克强", "zh": "李克强", "en": "Li Keqiang", "ja": "李克強",
               "fr": "Li Keqiang FR", "enwikiquote": "bad"}
        self.assertEqual(m.local_names(raw), {"en": "Li Keqiang", "zh": "李克强", "ja": "李克強"})

    def test_reviewed_through_with_photo_skips(self):
        people = [dict(id="Q360563", rank=4)]
        partial = [
            {"rank": 1, "reason": "missing_photo", "receipts": []},
            {"rank": 2, "reason": "missing_photo", "receipts": []},
            {"rank": 3, "reason": "missing_photo", "receipts": []},
        ]
        self.assertEqual(m.compute_reviewed_through(people, partial), 4)
        row = m.build_school_row("Q16955", [dict(id="Q360563", rank=4, names={"en": "Wu", "zh": "吴"})], partial)
        self.assertEqual(row["agent"]["reviewedThrough"], 4)
        self.assertEqual(len(row["agent"]["people"]), 1)
        self.assertNotIn("media", row)

    def test_reviewed_through_rejects_unexplained_gap(self):
        # rank 2 skipped without partial evidence -> gap at 2 when rank 3 passes
        with self.assertRaises(ValueError):
            m.compute_reviewed_through([dict(id="Q2", rank=1), dict(id="Q4", rank=3)], [])

    def test_reviewed_through_rejects_missing_photo_with_receipts(self):
        partial = [{"rank": 1, "reason": "missing_photo", "receipts": ["x"]}]
        with self.assertRaises(ValueError):
            m.compute_reviewed_through([dict(id="Q3", rank=2)], partial)

    def test_merge_school_rows_preserves_existing_and_skips_identical(self):
        r1 = m.build_school_row("Q13371", [dict(id="Q152505", rank=2, names={"en": "Bernstein"})],
                                [{"rank": 1, "reason": "missing_photo", "receipts": []}])
        r2 = m.build_school_row("Q16952", [dict(id="Q18111", rank=1, names={"zh": "李克强", "zh-cn": "x"})], [])
        # names raw passed through build_school_row are caller-prepared; pass clean
        r2["agent"]["people"][0]["names"] = {"zh": "李克强"}
        merged, changed = m.merge_school_rows([r1], [r1, r2])
        self.assertEqual(changed, ["Q16952"])
        self.assertEqual([r["agent"]["schoolQid"] for r in merged], ["Q13371", "Q16952"])
        merged2, changed2 = m.merge_school_rows(merged, [r2])
        self.assertEqual(changed2, [])
        self.assertEqual(merged2, merged)

    def test_merge_refuses_media_overwrite_and_duplicates(self):
        media = dict(agent=dict(schoolQid="Q9", people=[dict(id="Q1", rank=1, names={"en": "A"})], reviewedThrough=1),
                     media=dict(sprite={}))
        new = dict(agent=dict(schoolQid="Q9", people=[dict(id="Q1", rank=1, names={"en": "A"})], reviewedThrough=1))
        with self.assertRaises(ValueError):
            m.merge_school_rows([media], [new])
        with self.assertRaises(ValueError):
            m.merge_school_rows([new, new], [])

    def test_verify_attendance_turn_binds_index_and_quote(self):
        root = "/home/ider/.local/share/unirank/agent-250/runtime/harness/alumni"
        key = "a" * 64
        person, school = "Q892", "Q34433"
        names = {"en": "J. R. R. Tolkien", "ja": "J・R・R・トールキン", "zh": "托尔金"}
        spec = {"task": {"kind": "attendance", "subject": f"{school}/{person}"},
                "prompt": json.dumps({"school": school, "person": person, "names": names})}
        receipt = {"state": "completed", "result": {"decision": "pass", "reason": "supported",
                                                     "quote": "Tolkien studied at Oxford", "source": "ev1"}}
        spec_raw = json.dumps(spec).encode()
        rec_raw = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
        # task_hash(json.loads(rec_raw)) uses canonical_bytes on dict
        receipt_canon_hash = m.task_hash(json.loads(rec_raw))
        index_row = (m.task_hash([root, key]), "live", "alumni", "proof",
                     json.dumps({"digest": receipt_canon_hash}), 1, "rid-1")
        seat = {"personQid": person, "rank": 1, "names": names}
        src = {"personQid": person, "attendance": [{"id": "ev1", "text": "He; Tolkien studied at Oxford in 1911."}]}
        got = m.verify_attendance_turn(key, spec_raw, rec_raw, "rid-1", b"bill", index_row, root, src, seat)
        self.assertIsNotNone(got)
        self.assertEqual(got["names"], names)
        self.assertEqual(got["rank"], 1)
        # Non-pass receipt ignored without error
        rec_fail = dict(receipt, result={"decision": "uncertain"}, state="error")
        self.assertIsNone(m.verify_attendance_turn(key, spec_raw, json.dumps(rec_fail).encode(),
                                                   "rid-1", b"bill", None, root, src, seat))
        # Quote not verbatim in evidence must fail
        bad_src = {"personQid": person, "attendance": [{"id": "ev1", "text": "different text"}]}
        with self.assertRaises(ValueError):
            m.verify_attendance_turn(key, spec_raw, rec_raw, "rid-1", b"bill", index_row, root, bad_src, seat)

    def test_remote_script_compiles(self):
        raw, _ = m.rolling_source()
        script = m.build_remote_script(raw, {"op": "check", "params": {}, "anchor": {}})
        compile(script, "<remote>", "exec")
        body = (m.REMOTE_TEMPLATE.replace("__PURE_SOURCE__", m.pure_source())
                .replace("__HARVEST_LOGIC__", "").replace("ROUTES_PIN", repr(m.ROUTES_SHA256)))
        compile(body, "<remote-body>", "exec")


if __name__ == "__main__":
    unittest.main()
