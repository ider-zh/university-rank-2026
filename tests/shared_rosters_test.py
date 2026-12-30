import gzip
import os
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.ranking.rosters import adapters, bind, build, independent, monitor, progress, roster_client as rc


def item(qid):
    return SimpleNamespace(qid=qid)


class ReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.ids = ["Q2", "Q10", "Q7"]
        self.items = list(map(item, self.ids))
        ranking = build.pack(self.ids)
        self.files = {"a.gz": gzip.compress(b'{"qid":"Q2","aliases":["Two"]}\n{"qid":"Q7","aliases":["Seven"]}\n'),
                      "allowed.json": build.pack(["Q2", "Q7"]), "inputs/approved.json": ranking}
        period = dict(file="a.gz", count=2, qidDigest=rc.membership(["Q2","Q7"]),
                      refreshCount=2, refreshFile="allowed.json", refreshDigest=rc.membership(["Q2","Q7"]))
        self.doc = dict(schema="unirank-rosters-v1", approvedDigest=rc.membership(self.ids),
                        university_seeds={"2000-01-01":period, "2999-01-01":dict(period, count=1)})
        self.emulated = False
        self.install()

    def install(self):
        self.doc["files"] = {path:rc.digest(data) for path,data in self.files.items()}
        raw = build.pack(self.doc)
        self.folder = self.path / "releases" / rc.digest(raw)
        self.folder.mkdir(parents=True)
        for f, payload in {**self.files, "manifest.json":raw}.items():
            (self.folder/f).parent.mkdir(exist_ok=True)
            (self.folder/f).write_bytes(payload)
        self.ranking = self.folder / "inputs/approved.json"
        pointer = self.path / "current"
        if self.emulated:
            return
        if pointer.is_symlink():
            pointer.unlink()
        try:
            pointer.symlink_to(self.folder, target_is_directory=True)
        except OSError as error:
            # Windows may disable new symlinks for unprivileged users.
            if getattr(error, "winerror", None) != 1314:
                raise
            # Only emulate the current pointer when Windows lacks symlink
            # privileges. The production Linux run uses a real symlink.
            self.emulated = True
            original = Path.resolve
            def resolve(p, strict=False):
                return original(self.folder if p == pointer else p, strict=strict)
            resolve_patch = patch.object(Path, "resolve", resolve)
            resolve_patch.start()
            self.addCleanup(resolve_patch.stop)

    def test_monitor_requires_explicit_queue(self):
        with patch.dict(os.environ, UNIRANK_ROSTER_ROOT=str(self.path)):
            os.environ.pop("STATUS_RANKING_QUEUE", None)
            self.assertEqual(monitor.live(self.path / "other")[0], self.folder)
            with self.assertRaises(KeyError):
                monitor.ranking(1, self.fail, self.path, "inactive", None, None)
            queue = self.path / "missing.db"
            os.environ["STATUS_RANKING_QUEUE"] = str(queue)

            def readonly(path):
                self.assertEqual(path, queue)
                raise FileNotFoundError(path)

            with self.assertRaises(FileNotFoundError):
                monitor.ranking(1, readonly, self.path, "inactive", None, None)

    def test_day_and_bytes(self):
        self.assertEqual(rc.research_catalog(self.path), {"Q2":{"Two"},"Q7":{"Seven"}})
        self.assertEqual(rc.read_bundle(self.path, "2999-01-01")[2]["count"], 1)
        with self.assertRaises(ValueError):
            rc.read_bundle(self.path, "1999-12-31")
        (self.folder/"a.gz").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "changed input"):
            rc.research_catalog(self.path)
        (self.folder/"manifest.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "manifest digest"):
            rc.read_bundle(self.path)

    def test_refresh_preserves_order_and_object_identity(self):
        self.assertEqual(rc.eligible_refresh(self.items,self.ranking,self.path), [self.items[0],self.items[2]])
        for items in (self.items[:-1], self.items+[self.items[0]], self.items[:-1]+[item("Q404")]):
            with self.assertRaises(ValueError):
                rc.eligible_refresh(items,self.ranking,self.path)
        self.ranking.write_bytes(self.ranking.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"unapproved"):
            rc.eligible_refresh(self.items,self.ranking,self.path)

    def test_shared_refresh_and_seed_pool_coexist(self):
        from seed_pool_test import release

        seeds = self.path / "seeds"
        release(seeds, self.ids, {"2000-01-01": ["Q10"]})
        with patch.dict(os.environ, UNIRANK_ROSTER_ROOT=str(self.path), UNIRANK_SEED_BUNDLE=str(seeds)):
            self.assertEqual(monitor.live(self.path)[0], self.folder)
            self.assertEqual(rc.eligible_refresh(self.items, self.ranking, self.path),
                             [self.items[0], self.items[2]])
            self.assertEqual(rc.research_catalog(), {"Q10": {"Q10"}})
            self.assertEqual(rc.research_catalog(self.path), {"Q2": {"Two"}, "Q7": {"Seven"}})
        with patch.dict(os.environ, UNIRANK_SEED_BUNDLE=str(self.path)):
            with self.assertRaisesRegex(ValueError, "seed-only"):
                rc.read_seed_bundle()

    def test_refresh_checks_only_the_effective_seed_file(self):
        periods = self.doc["university_seeds"] = {}
        for day, ids in (("2026-12-20", ["Q7", "Q2"]), ("2026-12-21", ["Q2"]), ("2026-12-22", ["Q10", "Q7"])):
            seed, refresh = day + ".gz", day + ".json"
            self.files[seed] = gzip.compress(b"\n".join(build.pack(dict(qid=q, aliases=[q])) for q in ids))
            self.files[refresh] = build.pack(ids)
            periods[day] = dict(file=seed, count=len(ids), qidDigest=rc.membership(ids),
                                refreshFile=refresh, refreshCount=len(ids), refreshDigest=rc.membership(ids))
        self.install()
        third = self.folder / "2026-12-22.gz"
        third.write_bytes(self.files["2026-12-21.gz"])
        with patch.object(rc, "day_now", return_value="2026-12-19"), self.assertRaises(ValueError):
            rc.eligible_refresh(self.items, self.ranking, self.path)
        for day, expected in (("2026-12-20", [self.items[0], self.items[2]]), ("2026-12-21", [self.items[0]])):
            with patch.object(rc, "day_now", return_value=day):
                self.assertEqual(rc.eligible_refresh(self.items, self.ranking, self.path), expected)
        with patch.object(rc, "day_now", return_value="2026-12-22"):
            with self.assertRaisesRegex(ValueError, "changed input"):
                rc.eligible_refresh(self.items, self.ranking, self.path)
            third.write_bytes(self.files[third.name])
            self.assertEqual(rc.eligible_refresh(self.items, self.ranking, self.path), self.items[1:])

    def test_refresh_requires_exact_intersection_even_with_matching_digests(self):
        for ids in (["Q2"], ["Q2", "Q10"]):
            with self.subTest(ids=ids):
                self.files["allowed.json"] = build.pack(ids)
                self.doc["university_seeds"]["2000-01-01"].update(
                    refreshCount=len(ids), refreshDigest=rc.membership(ids))
                self.install()
                with self.assertRaises(ValueError):
                    rc.eligible_refresh(self.items, self.ranking, self.path)

    def test_duplicate_and_foreign_refresh_id(self):
        for ids in (["Q2","Q2"], ["Q2","Q55"]):
            self.files["allowed.json"] = build.pack(ids)
            self.install()
            with self.assertRaises(ValueError):
                rc.eligible_refresh(self.items,self.ranking,self.path)

    def test_duplicate_and_unverified_alias(self):
        for raw in (b'{"qid":"Q2","aliases":[" Two "]}',
                    b'{"qid":"Q2","aliases":["a"]}\n{"qid":"Q2","aliases":["b"]}',
                    b'{"qid":"Q2","qid":"Q2","aliases":["b"]}'):
            self.files["a.gz"] = gzip.compress(raw)
            self.install()
            with self.assertRaises(ValueError):
                rc.research_catalog(self.path)

    def test_no_implicit_enlargement(self):
        for fn in (adapters.research_reader,adapters.scan_reader):
            with self.assertRaisesRegex(ValueError,"changed installation"):
                fn(b"")
        with self.assertRaisesRegex(ValueError,"unexpected installation"):
            adapters.adapt("x",b"q=1\nq=1",rc.digest(b"q=1\nq=1"),[("q=1","q=2")])

    def test_parser_and_stable_identifier(self):
        for s in ('{"x":{"a":0,"\\u0061":2}}','[NaN]', '[-Infinity]'):
            with self.assertRaises(ValueError):
                rc.decode(s)
        self.assertEqual(rc.membership(["Q2","Q10"]),rc.digest(b"Q10\nQ2"))


class CohortTests(unittest.TestCase):
    def setUp(self):
        self.overall = [{"id":"Q1","siteRank":1},{"id":"Q2","siteRank":2}]
        self.values = [("Art",2,"Q1",76), ("Art",2,"Q3",76), ("Art",4,"Q4",65),
                       ("Medicine",1,"Q3",99), ("Medicine",1,"Q5",99)]
        self.subjects = {"Art":"a","Medicine":"m"}
        self.expected = {("Art","Q1"):(2,76)}
        self.cut = {"Art":2,"Medicine":1}

    def test_effective_dates(self):
        plan = {"base":"2026-12-26","rows":[["Q2","2026-12-26","review","r"],
               ["Q2","2026-12-31","exclude","r"],["Q3","2026-12-26","future","r"],
               ["Q3","2027-03-01","exclude","r"]]}
        rows = list(build.schedule(plan,{"Q1","Q2","Q3"}))
        self.assertEqual([r[1] for r in rows],[{"Q1","Q3"},{"Q1","Q3"},{"Q1"}])
        self.assertEqual([r[2]["exclude"] for r in rows],[0,1,2])
        plan["rows"].append(plan["rows"][0])
        with self.assertRaises(ValueError):
            list(build.schedule(plan,{"Q1","Q2","Q3"}))

    def test_subject_only_and_ties_preserve_source_ranks(self):
        rows = independent.independent(self.overall,self.subjects,self.values,self.cut,self.expected)
        self.assertEqual([r["qid"] for r in rows], ["Q1","Q2","Q3","Q5"])
        self.assertEqual(rows[2]["boards"],[{"board":"a","rank":2},{"board":"m","rank":1}])
        projected, summary = independent.classify(rows,{"Q1","Q2"},{"Q1","Q3"},
                                            {"Q1","Q2","Q3"},{"Q1","Q2","Q3"})
        self.assertEqual(summary["subjectOnlyInBoth"],1)
        self.assertEqual(summary["activeCombined"],2)
        self.assertEqual(projected[1]["reason"],"published-not-in-seeds")
        self.assertEqual(projected[-1]["reason"],"outside-universe")

    def test_independent_inputs_must_match_all_published_scores_before_cut(self):
        for data in (self.values[:-1]+self.values, self.values[1:],
                     [("Art",2,"Q1",77),*self.values[1:]],self.values+[("Art",3,"Q6",float("nan"))]):
            with self.assertRaises(ValueError):
                independent.independent(self.overall,self.subjects,data,dict(self.cut, Art=1),self.expected)
        with self.assertRaises(ValueError):
            build.ranked_union(self.overall,[("a",[{"id":"Q1","rank":True}])])

    def test_lifecycle_and_quality_count_once(self):
        rows = independent.independent(self.overall,self.subjects,self.values,self.cut,self.expected)
        _, stats = independent.classify(rows, {"Q1","Q2"},{"Q5"},{"Q1","Q2"},{"Q1","Q2","Q3","Q5"})
        self.assertEqual(stats["byReason"],{"published-not-in-seeds":2, "lifecycle-block":1, "not-in-quality-catalog":1})

    def test_module_lookup_by_qid(self):
        rows = [{"qid":"Q6"},{"qid":"Q7"},{"qid":"Q1"}]
        self.assertEqual(independent.select_rows(rows,["Q1","Q6"]),[rows[2],rows[0]])
        for group, selection in ((rows,["Q100"]), (rows+rows,[]), (rows,["Q6","Q6"])):
            with self.assertRaises(ValueError):
                independent.select_rows(group,selection)


class QueueTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name)
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE jobs(qid text PRIMARY KEY,pool text,site integer,seq integer,state text,
               origin text,at integer,name text,next integer);
            CREATE TABLE control(key text,value text);
            CREATE TABLE life133_plan(qid text,day text,action text,reason text);
            CREATE TABLE life133_meta(hash text);
            CREATE TABLE life133_block(qid text PRIMARY KEY);
            INSERT INTO control VALUES('input','version');
            INSERT INTO jobs VALUES('Q1','main',1,1,'queued','full',100,'first',1),
                                   ('Q2','medical',1,2,'held','full',100,'old',0),
                                   ('Q3','medical',0,3,'structure','full',100,'missing',0);
            INSERT INTO life133_block VALUES('Q2');
            INSERT INTO life133_meta VALUES('rules');
            INSERT INTO life133_plan VALUES('Q2','2026-12-26','exclude','x');
        """)
        ids = rc.membership(["Q1","Q2","Q3"])
        plan = build.pack({"ids":ids,"rows":[["Q2","2026-12-26","exclude","x"]]})
        (path/"lifecycle.json").write_bytes(plan)
        self.b = (path,dict(university_universe=dict(qidDigest=ids),
                           pins={"input":"version","plan":"rules"},files={"lifecycle.json":rc.digest(plan)}),
                     dict(count=2,qidDigest=rc.membership(["Q1","Q3"]),site=1,pools={"main":1,"medical":1}))
        self.db.execute("begin immediate")

    def test_repeat_bind_claim_guard_and_revert(self):
        before = self.db.total_changes
        self.assertTrue(bind.bind(self.db,self.b))
        self.assertFalse(bind.bind(self.db,self.b))
        self.assertEqual(bind.check_views(self.db,self.b),2)
        self.assertEqual(self.db.total_changes,before)
        for q in ("Q2","Q3"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute("update jobs set state='running' where qid=?",(q,))
        self.db.execute("update jobs set state='running' where qid='Q1'")
        bind.unbind(self.db)
        self.assertEqual(self.db.total_changes,before+1)
        self.assertEqual(self.db.execute("select count(*) from jobs").fetchone(),(3,))

    def test_partial_schema_rejected(self):
        self.db.execute(bind.DDL["university_universe"])
        with self.assertRaisesRegex(ValueError,"partial schema"):
            bind.bind(self.db,self.b)

    def test_drift_rolls_back_with_transaction(self):
        self.db.execute("update jobs set state='running' where qid='Q2'")
        with self.assertRaisesRegex(ValueError,"outside"):
            bind.bind(self.db,self.b)
        self.db.rollback()
        self.assertEqual(self.db.execute("select count(*) from sqlite_master where type='view'").fetchone(),(0,))
        self.db.execute("begin")
        self.db.execute("delete from life133_plan")
        with self.assertRaisesRegex(ValueError,"rules changed"):
            bind.bind(self.db,self.b)

    def test_active_progress_excludes_history(self):
        bind.bind(self.db,self.b)
        rows, counts = monitor.rank_scope(self.db,self.b)
        value = progress.rank_summary(rows,counts)
        self.assertEqual((value["settled"],value["siteSettled"],value["noSite"]),(1,0,1))
        self.assertEqual(counts["held"],0)
        self.db.execute("update jobs set state='value' where qid='Q1'")
        self.assertEqual(progress.rank_summary(*monitor.rank_scope(self.db,self.b))["siteSettled"],1)
        self.db.execute("delete from life133_block")
        with self.assertRaisesRegex(ValueError,"membership"):
            monitor.rank_scope(self.db,self.b)

    def test_research_counts_requests_not_currencies(self):
        self.db.executescript("create table tasks(spec,result)")
        self.db.executemany("insert into tasks values(?,?)",[
            (json.dumps({"qid":"Q1","year":2025}),json.dumps({"state":"completed","requests":[1,2,3]})),
            (json.dumps({"qid":"Q2","year":2026}),None)])
        stats = progress.research_summary(self.db,{"Q1","Q3"})
        self.assertEqual(stats["execution"],{"completed":1,"pending":1})
        self.assertEqual((stats["requests"],stats["schoolsOutsideCurrentSeed"]),(3,1))


class CampusTests(unittest.TestCase):
    def test_finished_and_partial_batches_do_not_overlap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stage = root/"stage"
            plan = {"order":["Q1","Q2","Q3"],"offset":1,
                    "batches":[{"run":"cycle-1-a","qids":["Q1"]}],
                    "active":{"run":"cycle-1-b","qids":["Q2","Q3"]}}
            for run, q, state in (("cycle-1-a","Q1","succeeded"),("cycle-1-b","Q2","failed")):
                folder = stage / "runs" / run
                folder.mkdir(parents=True)
                (folder/"report.json").write_bytes(build.pack({"run_id":run,"results":[
                    {"qid":q,"detail":{"selected":0},"status":state}]}))
            target = stage/"cycle.json"
            target.write_bytes(build.pack(plan))
            _,done,left,failures = monitor.cycle_state(root, set(plan["order"]))
            self.assertEqual(([r[0] for r in done],left,failures),(["Q1","Q2"],["Q3"],1))
            with self.assertRaises(ValueError):
                monitor.cycle_state(root,{"Q1","Q2"})
            plan["active"]["qids"][0] = "Q1"
            target.write_bytes(build.pack(plan))
            with self.assertRaisesRegex(ValueError,"overlapping"):
                monitor.cycle_state(root,set(plan["order"]))


if __name__ == "__main__":
    unittest.main()
