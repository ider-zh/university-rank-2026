"""Copy only news-owned databases into a fresh directory, including committed WAL changes."""
import argparse
from contextlib import closing
from pathlib import Path
import shutil
import sqlite3


def snapshot(source, target):
    target.mkdir(mode=0o700, exist_ok=False)
    for name in ("news.sqlite","discovery.sqlite"):
        uri = (source / name).resolve().as_uri()+"?mode=ro"
        with closing(sqlite3.connect(uri,uri=True)) as src, closing(sqlite3.connect(target/name)) as dst:
            src.backup(dst)
            if dst.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise RuntimeError("Snapshot verification failed: "+name)
    for name in ("roster.json","roster.previous.json"):
        if (source/name).exists():
            shutil.copy2(source/name,target/name)
    (target/"verified").write_text("ok\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source",type=Path)
    parser.add_argument("target",type=Path)
    args = parser.parse_args()
    snapshot(args.source,args.target)
