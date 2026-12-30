import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import duckdb

from backend.pipelines.graph import pool
from backend.pipelines.graph.seed_pipeline_common import file_sha, literal
from backend.ranking import catalog, offline, rerank
from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import digest
from lifecycle_test import qid, qual, time


def local_sql(cli, database, script, directory):
    with duckdb.connect(str(database)) as db:
        db.execute(script)


class PoolFixture(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.space = self.root / "space"
        self.shard = self.space / "batches/part-000000"
        for name in ("statements", "entities"):
            (self.shard / name).mkdir(parents=True)
        self.classes = self.root / "classes.json"
        self.classes.write_bytes(pack([dict(qid="Q3918", scope="institution")]))
        self.manifest = self.space / "manifest.json"
        self.manifest.write_bytes(pack(dict(snapshot_id="test", batch_count=1, scan_complete=True,
            raw_byte_audit_passed=True, projection_counts_audit_passed=True, source_verification={}, counts={})))

    def fixture(self, corrupt=False):
        part = self.shard / "statements/part-000000.parquet"
        rows = []

        def claim(q, prop, data, rank="normal", n=0):
            target = data["value"].get("id") if isinstance(data["value"], dict) else None
            sid = f"{q}${len(rows)}"
            rows.append((q, prop, sid, target, rank, "value", json.dumps(data), n))
            return sid

        for q in ("Q1", "Q2", "Q3", "Q4", "Q5"):
            claim(q, "P31", qid(3918))
        claim("Q1", "P5584", dict(value="abc"))
        claim("Q1", "P576", time("+2027-01-01"))
        claim("Q2", "P1365", qid(1))
        claim("Q3", "P1366", qid(1))
        claim("Q3", "P7888", qid(2))
        claim("Q4", "P1366", qid(20))
        claim("Q20", "P571", time("+2027-03-01"))
        sid = claim("Q5", "P1366", qid(2), n=1)
        raw = pack(dict(id="Q5", claims={"P1366": [dict(id=sid, rank="normal",
            mainsnak=dict(datavalue=qid(2)), qualifiers=qual("P518", qid(7)))]}))
        claim("Q6", "P31", qid(494230), "preferred")
        claim("Q6", "P582", time("+2027-01-01"))
        claim("Q7", "P5242", dict(value="id"))
        claim("Q8", "P31", qid(3918), "deprecated")
        claim("Q9", "P279", qid(3918))
        claim("Q9", "P279", qid(10))
        claim("Q10", "P279", qid(9))
        claim("Q11", "P31", qid(10))
        with duckdb.connect(str(self.space / "query.duckdb")) as db:
            db.execute("""CREATE TABLE statements(entity_id VARCHAR, property_id VARCHAR, statement_id VARCHAR,
                target_entity_id VARCHAR, rank VARCHAR, snaktype VARCHAR, datavalue_json VARCHAR,
                qualifier_property_count INTEGER)""")
            db.executemany("INSERT INTO statements VALUES (?,?,?,?,?,?,?,?)", rows)
            db.execute(f"COPY statements TO {literal(part)}")
            db.execute("CREATE TABLE sitelinks(entity_id VARCHAR, site_key VARCHAR, title VARCHAR)")
            db.execute("CREATE TABLE terms(entity_id VARCHAR, kind VARCHAR, language VARCHAR, text VARCHAR)")
            db.execute("CREATE TABLE entities(entity_id VARCHAR, raw_json VARCHAR, entity_sha256 VARCHAR)")
            db.execute("INSERT INTO entities VALUES ('Q5',?,?)", [raw.decode(), "bad" if corrupt else digest(raw)])
            db.execute(f"COPY entities TO {literal(self.shard / 'entities/part-000000.parquet')}")


class PoolTest(PoolFixture):
    def build(self, output, day):
        with patch("backend.pipelines.graph.project.sql", local_sql), patch("backend.pipelines.graph.evidence.sql", local_sql):
            pool.build(self.space, file_sha(self.manifest), self.classes, output,
                       Path(__file__), day, self.classes)

    def test_end_to_end(self):
        self.fixture()
        output = self.root / "pool"
        self.build(output, date(2026, 12, 30))
        _, items = offline.load_pool(output)
        self.assertEqual(set(items), {f"Q{i}" for i in range(1, 8)})
        self.assertEqual(json.loads((output / "new-classes.json").read_bytes()), {"Q9": ["Q10", "Q3918"], "Q10": ["Q9"]})
        self.assertEqual(items["Q1"]["status"], "send")
        self.assertEqual(items["Q2"]["status"], "send")
        self.assertEqual(items["Q3"]["reason"], "multiple_successors")
        self.assertEqual(items["Q4"]["schedule"][1][:2], ["2027-03-01", "exclude"])
        self.assertEqual(items["Q5"]["reason"], "P1366_limited_scope")
        self.assertEqual(items["Q6"]["hits"][0]["rank"], "preferred")
        self.assertEqual(items["Q7"]["status"], "insufficient-identity")
        after = self.root / "after"
        self.build(after, date(2027, 1, 1))
        _, later = offline.load_pool(after)
        self.assertEqual(later["Q1"]["status"], "closed-or-replaced")
        self.assertEqual(later["Q2"]["status"], "send")
        self.assertNotEqual(later["Q1"]["version"], items["Q1"]["version"])
        with self.assertRaises(FileExistsError):
            self.build(output, date(2027, 1, 1))
        self.assertEqual(offline.load_pool(output)[1], items)
        (output / "send.json").write_bytes(b"[]")
        with self.assertRaises(ValueError):
            rerank.run(output, self.root, "20251201", self.root / "rank")
        self.assertFalse((self.root / "rank").exists())

    def test_failed_claim_audit_never_installs(self):
        self.fixture(corrupt=True)
        with self.assertRaisesRegex(ValueError, "corrupt raw entity"):
            self.build(self.root / "pool", date(2026, 12, 30))
        self.assertFalse((self.root / "pool").exists())

    def test_missing_lifecycle_facts_in_either_pool(self):
        self.fixture()
        for prop in ("P7888", "P582"):
            with self.subTest(prop=prop):
                with duckdb.connect(str(self.space / "query.duckdb")) as db:
                    db.execute("UPDATE statements SET rank='deprecated' WHERE property_id=?", [prop])
                with self.assertRaisesRegex(ValueError, "incomplete lifecycle projection"):
                    self.build(self.root / prop, date(2026, 12, 30))
                self.assertFalse((self.root / prop).exists())
                with duckdb.connect(str(self.space / "query.duckdb")) as db:
                    db.execute("UPDATE statements SET rank='normal' WHERE property_id=?", [prop])

    def test_unit_and_independent_campus(self):
        profile = dict(instance_of=["Q3918"], en_description="campus of a public university")
        identity = pool.gate.institution_eligibility(profile)
        def status(review):
            return pool.disposition([["2026-12-30", "allow", ""]], identity, profile, ["Q2"], review)[0]
        self.assertEqual(status(None), "review")
        self.assertEqual(status(dict(finding="internal-unit")), "out-of-scope")
        self.assertEqual(status(dict(finding="overlapping-output")), "out-of-scope")
        review = dict(finding="independent", reference="file", periodVerified=True, nonOverlapping=False)
        self.classes.write_bytes(pack(dict(input="v1", reviews={"Q1": review})))
        with self.assertRaises(ValueError):
            pool.scope_reviews(self.classes, "v1", {"Q1"})
        review["nonOverlapping"] = True
        self.classes.write_bytes(pack(dict(input="v1", reviews={"Q1": review})))
        self.assertEqual(status(pool.scope_reviews(self.classes, "v1", {"Q1"})["Q1"]), "send")
        profile["en_description"] = "faculty of medicine"
        self.assertEqual(status(None), "review")

    def test_score_funnel(self):
        def score(i, rank, value):
            return dict(entity_id=f"Q{i}", rank=rank, total_score=value, **{m+"_score": .5 for m in catalog.METRICS})
        groups = {"Q1": [score(1, 3, .5), score(1, 1, .5)], "Q2": [score(2, 2, .4), score(2, 4, .2)],
                  "Q3": [score(3, 5, .3)], "Q4": [score(4, 6, .8)]}
        profile = dict(instance_of=["Q3918"], en_label="A", en_description="university", country_code="CN",
                       works_count=2, cited_by_count=3, websites="https://example.edu")
        profiles = {q: dict(profile) for q in groups}
        profiles["Q3"]["works_count"] = 0
        schools = {f"Q{i}": dict(status="send", reason="identity") for i in (1, 2, 3, 5)}
        before, after, decisions, changes, counts = rerank.evaluate(schools, groups, profiles, {})
        self.assertEqual((len(before), len(after), after[0]["rank"]), (2, 1, 1))
        self.assertEqual(decisions["Q5"]["result"], "missing-scores")
        self.assertEqual(decisions["Q3"]["result"], "profile-gaps")
        self.assertEqual(decisions["Q2"]["result"], "conflicting-or-invalid-scores")
        self.assertEqual(counts["sentWithValidScores"], 2)
        self.assertEqual(counts["outside"], 1)
        self.assertEqual([r["qid"] for r in changes], ["Q1", "Q4"])
