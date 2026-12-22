"""Read-only 227 checks. Run in ~/project/unirank-news before stopping writers."""
import argparse
import hashlib
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import time

ROOT = Path.cwd().resolve()
DATA = ROOT / "backend/news/data"
NAMES = ["unirank-news-api","unirank-news-collector-1","unirank-news-translator-1"]


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=20)


def check_mounts():
    mounts = json.loads(docker("inspect", *NAMES))
    for i, service in enumerate(mounts):
        by_path = {m["Destination"]:m for m in service["Mounts"]}
        data = by_path["/data"]
        if not service["State"]["Running"] or Path(data["Source"]).resolve() != DATA or not data["RW"]:
            raise RuntimeError("Wrong or inactive /data mount")
        if ("/run/secrets/newapi.json" in by_path) != (i == 2):
            raise RuntimeError("Unexpected New API mount")
        if i == 2:
            for name in ("translate.mjs","opencode.mjs"):
                binding = by_path["/app/backend/news/"+name]
                if binding["RW"] or Path(binding["Source"]).resolve() != ROOT / "backend/news" / name:
                    raise RuntimeError("Unexpected translator mount")
    print("Three shared /data mounts, translator-only New API, recreate single-file mounts")


def readonly(path):
    return closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True))


def leases(data, now):
    with readonly(data/"discovery.sqlite") as db:
        live = db.execute("SELECT count(*) FROM discovery WHERE json_extract(data,'$.leaseUntil')>?",(now,)).fetchone()[0]
    with readonly(data/"inference.sqlite") as db:
        slots = db.execute("SELECT count(*) FROM slots WHERE kind IN ('discovery','title','summary') AND expires>?",
                           (now,)).fetchone()[0]
    return live, slots


def busy_threads():
    idle = {"MainThread","DelayedTaskSche","V8Worker","SignalInspector","libuv-worker"}
    count = 0
    for name in NAMES[1:]:
        rows = docker("top",name,"-eLo","pid,tid,comm").splitlines()[1:]
        if not rows:
            raise RuntimeError("Missing process list")
        count += sum(row.split(maxsplit=2)[2] not in idle for row in rows)
    return count


def sample():
    active, slots = leases(DATA, int(time.time()*1000))
    workers = busy_threads()
    print(f"discovery={active} inference={slots} otherThreads={workers}",flush=True)
    if active or slots or workers:
        return None
    # discovery_schedule advances even when idle. Compare actual work instead
    # of WAL mtimes so the scheduler heartbeat does not block a quiet window.
    with readonly(DATA/"news.sqlite") as db:
        return db.execute("""SELECT
          (SELECT max(updatedAt) FROM refresh), (SELECT count(*) FROM news_details),
          (SELECT total(next) FROM news_details), (SELECT max(rowid) FROM news_titles),
          (SELECT max(rowid) FROM news_summaries)""").fetchone()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait",action="store_true",help="require a 20-second quiet window within 15 minutes")
    parser.add_argument("--stopped",action="store_true",help="verify stopped writers and leases")
    parser.add_argument("--baseline",type=Path,help="verify deployed runtime hashes against the bundle baseline")
    args = parser.parse_args()
    if args.baseline:
        hashes = json.loads(args.baseline.read_bytes())
        for path, expected in hashes.items():
            raw = (ROOT/path).read_bytes().replace(b"\r\n",b"\n")
            if hashlib.sha256(raw).hexdigest() != expected:
                raise RuntimeError("Deployed file changed: "+path)
        if "scripts/news/publish_roster.py" not in hashes and (ROOT/"scripts/news/publish_roster.py").exists():
            raise RuntimeError("Unexpected roster receiver already deployed")
        print("Baseline verified",len(hashes))
    if args.stopped:
        if any(c["State"]["Running"] for c in json.loads(docker("inspect", *NAMES[1:]))):
            raise RuntimeError("News writers still running")
        if any(leases(DATA,int(time.time()*1000))):
            raise RuntimeError("News leases still live")
        return
    check_mounts()
    for name in ("news","discovery","inference"):
        with readonly(DATA/(name+".sqlite")) as db:
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("Integrity check failed: "+name)
    if not args.wait:
        sample()
        return
    start = quiet = time.monotonic()
    last = None
    while time.monotonic()-start < 900:
        state = sample()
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
