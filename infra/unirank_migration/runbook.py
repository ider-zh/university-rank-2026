"""Run only on 229. Dry plans have no service, filesystem or database mutations."""
import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import sqlite3
import subprocess
import sys
import time

from . import snapshots as snap
from .common import direct, environment, mode, require

DATA = Path("/data/unirank")
REMOTE = "ider@192.168.1.227"
SSH = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=6"]
SEEDS = DATA / "releases/university-seeds"
PYTHON = snap.AGENT / "venv/bin/python"
CONFIG = Path("/home/ider/.config/opencode/opencode.jsonc")
PHYSICAL = {k: DATA / "state" / k for k in snap.ROOTS}
MOUNTS = {**snap.ROOTS, "rosters": snap.SHARE / "unirank/rosters", "status": snap.SHARE / "unirank-status"}
DOMAINS = ("wiki-global", "wiki-refresh")
WORKERS = ["unirank-ranking-full.service", "unirank-wiki-extract.service"]
CAMPUS = ["unirank-campus-discovery.timer", "unirank-campus-stream.timer"]
BRIDGE = "unirank-status-bridge.timer"
AUX = [BRIDGE, "unirank-research-pool.timer", "unirank-campus-discovery.timer"]
KNOWN = {"6177959d69fd644566f17d7bbcea1a1c1b98c4d809a536ec7911aff3b094f550":
         (26285, "fb0aa1fd5f5dc6e7f000925078714648b1140090e954ef81cc5e70ab7304ed14"),
         "f5b29d6e30f001c099dc139ef21c8126d867ed9940af9b1d8f03b0c2eb994731":
         (26284, "95dfd9e416b5c5c7bd1149343298be42e601de23e839b701f87483076254f56f")}


def run(*args, remote=False, cwd=None):
    cmd = list(map(str, args))
    if remote:
        cmd = SSH + [REMOTE, shlex.join(cmd)]
    return subprocess.run(cmd, check=True, text=True, stdout=subprocess.PIPE, cwd=cwd).stdout.strip()


def remote_snapshot(fn, *args):
    code = Path(snap.__file__).read_text() + "\nimport sys\nprint(json.dumps(" + fn + "))"
    return json.loads(run("python3", "-B", "-c", code, *args, remote=True))


def system(remote, *args):
    return run("systemctl", "--user", *args, remote=remote)


def inactive(remote, units, campus=False):
    for unit in units:
        raw = system(remote, "show", unit, "-p", "LoadState,ActiveState,MainPID")
        info = dict(line.split("=", 1) for line in raw.splitlines())
        require(info.get("LoadState") == "loaded" and info.get("ActiveState") == "inactive"
                and (unit.endswith(".timer") or info.get("MainPID") == "0"), f"not inactive: {unit}")
    if remote:
        require(remote_snapshot(f"unlocked(ROOTS, {campus})"), "227 locks")
    else:
        snap.unlocked(PHYSICAL, campus)


def precheck(min_free, *, preparing=False):
    checks = {}

    def probe(key, action):
        try:
            result = action()
            checks[key] = dict(ok=bool(result), result=result)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            checks[key] = dict(ok=False, error=type(exc).__name__)

    def mount():
        value = run("findmnt", "-n", "-M", direct(DATA), "-o", "SOURCE,FSROOT")
        return value if Path("/mnt/nvme2").is_mount() and DATA.stat().st_dev == Path("/mnt/nvme2").stat().st_dev else False

    def bind(key, target):
        src = direct(DATA / "state" / key)
        if not src.is_dir() or src.stat().st_dev != DATA.stat().st_dev or not direct(target).is_dir():
            return False
        if src.samefile(target):
            return run("findmnt", "-n", "-M", target, "-o", "SOURCE,FSROOT")
        if preparing and not any(target.iterdir()):
            return "empty target, bind pending"
        return False

    def tcp(port, host):
        with socket.create_connection((host, port), timeout=4) as sock:
            return sock.getsockname()[0] == "192.168.1.229"

    probe("data", mount)
    for key, target in MOUNTS.items():
        probe(key, lambda: bind(key, target))
    for name in DOMAINS:
        probe(name, lambda: (direct(release(name)) / "migration-release.json").is_file())
    probe("seeds", lambda: (direct(SEEDS) / "current/manifest.json").is_file())
    probe("runtime", lambda: direct(PHYSICAL["runtime"]).is_dir())
    probe("python", lambda: direct(PYTHON.parent) and
          run(PYTHON, "-B", "-c", "import sys;print(sys.executable)") == str(PYTHON))
    probe("gateway", lambda: direct(CONFIG).is_file() and CONFIG.stat().st_mode & 0o777 == 0o600
          and CONFIG.stat().st_uid == os.getuid())
    for port, host in ((5432, "192.168.1.227"), (8899, "192.168.1.220"), (13499, "192.168.1.220")):
        probe(str(port), lambda: tcp(port, host))
    probe("ssh", lambda: run("id", "-un", remote=True) == "ider")
    probe("freeBytes", lambda: (free if (free := shutil.disk_usage(DATA).free) >= min_free else False))
    return checks


def release(domain):
    return snap.AGENT / "releases" / (domain + "-229")


def mount_and_link():
    for name, dst in MOUNTS.items():
        src = direct(DATA / "state" / name)
        if not src.samefile(direct(dst)):
            require(not any(dst.iterdir()), f"nonempty mount point {dst}")
            run("sudo", "-n", "mount", "--bind", src, dst)
        require(src.samefile(dst), "bind mismatch")
    for link, name in [(snap.AGENT / d, d) for d in DOMAINS] + [
            (snap.AGENT / "current", "wiki-refresh"), (snap.REFRESH / "current", "wiki-refresh")]:
        direct(link.parent)
        require(link.is_symlink() or not link.exists(), f"unexpected file {link}")
        target = direct(release(name))
        if link.resolve() != target:
            temp = link.with_name(link.name + ".migration")
            temp.symlink_to(target)
            temp.replace(link)
    for name in DOMAINS:
        direct(snap.ROOTS["runtime"] / (name + ".enabled")).touch(exist_ok=True)


def pool(queue, before, install=False, seeds=SEEDS):
    from backend.ranking.rosters import bind, roster_client as rc

    bundle = rc.read_seed_bundle(seeds)
    _, doc, period = bundle
    expected = KNOWN[doc["files"][period["file"]]]
    require((period["count"], period["qidDigest"]) == expected, "period drift")
    current = snap.counts(queue)
    require(current["jobs"] == before["jobs"] == 41486 and current["inputs"] == before["inputs"]
            and all(current[k] >= before[k] for k in ("value", "empty")), "queue regression")
    with closing(sqlite3.connect(queue.as_uri() + ("?mode=rw" if install else "?mode=ro"), uri=True)) as db, db:
        if install:
            db.execute("BEGIN IMMEDIATE")
            bind.install_pool_schema(db, bundle)  # includes sync_pool in A's implementation
        else:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
        progress = bind.pool_progress(db, bundle)
        digest = rc.membership(q for q, in db.execute("SELECT qid FROM unirank_seed_pool"))
        require((progress["count"], digest) == expected, "membership mismatch")
        breakdown = progress.pop("by_state_reason")
        return dict(current, membership=digest, period=period["file"], progress=progress,
                    byStateReason=[[s, r, n] for (s, r), n in breakdown.items()])


def verify(before):
    report = pool(snap.GLOBAL / "queue.db", before)
    report["host"] = json.loads(run(PYTHON, "-B", "-m", "infra.harness.host", "verify",
                                    cwd=release("wiki-global")))
    require(report["host"]["identity"] == "verified", "host verify")
    with snap.readonly(snap.GLOBAL / "queue.db") as db:
        for path, in db.execute("SELECT artifact FROM jobs WHERE artifact IS NOT NULL "
                                "UNION SELECT path FROM history WHERE path IS NOT NULL"):
            require(Path(path).is_absolute() and Path(path).exists(), "missing historical artifact")
    return report


CANARY = """
import sys
from infra.harness.service import configure
configure('wiki-global', True)
from backend.pipelines.wiki.global_rank import worker
original = worker.claim_pool_job
called = []
def once(db, qid, t):
    if called:
        raise RuntimeError('one school only')
    called.append(qid)
    return original(db, qid, t)
worker.claim_pool_job = once
sys.argv = ['worker', 'canary']
worker.start()
if len(called) != 1:
    raise RuntimeError('canary deferred')
with worker.sqlite3.connect(worker.batch_root() / 'queue.db') as db:
    if db.execute('SELECT state FROM jobs WHERE qid=?', called).fetchone()[0] not in ('value', 'empty'):
        raise RuntimeError('canary incomplete')
"""


def canary(live):
    from backend.pipelines.wiki.global_rank.pool_dispatch import next_pool_job

    for domain in DOMAINS:
        run(PYTHON, "-B", "-m", "infra.harness.service", "check", domain, cwd=release(domain))
    with snap.readonly(snap.GLOBAL / "queue.db") as db:
        job = next_pool_job(db, int(time.time()))
        require(job is not None, "no eligible canary")
        row = db.execute("SELECT body FROM inputs WHERE qid=?", (job[0],)).fetchone()
        item = json.loads(row[0]) if row else {}
        require(item.get("qid") == job[0] and item.get("links") and "prior" in item
                and not item["prior"], "invalid canary input")
    if live:
        with environment(UNIRANK_SEED_BUNDLE=SEEDS):
            run(PYTHON, "-B", "-c", CANARY, cwd=release("wiki-global"))


def sync(src, dst, *, assets=False, save=None):
    args = ["rsync", "-a", "--checksum", "--delay-updates", "-e", shlex.join(SSH)]
    if assets:
        for pattern in ("*.db", "*.sqlite", "*.sqlite3", "*.db-*", "*.sqlite-*", "*.sqlite3-*",
                        "*.lock", "*.enabled", "/current", "/identity"):
            args += ["--exclude", pattern]
    if save:
        args += ["--backup", "--backup-dir", save]
    run(*args, str(src) + "/", str(dst) + "/")


def assets(remote_dir, local_dir, reverse):
    for name, old in snap.ROOTS.items():
        remote = REMOTE + ":" + str(old)
        if reverse:
            sync(PHYSICAL[name], remote, assets=True, save=remote_dir / "previous" / name)
        else:
            sync(remote, PHYSICAL[name], assets=True, save=local_dir / "previous" / name)


def legacy_copy(stage, original, sums):
    from backend.ranking.rosters import bind

    path = stage / snap.FILES[0]
    with snap.readonly(original / snap.FILES[0]) as old:
        schema = dict(old.execute("SELECT name,sql FROM sqlite_master WHERE name IN (?,?,?,?)", tuple(bind.DDL)))
    if schema == bind.DDL:
        return
    require(schema in ({}, bind.LEGACY_DDL), "unknown legacy schema")
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        bind.unbind(db)
        for sql in schema.values():
            db.execute(sql)
    sums[snap.FILES[0]] = snap.digest(path)


def write_once(path, value):
    with path.open("x") as f:
        json.dump(value, f, indent=2)
        f.flush()
        os.fsync(f.fileno())


def load(path):
    return json.loads(direct(path).read_bytes())


class Window:
    def __init__(self, args, report):
        self.args = args
        key = report["id"]
        require(re.fullmatch("[A-Za-z0-9_-]+", key), "window id")
        self.local = direct(DATA / "migration" / key)
        self.remote = snap.SHARE / "unirank-migration" / key
        self.source = self.local / "source.json"
        self.baseline = self.local / "installed.json"
        self.social = report.get("socialTimers", [])
        if args.social_action == "keep229":
            require(report.get("socialApproved") is True and self.social and all(
                re.fullmatch(r"unirank-social[-\w]*\.timer", name) for name in self.social), "social review")
        self.old = WORKERS + (CAMPUS + [u.replace(".timer", ".service") for u in CAMPUS]
                              if args.campus else [])
        self.new = WORKERS + AUX + [u.replace(".timer", ".service") for u in AUX]
        self.active = DATA / "migration/active.json"

    def import_snapshot(self):
        info = remote_snapshot("backup(ROOTS, Path(sys.argv[1]))", self.remote / "final")
        write_once(self.source, info)
        sync(REMOTE + ":" + str(self.remote / "final"), self.local / "final")
        assets(self.remote, self.local, False)
        snap.restore(self.local / "final", PHYSICAL, info["hashes"])
        result = pool(PHYSICAL["wiki-global"] / "queue.db", info["counts"], True)
        write_once(self.local / "pool.json", result)
        return result

    def backfill(self):
        info = load(self.source)
        require(remote_snapshot("fingerprints(ROOTS)") == info["original"], "227 diverged, reconcile offline")
        if snap.fingerprints(PHYSICAL) == load(self.baseline):
            return "unchanged"
        stage = self.local / "return"
        backup = snap.backup(PHYSICAL, stage)
        legacy_copy(stage, self.local / "final", backup["hashes"])
        previous = remote_snapshot("backup(ROOTS, Path(sys.argv[1]))", self.remote / "before-return")
        require(previous["original"] == info["original"], "227 changed while preparing restore")
        sync(stage, REMOTE + ":" + str(self.remote / "return"))
        assets(self.remote, self.local, True)
        inactive(False, self.new, self.args.campus)
        inactive(True, self.old, self.args.campus)
        require(remote_snapshot("fingerprints(ROOTS)") == info["original"], "227 changed before restore")
        remote_snapshot("restore(Path(sys.argv[1]), ROOTS, json.loads(sys.argv[2]), True)",
                        self.remote / "return", json.dumps(backup["hashes"]))
        require(live_counts() == backup["counts"], "backfill mismatch")
        return "restored"

    def cutover(self):
        inactive(False, self.new, self.args.campus)
        require(not self.local.exists(), "window already used")
        self.local.mkdir(mode=0o700, parents=True)
        write_once(self.active, dict(id=self.local.name, campus=self.args.campus))
        system(True, "stop", *WORKERS)
        inactive(True, WORKERS)
        if self.args.campus:
            system(True, "disable", "--now", *CAMPUS)
            system(True, "stop", *self.old[len(WORKERS)+len(CAMPUS):])
        if self.args.social_action == "keep229":
            for unit in self.social:
                require(system(False, "is-active", unit) == "active", unit)
            system(True, "disable", "--now", *self.social)
            inactive(True, self.social + [u.replace(".timer", ".service") for u in self.social])
        inactive(True, self.old, self.args.campus)
        result = self.import_snapshot()
        mount_and_link()
        require(all(v["ok"] for v in precheck(1).values()), "post-bind precheck")
        verify(load(self.source)["counts"])
        write_once(self.baseline, snap.fingerprints(PHYSICAL))
        inactive(True, self.old, self.args.campus)
        require(remote_snapshot("fingerprints(ROOTS)") == load(self.source)["original"], "source drift")
        system(True, "disable", *WORKERS)
        canary(self.args.run_model_canary)
        inactive(True, self.old, self.args.campus)
        try:
            system(False, "start", *WORKERS)
            for unit in WORKERS:
                require(system(False, "is-active", unit) == "active", unit)
            system(False, "start", "unirank-status-bridge.service")
            system(False, "start", BRIDGE)
            inactive(True, self.old, self.args.campus)
        except BaseException:
            system(False, "stop", *WORKERS, BRIDGE, "unirank-status-bridge.service")
            raise
        return result

    def rollback(self):
        system(False, "stop", *AUX)
        system(False, "stop", *[u for u in self.new if u.endswith(".service")])
        inactive(False, self.new, self.args.campus)
        require(load(self.active) == dict(id=self.local.name, campus=self.args.campus), "wrong rollback window")
        system(False, "disable", *WORKERS, *AUX)
        inactive(True, self.old, self.args.campus)
        result = self.backfill() if self.baseline.exists() else "before dispatch gate"
        inactive(False, self.new, self.args.campus)
        remote_snapshot("archive_inbox(Path(sys.argv[1]))", self.remote)
        system(True, "enable", "--now", *WORKERS)
        self.active.rename(self.local / "rolled-back.json")
        return result


def live_counts():
    return remote_snapshot("counts(GLOBAL / 'queue.db')")


def plan(window, reverse):
    def ctl(remote, *args):
        cmd = ["systemctl", "--user", *args]
        return shlex.join([*SSH, REMOTE, shlex.join(cmd)] if remote else cmd)

    if reverse:
        return [ctl(False, "stop", *AUX), ctl(False, "stop", *[u for u in window.new if u.endswith(".service")]),
                "229 inactive + MainPID=0 + flock; 227 inactive", ctl(False, "disable", *WORKERS, *AUX),
                "compare installed database and WAL hashes; unchanged => skip restore",
                "changed => .backup 229, restore prior DDL on copy, archive 227, rsync, sha256 + quick_check, restore",
                "229 inactive + MainPID=0 + flock again", "archive bridge inbox", ctl(True, "enable", "--now", *WORKERS)]
    return [f"229 inactive {window.new}", ctl(True, "stop", *WORKERS), "227 inactive + MainPID=0 + flock",
            ctl(True, "disable", "--now", *CAMPUS) if window.args.campus else "campus unchanged",
            ctl(True, "disable", "--now", *window.social) if window.args.social_action == "keep229"
            else "social unchanged (" + window.args.social_action + ")",
            f"227 SQLite .backup + identity to {window.remote}/final",
            f"rsync -ac --delay-updates to {window.local}/final; sha256 + quick_check",
            "229 install_pool_schema (sync_pool), pool_progress",
            *[f"mount --bind {DATA}/state/{k} {v}" for k, v in MOUNTS.items()],
            "link both domains, agent current and thousand-a0e30d/current to refresh; host verify",
            ctl(True, "disable", *WORKERS), "keep files and data for at least 48h",
            *[f"cd {release(d)} && {PYTHON} -B -m infra.harness.service check {d}" for d in DOMAINS],
            "one-school model canary" if window.args.run_model_canary else "offline checks only",
            "227 inactive + MainPID=0 + flock", ctl(False, "start", *WORKERS),
            ctl(False, "start", "unirank-status-bridge.service"), ctl(False, "start", BRIDGE),
            "227 verify inactive again"]


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["precheck-229", "cutover-plan", "verify-after-cutover", "rollback"])
    p.add_argument("--presync", type=Path)
    p.add_argument("--yes-i-am-ava", action="store_true")
    p.add_argument("--run-model-canary", action="store_true")
    p.add_argument("--campus", action="store_true")
    p.add_argument("--social-action", choices=["keep229", "keep227", "none"], default="keep227")
    mode(p)
    args = p.parse_args(argv)
    if args.apply != args.yes_i_am_ava:
        p.error("execution needs --apply --yes-i-am-ava")
    os.umask(0o077)
    report = load(args.presync) if args.presync else {}
    minimum = report.get("minFreeBytes", 10 * 1024**3)
    if args.action == "precheck-229":
        checks = precheck(minimum)
        print(json.dumps(checks, indent=2))
        return 0 if all(v["ok"] for v in checks.values()) else 1
    require(args.presync, "--presync is required")
    window = Window(args, report)
    sys.path.insert(0, str(release("wiki-global")))
    if args.action == "verify-after-cutover":
        print(json.dumps(verify(load(window.source)["counts"]), indent=2))
        return 0
    reverse = args.action == "rollback"
    recovery = shlex.join([sys.executable, "-B", "-m", "infra.unirank_migration.runbook", "rollback",
                           "--presync", str(args.presync.absolute()), *(["--campus"] if args.campus else []),
                           "--apply", "--yes-i-am-ava"])
    try:
        checks = precheck(minimum, preparing=not reverse)
        print(json.dumps(dict(steps=plan(window, reverse), presync=report.get("ready"), checks=checks,
                              counts=None if reverse else live_counts(), rollback=recovery,
                              apply=args.apply), indent=2), flush=True)
        if args.apply:
            require(Path.home() == Path("/home/ider") and "192.168.1.229" in run("hostname", "-I").split(),
                    "must run on 229")
            if not reverse:
                require(report.get("ready") is True and report.get("sharedWritersFrozen") is True
                        and report.get("bridgeReady") is True and minimum > 0
                        and all(c["ok"] for c in checks.values()), "precheck failed")
            with direct(DATA / ".migration.lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                print(json.dumps(window.rollback() if reverse else window.cutover()))
    except BaseException:
        print("Stopped. Inspect both hosts before recovery.\n" + recovery, file=sys.stderr)
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
