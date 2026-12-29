"""Offline release, grain, provenance and coverage checks for item 119."""
import json
import tempfile
import unittest
from pathlib import Path

from backend.pipelines.education.pipeline.programs.build import publish
from backend.pipelines.education.pipeline.programs.extract import check_cip, eligible, normalize, records
from backend.pipelines.education.pipeline.programs.sources import BASE, FIELDS, sha


def read(name):
    return json.loads((BASE / "generated" / name).read_bytes())


class ProgramFacts(unittest.TestCase):
    def test_privacy_and_real_zero(self):
        for cell in ["PS", "PrivacySuppressed", "suppressed"]:
            self.assertEqual(normalize(cell), (None, "suppressed"))
        for cell in ["", "  ", "NA", "NULL", "N/A"]:
            self.assertEqual(normalize(cell), (None, "missing"))
        self.assertEqual(normalize("0"), (0, "zero"))
        self.assertEqual(normalize("120"), (120, "value"))
        with self.assertRaises(ValueError):
            normalize("unknown")

    def test_cip_width_and_title(self):
        catalog = {"11": "Family", "1101": "Group", "110101": "Program"}
        self.assertFalse(check_cip("11", catalog, 4))
        self.assertFalse(check_cip("11", catalog, 6))
        self.assertFalse(check_cip("1101", catalog, 6))
        self.assertFalse(check_cip("1101", catalog, 4, "Other vintage"))
        self.assertTrue(check_cip("1101", catalog, 4, "Group"))
        self.assertTrue(check_cip("11.0101", catalog, 6))

    def test_system_copy_cannot_be_allocated_even_to_main(self):
        o, u = "000001", "100001"
        directory = {u: (o, "1", "1")}
        self.assertTrue(eligible(u, o, {o: {u}}, directory))
        self.assertFalse(eligible(u, o, {o: {u, "100002"}}, directory))
        self.assertFalse(eligible(u, o, {o: {u}}, {}))
        self.assertFalse(eligible(u, o, {o: {u}}, {u: (o, "2", "1")}))
        spec = read("dictionary.json")["metrics"]
        r = (None, o, "1101", "3", dict.fromkeys(FIELDS, "42"), [(u, 4), ("100002", 5)])
        rows = list(records(r, {u: "Q1"}, spec))
        self.assertEqual(len({row["key"] for row in rows}), len(FIELDS))
        self.assertTrue(all(row["qid"] is None and row["unitid"] is None for row in rows))
        spec[FIELDS[0]]["cohort"] = "other"
        self.assertNotEqual(next(records(r, {}, spec))["key"], rows[0]["key"])

    def test_immutable_versions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for value in ("1", "1", "2"):
                src = root / "stage"
                src.mkdir(exist_ok=True)
                (src / "fact").write_text(value)
                if value == "2":
                    with self.assertRaises(ValueError):
                        publish(src, root / "v1")
                    self.assertTrue(publish(src, root / "v2"))
                else:
                    expected = not (root / "v1").exists()
                    self.assertEqual(publish(src, root / "v1"), expected)
            self.assertEqual((root / "v1/fact").read_text(), "1")
            self.assertEqual((root / "v2/fact").read_text(), "2")

    def test_pinned_coverage_and_indexes(self):
        index = read("index.json")
        self.assertEqual(len(index["qid"]), 350)
        self.assertEqual(len(index["unitid"]), 347)
        self.assertEqual({q for q, us in index["qid"].items() if not us},
                         {"Q4114428", "Q499451", "Q6423659"})
        stats = read("coverage.json")
        self.assertEqual(stats["rejected"], [])
        self.assertEqual(stats["scopeCounts"], {"no_fos": 2, "one_to_one": 301, "shared_opeid6": 44})
        self.assertEqual(stats["metrics"]["CTOTALT_1"]["linked"]["zero"], 16518)
        self.assertEqual(stats["metrics"]["EARN_MDN_1YR"]["linkedValid"], 14248)
        self.assertEqual(sum(m["rows"] for m in stats["metrics"].values()), 639106)
        for u, q in index["unitid"].items():
            school = read(f"schools/{q}.json")["institutions"][0]
            self.assertEqual(school["unitid"], u)
            if school["match"] != "one_to_one":
                self.assertFalse(set(school["ranges"]) & set(FIELDS))
        for k, (offset, count) in read("schools/Q49108.json")["institutions"][0]["ranges"].items():
            with (BASE / "generated/records" / (k + ".jsonl")).open("rb") as f:
                f.seek(offset)
                self.assertTrue(count)
                for _ in range(count):
                    r = json.loads(f.readline())
                    self.assertEqual((r["qid"], r["unitid"], r["metric"]), ("Q49108", "166683", k))

    def test_manifest_and_dict(self):
        for path, expected in read("manifest.json").items():
            self.assertEqual(sha(BASE / "generated" / path), expected, path)
        d = read("dictionary.json")
        self.assertEqual(d["sourcesSha256"], sha(BASE / "sources.json"))
        self.assertEqual(d["metrics"]["EARN_NE_MDN_3YR"]["dollarYear"], 2020)
        self.assertEqual(d["metrics"]["EARN_MDN_7YR"]["observation"], "2022+2023")
        self.assertEqual(d["metrics"]["DEBT_ALL_STGP_ANY_MDN"]["cohort"], "2022-23+2023-24")
        self.assertNotEqual(d["CREDLEV"]["3"], d["AWLEVEL"]["3"])
        self.assertEqual(len(read("reconciliation.json")), 59)
