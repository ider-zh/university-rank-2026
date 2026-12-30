import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.agents.research.ranking import __main__ as cli, selection
from backend.agents.research.store import digest, encode
from backend.ranking.rosters import bind, roster_client as rc
from seed_pool_test import release


class SelectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.batch = root / "batch"
        self.batch.mkdir()
        queue = root / "queue.db"
        self.ids = [f"Q{i}" for i in range(45, 0, -1)]
        release(root, self.ids, {"2000-01-01": self.ids})
        self.bundle = rc.read_bundle(root)
        self.db = c = sqlite3.connect(queue)
        self.addCleanup(c.close)
        c.executescript("""
            CREATE TABLE jobs(qid TEXT PRIMARY KEY, pool, site, seq, state);
            CREATE TABLE inputs(qid TEXT PRIMARY KEY, body);
        """)
        with c:
            for i, q in enumerate(reversed(self.ids), 1):
                c.execute("INSERT INTO jobs VALUES(?,'main',1,?,'value')", (q, i))
                c.execute("INSERT INTO inputs VALUES(?,?)", (q, json.dumps(dict(qid=q, links={}, claims=[]))))
            bind.install_pool_schema(c, self.bundle)
        env = patch.dict(os.environ, UNIRANK_ROSTER_ROOT=str(root), RESEARCH_QUEUE=str(queue))
        env.start()
        self.addCleanup(env.stop)

    def test_dedicated_root_release_and_explicit_override(self):
        release_path = self.bundle[0]
        root = release_path.parent.parent
        expected = selection.make_plan()
        for path in (root, release_path):
            with patch.dict(os.environ, UNIRANK_ROSTER_ROOT=str(self.batch), UNIRANK_SEED_BUNDLE=str(path)):
                self.assertEqual(selection.make_plan(), expected)
                self.assertEqual(selection.pool_chunks(), [(0, 20), (20, 20), (40, 5)])
                self.assertEqual(list(rc.research_catalog()), self.ids)
            with patch.dict(os.environ, UNIRANK_SEED_BUNDLE=""):
                with self.assertRaisesRegex(ValueError, "empty seed bundle"):
                    selection.make_plan()
                self.assertEqual(selection.make_plan(rosters=path), expected)
                self.assertEqual(selection.pool_chunks(rosters=path)[-1], (40, 5))
                self.assertEqual(selection.remaining_pool_chunks(rosters=path, completed_qids=self.ids[:40]),
                                 [(40, 5)])
        with patch.dict(os.environ, UNIRANK_SEED_BUNDLE=str(self.batch)):
            with self.assertRaises(FileNotFoundError):
                selection.make_plan()
        (release_path / "manifest.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "manifest digest"):
            selection.make_plan(rosters=release_path)

    def test_original_selection_bytes_and_verified_pin(self):
        path, doc, period = self.bundle
        ids = self.ids[:20]
        original = dict(schema="unirank-research-input/2", source="university_seeds", release=path.name,
                        count=45, membership=rc.membership(self.ids), file=period["file"],
                        fileSha256=doc["files"][period["file"]], orderSha256=digest(ids),
                        schools=[dict(qid=q, title=q, aliases=[q], country="US", language="en", websites=[],
                                      hasWikipedia=True, pool="main", subjectCheck="school", position=i)
                                 for i, q in enumerate(ids, 1)])
        original["selectionSha256"] = digest(original)
        self.assertEqual(selection.make_plan(), original)
        file = self.batch / "selection.json"
        raw = (encode(original) + "\n").encode()
        file.write_bytes(raw)
        self.assertEqual(selection.pin(self.batch, verify=True), original)
        self.assertEqual(file.read_bytes(), raw)
        with self.db:
            self.db.execute("UPDATE inputs SET body=? WHERE qid='Q45'",
                            (json.dumps(dict(qid="Q45", links={"en": "Changed"}, claims=[])),))
        with self.assertRaisesRegex(ValueError, "seed changed"):
            selection.pin(self.batch, verify=True)
        self.assertEqual(selection.pin(self.batch), original)

    def test_chunks_are_slices_of_original_order_even_with_holes(self):
        self.assertEqual(selection.pool_chunks(self.bundle), [(0, 20), (20, 20), (40, 5)])
        for done in (set(), set(self.ids), set(self.ids[:20]), {"Q45", "Q43", "Q21", "Q20", "Q1", "Q99"}):
            chunks = selection.remaining_pool_chunks(self.bundle, done)
            actual = []
            for offset, count in chunks:
                self.assertTrue(0 < count <= 20)
                plan = selection.validate(selection.make_plan(offset=offset, size=count))
                actual.extend(r["qid"] for r in plan["schools"])
            self.assertEqual(actual, [q for q in self.ids if q not in done])

    def test_cli_tail_pin_and_reuse(self):
        def run(*args):
            with patch.object(sys, "argv", ["ranking", *args, "--root", str(self.batch)]):
                cli.main()

        run("prepare", "--offset", "40", "--size", "20")
        tail = selection.pin(self.batch, verify=True)
        self.assertEqual((tail["offset"], tail["size"]), (40, 20))
        self.assertEqual([r["position"] for r in tail["schools"]], [1, 2, 3, 4, 5])
        self.assertEqual([r["qid"] for r in tail["schools"]], self.ids[40:])
        run("prepare")
        run("prefix")
        with self.assertRaisesRegex(ValueError, "chunk changed"):
            selection.pin(self.batch, verify=True, offset=0)
        with self.db:
            self.db.execute("DELETE FROM inputs WHERE qid='Q1'")
        with self.assertRaisesRegex(ValueError, "missing public identifiers"):
            selection.pin(self.batch, verify=True)
        self.assertEqual(selection.pin(self.batch), tail)

    def test_cli_rejects_symlink_batch_root(self):
        alias = self.batch.parent / "alias"
        alias.symlink_to(self.batch, target_is_directory=True)
        with patch.object(sys, "argv", ["ranking", "prepare", "--root", str(alias)]), \
             self.assertRaisesRegex(ValueError, "indirect batch"):
            cli.main()
        self.assertFalse((self.batch / "selection.json").exists())

    def test_invalid_bounds_and_rehashed_malformed_plans(self):
        for offset, size in ((45, 1), (-1, 2), (1, 0), (True, 5), (0, 1.5)):
            with self.assertRaises(ValueError):
                selection.make_plan(offset=offset, size=size)
        with self.assertRaises(ValueError):
            selection.pool_chunks(self.bundle, size=0)
        plan = selection.make_plan(offset=20, size=3)
        with self.assertRaisesRegex(ValueError, "selection digest"):
            selection.validate(dict(plan, offset=21))
        for change in ("offset", "size", "order", "length", "duplicate"):
            bad = json.loads(encode(plan))
            del bad["selectionSha256"]
            rows = bad["schools"]
            if change in ("offset", "size"):
                del bad[change]
            elif change == "order":
                rows[0]["position"] = 21
            elif change == "length":
                rows.pop()
            else:
                rows[0]["qid"] = rows[-1]["qid"]
            bad["orderSha256"] = digest([r["qid"] for r in rows])
            with self.assertRaises(ValueError):
                selection.validate(dict(bad, selectionSha256=digest(bad)))
        with self.db:
            self.db.execute("DELETE FROM unirank_seed_pool WHERE qid='Q25'")
        with self.assertRaisesRegex(ValueError, "missing public identifiers"):
            selection.make_plan(offset=20, size=3)
