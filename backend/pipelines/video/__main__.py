import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

from .targets import RouteError, require_gateway
from .workflow import run


def main():
    parser = argparse.ArgumentParser(description="Daily university video snapshot")
    parser.add_argument("--accounts", required=True, type=Path)
    parser.add_argument("--schools", type=Path)
    parser.add_argument("--archives", type=Path)
    parser.add_argument("--articles", type=Path)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--grant", type=Path)
    parser.add_argument("--discover", action="store_true")
    parser.add_argument("--agent-limit", type=int, default=0)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    root = Path(os.environ.get("UNIRANK_DATA_ROOT", ""))
    if not root.is_absolute() or args.agent_limit < 0:
        parser.error("absolute UNIRANK_DATA_ROOT and nonnegative agent limit required")
    if args.live:
        try:
            require_gateway()
        except RouteError:
            parser.error("project model gateway required")
    if os.name == "posix":
        os.umask(0o077)
    try:
        summary = args.accounts.with_name("summary.json")
        metadata = json.loads(summary.read_bytes()) if summary.is_file() and args.accounts.name == "accounts.jsonl" else None
        if metadata:
            digest = hashlib.sha256(args.accounts.read_bytes()).hexdigest()
            if metadata["files"]["accounts.jsonl"] != digest:
                return "account snapshot mismatch"
        status = run(root / "school-video", args.accounts, schools=args.schools, grant=args.grant,
                     archives=args.archives, articles=args.articles, selection=args.selection, discover=args.discover,
                     agent_limit=args.agent_limit, live=args.live,
                     total=metadata["schools_total"] if metadata else None)
    except sqlite3.OperationalError as exc:
        return "video lock busy" if "locked" in str(exc) else "video database error"
    except Exception as exc:
        return "video processing stopped (" + type(exc).__name__ + ")"
    print(json.dumps(status, sort_keys=True))
    return int(status["state"] != "ok")


if __name__ == "__main__":
    sys.exit(main())
