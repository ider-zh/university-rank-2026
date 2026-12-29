"""Read one JSON request on stdin. Gateway settings are controlled by the host."""
import argparse
import os
from pathlib import Path
import sys

from .accounting import flush, initialize
from .receipts import decode, encode, require


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--action", choices=("run", "lookup", "settle", "block", "flush", "init", "index", "recover"),
                        default="run")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--loopback")
    mode.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if args.action == "init":
        require(not args.live and not args.loopback, "setup only")
        return initialize(args.root)
    if args.action == "flush":
        return flush(args.root)
    data = sys.stdin.buffer.read(1_000_001)
    require(len(data) <= 1_000_000, "request size")
    request = decode(data)
    from .jobs import block_legacy, index_history, lookup, recover, run_model, settle

    if args.action == "index":
        return index_history(args.root)
    if args.action == "recover":
        return recover(args.root, request["key"])
    if args.action == "lookup":
        return lookup(args.root, request["key"])
    if args.action == "settle":
        return settle(args.root, request["key"], request["records"])
    if args.action == "block":
        return {"key": block_legacy(args.root, request["task"], request["reference"])}
    return run_model(args.root, request, live=args.live, loopback=args.loopback)


if __name__ == "__main__":
    os.umask(0o077)
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(encode(main()))
    except Exception:
        print(encode({"state": "error", "reason": "harness.rejected"}))
        sys.exit(1)
