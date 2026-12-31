import argparse
import json
import os
import sqlite3
from pathlib import Path
import sys

from .status import heartbeat, flush
from .reconciliation import inspect, reconcile, UNKNOWN
from backend.ranking.rosters.roster_client import research_catalog
from .store import Store, encode
from .tools import Fault
from .workflow import ingest


def main():
    parser = argparse.ArgumentParser(description="Local research candidates only")
    parser.add_argument("--root", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    web = commands.add_parser("web")
    web.add_argument("action", choices=["search", "fetch", "download", "reverse"])
    web.add_argument("value")
    web.add_argument("--site")
    web.add_argument("--engines", help="search: comma-separated engine fallback chain when --site is auto or omitted")
    web.add_argument("--language", default="zh")
    web.add_argument("--domain")
    web.add_argument("--row", help="fetch: exact cell value to locate in HTML tables")
    web.add_argument("--mode", choices=["browser", "http"], default="browser")
    web.add_argument("--wait", choices=["done", "domcontentloaded", "networkidle", "domstable"], default="done")
    web.add_argument("--referrer")
    web.add_argument("--page", type=int)
    web.add_argument("--batch", default="v1")
    receive = commands.add_parser("receive")
    receive.add_argument("path", type=Path)
    receive.add_argument("--role", choices=["public", "donations"], default="public")
    receive.add_argument("--admissions", action="store_true")
    receive.add_argument("--qid")
    receive.add_argument("--batch", default="v1")
    commands.add_parser("flush")
    commands.add_parser("project")
    commands.add_parser("pending")
    settle = commands.add_parser("reconcile")
    settle.add_argument("receipt", type=Path)
    resolve = commands.add_parser("resolve")
    resolve.add_argument("item")
    resolve.add_argument("qid")
    verify = commands.add_parser("ranking-replay", help="Verify a sealed Research v2 snapshot offline")
    verify.add_argument("snapshot", type=Path)
    details = verify.add_mutually_exclusive_group()
    details.add_argument("--incident", help="Inspect one event in the sealed batch")
    details.add_argument("--repairs", action="store_true", help="List open causes and affected tasks")
    args = parser.parse_args()
    if args.command == "ranking-replay":
        from .ranking.inbox import replay
        return replay(args.snapshot, incident=args.incident, repairs=args.repairs)
    if args.root is None:
        parser.error("--root is required for workspace operations")
    if args.command == "pending":
        return dict(state="inspected", pending=inspect(args.root))
    schools = research_catalog(Path(os.environ["UNIRANK_ROSTER_ROOT"])) if args.command in {"receive", "resolve", "project"} else {}
    store = Store(args.root, schools)
    try:
        if args.command == "reconcile":
            return reconcile(store, json.loads(args.receipt.read_bytes()))
        if args.command == "flush":
            return flush(store)
        if args.command == "project":
            store.project()
            return dict(state="rebuilt")
        with heartbeat(store):
            if args.command == "web":
                from .web import web_command
                return web_command(args, store)
            if args.command == "resolve":
                return store.resolve(args.item, args.qid)
            return ingest(store, args.path, args.batch, args.role, args.admissions, args.qid)
    finally:
        store.db.close()


if __name__ == "__main__":
    # NDJSON receipts must remain readable through a Windows GBK pipe too.
    sys.stdout.reconfigure(encoding="utf-8")
    os.umask(0o077)
    try:
        result = main()
    except Fault as error:
        result = dict(state="error", reason=str(error))
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error):
        result = dict(state="error", reason="input-or-local-io")
    print(encode(result))
    sys.exit(2 if result["state"] == UNKNOWN else int(result["state"] in ("error", "deferred")))
