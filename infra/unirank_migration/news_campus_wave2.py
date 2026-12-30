"""Run on 229. No action starts or stops workers."""
import argparse
from contextlib import closing, contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import tempfile
import time
import uuid

from .common import direct, mode, require
from .status_bridge import validate_news

STATE = Path("/data/unirank/state")
NEWS = STATE / "news-data"
AGG = STATE / "news-aggregate/state"
STAGE = Path("discovery-20261221-blind/stage")
LOCAL_STAGE = STATE / "unirank-campus" / STAGE
SHARE = Path("/home/ider/.local/share")
REMOTE_STAGE = SHARE / "unirank-campus" / STAGE
REMOTE_NEWS = Path("/home/ider/project/unirank-news/backend/news/data")
REMOTE_AGG = SHARE / "unirank-news-aggregate/state"
DATABASES = ("news.sqlite", "discovery.sqlite", "inference.sqlite", "pilot.sqlite")
HOST = "ider@192.168.1.227"
SSH = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=8"]
REMOTE = "cd ~/project/unirank-migration && export XDG_RUNTIME_DIR=/run/user/1000 && "
NEWS_UNITS = ("news-collector.service", "news-translator.service", "news-aggregate.timer", "news-aggregate.service")
CAMPUS_UNITS = ("campus-discovery.timer", "campus-discovery.service")
SYNC_UNITS = ("news-sync-back.timer", "news-sync-back.service")
NETWORK_SHA = "ca064bd62c7c5b1838ec5227713ca0072ada7221db11a8c3106800cac622c631"
PILOT_SHA = "aa740efc3a88b6a1e47a2fc683c7bbba0bfd2da13fbdbb62fd222c87e94b5ba9"

# Only these fixed profile URLs use the tunnel. Discovered URLs retain the
# original DNS pinning, robots policy and redirect checks.
TUNNEL_FETCH = """
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

const tunnelFeeds = new Set(['https://news.berkeley.edu/feed/', 'https://www.utoronto.ca/news']);
async function tunnelBody(url) {
  const value = process.env.HTTPS_PROXY;
  if (!URL.canParse(value) || new URL(value).origin !== 'http://127.0.0.1:17890') throw Error('Invalid proxy');
  const max = 3 * 1024 ** 2;
  const env = {HTTPS_PROXY:value, NO_PROXY:process.env.NO_PROXY};
  let output;
  try {
    const result = await promisify(execFile)('/usr/bin/curl', [
      '--disable', '--silent', '--proto', '=https', '--max-time', '8',
      '--max-filesize', String(max), '--write-out', '%{http_code}',
      '-A', 'UniversityRankNews/1.0', '-H', 'Accept-Encoding: identity', url.href,
    ], {env, timeout:9000, encoding:'buffer', maxBuffer:max+3});
    output = result.stdout;
  } catch (err) {
    if (err.code === 63 || err.code === 'ERR_CHILD_PROCESS_STDIO_MAXBUFFER')
      throw Error('News response too large');
    throw Object.assign(Error('Feed request failed'), {code:err.code === 28 || err.killed ? 'ETIMEDOUT' : 'EIO'});
  }
  const status = Number(output.subarray(-3).toString());
  if (status !== 200) throw Object.assign(Error('HTTP ' + status), {status});
  return output.subarray(0,-3).toString();
}
"""


def prepare_egress(root, apply=False):
    host = direct(root / "news-host")
    runtime = host / "runtime"
    network = Path("scripts/news/network.mjs")
    pilot = direct(root / "news-aggregate/scripts/news-aggregate/pilot.mjs")
    node = host / "bin/node"

    def pinned(path, digest):
        raw = direct(path).read_bytes()
        require(hashlib.sha256(raw).hexdigest() == digest, f"unexpected source: {path.name}")
        return raw.decode()

    code = pinned(runtime / network, NETWORK_SHA)
    code = TUNNEL_FETCH + code.replace("async function request(url) {", "async function directBody(url) {")
    code = code.replace("  const body = Buffer.concat(chunks).toString();", """  return Buffer.concat(chunks).toString();
}

async function request(url) {
  const body = await (tunnelFeeds.has(url.href) ? tunnelBody(url) : directBody(url));""")
    dispatcher = pinned(pilot, PILOT_SHA)
    dispatcher = dispatcher.replace("proxy.hostname!=='192.168.1.220' || proxy.port!=='7890'",
                                    "proxy.hostname!=='127.0.0.1' || proxy.port!=='17890'")
    dispatcher = dispatcher.replace("https_proxy:proxy.href}", "https_proxy:proxy.href,NO_PROXY:process.env.NO_PROXY}")
    require("tunnelFeeds.has(url.href)" in code and "proxy.port!=='17890'" in dispatcher, "tunnel adaptation")
    target = direct(host / "runtime-229")
    entry = direct(pilot.with_name("pilot-229.mjs"))
    require(not target.exists() or (target / network).is_file(), "incomplete runtime-229")
    require(not any(p.is_symlink() for p in runtime.rglob("*")), "unexpected runtime link")
    for path, body in ((target / network, code), (entry, dispatcher)):
        subprocess.run([node, "--input-type=module", "--check"], input=body.encode(), check=True, timeout=10)
        if path.exists():
            require(direct(path).read_bytes() == body.encode(), f"existing file differs: {path}")
        print(path)
    if apply and not target.exists():
        with tempfile.TemporaryDirectory(dir=host) as tmp:
            copy = Path(tmp) / "runtime"
            shutil.copytree(runtime, copy)
            (copy / network).write_text(code)
            copy.rename(target)
    if apply and not entry.exists():
        with tempfile.TemporaryDirectory(dir=entry.parent) as tmp:
            path = Path(tmp) / entry.name
            path.write_text(dispatcher)
            path.rename(entry)


def inactive(units):
    for name in units:
        result = subprocess.check_output(
            ["systemctl", "--user", "show", "unirank-" + name, "-p", "LoadState,ActiveState,MainPID"],
            text=True, timeout=5)
        props = dict(line.split("=", 1) for line in result.splitlines())
        require(props.get("LoadState") == "loaded" and props.get("ActiveState") == "inactive"
                and (name.endswith(".timer") or props.get("MainPID") == "0"), f"not inactive: {name}")


def remote(code):
    script = "from infra.unirank_migration import news_campus_wave2 as w; " + code
    subprocess.run([*SSH, HOST, REMOTE + "python3 -B -c " + shlex.quote(script)], check=True, timeout=180)


def rsync(src, dst, *options, apply):
    args = ["rsync", "-a", "-e", shlex.join(SSH), "--timeout=90", *options]
    if not apply:
        args.extend(["--dry-run", "--stats"])
    subprocess.run([*args, str(src), str(dst)], check=True, timeout=600)


def stage_sync(src, dst, apply=False):
    rsync(f"{src}/", f"{dst}/", "--exclude=*.lock", "--exclude=cycle.lock", apply=apply)


@contextmanager
def locked(root):
    direct(root).mkdir(mode=0o700, exist_ok=True)
    with direct(root / "sync.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def readonly(path):
    return closing(sqlite3.connect(direct(path).as_uri() + "?mode=ro", uri=True, timeout=5))


def verify(path):
    require(direct(path).is_file() and path.stat().st_size > 0, "empty snapshot")
    with readonly(path) as db:
        require(db.execute("PRAGMA quick_check").fetchall() == [("ok",)], "damaged snapshot")
        require(db.execute("PRAGMA journal_mode").fetchone() == ("delete",), "not a standalone snapshot")


def backup(source, tmp):
    with direct(tmp).open("xb"):
        pass
    tmp.chmod(0o600)
    with readonly(source) as src, closing(sqlite3.connect(tmp)) as dst:
        src.backup(dst, pages=4096)
        dst.execute("PRAGMA journal_mode=DELETE")
    verify(tmp)


def check_target(target):
    direct(target)
    for suffix in ("-wal", "-journal"):
        sidecar = direct(target.with_name(target.name + suffix))
        require(not sidecar.exists() or not sidecar.stat().st_size, f"live journal: {target.name}")


def install(tmp, target):
    try:
        verify(tmp)
        check_target(target)
        tmp.chmod(0o600)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def install_in_place(tmp, target):
    # News API holds one readOnly DatabaseSync handle for process lifetime; update the
    # existing inode via SQLite online backup instead of os.replace.
    try:
        verify(tmp)
        direct(target)
        with readonly(tmp) as src, closing(sqlite3.connect(direct(target), timeout=15)) as dst:
            src.backup(dst, pages=1024, sleep=0.02)
        with readonly(target) as check:
            require(check.execute("PRAGMA quick_check").fetchall() == [("ok",)], "target quick_check failed")
        target.chmod(0o600)
    finally:
        tmp.unlink(missing_ok=True)


def source_db(name):
    return (REMOTE_AGG if name == "pilot.sqlite" else REMOTE_NEWS) / name


def export_snapshots(folder):
    inactive(NEWS_UNITS + CAMPUS_UNITS)
    folder.mkdir(mode=0o700)
    for name in DATABASES:
        backup(source_db(name), folder / name)


def final_import(apply=False):
    if not apply:
        print("SQLite backup:", *DATABASES, "and roster.json")
    else:
        inactive(NEWS_UNITS + CAMPUS_UNITS + SYNC_UNITS)
        remote("w.inactive(w.NEWS_UNITS + w.CAMPUS_UNITS)")
    rsync(f"{HOST}:{REMOTE_AGG}/", f"{AGG}/", "--exclude=*.sqlite*", "--exclude=*.pid",
          "--exclude=*.lock", "--exclude=sources.json", apply=apply)
    stage_sync(f"{HOST}:{REMOTE_STAGE}", LOCAL_STAGE, apply)
    if not apply:
        return
    folder = "/tmp/news-wave2-" + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(dir=NEWS) as root:
        tmp = Path(root)
        try:
            remote(f"w.export_snapshots(w.Path('{folder}'))")
            rsync(f"{HOST}:{folder}/", f"{tmp}/", apply=True)
        finally:
            remote(f"import shutil; shutil.rmtree('{folder}', ignore_errors=True)")
        rsync(f"{HOST}:{REMOTE_NEWS}/roster.json", f"{tmp}/", apply=True)
        require(json.loads(direct(tmp / "roster.json").read_bytes()), "empty roster")
        for name in DATABASES:
            verify(tmp / name)
            check_target((AGG if name == "pilot.sqlite" else NEWS) / name)
        inactive(NEWS_UNITS + CAMPUS_UNITS + SYNC_UNITS)
        remote("w.inactive(w.NEWS_UNITS + w.CAMPUS_UNITS)")
        for name in DATABASES:
            target = (AGG if name == "pilot.sqlite" else NEWS) / name
            os.replace(tmp / name, target)
        os.replace(tmp / "roster.json", NEWS / "roster.json")


def push_db(source, target, root):
    # Same basename lets rsync use the previous DB as its delta basis.
    folder = target.parent / (".wave2-" + uuid.uuid4().hex)
    with tempfile.TemporaryDirectory(dir=root) as work:
        tmp = Path(work) / target.name
        backup(source, tmp)
        try:
            rsync(tmp, f"{HOST}:{folder}/", "--copy-dest=..", "--ignore-times", apply=True)
            installer = "w.install_in_place" if target.name == "news.sqlite" else "w.install"
            remote(f"w.inactive(w.NEWS_UNITS); {installer}(w.Path('{folder / target.name}'), "
                   f"w.Path('{target}')); w.Path('{folder}').rmdir()")
        except BaseException:
            remote(f"import shutil; shutil.rmtree('{folder}', ignore_errors=True)")
            raise


def sample_news(now):
    from backend.status import collect, workflows

    require(collect.NEWS == NEWS, "NEWS_DATA_DIR mismatch")
    workers = {k: int(workflows.active(f"unirank-news-{k}.service") == "active")
               for k in ("collector", "translator")}
    workflow = workflows.discovery(now, collect.readonly, NEWS, {"translator": {"running": workers["translator"]}})
    with readonly(NEWS / "inference.sqlite") as db:
        kinds = [k for k, in db.execute("SELECT kind FROM slots WHERE expires>?", (now * 1000,))]
    with readonly(AGG / "pilot.sqlite") as db:
        busy, = db.execute("SELECT busy FROM dispatcher WHERE id=1").fetchone()
    active = int(workflows.active("unirank-news-aggregate.service") == "active" and busy)
    data = dict(at=now, news_discovery=collect.discovery(now), news_slots=dict(active=len(kinds)),
                translation_slots=[k for k in kinds if k in ("title", "summary")],
                workers=workers, workflow=workflow, aggregate_active=active)
    validate_news(data)
    return data


def sync_back(apply=False):
    if not apply:
        print("Would send news.sqlite, pilot.sqlite and news-229.json")
        return
    root = STATE / "news-sync-tmp"
    with locked(root):
        remote("w.inactive(w.NEWS_UNITS)")
        push_db(NEWS / "news.sqlite", REMOTE_NEWS / "news.sqlite", root)
        push_db(AGG / "pilot.sqlite", REMOTE_AGG / "pilot.sqlite", root)
        data = sample_news(int(time.time()))
        subprocess.run([*SSH, HOST, REMOTE + "python3 -B -m infra.unirank_migration.status_bridge "
                        "--receive-news --apply"], input=json.dumps(data, allow_nan=False).encode(),
                       timeout=12, check=True)


def main(argv=None):
    parser = argparse.ArgumentParser()
    mode(parser)
    parser.add_argument("action", choices=["final-import", "sync-back", "stage-back", "sample-news",
                                           "prepare-egress"])
    args = parser.parse_args(argv)
    os.umask(0o077)
    if args.action == "prepare-egress":
        prepare_egress(STATE, args.apply)
    elif args.action == "stage-back":
        if args.apply:
            remote("w.inactive(w.CAMPUS_UNITS)")
        stage_sync(LOCAL_STAGE, f"{HOST}:{REMOTE_STAGE}", args.apply)
    elif args.action == "final-import":
        if args.apply:
            with locked(STATE / "news-sync-tmp"):
                final_import(True)
        else:
            final_import()
    elif args.action == "sample-news":
        print(json.dumps(sample_news(int(time.time())), allow_nan=False))
    else:
        sync_back(args.apply)


if __name__ == "__main__":
    main()
