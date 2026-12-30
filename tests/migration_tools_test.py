"""Isolated Linux-only tests. All commands touching systemd or another host are mocked."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("fcntl")

from infra.unirank_migration import build_releases as build
from infra.unirank_migration import research_pool_runner as runner
from infra.unirank_migration import runbook as rb
from infra.unirank_migration import snapshots as snap
from infra.unirank_migration import status_bridge as bridge

SERVICE = b'''def configure(domain, live):
    require(Path(sys.executable) == PYTHON, "runtime mismatch")
    if live:
        require(config.resolve() == config, "config")
    for key in list(os.environ):
        if key.startswith("UNIRANK_"):
            if key not in ("UNIRANK_MODEL_INDEX", "UNIRANK_MODEL_INDEX_ID"):
                del os.environ[key]
    os.environ.update(UNIRANK_ROSTER_ROOT=str(ROSTER))
'''


@pytest.mark.parametrize("seed", [None, "/seed"])
def test_patch(seed):
    env = {"UNIRANK_OTHER": "1", "UNIRANK_MODEL_INDEX": "shared"}
    if seed:
        env["UNIRANK_SEED_BUNDLE"] = seed
    scope = dict(os=SimpleNamespace(environ=env), Path=Path, PYTHON=Path(sys.executable), sys=sys,
                 ROSTER="/shared", require=rb.require)
    raw = SERVICE.replace(b"\n", b"\r\n")
    patched = build.patch(raw)
    exec(patched, scope)
    scope["configure"]("wiki-global", False)
    assert env == {"UNIRANK_SEED_BUNDLE": seed or str(rb.SEEDS), "UNIRANK_ROSTER_ROOT": "/shared",
                   "UNIRANK_MODEL_INDEX": "shared"}
    for broken in (patched, raw + raw, raw.replace(b"list(os.environ)", b"[]")):
        with pytest.raises(ValueError):
            build.patch(broken)


def test_build(tmp_path):
    src, dst, pool = (tmp_path / x for x in ["source", "dest", "pool"])
    service = src / build.SERVICE
    service.parent.mkdir(parents=True)
    service.write_bytes(SERVICE)
    for root in (src, pool):
        for scope in build.SCOPES:
            (root / scope).mkdir(parents=True)
            (root / scope / "special.py").write_text(root.name)
    overlay = build.SCOPES[0] + "/new.py"
    (pool / overlay).write_text("a = 2")
    (src / "link").symlink_to("backend")
    args = ["--source", str(src), "--output", str(dst), "--release-id", "copy", "--pool-src",
            str(pool), "--pool-commit", "a"*40, "--overlay", overlay]
    build.main(args)
    assert not dst.exists()
    build.main([*args, "--apply"])
    copy = dst / "copy"
    assert service.read_bytes() == SERVICE and (copy / build.SERVICE).read_bytes() == build.patch(SERVICE)
    assert (copy / "link").readlink() == Path("backend")
    assert list(build.differences(src, copy)) == [overlay]
    assert (copy / overlay).read_text() == "a = 2"
    assert json.loads((copy / "migration-release.json").read_bytes())["overlay"] == [overlay]
    for extra in ([], ["--release-id", "../outside"], ["--overlay", "backend/../outside"]):
        with pytest.raises(ValueError):
            build.main([*args, *extra, "--apply"])


@pytest.fixture
def research(tmp_path, monkeypatch):
    from backend.agents.research.ranking import selection

    ids = ["Q1", "Q2", "Q3", "Q4", "Q5"]
    queue = tmp_path / "test.db"
    with closing(sqlite3.connect(queue)) as db, db:
        db.executescript("CREATE TABLE inputs(qid, body); CREATE VIEW university_seeds AS SELECT qid FROM inputs;")
        db.executemany("INSERT INTO inputs VALUES(?,1)", [(q,) for q in ids])
    bundle = (tmp_path, {}, {"file": "seeds"})
    monkeypatch.setattr(selection, "read_seed_bundle", lambda: bundle, raising=False)
    monkeypatch.setattr(selection, "seed_records", lambda b: dict.fromkeys(ids), raising=False)
    monkeypatch.setattr(selection, "remaining_pool_chunks",
                        lambda b, skip, n: [(i, 1) for i, q in enumerate(ids) if q not in skip], raising=False)

    def make(offset, size):
        assert os.environ["RESEARCH_QUEUE"] == str(queue)
        return dict(release=tmp_path.name, file="seeds", schools=[dict(qid=ids[offset])], offset=offset, size=size)

    def pin(root, verify=False, **kw):
        path = root / "selection.json"
        if verify:
            with path.open("x") as f:
                json.dump(make(**kw), f)
        return json.loads(path.read_bytes())

    monkeypatch.setattr(selection, "make_plan", make)
    monkeypatch.setattr(selection, "validate", lambda plan: plan)
    monkeypatch.setattr(selection, "pin", pin)
    return runner.parse(["--bundle", str(tmp_path), "--queue-db", str(queue),
                         "--state-root", str(tmp_path / "state")])


def test_research_dry_lock_and_reentry(research):
    execute = Mock()
    assert runner.schedule(research, execute) == [dict(offset=0, size=1, qids=["Q1"])]
    assert not research.state_root.exists()
    execute.assert_not_called()
    research.apply = True
    with runner.locked(research.state_root, True), pytest.raises(BlockingIOError):
        runner.schedule(research, execute)
    research.max_chunks = 2
    assert [i["offset"] for i in runner.schedule(research, execute)] == [0, 1]
    pin = execute.call_args_list[0].args[0] / "selection.json"
    stat = pin.stat()
    assert [i["offset"] for i in runner.schedule(research, execute)] == [2, 3]
    assert pin.stat().st_mtime_ns == stat.st_mtime_ns and execute.call_count == 4
    pin.write_text(pin.read_text().replace("Q1", "Q5"))
    with pytest.raises(ValueError, match="pin drift"):
        runner.schedule(research)


def test_research_completed_receipt(research, tmp_path, monkeypatch):
    old = tmp_path / "old"
    old.mkdir()
    (old / "selection.json").write_text(json.dumps(dict(schools=[{"qid": "Q1"}])))
    research.completed_from = [old]
    spec = dict(qid="Q1")
    receipt = dict(spec=spec, key="ok", execution=dict(state="completed", requests=[1]))
    fake = SimpleNamespace(stored=lambda *a: receipt, selected=lambda *a: (None, None, spec),
                           digest=lambda s: "ok", settlement=lambda *a: {"verified": 1})
    import backend.agents.research.ranking as ranking

    monkeypatch.setattr(ranking, "inference", fake, raising=False)
    assert runner.schedule(research)[0]["offset"] == 1
    fake.settlement = lambda *a: None
    with pytest.raises(ValueError, match="settlement"):
        runner.schedule(research)


@pytest.mark.parametrize("link", [".", "chunks", "chunks/chunk-000000-000001", ".runner.lock"])
def test_research_symlink(research, link, tmp_path):
    path = research.state_root / link
    path.parent.mkdir(parents=True, exist_ok=True)
    path.symlink_to(tmp_path)
    research.apply = True
    with pytest.raises(ValueError, match="indirect"):
        runner.schedule(research)


def test_queue_gap(research):
    with closing(sqlite3.connect(research.queue_db)) as db, db:
        db.execute("DELETE FROM inputs WHERE qid IN ('Q4','Q5')")
    with pytest.raises(ValueError, match="missing 2.*Q4.*Q5"):
        runner.schedule(research)


def public(folder):
    folder.mkdir()
    doc = {k: {} for k in bridge.REQUIRED}
    doc["workflows"] = {k: {} for k in "ranking refresh research profile website translation discovery campus cohorts".split()}
    (folder / "snapshot.json").write_text(json.dumps(doc))
    return doc


def test_publish(tmp_path, monkeypatch):
    src, dst = tmp_path / "src", tmp_path / "public"
    doc = public(src)
    dst.mkdir()
    old = dst / "snapshot.json"
    old.write_text("previous")
    args = ["--source-public", str(src), "--target-public", str(dst)]
    bridge.main(args)
    assert old.read_text() == "previous"
    (src / "snapshot.json").write_text("{}")
    with pytest.raises(ValueError):
        bridge.main([*args, "--apply"])
    assert old.read_text() == "previous"
    (src / "snapshot.json").write_text(json.dumps(doc))
    with monkeypatch.context() as m:
        m.setattr(Path, "replace", Mock(side_effect=OSError("disk")))
        with pytest.raises(OSError):
            bridge.main([*args, "--apply"])
        assert old.read_text() == "previous"
    with old.open() as previous:
        bridge.main([*args, "--apply"])
        assert previous.read() == "previous"
    assert bridge.validate_public(dst) == doc


def test_global_scope_and_projection(tmp_path):
    from backend.status import serve

    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""CREATE TABLE jobs(state, pool, site, origin, at);
            CREATE TABLE calls(input, output, started, ended);""")
        db.executemany("INSERT INTO jobs VALUES('empty','main',1,'full',99)", [()] * 41486)
        rank = bridge.full_queue(db, 100, True)
        assert serve.ranked(rank, 100, {})["completed"] == 41486


def test_fingerprints_ignore_wal_checkpoint_layout(tmp_path):
    roots = {k: tmp_path / k for k in snap.ROOTS}
    for key in snap.FILES:
        p = snap.resolve_file(roots, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(p)) as db, db:
            db.executescript("PRAGMA journal_mode=WAL; CREATE TABLE jobs(state); CREATE TABLE inputs(qid); "
                             "INSERT INTO jobs VALUES('value');")
    snap.resolve_file(roots, snap.IDENTITY).write_text("a" * 32)
    keep = sqlite3.connect(str(snap.resolve_file(roots, "wiki-global/queue.db")), isolation_level=None)
    keep.execute("BEGIN IMMEDIATE")
    keep.execute("INSERT INTO jobs VALUES('queued')")
    keep.execute("COMMIT")
    keep.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    fp1 = snap.fingerprints(roots)
    keep.close()
    with closing(sqlite3.connect(snap.resolve_file(roots, "wiki-global/queue.db"), isolation_level=None)) as c2:
        c2.execute("PRAGMA journal_mode=WAL")
        c2.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    fp2 = snap.fingerprints(roots)
    assert fp1 == fp2


def test_backfill_merge_preserves_remote_news(tmp_path):
    roots = {k: tmp_path / k for k in snap.ROOTS}
    for key in snap.FILES:
        p = snap.resolve_file(roots, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(p)) as db, db:
            if key == "wiki-global/queue.db":
                db.executescript("CREATE TABLE jobs(state); CREATE TABLE inputs(qid); INSERT INTO jobs VALUES('value');")
            else:
                db.execute("CREATE TABLE t(x INTEGER)")
    mi = snap.resolve_file(roots, snap.MODEL_INDEX)
    with closing(sqlite3.connect(mi)) as db, db:
        db.executescript("""CREATE TABLE executions(business TEXT PRIMARY KEY, owner TEXT, domain TEXT,
            origin TEXT, started TEXT, outcome TEXT, proof TEXT);
            CREATE TABLE requests(id TEXT PRIMARY KEY, business TEXT, seq INTEGER, details TEXT);
            CREATE TABLE conflicts(business TEXT, evidence TEXT, seen TEXT);
            CREATE TABLE outbox(id TEXT PRIMARY KEY, payload TEXT, delivered INTEGER DEFAULT 0);
            CREATE TABLE index_identity(id TEXT PRIMARY KEY);
            CREATE TABLE outbox_retry(id TEXT PRIMARY KEY, turn INTEGER);""")
        db.executemany("INSERT INTO index_identity VALUES(?)", [("idx1",)])
        db.executemany("INSERT INTO executions VALUES(?,?,?,?,?,?,?)", [
            ("w1", "o", "wiki-global", "x", "t1", None, None),
            ("n1", "o", "news", "x", "t1", "ok", "p1")])
        db.execute("INSERT INTO outbox VALUES('o1','{}',0)")
    snap.resolve_file(roots, snap.IDENTITY).write_text("a" * 32)
    before = snap.fingerprints(roots)
    # 227 news writes during 229 run: index and news turns change, wiki fingerprints stay stable
    with closing(sqlite3.connect(mi)) as db, db:
        db.execute("INSERT INTO executions VALUES('n2','o','news','x','t2','ok','p2')")
        db.execute("UPDATE executions SET outcome='late-ok' WHERE business='w1'")
        db.execute("UPDATE outbox SET delivered=1 WHERE id='o1'")
    with closing(sqlite3.connect(snap.resolve_file(roots, "runtime/harness/news/turns.sqlite"))) as db, db:
        db.execute("INSERT INTO t VALUES(99)")
    assert snap.fingerprints(roots) == before
    # 229 snapshot has wiki progress (w1 outcome, w2 new row) and news2 stale copy
    with closing(sqlite3.connect(mi)) as db, db:
        db.execute("UPDATE executions SET outcome='wiki-done' WHERE business='w1'")
        db.execute("INSERT INTO executions VALUES('w2','o','wiki-global','x','t3','ok','pw')")
        db.execute("INSERT INTO outbox VALUES('o2','{}',1)")
    with closing(sqlite3.connect(snap.resolve_file(roots, "wiki-global/queue.db"))) as db, db:
        db.execute("INSERT INTO jobs VALUES('value')")
    assert snap.fingerprints(roots) != before
    stage = tmp_path / "stage"
    info = snap.backup(roots, stage)  # 229 snapshot has w2/o2 but lacks n3/o3 and has old o1
    dest = {k: tmp_path / "restored" / k for k in roots}
    # Live 227 at rollback time: keep current index/news turns untouched by 229 stage copy
    for key in snap.FILES:
        snap.copy_db(snap.resolve_file(roots, key), snap.resolve_file(dest, key))
    snap.resolve_file(dest, snap.IDENTITY).write_text("a" * 32)
    # Remove 229-only wiki rows from 227 live copy and add 227-only n3/o3 rows
    with closing(sqlite3.connect(snap.resolve_file(dest, snap.MODEL_INDEX))) as db, db:
        db.execute("DELETE FROM executions WHERE business IN ('w1','w2')")
        db.execute("INSERT INTO executions VALUES('w1','o','wiki-global','x','t1','ok','old')")
        db.execute("INSERT INTO executions VALUES('n3','o','news','x','t4','ok','pn3')")
        db.execute("INSERT INTO outbox VALUES('o3','{}',0)")
    with closing(sqlite3.connect(snap.resolve_file(dest, "runtime/harness/news/turns.sqlite"))) as db, db:
        db.execute("INSERT INTO t VALUES(99)")
    snap.restore(stage, dest, info["hashes"], True)
    with snap.readonly(snap.resolve_file(dest, snap.MODEL_INDEX)) as db:
        rows = {r[0]: r for r in db.execute("SELECT business, outcome FROM executions")}
        assert rows["w1"] == ("w1", "wiki-done")
        assert rows["w2"] == ("w2", "ok")
        assert "n1" in rows and "n2" in rows and "n3" in rows
        ob = dict(db.execute("SELECT id, delivered FROM outbox"))
        assert ob == {"o1": 1, "o2": 1, "o3": 0}
    with snap.readonly(snap.resolve_file(dest, "runtime/harness/news/turns.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM t WHERE x=99").fetchone()[0] == 2


def test_backup_roundtrip_and_corruption(tmp_path):
    roots = {k: tmp_path / k for k in snap.ROOTS}
    for key in snap.FILES:
        p = snap.resolve_file(roots, key)
        p.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(p)) as db:
            db.executescript("CREATE TABLE jobs(state); CREATE TABLE inputs(qid); INSERT INTO jobs VALUES('value');")
    snap.resolve_file(roots, snap.IDENTITY).write_text("a"*32)
    stage = tmp_path / "stage"
    info = snap.backup(roots, stage)
    dest = {k: tmp_path / "restored" / k for k in roots}
    snap.restore(stage, dest, info["hashes"])
    assert snap.counts(dest["wiki-global"] / "queue.db") == info["counts"]
    (stage / snap.IDENTITY).write_text("x")
    with pytest.raises(ValueError, match="sha256"):
        snap.restore(stage, dest, info["hashes"])


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr(rb, "DATA", tmp_path)
    args = argparse.Namespace(campus=False, social_action="keep227", run_model_canary=False)
    w = rb.Window(args, {"id": "test"})
    monkeypatch.setattr(rb.snap, "unlocked", lambda *args: True)
    monkeypatch.setattr(rb, "remote_snapshot", lambda *args: True)
    return w


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("failure", ["ActiveState=active\nMainPID=0", "ActiveState=inactive\nMainPID=1"])
def test_no_double_start(window, reverse, failure, monkeypatch):
    commands = []

    def fake(cmd, **kwargs):
        remote = cmd[0] == "ssh"
        commands.append(" ".join(cmd))
        fields = failure if remote != reverse else "ActiveState=inactive\nMainPID=0"
        return subprocess.CompletedProcess(cmd, 0, "LoadState=loaded\n" + fields)

    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(ValueError, match="inactive"):
        (window.rollback if reverse else window.cutover)()
    assert any(" stop " in cmd for cmd in commands)
    assert not any(" start " in cmd or " enable " in cmd for cmd in commands)


@pytest.mark.parametrize("changed", [True, False])
def test_rollback_order(window, monkeypatch, changed):
    events = []
    window.local.mkdir(parents=True)
    rb.write_once(window.active, dict(id=window.local.name, campus=False))
    rb.write_once(window.baseline, {"hash": 1})
    rb.write_once(window.source, {"original": True})
    monkeypatch.setattr(rb, "inactive", lambda remote, *a: events.append(("inactive", remote)))
    monkeypatch.setattr(rb, "system", lambda remote, *a: events.append((a[0], remote)))
    monkeypatch.setattr(snap, "fingerprints", lambda r: {"hash": 2 if changed else 1})
    monkeypatch.setattr(snap, "backup", lambda *a: {"hashes": {}, "counts": {}})
    def remote(cmd, *args):
        events.append((cmd.split("(")[0], True))
        return {"original": True} if cmd.startswith("backup(") else True

    monkeypatch.setattr(rb, "remote_snapshot", remote)
    for fn in ("legacy_copy", "sync", "assets"):
        monkeypatch.setattr(rb, fn, Mock())
    monkeypatch.setattr(rb, "live_counts", lambda: {})
    assert window.rollback() == ("restored" if changed else "unchanged")
    assert events[0] == ("stop", False) and events[-1] == ("enable", True)
    assert (("restore", True) in events) == changed
    if changed:
        assert events.index(("inactive", False)) < events.index(("restore", True)) < events.index(("enable", True))


def test_dry_plan_and_dual_confirmation(tmp_path, monkeypatch):
    path = tmp_path / "report.json"
    path.write_text('{"id":"test"}')
    args = ["cutover-plan", "--presync", str(path)]
    monkeypatch.setattr(rb, "precheck", lambda *a, **kw: {})
    monkeypatch.setattr(rb, "live_counts", lambda: {})
    calls = Mock()
    monkeypatch.setattr(rb, "system", calls)
    rb.main(args)
    calls.assert_not_called()
    for flag in ["--apply", "--yes-i-am-ava"]:
        with pytest.raises(SystemExit):
            rb.main([*args, flag])


@pytest.mark.parametrize("fail", [None, "check", "bridge"])
def test_cutover_order(window, monkeypatch, fail):
    events = []

    def system(remote, action, *args):
        events.append((remote, action, *args))
        if fail == "bridge" and action == "start" and args[0] == rb.BRIDGE:
            raise OSError("bridge")
        return "active"

    def check(live):
        assert not live
        events.append("check")
        if fail == "check":
            raise ValueError("check")

    def snapshot():
        events.append("copy")
        rb.write_once(window.source, {"counts": {}, "original": True})

    monkeypatch.setattr(rb, "system", system)
    monkeypatch.setattr(rb, "inactive", lambda remote, *a: events.append(("inactive", remote)))
    monkeypatch.setattr(window, "import_snapshot", snapshot)
    monkeypatch.setattr(rb, "mount_and_link", lambda: events.append("mount"))
    monkeypatch.setattr(rb, "verify", Mock())
    monkeypatch.setattr(rb, "precheck", lambda *a: {"ok": {"ok": True}})
    monkeypatch.setattr(snap, "fingerprints", lambda roots: {})
    monkeypatch.setattr(rb, "canary", check)
    start = (False, "start", *rb.WORKERS)
    if fail:
        with pytest.raises((ValueError, OSError), match=fail):
            window.cutover()
        if fail == "bridge":
            assert events[-1][:2] == (False, "stop")
        else:
            assert start not in events
    else:
        window.cutover()
        assert events.index((True, "stop", *rb.WORKERS)) < events.index(("inactive", True)) < events.index("copy")
        assert events.index("copy") < events.index("mount") < events.index("check") < events.index(start)
        assert events.index(start) < events.index((False, "start", rb.BRIDGE))


def test_worker_lock_busy(tmp_path):
    import fcntl

    with (tmp_path / "worker.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            snap.unlocked({"wiki-global": tmp_path, "wiki-refresh": tmp_path}, False)


def test_bridge_inbox(tmp_path, monkeypatch):
    monkeypatch.setattr(bridge.time, "time", lambda: 200)
    inbox = tmp_path / "inbox.json"
    row = dict(at=200, state="complete", total=41486, completed=41486, failed=0, active=0, backlog=0)
    data = dict(wiki=dict(at=200, tasks=2), ranking=row,
                refresh=dict(row, approved=41486, succeeded=41486, dead=0, reused=0, lastScanAt=180))
    bridge.receive(data, inbox)
    saved = inbox.read_bytes()
    data["wiki"]["text"] = "private"
    with pytest.raises(ValueError):
        bridge.receive(data, inbox)
    assert inbox.read_bytes() == saved
