from contextlib import closing
from functools import partial
import json
import os
from pathlib import Path
import socket
import sqlite3
from unittest.mock import Mock

import pytest

pytest.importorskip("fcntl")

from backend.harness import accounting
from infra.unirank_migration import research_live_runner as runner
from seed_pool_test import release


@pytest.fixture
def cli(tmp_path, monkeypatch):
    monkeypatch.setenv("STATUS_ENABLED", "0")
    monkeypatch.setattr(socket.socket, "connect", Mock(side_effect=AssertionError("external connection")))
    ids = ["Q5", "Q2", "Q3", "Q4", "Q1"]
    release(tmp_path, ids, {"2000-01-01": ids})
    queue = tmp_path / "queue.db"
    with closing(sqlite3.connect(queue)) as db, db:
        db.executescript("CREATE TABLE inputs(qid PRIMARY KEY,body);"
                         "CREATE VIEW university_seeds AS SELECT qid FROM inputs;")
        db.executemany("INSERT INTO inputs VALUES(?,?)",
                       [(q, json.dumps(dict(qid=q, claims=[]))) for q in ids])
    runtime = tmp_path / "runtime"
    with runner.environment(UNIRANK_MODEL_INDEX=runtime / "index/model-index.sqlite", UNIRANK_MODEL_INDEX_ID=""):
        identity = accounting.initialize(runtime)
    (runtime / "identity").write_text(identity["indexId"])
    config = tmp_path / "gateway.json"
    provider = dict(npm="@ai-sdk/openai-compatible", options=dict(baseURL=runner.NEW_API, apiKey="test-only"))
    model = "newapi/" + runner.gateway.MODEL
    config.write_text(json.dumps(dict(provider=dict(newapi=provider), enabled_providers=["newapi"],
                                      model=model, small_model=model)))
    config.chmod(0o600)
    return ["--bundle", str(tmp_path), "--queue-db", str(queue), "--state-root", str(tmp_path / "state"),
            "--gateway-config", str(config), "--model-runtime", str(runtime)]


def history(tmp_path, records):
    root = tmp_path / "history"
    (root / "runs").mkdir(parents=True)
    (root / "selection.json").write_text('{"release":"old"}')
    for qid, state, simulated in records:
        spec = dict(qid=qid)
        rec = dict(spec=spec, key=runner.digest(spec), execution=dict(state=state, simulated=simulated))
        (root / "runs" / (qid + ".json")).write_text(json.dumps(rec))
    return root


def test_dry_history_and_holes(tmp_path, cli, monkeypatch):
    old = history(tmp_path, [("Q2", "error", False), ("Q4", "skipped", False), ("Q9", "completed", False),
                             ("Q1", "completed", True)])
    never = Mock(side_effect=AssertionError)
    for fn in ("live_environment", "execute_batch"):
        monkeypatch.setattr(runner, fn, never)
    args = runner.parse(cli + ["--dry-run", "--max-chunks", "5", "--completed-history", str(old)])
    result = runner.schedule(args)
    assert args.concurrency == 1 and args.chunk_size == 20
    assert result["history"]["union"] == 3 and result["history"]["intersection"] == 2
    assert [(b["offset"], b["qids"]) for b in result["batches"]] == [(0, ["Q5"]), (2, ["Q3"]), (4, ["Q1"])]
    assert not args.state_root.exists() and not (old / "stage.lock").exists()
    assert not socket.socket.connect.called and not never.called


def test_unresolved_history_fences_dispatch(tmp_path, cli):
    old = history(tmp_path, [("Q3", "execution_unknown", False)])
    with pytest.raises(ValueError, match="reconciliation"):
        runner.schedule(runner.parse(cli + ["--apply", "--completed-history", str(old)]))


def test_reentry(cli, capsys):
    args = runner.parse(cli)
    with runner.locked(args.state_root, True):
        assert runner.main(cli + ["--apply"]) == 0
        assert json.loads(capsys.readouterr().out) == dict(state="skipped", reason="locked")
    assert not (args.state_root / "chunks").exists()


def test_gateway_and_runtime_preflight(cli, tmp_path, capsys):
    args = runner.parse(cli)
    args.gateway_config.chmod(0o644)
    assert runner.main(cli + ["--apply"]) == 1
    assert "test-only" not in capsys.readouterr().out
    args.gateway_config.chmod(0o600)
    (args.model_runtime / "identity").write_text("a" * 32)
    with pytest.raises(ValueError, match="index identity"):
        runner.schedule(runner.parse(cli + ["--apply"]))
    assert not (tmp_path / "state/chunks").exists()


@pytest.mark.parametrize("name", ["chunks", ".runner.lock", "chunks/chunk-000000-000005"])
def test_indirect_paths(cli, tmp_path, name):
    path = tmp_path / "state" / name
    path.parent.mkdir(parents=True)
    path.symlink_to(tmp_path)
    with pytest.raises(ValueError, match="indirect"):
        runner.schedule(runner.parse(cli + ["--apply"]))


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(runner.agent, "environment", lambda: dict(runtime="test"))
    monkeypatch.setattr(runner.acquire, "acquire", partial(
        runner.acquire.acquire, transport=lambda spec: dict(state="dns-error", attempts=[])))


def test_live_failure_isolation_and_resume(cli, offline, monkeypatch):
    calls = []
    receipts = {}

    def execute(root, plan, doc, text, spec, *, live):
        q = spec["qid"]
        calls.append(q)
        assert live and os.environ["UNIRANK_HARNESS_LIVE"] == "1"
        if q == "Q5":
            raise RuntimeError("Authorization: Bearer test-only")
        execution = dict(state="error" if q == "Q2" else "skipped", simulated=False, requests=[])
        receipts[q] = dict(spec=spec, key=runner.digest(spec), execution=execution)

    monkeypatch.setattr(runner.inference, "execute", execute)
    monkeypatch.setattr(runner.inference, "stored", lambda root, q: receipts.get(q))
    args = runner.parse(cli + ["--apply", "--chunk-size", "3"])
    first, = runner.schedule(args)["batches"]
    assert calls == ["Q5", "Q2", "Q3"]
    assert first["counts"] == dict(completed=0, error=2, skipped=1)
    assert first["schools"][0]["reason"] == "RuntimeError" and "test-only" not in json.dumps(first)
    incident, = (Path(first["path"]) / "incident-log").glob("*.json")
    assert "test-only" not in incident.read_text()
    assert first["settled_prefix"] == 0
    (Path(first["path"]) / "runner.json").unlink()
    runner.schedule(args)
    assert calls == ["Q5", "Q2", "Q3", "Q5"]
    assert runner.schedule(args)["batches"][0]["offset"] == 3
    assert not runner.schedule(args)["batches"]


def test_no_passage_uses_real_skipped_receipt(cli, offline, monkeypatch):
    fail = Mock(side_effect=AssertionError)
    monkeypatch.setattr(runner.agent, "run", fail)
    args = runner.parse(cli + ["--apply", "--chunk-size", "1", "--offset", "2"])
    batch, = runner.schedule(args)["batches"]
    assert batch["settled_prefix"] == 1 and batch["schools"][0]["calls"] == 0
    ex = runner.inference.stored(Path(batch["path"]), "Q3")["execution"]
    assert ex == dict(state="skipped", simulated=False, requests=[], reason="no-eligible-passage")
    with closing(sqlite3.connect(Path(batch["path"]) / "model-ledger/research.db")) as db:
        assert db.execute("SELECT count(*) FROM outbox WHERE kind='heartbeat'").fetchone()[0] >= 1
    assert not fail.called and not socket.socket.connect.called


def test_pending_invoice_resumes_without_model_retry(cli, offline, monkeypatch):
    calls, receipts, proofs = [], {}, {}

    def execute(root, plan, doc, text, spec, *, live):
        qid = spec["qid"]
        calls.append(qid)
        requests = [dict(tokens=dict(total=12))]
        ex = dict(state="completed", simulated=False, requests=requests)
        receipts[qid] = dict(spec=spec, key=runner.digest(spec), execution=ex)

    def commit(root, rec, records, *, packet):
        proofs[packet["qid"]] = {packet["qid"]: records}

    monkeypatch.setattr(runner.inference, "execute", execute)
    monkeypatch.setattr(runner.inference, "stored", lambda root, q: receipts.get(q))
    monkeypatch.setattr(runner.inference, "settlement", lambda root, q, rec: proofs.get(q))
    monkeypatch.setattr(runner.inference, "commit_meter", commit)
    monkeypatch.setattr(runner, "invoices", Mock(side_effect=[TimeoutError, ["first"], ["second"]]))
    args = runner.parse(cli + ["--apply", "--chunk-size", "2"])
    pending, = runner.schedule(args)["batches"]
    assert pending["pending"] and pending["settled_prefix"] == 0 and calls == ["Q5"]
    settled, = runner.schedule(args)["batches"]
    assert settled["settled_prefix"] == 2 and settled["schools"][0]["reused"]
    assert not settled["pending"] and calls == ["Q5", "Q2"]


def test_exact_gateway_billing(monkeypatch):
    monkeypatch.setattr(runner.gateway, "endpoint", lambda domain: (runner.NEW_API, "test-only"))
    row = dict(request_id="abc", model_name=runner.gateway.MODEL, type=2, is_stream=False,
               prompt_tokens=3, completion_tokens=5, quota=7, use_time=9)
    logs = [dict(row, request_id="irrelevant"), row]
    response = Mock()
    response.json.return_value = dict(success=True, data=logs)
    monkeypatch.setattr(runner.httpx, "get", Mock(return_value=response))
    identifier = runner.digest(b"abc")
    tokens = dict(input=3, output=5, cache=dict(read=0, write=0), reasoning=0, total=8)
    ex = dict(state="completed", requests=[dict(id_sha256=identifier, nonstream=True, tokens=tokens)])
    assert runner.invoices(ex) == [identifier + "|2|3|5|7|9|"]
    row["quota"] = -1
    with pytest.raises(ValueError):
        runner.invoices(ex)
    row["quota"] = 7
    logs.append(row)
    with pytest.raises(ValueError):
        runner.invoices(ex)
