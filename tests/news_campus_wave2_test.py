"""Exercise Wave 2 without production paths, systemd or network access."""
from contextlib import closing
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

pytest.importorskip("fcntl")
from infra.unirank_migration import news_campus_wave2 as wave
from infra.unirank_migration import status_bridge as bridge


def make_db(path, value):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE t(n)")
        db.execute("INSERT INTO t VALUES(?)", (value,))


def test_atomic_wal_roundtrip(tmp_path):
    old, source, tmp = (tmp_path / n for n in ("old", "source", "tmp"))
    make_db(old, 1)
    make_db(source, 2)
    with closing(sqlite3.connect(source)) as writer, wave.readonly(old) as reader:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("INSERT INTO t VALUES(3)")
        writer.commit()
        wave.backup(source, tmp)
        wave.install(tmp, old)
        assert reader.execute("SELECT n FROM t").fetchall() == [(1,)]
        with wave.readonly(old) as db:
            assert db.execute("SELECT n FROM t").fetchall() == [(2,), (3,)]
    assert not tmp.exists() and old.stat().st_mode & 0o777 == 0o600


def test_install_in_place_keeps_inode_and_wal(tmp_path):
    target, tmp = tmp_path / "target.sqlite", tmp_path / "tmp.sqlite"
    make_db(target, 1)
    with closing(sqlite3.connect(target)) as writer:
        assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    make_db(tmp, 2)
    ino = target.stat().st_ino
    wave.install_in_place(tmp, target)
    assert target.stat().st_ino == ino and not tmp.exists()
    assert target.stat().st_mode & 0o777 == 0o600
    with wave.readonly(target) as db:
        assert db.execute("SELECT n FROM t").fetchall() == [(2,)]
        assert db.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    tmp.write_bytes(b"broken")
    before = target.read_bytes()
    with pytest.raises((OSError, ValueError, sqlite3.DatabaseError)):
        wave.install_in_place(tmp, target)
    assert target.read_bytes() == before


@pytest.mark.parametrize("failure", ["empty", "corrupt", "journal", "replace"])
def test_rollback(tmp_path, monkeypatch, failure):
    target, tmp = tmp_path / "target", tmp_path / "tmp"
    make_db(target, 1)
    before = target.read_bytes()
    if failure in ("empty", "corrupt"):
        tmp.write_bytes(b"" if failure == "empty" else b"corrupt")
    else:
        make_db(tmp, 2)
        if failure == "journal":
            (tmp_path / "target-wal").write_bytes(b"live")
        else:
            monkeypatch.setattr(wave.os, "replace", Mock(side_effect=OSError("disk")))
    with pytest.raises((OSError, ValueError, sqlite3.DatabaseError)):
        wave.install(tmp, target)
    assert not tmp.exists() and target.read_bytes() == before


def test_stage_sync(tmp_path):
    src, dst = tmp_path / "src", tmp_path / "dst"
    src.mkdir()
    dst.mkdir()
    for name in ["cycle.lock", "other.lock", "latest.json"]:
        (src / name).write_text("new")
    (dst / "kept").touch()
    wave.stage_sync(src, dst)
    assert list(dst.iterdir()) == [dst / "kept"]
    wave.stage_sync(src, dst, True)
    assert sorted(p.name for p in dst.iterdir()) == ["kept", "latest.json"]


def test_apply_guard(tmp_path, monkeypatch):
    run = Mock()
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(wave, "STATE", tmp_path)
    for action in ("sync-back", "stage-back", "final-import"):
        wave.main([action])
        wave.main([action, "--dry-run"])
        with pytest.raises(SystemExit):
            wave.main([action, "--dry-run", "--apply"])
    assert not list(tmp_path.iterdir())
    assert run.call_count == 6
    for call in run.call_args_list:
        args = call.args[0]
        assert args[0] == "rsync" and "--dry-run" in args and "--delete" not in args
        assert "StrictHostKeyChecking=yes" in args[args.index("-e") + 1]
    with wave.locked(tmp_path / "news-sync-tmp"), pytest.raises(BlockingIOError):
        wave.main(["sync-back", "--apply"])
    assert run.call_count == 6


@pytest.mark.parametrize("state", ["ActiveState=active\nMainPID=0", "ActiveState=inactive\nMainPID=1",
                                   "ActiveState=inactive"])
def test_final_import_refuses_live(state, monkeypatch):
    monkeypatch.setattr(subprocess, "check_output", Mock(return_value="LoadState=loaded\n" + state))
    monkeypatch.setattr(subprocess, "run", Mock(side_effect=AssertionError))
    with pytest.raises(ValueError, match="not inactive"):
        wave.final_import(True)


@pytest.fixture
def news():
    return dict(at=200, news_discovery=dict(tasks=4, backlog=1, ok=2, anomalies=1, heartbeat=199, last=None),
                news_slots=dict(active=2), workers=dict(collector=1, translator=1),
                translation_slots=["title"], aggregate_active=1,
                workflow=dict(state="queued", total=5, completed=4, sources=2, failed=1, coverageAt=198,
                              backlog=1, retries=0, active=0, current=[], queued=[], recent=[], hours=[0]*24,
                              calls=0, meteredCalls=0, tokenHours=[None]*24, tokens=None))


@pytest.mark.parametrize("path,value", [
    ("at", True), ("at", -1), ("news_discovery.ok", 2**53), ("news_discovery.last", "secret"),
    ("news_discovery.tasks", None), ("news_slots.active", False), ("workers.collector", 2),
    ("translation_slots", ["text"]), ("workflow.hours", []), ("workflow.calls", 1.2),
    ("workflow.queued", [{"school": "secret", "at": None, "result": "queued"}]),
    ("unexpected", 1), ("news_slots", {}), ("workflow.state", "secret"),
])
def test_invalid_inbox(news, path, value, tmp_path, monkeypatch):
    monkeypatch.setattr(bridge.time, "time", lambda: 200)
    inbox = tmp_path / "news-229.json"
    bridge.receive(news, inbox, news=True)
    saved = inbox.read_bytes()
    *parts, key = path.split(".")
    parent = news
    for part in parts:
        parent = parent[part]
    parent[key] = value
    with pytest.raises(ValueError):
        bridge.receive(news, inbox, news=True)
    assert inbox.read_bytes() == saved


def test_inbox_order(news, tmp_path, monkeypatch):
    monkeypatch.setattr(bridge.time, "time", lambda: 200)
    inbox = tmp_path / "news-229.json"
    with pytest.raises(ValueError):
        bridge.validate_delta(news)
    bridge.receive(news, inbox, news=True)
    for at in [199, 206, 1]:
        with pytest.raises(ValueError):
            bridge.receive(dict(news, at=at), inbox, news=True)
    assert json.loads(inbox.read_bytes()) == news


def test_collect_optional_news(tmp_path, monkeypatch, news):
    public = tmp_path / "public"
    public.mkdir()
    wiki = tmp_path / "wiki-229.json"
    doc = {k: {} for k in bridge.REQUIRED}
    doc["workflows"] = {k: {} for k in
                        "ranking refresh research profile website translation discovery campus cohorts".split()}
    doc["workflows"]["translation"] = dict(enqueued=1, state="stopped")
    doc["news-aggregate"] = dict(heartbeat=195, active=0)
    collect = SimpleNamespace(snapshot=lambda *a: json.loads(json.dumps(doc)), NEWS=tmp_path,
                              readonly=wave.readonly,
                              save_snapshot=lambda path, obj, labels: path.write_text(json.dumps(obj)))
    monkeypatch.setitem(sys.modules, "collect", collect)
    make_db(tmp_path / "discovery.sqlite", 1)
    bridge.collect_227(wiki, public, 200)
    assert bridge.validate_public(public) == doc
    inbox = tmp_path / "news-229.json"
    inbox.write_text("{}")
    bridge.collect_227(wiki, public, 200)
    assert bridge.validate_public(public) == doc
    inbox.write_text(json.dumps(news))
    bridge.collect_227(wiki, public, 201)
    result = bridge.validate_public(public)
    assert result["discovery"] == dict(news["news_discovery"], at=200)
    assert result["slots"] == {"active": 2, "at": 200}
    assert result["workflows"]["discovery"] == dict(news["workflow"], at=200)
    assert result["translator"]["running"] == result["collector"]["running"] == 1
    assert result["workflows"]["translation"]["state"] == "running"
    assert result["news-aggregate"]["active"] == 1
    for key in ("news", "translation", "wiki", "collections"):
        assert result[key] == doc[key]


def test_receive_news_keeps_wiki(tmp_path, monkeypatch, news):
    wiki = tmp_path / "wiki-229.json"
    wiki.write_bytes(b"unchanged")
    monkeypatch.setattr(bridge, "INBOX", wiki)
    monkeypatch.setattr(bridge.time, "time", lambda: 200)
    inbox = tmp_path / "news-229.json"
    for args in ([], ["--apply"]):
        monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(json.dumps(news).encode())))
        bridge.main(["--receive-news", *args])
        assert inbox.exists() == bool(args)
    assert wiki.read_bytes() == b"unchanged"
    assert json.loads(inbox.read_bytes()) == news


def test_catalog_and_slots(tmp_path, monkeypatch, news):
    from backend.status import collect, workflows

    monkeypatch.setattr(collect, "NEWS", tmp_path)
    monkeypatch.setattr(wave, "NEWS", tmp_path)
    monkeypatch.setattr(wave, "AGG", tmp_path)
    monkeypatch.setenv("CATALOG", "current")
    monkeypatch.setattr(workflows, "active", lambda unit: "active")
    monkeypatch.setattr(workflows, "discovery", Mock(return_value=news["workflow"]))
    for name, ddl in [
        ("inference", "CREATE TABLE slots(kind,expires); INSERT INTO slots VALUES "
                      "('title',200001),('summary',200000),('other',200010);"),
        ("pilot", "CREATE TABLE dispatcher(id,busy); INSERT INTO dispatcher VALUES(1,1);"),
        ("discovery", """CREATE TABLE discovery(release,data);
          INSERT INTO discovery VALUES ('other','{}'), ('current','{}'),
          ('current','{"attemptedAt":199999,"status":"active","lastSuccess":187000}');"""),
    ]:
        with closing(sqlite3.connect(tmp_path / (name + ".sqlite"))) as db:
            db.executescript(ddl)
    data = wave.sample_news(200)
    assert data["news_discovery"] == dict(tasks=1, backlog=1, ok=1, anomalies=0, heartbeat=199, last=187)
    assert data["news_slots"] == collect.slots(200) == {"active": 2}
    assert data["translation_slots"] == ["title"]
    assert data["aggregate_active"] == 1


def test_egress_generation(tmp_path, monkeypatch):
    host = tmp_path / "news-host"
    network = host / "runtime/scripts/news/network.mjs"
    pilot = tmp_path / "news-aggregate/scripts/news-aggregate/pilot.mjs"
    for path in (network, pilot):
        path.parent.mkdir(parents=True)
    network.write_text("async function request(url) {\n  const body = Buffer.concat(chunks).toString();\n"
                       "  return body;\n}")
    pilot.write_text("if (proxy.hostname!=='192.168.1.220' || proxy.port!=='7890') throw Error();\n"
                     "const env = {https_proxy:proxy.href};")
    monkeypatch.setattr(wave, "STATE", tmp_path)
    monkeypatch.setattr(wave, "NETWORK_SHA", hashlib.sha256(network.read_bytes()).hexdigest())
    monkeypatch.setattr(wave, "PILOT_SHA", hashlib.sha256(pilot.read_bytes()).hexdigest())
    monkeypatch.setattr(subprocess, "run", Mock())
    dest = host / "runtime-229/scripts/news/network.mjs"
    entry = pilot.with_name("pilot-229.mjs")
    wave.main(["prepare-egress"])
    assert not dest.exists() and not entry.exists()
    wave.main(["prepare-egress", "--apply"])
    wave.main(["prepare-egress", "--apply"])
    assert "directBody(url)" in dest.read_text() and "tunnelFeeds.has(url.href)" in dest.read_text()
    assert "--location" not in dest.read_text() and "127.0.0.1:17890" in dest.read_text()
    assert "127.0.0.1" in entry.read_text() and "NO_PROXY" in entry.read_text()
    assert "192.168.1.220" in pilot.read_text() and "directBody" not in network.read_text()
    entry.write_text("operator edit")
    with pytest.raises(ValueError, match="existing file differs"):
        wave.main(["prepare-egress", "--apply"])
    assert entry.read_text() == "operator edit"
    network.write_text("different release")
    with pytest.raises(ValueError, match="unexpected source"):
        wave.main(["prepare-egress", "--apply"])


def test_tunnel_units():
    units = Path(wave.__file__).parent / "units"
    for role, marker in (("news-collector", "runtime-229"), ("news-aggregate", "pilot-229.mjs"),
                         ("campus-discovery", "CAMPUS_PROXY_HOST=127.0.0.1")):
        unit = (units / f"unirank-{role}.service").read_text()
        assert "unirank-wiki-proxy-tunnel.service" in unit and marker in unit
        if role.startswith("news-"):
            assert "EnvironmentFile=%h/.config/unirank/wiki-proxy.env" in unit
        else:
            assert "192.168.0.0/16" in unit
