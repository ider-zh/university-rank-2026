"""Read-only API mount and host worker checks."""
import argparse
import os
import hashlib
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import time

ROOT = Path.cwd().resolve()
WORKERS = ("unirank-news-collector.service", "unirank-news-translator.service",
           "unirank-news-aggregate.service")


def check_mounts(data_dir):
    if subprocess.check_output(["docker", "inspect", "--format", "{{.State.Running}}",
                                "unirank-news-api"], timeout=20).strip() != b"true":
        raise RuntimeError("News API stopped")
    raw = subprocess.check_output(["docker", "inspect", "--format", "{{json .Mounts}}",
                                   "unirank-news-api"], timeout=20)
    mounts = {m["Destination"]: m for m in json.loads(raw)}
    data = mounts["/data"]
    if Path(data["Source"]).resolve() != data_dir or data["RW"]:
        raise RuntimeError("Unexpected news database mount")
    if Path(mounts["/rosters"]["Source"]).resolve() != Path(os.environ["UNIRANK_ROSTER_ROOT"]).resolve() or mounts["/rosters"]["RW"]:
        raise RuntimeError("Unexpected roster mount")
    if any(key.startswith("/run/secrets") for key in mounts):
        raise RuntimeError("Unexpected API credential mount")


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True))


def leases(data, now):
    with readonly(data/"discovery.sqlite") as db:
        live = db.execute("SELECT count(*) FROM discovery WHERE json_extract(data,'$.leaseUntil')>?",(now,)).fetchone()[0]
    with readonly(data/"inference.sqlite") as db:
        slots = db.execute("SELECT count(*) FROM slots WHERE kind IN ('discovery','title','summary') AND expires>?",
                           (now,)).fetchone()[0]
    return live, slots


def active_workers():
    for name in WORKERS:
        state = subprocess.check_output(["systemctl", "--user", "show", name,
            "-p", "LoadState", "-p", "ActiveState", "--value"], text=True, timeout=5).splitlines()
        if "loaded" not in state:
            raise RuntimeError("Worker status unavailable")
        if not {"inactive", "failed"}.intersection(state):
            yield name


def sample(data_dir):
    active, slots = leases(data_dir, int(time.time()*1000))
    print(f"discovery={active} inference={slots}",flush=True)
    if active or slots:
        return None
    # discovery_schedule advances even when idle. Compare actual work instead
    # of WAL mtimes so the scheduler heartbeat does not block a quiet window.
    with readonly(data_dir/"news.sqlite") as db:
        return db.execute("""SELECT
          (SELECT max(updatedAt) FROM refresh), (SELECT count(*) FROM news_details),
          (SELECT total(next) FROM news_details), (SELECT max(rowid) FROM news_titles),
          (SELECT max(rowid) FROM news_summaries)""").fetchone()


def main():
    data_dir = Path(os.environ["NEWS_DATA_DIR"]).resolve()
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait",action="store_true",help="require a 20-second quiet window within 15 minutes")
    parser.add_argument("--stopped",action="store_true",help="verify stopped writers and leases")
    parser.add_argument("--baseline",type=Path,help="verify deployed runtime hashes against the bundle baseline")
    args = parser.parse_args()
    if args.baseline:
        hashes = json.loads(args.baseline.read_bytes())
        for path, expected in hashes.items():
            file = (ROOT/path).resolve(strict=True)
            if not file.is_relative_to(ROOT):
                raise ValueError("Invalid baseline path")
            raw = file.read_bytes().replace(b"\r\n",b"\n")
            if hashlib.sha256(raw).hexdigest() != expected:
                raise RuntimeError("Deployed file changed: "+path)
        print("Baseline verified",len(hashes))
    if args.stopped:
        if any(active_workers()):
            raise RuntimeError("News writers still running")
        if any(leases(data_dir,int(time.time()*1000))):
            raise RuntimeError("News leases still live")
        return
    check_mounts(data_dir)
    for name in ("news","discovery","inference"):
        with readonly(data_dir/(name+".sqlite")) as db:
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("Integrity check failed: "+name)
    if not args.wait:
        sample(data_dir)
        return
    start = quiet = time.monotonic()
    last = None
    while time.monotonic()-start < 900:
        state = sample(data_dir)
        if state is None or last != state:
            quiet = time.monotonic()
        elif time.monotonic()-quiet >= 20:
            print("Quiet window observed")
            return
        last = state
        time.sleep(2)
    raise SystemExit("No quiet window. Defer cutover.")


if __name__ == "__main__":
    main()
