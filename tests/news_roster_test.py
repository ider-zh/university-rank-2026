import json
from pathlib import Path
import tempfile
import unittest

from backend.pipelines.news.discovery.publish_roster import build, install, read


class NewsRoster(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "private"
        self.release = "catalog-20261222T000001Z"
        self.selection = {"qualityPassedCount": 3, "limit": 2, "ruleVersion": "higher-education-v2"}
        self.news = {"sourceSnapshot": "20251201", "ruleVersion": "higher-education-v2",
                     "universities": [{"id": q, "countryCode": "US", "website": "https://example.edu/",
                                       "names": {"en": "Test University", "zh": "示范大学"}} for q in ["Q1","Q2","Q3"]]}

    def stage(self, top=("Q1","Q2")):
        meta = dict(release=self.release, sourceSnapshot="20251201", selection=self.selection)
        decisions = [dict(id=q, status="eligible") for q in ("Q1","Q2","Q3","Q4")]
        decisions.append(dict(id="Q5", status="quarantined"))
        for path, data in {
            "src/data/catalog.json": {"release": self.release},
            f"public/data/{self.release}/ranking.json": {"release": self.release, "universities": [
                {"id": q, "names": {"en": "Published", "zh": "示范大学"}} for q in top]},
            f"public/data/{self.release}/manifest.json": dict(meta, universityCount=2),
            f"reports/{self.release}/quality.json": dict(meta, admissionDecisions=decisions,
                                                        qualityFailures=[dict(id="Q4")], selectedIds=list(top))
        }.items():
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(data))

    def test_filtered_membership_and_order(self):
        self.stage()
        roster = build(self.root,self.news)
        self.assertEqual(roster["universities"][0]["names"]["en"], "Published")
        for wrong in ["Q1","Q4","Q5"]:
            self.news["universities"][-1]["id"] = wrong
            with self.assertRaises(ValueError):
                build(self.root,self.news)
        self.news["universities"][-1]["id"] = "Q3"
        self.stage(("Q2","Q1"))
        with self.assertRaises(ValueError):
            build(self.root,self.news)

    def test_failed_or_out_of_order_publish_keeps_last_release(self):
        self.stage()
        old = build(self.root,self.news)
        install(self.out,old)
        self.release = "catalog-20261223T000001Z"
        self.stage()
        new = build(self.root,self.news)
        install(self.out,new)
        install(self.out,new)
        for broken in (old, dict(new,universities=[]), dict(new,sha256="invalid")):
            with self.assertRaises(ValueError):
                install(self.out,broken)
            self.assertEqual(read(self.out/"roster.json"),new)
            self.assertEqual(read(self.out/"roster.previous.json"),old)


if __name__ == "__main__":
    unittest.main()
