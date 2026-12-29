"""Exercise separate workflow ledgers against the same host index."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import httpx

from backend.harness import accounting, delivery, gateway
from backend.harness.jobs import block_legacy, index_history, lookup, recover, run_model, settle
from backend.harness.receipts import decode, digest, encode
from harness_test import TASK, TURN, invoice, response


class Accounting(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.index = self.root / "index.sqlite"
        self.enterContext(patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.index),
                                     UNIRANK_MODEL_INDEX_ID="", STATUS_ENABLED="0"))
        self.posts = []

    def mock(self, request):
        self.posts.append(1)
        return response()

    def initialize(self):
        os.environ["UNIRANK_MODEL_INDEX_ID"] = accounting.initialize(self.root)["indexId"]

    def isolated(self, domain, identifier, kind="draft"):
        def local(request):
            self.posts.append(1)
            return response(identifier=identifier)

        with (patch.object(gateway, "endpoint", return_value=(gateway.OFFLINE, "offline")),
              patch.object(httpx, "AsyncHTTPTransport", return_value=httpx.MockTransport(local))):
            return run_model(self.root / domain, dict(TURN, task=dict(TASK, domain=domain, kind=kind)), live=True)

    def test_live_requires_explicit_host_index(self):
        with self.assertRaises(ValueError):
            self.isolated("profiles", "mock")
        self.assertFalse(self.index.exists())
        self.initialize()
        with self.assertRaises(ValueError):
            accounting.initialize(self.root)
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX_ID="a" * 32), self.assertRaises(ValueError):
            self.isolated("profiles", "mock")
        self.assertEqual(self.posts, [])

    def test_simulation_cannot_become_host_index(self):
        run_model(self.root, TURN, mock=self.mock)
        with self.assertRaises(ValueError):
            accounting.initialize(self.root)
        with self.assertRaises(ValueError):
            self.isolated("wiki-global", "other")
        self.assertEqual(len(self.posts), 1)

    def test_init_adopts_pre_identity_host_without_reissuing_usage(self):
        self.initialize()
        key = self.isolated("profiles", "mock")["key"]
        root = self.root / "profiles"
        settle(root, key, invoice())
        with closing(sqlite3.connect(self.index)) as db, db:
            db.execute("DROP TABLE index_identity")
        os.environ["UNIRANK_MODEL_INDEX_ID"] = ""
        self.assertNotIn("result", lookup(root, key))
        self.initialize()
        self.assertEqual(lookup(root, key)["result"], "大学")
        self.assertTrue(recover(root, key)["reused"])
        self.assertEqual(self.rows("SELECT count(*) FROM outbox"), [(1,)])
        self.assertEqual(len(self.posts), 1)

    def test_inconsistent_legacy_bill_cannot_be_imported_as_confirmed(self):
        root = self.root / "old"
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX=""):
            first = run_model(root, TURN, mock=self.mock)
            settle(root, first["key"], invoice())
        with closing(sqlite3.connect(root / "turns.sqlite")) as db, db:
            bill = decode(db.execute("SELECT bill FROM turns").fetchone()[0])
            bill[first["requestIds"][0]]["input"] += 1
            db.execute("UPDATE turns SET bill=?", (encode(bill),))
        self.initialize()
        with self.assertRaises(ValueError):
            index_history(root)
        self.assertNotIn("result", lookup(root, first["key"]))
        with self.assertRaises(ValueError):
            run_model(self.root / "other", TURN, mock=self.mock)
        self.assertEqual(len(self.posts), 1)

    def test_publication_only_releases_confirmed_results(self):
        self.initialize()
        root = self.root / "publication"
        for kind in ("content", "polish"):
            receipt = self.isolated("publication", kind, kind)
            key = receipt["key"]
            self.assertFalse(lookup(root, key)["settled"])
            self.assertEqual(receipt["requestIds"], [digest(kind.encode())])
            self.assertTrue(self.isolated("publication", kind, kind)["reused"])
            settle(root, key, invoice(kind))
            self.assertTrue(recover(root, key)["reused"])
            self.assertEqual(self.isolated("publication", kind, kind)["result"], "大学")
            self.assertEqual(len(self.posts), 1 if kind == "content" else 2)
        events = [decode(r[0]) for r in self.rows("SELECT payload FROM outbox")]
        self.assertEqual([(e["module"], e["tokens"]) for e in events], [("publication", 14)] * 2)

    def test_unconfirmed_receipt_exposes_no_result_even_on_reentry(self):
        self.initialize()
        first = self.isolated("profiles", "mock")
        root = self.root / "profiles"
        for receipt in (first, self.isolated("profiles", "mock"), lookup(root, first["key"])):
            self.assertEqual((receipt["state"], receipt["settled"]), ("completed", False))
            self.assertNotIn("result", receipt)
        self.assertEqual(len(self.posts), 1)

    def test_missing_or_reset_index_cannot_reauthorize_dispatch(self):
        self.initialize()
        first = run_model(self.root / "profiles", TURN, mock=self.mock)
        root, key = self.root / "profiles", first["key"]
        settle(root, key, invoice())
        self.index.rename(self.root / "backup.sqlite")
        for state in ("missing", "empty"):
            with self.subTest(state=state):
                if state == "empty":
                    self.index.touch()
                self.assertNotIn("result", lookup(root, key))
                child = dict(TURN, previous=key, task=dict(TASK, kind="review"))
                with self.assertRaises(ValueError):
                    run_model(root, child, mock=self.mock)
                with self.assertRaises(ValueError):
                    run_model(self.root / "other", TURN, mock=self.mock)
        self.assertEqual(len(self.posts), 1)

    def test_local_bill_alone_cannot_authorize_child_or_replay(self):
        first = run_model(self.root, TURN, mock=self.mock)
        key = first["key"]
        with closing(sqlite3.connect(self.root / "turns.sqlite")) as db, db:
            db.execute("UPDATE turns SET bill=?", (encode({first["requestIds"][0]: {"quota": 7}}),))
        self.assertFalse(lookup(self.root, key)["settled"])
        with self.assertRaises(ValueError):
            run_model(self.root, dict(TURN, previous=key, task=dict(TASK, kind="review")), mock=self.mock)
        self.assertEqual(len(self.posts), 1)

    def test_rollback_of_shared_index_freezes_result_until_restored(self):
        self.initialize()
        key = self.isolated("campus", "mock")["key"]
        root = self.root / "campus"
        pending, confirmed = self.root / "pending.sqlite", self.root / "confirmed.sqlite"

        def copy(source, target):
            with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dest:
                src.backup(dest)

        copy(self.index, pending)
        settle(root, key, invoice())
        copy(self.index, confirmed)
        copy(pending, self.index)
        self.assertFalse(lookup(root, key)["settled"])
        self.assertNotIn("result", self.isolated("campus", "mock"))
        with self.assertRaises(ValueError):
            recover(root, key)
        copy(confirmed, self.index)
        self.assertEqual(self.isolated("campus", "mock")["result"], "大学")
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(self.rows("SELECT count(*) FROM outbox"), [(0,)])

    def rows(self, sql):
        with closing(sqlite3.connect(self.index.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute(sql).fetchall()

    def test_concurrent_execution_lease(self):
        def run(name):
            try:
                return run_model(self.root / name, TURN, mock=self.mock)["state"]
            except ValueError:
                return "blocked"

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, ("one", "two")))
        self.assertEqual(len(self.posts), 1)
        self.assertCountEqual(results, ["completed", "blocked"])

    def test_flush_never_waits_for_input(self):
        command = [sys.executable, "-B", "-m", "backend.harness", "--root", str(self.root), "--action", "flush"]
        read, write = os.pipe()
        with os.fdopen(read, "rb") as reader, os.fdopen(write, "wb"):
            for stdin in (reader, subprocess.DEVNULL):
                result = subprocess.run(command, stdin=stdin, capture_output=True, check=True, timeout=90)
                self.assertEqual(decode(result.stdout), {"state": "disabled"})
        self.assertFalse(self.index.exists())

    def test_duplicate_request_across_domains(self):
        first = run_model(self.root / "one", TURN, mock=self.mock)
        other = dict(TURN, task=dict(TASK, subject="Q2", domain="wiki"))
        second = run_model(self.root / "two", other, mock=self.mock)
        settle(self.root / "one", first["key"], invoice())
        with self.assertRaises(ValueError):
            settle(self.root / "two", second["key"], invoice())
        self.assertEqual(second["state"], "execution_unknown")
        self.assertFalse(lookup(self.root / "two", second["key"])["settled"])

    def test_legacy_alias_and_business_key_are_fenced(self):
        other = dict(TASK, kind="old")
        block_legacy(self.root / "old", TASK, digest(other))
        for task in (TASK, other):
            with self.assertRaises(ValueError):
                run_model(self.root / "new", dict(TURN, task=task), mock=self.mock)
        self.assertFalse(self.posts)

    def test_history_and_mock_do_not_emit_usage(self):
        root = self.root / "old"
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX=""):
            first = run_model(root, TURN, mock=self.mock)
            settle(root, first["key"], invoice())
        before = digest((root / "turns.sqlite").read_bytes())
        self.initialize()
        for _ in range(2):
            self.assertEqual(index_history(root), {"indexed": 1, "pending": 0})
            self.assertEqual(lookup(root, first["key"])["result"], "大学")
        self.assertEqual(digest((root / "turns.sqlite").read_bytes()), before)
        with self.assertRaises(ValueError):
            run_model(self.root / "new", TURN, mock=self.mock)
        duplicate = self.isolated("wiki-global", "mock")
        self.assertEqual(duplicate["state"], "execution_unknown")
        self.assertEqual(self.rows("SELECT count(*) FROM outbox"), [(0,)])
        self.assertEqual(self.rows("SELECT count(*) FROM conflicts"), [(2,)])

    def test_settle_is_atomic_and_local_projection_is_repairable(self):
        self.initialize()
        result = self.isolated("profiles", "mock")
        root, key = self.root / "profiles", result["key"]
        with patch.object(accounting, "queue_usage", side_effect=OSError), self.assertRaises(OSError):
            settle(root, key, invoice())
        self.assertEqual(self.rows("SELECT details FROM requests"), [(None,)])
        self.assertEqual(self.rows("SELECT proof FROM executions"), [(None,)])
        self.assertFalse(lookup(root, key)["settled"])
        with closing(sqlite3.connect(root / "turns.sqlite")) as db:
            db.execute("CREATE TRIGGER crash BEFORE UPDATE ON turns BEGIN SELECT RAISE(ABORT,'offline'); END")
            with self.assertRaises(sqlite3.IntegrityError):
                settle(root, key, invoice())
            db.execute("DROP TRIGGER crash")
        self.assertFalse(lookup(root, key)["settled"])
        self.assertEqual(recover(root, key)["usage"]["quota"], 7)
        self.assertTrue(recover(root, key)["reused"])
        with self.assertRaises(ValueError):
            settle(root, key, [invoice()[0].replace("|7|", "|8|")])
        self.assertEqual(lookup(root, key)["usage"]["quota"], 7)
        self.assertEqual(self.rows("SELECT count(*) FROM conflicts"), [(1,)])
        self.assertEqual(self.rows("SELECT count(*) FROM outbox"), [(1,)])
        self.assertEqual(len(self.posts), 1)

    def test_conflicting_archive_keeps_dispatch_frozen(self):
        self.initialize()
        run_model(self.root / "first", TURN, mock=self.mock)
        other = dict(TURN, task=dict(TASK, subject="Q2"))
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX="", UNIRANK_MODEL_INDEX_ID=""):
            run_model(self.root / "archive", other, mock=self.mock)
        with self.assertRaises(ValueError):
            index_history(self.root / "archive")
        with self.assertRaises(ValueError):
            run_model(self.root / "second", other, mock=self.mock)
        self.assertEqual(len(self.posts), 2)

    def test_inconsistent_execution_fields_prevent_settlement(self):
        self.initialize()
        result = self.isolated("profiles", "mock")
        root, key = self.root / "profiles", result["key"]
        with closing(sqlite3.connect(root / "turns.sqlite")) as db:
            raw = db.execute("SELECT receipt FROM turns").fetchone()[0]
            for field in ("model", "time", "usage", "response"):
                receipt = decode(raw)
                if field == "model":
                    receipt["model"] = "other"
                if field == "time":
                    receipt["requests"][0]["startedAt"] = "2099-01-01T00:00:00Z"
                if field == "usage":
                    receipt["requests"][0]["tokens"]["cache"]["read"] = -1
                if field == "response":
                    receipt["responses"][0]["finish"] = "length"
                with db:
                    db.execute("UPDATE turns SET receipt=?", (encode(receipt),))
                with self.subTest(field=field), self.assertRaises(ValueError):
                    settle(root, key, invoice())
        self.assertFalse(lookup(root, key)["settled"])
        self.assertEqual(self.rows("SELECT count(*) FROM outbox"), [(0,)])
        self.assertEqual(len(self.posts), 1)

    def test_mapping_and_local_metrics_after_lost_ack(self):
        self.initialize()
        domains = ("profiles", "wiki-global", "wiki-refresh", "news", "campus")
        for domain in domains:
            record = self.isolated(domain, domain)
            key = record["key"]
            for _ in range(2):
                settle(self.root / domain, key, invoice(domain))
        self.assertEqual(self.rows("SELECT count(*) FROM requests WHERE details IS NOT NULL"), [(5,)])
        events = [decode(row[0]) for row in self.rows("SELECT payload FROM outbox ORDER BY rowid")]
        self.assertEqual([e["module"] for e in events], ["profiles", "wiki", "wiki"])
        self.assertEqual([e["tokens"] for e in events], [14, 14, 14])
        self.assertEqual(accounting.flush(self.root), {"state": "disabled"})
        status_db = self.root / ".local/share/unirank-status/events.db"
        status_db.parent.mkdir(parents=True)
        with (patch.dict(os.environ, STATUS_DB=str(status_db), HOME=str(self.root), USERPROFILE=str(self.root)),
              patch.object(delivery, "enabled", return_value=True)):
            with patch.object(delivery, "deliver", return_value=False):
                self.assertEqual(accounting.flush(self.root), {"state": "deferred", "sent": 0})
            self.assertTrue(delivery.deliver(self.rows("SELECT payload FROM outbox ORDER BY rowid")[0][0]))
            self.assertEqual(accounting.flush(self.root), {"state": "sent", "sent": 3})
            self.assertEqual(accounting.flush(self.root), {"state": "sent", "sent": 0})
            with patch("time.sleep"):
                self.assertFalse(delivery.deliver(encode(dict(events[0], tokens=15))))
        with closing(sqlite3.connect(status_db.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual([decode(r[0]) for r in db.execute("SELECT data FROM events ORDER BY rowid")], events)
        self.assertEqual(len(self.posts), len(domains))
