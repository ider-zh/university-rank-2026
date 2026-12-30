import gzip
from datetime import date
from pathlib import Path
from unittest.mock import patch

import duckdb

from backend.pipelines.graph.seed_pipeline_common import file_sha, literal
from backend.ranking.rosters import build, roster_client as client, wikidata
from institution_pool_test import PoolFixture, local_sql
from lifecycle_test import qid, time


class WikidataSeedsTest(PoolFixture):
    def setUp(self):
        super().setUp()
        self.fixture()
        self.output = self.root / "seeds"
        self.day = date(2026, 12, 30)

    def generate(self, names_from=None):
        with patch("backend.pipelines.graph.project.sql", local_sql), \
             patch("backend.pipelines.graph.evidence.sql", local_sql), patch.object(wikidata, "sql", local_sql):
            return wikidata.build(self.space, file_sha(self.manifest), self.classes, self.output,
                                  Path(__file__), self.day, self.classes, names_from)

    def test_project_membership_and_effective_periods(self):
        other = """commonswiki specieswiki wikidatawiki metawiki mediawikiwiki incubatorwiki foundationwiki
                   outreachwiki sourceswiki frwikisource zhwiktionary jawikivoyage dewikinews enwikibooks
                   enwikiquote itwikiversity testwiki test2wiki abstractwiki wikifunctionswiki wikimaniawiki
                   unknownwiki""".split()
        with duckdb.connect(str(self.space / "query.duckdb")) as db:
            def claim(q, prop, data):
                db.execute("INSERT INTO statements VALUES (?,?,?,?, 'normal','value',?,0)",
                           [q, prop, q + "$" + prop, data["value"].get("id") if isinstance(data["value"], dict)
                            else None, build.pack(data).decode()])

            for n, site in enumerate(other, 100):
                q = f"Q{n}"
                claim(q, "P31", qid(3918))
                db.execute("INSERT INTO sitelinks VALUES (?,?, 'Other')", [q, site])
            for q in ("Q12", "Q13", "Q14"):
                claim(q, "P31", qid(3918))
            claim("Q12", "P576", time())
            claim("Q13", "P7888", qid(2))
            claim("Q1", "P17", qid(30))
            claim("Q30", "P297", dict(value="US"))
            db.execute("UPDATE statements SET rank='preferred' WHERE property_id='P297'")
            db.execute("""INSERT INTO statements VALUES
                ('Q30','P297','Q30$old',NULL,'normal','value','{"value":"XX"}',0)""")
            claim("Q2", "P361", qid(1))
            db.execute(f"COPY statements TO {literal(self.shard / 'statements/part-000000.parquet')}")
            db.execute("""INSERT INTO sitelinks VALUES
                ('Q1','enwiki',' One '), ('Q1','zhwiki','一'), ('Q1','commonswiki','One category'),
                ('Q2','zhwiki','二'), ('Q3','enwiki','Three'), ('Q4','simplewiki','Four'),
                ('Q6','jawiki','六'), ('Q7','zh_min_nanwiki','Seven'), ('Q12','enwiki','Twelve')""")
        version = self.generate()
        release = self.output / "releases" / version
        self.assertFalse((self.output / "current").is_symlink())
        (self.output / "current").symlink_to(release, target_is_directory=True)
        self.assertEqual(version, file_sha(release / "manifest.json"))
        with self.assertRaisesRegex(ValueError, "no effective"):
            client.read_bundle(self.output, "2026-12-29")
        first = client.read_bundle(self.output, "2026-12-30")
        self.assertEqual(first[1]["scope"], "university_seeds")
        with patch.object(client, "day_now", return_value="2026-12-30"):
            self.assertEqual(client.research_catalog(self.output), client.seed_catalog(first))
        self.assertEqual(client.seed_catalog(first), {"Q1": {"One", "一"}, "Q2": {"二"}, "Q4": {"Four"},
                                                     "Q6": {"六"}, "Q7": {"Seven"}})
        self.assertEqual(first[1]["university_universe"]["count"], 10 + len(other))
        period = first[2]
        self.assertEqual((period["count"], period["site"], period["excluded"], period["held"],
                          period["withoutWikipedia"]), (5, 5, 2, 2, 1 + len(other)))
        self.assertEqual(period["pools"], {"main": 4, "medical": 1})
        self.assertEqual(period["qidDigest"], client.membership({"Q1", "Q2", "Q4", "Q6", "Q7"}))
        raw = client.verified(first, period["file"])
        rows = {row["qid"]: row for row in map(client.decode, gzip.decompress(raw).splitlines())}
        self.assertTrue(all(row["hasWikipedia"] is True for row in rows.values()))
        self.assertEqual((rows["Q1"]["country"], rows["Q1"]["title"]), ("US", "One"))
        self.assertEqual(client.read_bundle(self.output, "2026-12-31")[2], period)
        later = client.read_bundle(self.output, "2027-01-01")
        self.assertEqual(set(client.seed_catalog(later)), {"Q2", "Q4", "Q7"})
        self.assertEqual((later[2]["excluded"], later[2]["held"]), (3, 3))
        self.assertEqual(set(client.seed_catalog(client.read_bundle(self.output, "2027-03-01"))), {"Q2", "Q7"})
        with self.assertRaises(FileExistsError):
            self.generate()
        (release / period["file"]).write_bytes(raw + b" ")
        with self.assertRaisesRegex(ValueError, "changed input"):
            wikidata.verify(release)

    def test_no_links_is_an_empty_seed_catalog(self):
        version = self.generate()
        release = self.output / "releases" / version
        (self.output / "current").symlink_to(release, target_is_directory=True)
        bundle = client.read_bundle(self.output, self.day.isoformat())
        self.assertEqual(bundle[2]["withoutWikipedia"], 5)
        self.assertEqual(client.seed_catalog(bundle), {})

    def test_prior_names_cannot_admit_or_remove_qids(self):
        with duckdb.connect(str(self.space / "query.duckdb")) as db:
            db.execute("INSERT INTO sitelinks VALUES ('Q1','enwiki','One'), ('Q6','zhwiki','六')")
        prior = self.output / "releases" / self.generate()
        with duckdb.connect(str(self.space / "query.duckdb")) as db:
            db.execute("DELETE FROM sitelinks")
            db.execute("INSERT INTO sitelinks VALUES ('Q1','zhwiki','一'), ('Q2','enwiki','Two')")
        self.output = self.root / "rebuilt"
        release = self.output / "releases" / self.generate(prior)
        with wikidata.linked_root(release) as root:
            bundle = client.read_bundle(root, self.day.isoformat())
            self.assertEqual(client.seed_catalog(bundle), {"Q1": {"One", "一"}, "Q2": {"Two"}})
            pin = bundle[1]["pins"]["names"]
            self.assertEqual(pin["release"], prior.name)
            self.assertEqual(pin["sha256"], file_sha(prior / pin["file"]))
            raw = client.verified(bundle, bundle[2]["file"])
            self.assertEqual(client.decode(gzip.decompress(raw).splitlines()[0])["title"], "One")
        (prior / pin["file"]).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed input"):
            wikidata.retain_names(prior, self.day, {}, {})

    def test_failed_verification_leaves_no_output(self):
        with patch.object(client, "seed_catalog", side_effect=ValueError("changed seeds")):
            with self.assertRaisesRegex(ValueError, "changed seeds"):
                self.generate()
        self.assertFalse(self.output.exists())

    def test_pinned_build_still_rejects_changed_source(self):
        (self.root / "source.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed source"):
            build.build(self.root, self.output)

    def test_strict_date(self):
        self.assertEqual(wikidata.beijing_day("2026-12-30"), self.day)
        for value in ("20261230", "2026-02-29", "2026-W01-1"):
            with self.assertRaises(ValueError):
                wikidata.beijing_day(value)
