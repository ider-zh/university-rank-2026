"""Run one pinned Research batch. Never mutates public scores or older batches."""

import argparse
import os
from pathlib import Path

from backend.ranking.rosters.roster_client import require
from ..store import encode
from .acquire import fetch_all
from .selection import pin


def main():
    os.umask(0o077)
    ap = argparse.ArgumentParser(prog="python -m backend.agents.research.ranking")
    ap.add_argument(
        "action",
        choices=(
            "verify-cells",
            "diagnose-ocr",
            "prefix",
            "index",
            "prepare",
            "initial",
            "follow",
            "supplement",
            "recover",
            "seal",
            "probe",
            "infer",
            "replay",
            "settle",
            "close-error",
            "export",
        ),
    )
    ap.add_argument("qid", nargs="?")
    ap.add_argument("--receipts", nargs="*", default=[])
    ap.add_argument("--promote-counts", help="only publish the checked digest from export")
    ap.add_argument("--live", action="store_true")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--offset", type=int)
    ap.add_argument("--size", type=int)
    args = ap.parse_args()
    if args.action != "prepare" and (args.offset is not None or args.size is not None):
        ap.error("--offset and --size apply only to prepare")
    root = args.root.resolve(strict=True)
    require(root == args.root.absolute() and root.is_dir(), "indirect batch")
    if args.action == "index":
        from .inference import index_history

        print(encode(index_history(root)))
        return
    if args.action == "prefix":
        from .inference import settled_prefix

        through = int(args.qid) if args.qid else len(pin(root)["schools"])
        print(encode(settled_prefix(root, through)))
        return
    if args.action == "export":
        return execute(root, args)
    from .incidents import capture

    phase = {
        "verify-cells": "parse",
        "diagnose-ocr": "parse",
        "settle": "gateway",
        "close-error": "gateway",
        "seal": "parse",
        "supplement": "fetch",
        "recover": "parse",
        "initial": "search",
        "follow": "fetch",
        "replay": "validate",
        "prepare": "validate",
    }
    with capture(root, phase.get(args.action, "harness"), args.action, subject=args.qid):
        return execute(root, args)


def execute(root, args):
    if args.action == "verify-cells":
        from .scan import diagnose

        print(encode(diagnose(root, args.qid)))
        return
    if args.action == "diagnose-ocr":
        from .ocr import inspect

        print(encode(inspect(root, args.qid)))
        return
    if args.action == "export":
        from .publication import export

        print(encode(export(root, args.promote_counts)))
        return
    if args.action == "prepare":
        cohort = pin(root, verify=True, offset=args.offset, size=args.size)
        print(encode({k: cohort[k] for k in ("selectionSha256", "orderSha256")}))
        return

    def progress(row, receipts):
        print(row["qid"], " ".join(r.get("code", r["resolution"]) for r in receipts), flush=True)

    if args.action in {"probe", "infer", "replay", "settle", "close-error"}:
        from .inference import infer, probe, settle

        require(args.qid, "missing qid")
        if args.action == "probe":
            from .acquire import exclusive

            with exclusive(root):
                result = probe(root, args.qid)
        elif args.action == "close-error":
            from .inference import close_failed_stream

            result = close_failed_stream(root, args.qid, args.receipts)
        elif args.action == "settle":
            result = settle(root, args.qid, args.receipts)
        else:
            result = infer(root, args.qid, live=args.live and args.action == "infer")
        print(encode(result))
        return
    if args.action == "seal":
        from .evidence import seal

        return seal(root)
    if args.action == "recover":
        from .sources import recover

        return recover(root)
    if args.action == "supplement":
        from .sources import supplement

        return supplement(root, progress)
    fetch_all(root, phases=(args.action,), progress=progress)


if __name__ == "__main__":
    main()
