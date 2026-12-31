"""Exercise the same history, lookup and reservation paths as Campus discovery."""
from contextlib import closing, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend.agents.campus import planning
from backend.harness.accounting import Claim
from backend.harness.jobs import block_legacy, lookup, run_model
from backend.harness.receipts import digest, encode
from backend.pipelines.campus import inference
from infra.unirank_migration import campus_legacy_cleanup as cleanup


def failure(qid):
    prompt = f"Plan {qid}"
    return dict(qid=qid, prompt=prompt, promptHash=digest(prompt.encode()), route="1.19.6", error="timeout")


def line(record):
    return (json.dumps(record, ensure_ascii=False) + "\n").encode()


class LegacyCleanup(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.root = self.folder / "campus"
        self.index = self.folder / "model-index.sqlite"
        self.backup = self.folder / "backup"
        self.calls = self.folder / "plans/calls.jsonl"
        self.calls.parent.mkdir()
        self.enterContext(patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.index),
                                     UNIRANK_MODEL_INDEX_ID="", UNIRANK_HARNESS_LIVE="0", STATUS_ENABLED="0"))
        self.failed = failure("Q1")
        self.task = planning.task_for("Q1", self.failed["prompt"], "plan")
        self.ref = digest(line(self.failed))
        self.key = block_legacy(self.root, self.task.model_dump(), self.ref)
        self.marker = dict(self.failed, route="plan", task=self.key, reason="legacy.pending",
                           reference=self.ref, requestIds=[], state="execution_unknown", settled=False)
        self.calls.write_bytes(line(self.failed) + line(self.marker))
        self.calls.chmod(0o600)
        self.args = ["--calls-jsonl", str(self.calls), "--ledger-root", str(self.root),
                     "--model-index", str(self.index)]
        self.apply = [*self.args, "--apply", "--backup-dir", str(self.backup)]
        self.rollback = ["rollback", "--from-backup", str(self.backup)]

    def cli(self, args):
        with redirect_stdout(io.StringIO()) as out:
            cleanup.main(args)
        return json.loads(out.getvalue())

    def snapshot(self):
        with closing(sqlite3.connect(self.root / "turns.sqlite")) as db, closing(sqlite3.connect(self.index)) as idx:
            return (digest(self.calls.read_bytes()), db.execute("SELECT * FROM turns ORDER BY key").fetchall(),
                    idx.execute("SELECT * FROM executions ORDER BY business").fetchall())

    def test_writes_require_explicit_apply_and_new_backup_directory(self):
        before = self.snapshot()
        for args in (["--apply"], ["--app", "--backup-dir", str(self.backup)]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.cli([*self.args, *args])
        self.backup.mkdir()
        with self.assertRaises(FileExistsError):
            self.cli(self.apply)
        self.assertEqual(self.snapshot(), before)

    def test_clean_replay_idempotence_and_restore(self):
        cached = failure("Q2")
        success = dict(cached, route="2.6.7", model="newapi/qwen4-35b-a3b",
                       result={k: ["大学"] for k in planning.PLAN})
        del success["error"]
        cache = self.calls.parent / f"Q2-{cached['promptHash']}.json"
        cache.write_bytes(line(success))
        keep = line(self.marker) + line(cached) + line(success).replace(b"\n", b"\r\n")
        self.calls.write_bytes(line(self.failed) + keep)
        before = self.snapshot()
        self.assertEqual(planning.legacy_reference(self.calls, "Q1", self.failed["promptHash"]), self.ref)
        self.assertEqual(lookup(self.root, self.key)["reason"], "legacy.pending")
        self.assertEqual(self.cli(self.args)["removed"], dict(calls=1, turns=1, claims=2))
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(self.backup.exists())
        report = self.cli(self.apply)
        self.assertEqual(report["kept"]["legacyCached"], 2)
        self.assertEqual(report["failedQuarantined"], 1)
        self.assertEqual(report["removedTurns"], [dict(key=self.key, qid="Q1", reference=self.ref,
                                                     promptHash=self.failed["promptHash"])])
        self.assertEqual(report["affectedQids"], ["Q1"])
        self.assertEqual(report["remainingPending"], 0)
        self.assertEqual(self.calls.read_bytes(), keep)
        self.assertIsNone(lookup(self.root, self.key))
        self.assertIsNone(planning.legacy_reference(self.calls, "Q1", self.failed["promptHash"]))
        if hasattr(planning, "text_history"):
            self.assertEqual(planning.text_history(self.calls, "Q1", self.failed["promptHash"]), (None, None))
        self.assertEqual(cache.read_bytes(), line(success))
        self.assertTrue(planning.legacy_text(success))
        inference.validate_plan(success)
        self.assertEqual(inference.invoke(self.folder, "Q2", success["prompt"]), success)
        if os.name == "posix":
            self.assertEqual(self.calls.stat().st_mode & 0o777, 0o600)
        manifest = json.loads((self.backup / "manifest.json").read_bytes())
        self.assertEqual(manifest["keys"], [self.key])
        self.assertEqual(manifest["lineHashes"], [self.ref])
        for args in (self.args, self.apply):
            self.assertEqual(self.cli(args)["removed"], dict(calls=0, turns=0, claims=0))
        self.cli(self.rollback)
        self.assertEqual(self.snapshot(), before)

    def test_history_claim_rejects_fresh_execution_until_both_reservations_removed(self):
        claim = Claim.for_task(self.root, self.key, "campus")
        with closing(sqlite3.connect(self.index)) as src, closing(sqlite3.connect(self.folder / "copy")) as dst:
            src.backup(dst)
        with patch.dict(os.environ, UNIRANK_MODEL_INDEX=str(self.folder / "copy")):
            with self.assertRaisesRegex(ValueError, "accounting conflict"):
                Claim.for_task(self.root, self.key, "campus").reserve("live")
        self.cli(self.apply)
        self.assertEqual(self.snapshot()[2], [])
        claim.reserve("live")
        with self.assertRaises(ValueError):
            self.cli(self.rollback)
        self.assertEqual(self.snapshot()[2][0][3], "live")

    def test_real_turns_and_other_pending_states_are_protected(self):
        changes = [dict(bill="{}"), dict(spec="{}"), dict(request_id="recorded"),
                   dict(requestIds=["recorded"]), dict(requestIds=[None]), dict(state="completed"),
                   dict(reason="dispatch.interrupted"), dict(requests=[{}])]
        for n, fields in enumerate(changes, 2):
            record = failure(f"Q{n}")
            with self.calls.open("ab") as log:
                log.write(line(record))
            task = planning.task_for(record["qid"], record["prompt"], "plan")
            key = block_legacy(self.root, task.model_dump(), digest(line(record)))
            with closing(sqlite3.connect(self.root / "turns.sqlite")) as db, db:
                rec = json.loads(db.execute("SELECT receipt FROM turns WHERE key=?", (key,)).fetchone()[0])
                if set(fields) <= {"spec", "bill", "request_id"}:
                    db.execute("UPDATE turns SET bill=?,spec=?,request_id=? WHERE key=?",
                               (fields.get("bill"), fields.get("spec"), fields.get("request_id"), key))
                else:
                    db.execute("UPDATE turns SET receipt=? WHERE key=?", (encode(dict(rec, **fields)), key))
        before = self.snapshot()
        report = self.cli(self.apply)
        self.assertEqual(report["removed"], dict(calls=1, turns=1, claims=2))
        self.assertEqual(report["remainingPending"], len(changes) - 1)
        self.assertTrue(report["warnings"])
        self.assertEqual(self.snapshot()[1], [r for r in before[1] if r[0] != self.key])
        self.assertEqual(self.snapshot()[2], [r for r in before[2] if r[0] not in (self.ref, self.key)])
        self.cli(self.rollback)
        self.assertEqual(self.snapshot(), before)

    def test_uncached_success_invalid_cache_and_modern_lines(self):
        plans = self.folder / "cache"
        plans.mkdir()
        old = failure("Q2")
        del old["route"], old["error"]
        invalid = plans / f"Q2-{old['promptHash']}.json"
        invalid.write_bytes(line(dict(old, qid="Q3", result={})))
        success = dict(failure("Q3"), result={k: ["Example"] for k in planning.PLAN})
        del success["error"]
        tail = (line(old) + line(success) + line(dict(self.marker, requestIds=[None]))
                + line(dict(old, route="discovery")).rstrip())
        with self.calls.open("ab") as log:
            log.write(tail)
        result = self.cli([*self.apply, "--plans-dir", str(plans)])
        self.assertEqual(result["removed"]["calls"], 1)
        self.assertEqual(result["failedQuarantined"], 1)
        self.assertEqual(self.calls.read_bytes(), line(self.marker) + tail)
        self.assertEqual(invalid.read_bytes(), line(dict(old, qid="Q3", result={})))

    def test_no_spec_column_fails_closed(self):
        with closing(sqlite3.connect(self.root / "turns.sqlite")) as db, db:
            db.execute("ALTER TABLE turns DROP COLUMN spec")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "incomplete turns schema"):
            self.cli(self.apply)
        self.assertEqual(self.snapshot(), before)

    def test_unclaimed_failures_and_duplicate_lines(self):
        other = failure("Q3")
        del other["route"]
        with self.calls.open("ab") as log:
            log.write(line(other) * 2 + line(dict(failure("Q4"), route="2.6.7")))
        original = self.snapshot()
        report = self.cli(self.apply)
        self.assertEqual(report["removed"], dict(calls=4, turns=1, claims=2))
        self.assertEqual(report["affectedQids"], ["Q1", "Q3", "Q4"])
        self.cli(self.rollback)
        self.assertEqual(self.snapshot(), original)

    def test_wrong_owner_or_settled_claim_aborts_everything(self):
        for field in ("owner", "domain", "origin", "proof", "outcome"):
            with self.subTest(field=field), closing(sqlite3.connect(self.index)) as db:
                old = db.execute(f"SELECT {field} FROM executions WHERE business=?", (self.key,)).fetchone()[0]
                with db:
                    db.execute(f"UPDATE executions SET {field}='other' WHERE business=?", (self.key,))
                original = self.snapshot()
                with self.assertRaisesRegex(ValueError, "unsafe history reservation"):
                    self.cli(self.apply)
                self.assertEqual(self.snapshot(), original)
                self.assertFalse(self.backup.exists())
                with db:
                    db.execute(f"UPDATE executions SET {field}=? WHERE business=?", (old, self.key))

    def test_existing_task_directory_refuses_cleanup(self):
        (self.root / self.key).mkdir()
        original = self.snapshot()
        with self.assertRaisesRegex(ValueError, "existing task directory"):
            self.cli(self.apply)
        self.assertEqual(self.snapshot(), original)

    def test_manifest_damage_refuses_restore(self):
        self.cli(self.apply)
        cleaned = self.snapshot()
        path = self.backup / "manifest.json"
        audit = json.loads(path.read_bytes())
        audit["claims"].pop()
        path.write_bytes(line(audit))
        with self.assertRaisesRegex(ValueError, "manifest changed"):
            self.cli(self.rollback)
        self.assertEqual(self.snapshot(), cleaned)

    def test_request_evidence_blocks_apply(self):
        with closing(sqlite3.connect(self.index)) as db, db:
            db.execute("INSERT INTO requests VALUES('observed',?,1,NULL)", (self.ref,))
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError, "request or conflict"):
            self.cli(self.apply)
        self.assertFalse(self.backup.exists())
        self.assertEqual(self.snapshot(), before)

    def test_rollback_refuses_appended_calls(self):
        self.cli(self.apply)
        with self.calls.open("ab") as out:
            out.write(line(self.marker))
        modified = self.snapshot()
        with self.assertRaisesRegex(ValueError, "call log changed"):
            self.cli(self.rollback)
        self.assertEqual(self.snapshot(), modified)

    def test_rollback_preserves_other_domains(self):
        self.cli(self.apply)
        other = Claim.for_task(self.folder / "wiki", digest("unrelated"), "wiki")
        other.reserve("simulation")
        self.cli(self.rollback)
        self.assertEqual(len(self.snapshot()[2]), 3)
        self.assertIn(other.business, [r[0] for r in self.snapshot()[2]])

    def test_recover_interruption_between_file_replace_and_commit(self):
        original = self.snapshot()
        real_write = cleanup.write

        def interrupted(path, data, **kwargs):
            real_write(path, data, **kwargs)
            if path == self.calls:
                raise OSError("interrupted")

        with patch.object(cleanup, "write", interrupted), self.assertRaises(OSError):
            self.cli(self.apply)
        self.assertEqual(self.snapshot()[1:], original[1:])
        self.assertNotEqual(self.snapshot()[0], original[0])
        self.cli(self.rollback)
        self.assertEqual(self.snapshot(), original)

    def test_run_model_reaches_transport_after_cleanup(self):
        self.cli(self.apply)
        request = dict(task=self.task.model_dump(), prompt=self.failed["prompt"])
        with patch("backend.harness.jobs.gateway.generate", side_effect=RuntimeError("transport reached")) as send:
            with self.assertRaisesRegex(RuntimeError, "transport reached"):
                run_model(self.root, request, mock=lambda _: None)
            send.assert_awaited_once()
        self.assertEqual(self.snapshot()[2][0][3], "simulation")
