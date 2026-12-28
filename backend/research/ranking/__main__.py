"""A separate, pinned first-20 experiment. Never mutates public scores or older batches."""
import argparse
import os
from pathlib import Path
from .selection import pin
from ..roster_client import require
from ..store import encode
from .acquire import fetch_all


def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser(prog="python -m backend.research.ranking")
    ap.add_argument("action",choices=("prepare","initial","follow","supplement","recover","seal","probe","infer","replay","settle","close-error"))
    ap.add_argument("qid",nargs="?")
    ap.add_argument("--receipts",nargs="*",default=[])
    ap.add_argument("--live",action="store_true")
    args=ap.parse_args()
    root=Path(__file__).resolve().parents[4]
    require(root==Path.home()/".local/share/unirank-research/ranking-v2/first20-20261228","wrong batch path")
    if args.action=="prepare":
        cohort=pin(root,verify=True)
        print(encode({k:cohort[k] for k in ("selectionSha256","orderSha256")}))
        return
    def progress(row,receipts):
        print(row["qid"]," ".join(r.get("code",r["resolution"]) for r in receipts),flush=True)
    if args.action in {"probe","infer","replay","settle","close-error"}:
        from .inference import probe,infer,settle
        require(args.qid,"missing qid")
        if args.action=="probe":
            from .acquire import exclusive
            with exclusive(root):
                result=probe(root,args.qid)
        elif args.action=="close-error":
            from .inference import close_failed_stream
            result=close_failed_stream(root,args.qid,args.receipts)
        elif args.action=="settle":
            result=settle(root,args.qid,args.receipts)
        else:
            result=infer(root,args.qid,live=args.live and args.action=="infer")
        print(encode(result))
        return
    if args.action=="seal":
        from .evidence import seal
        return seal(root)
    if args.action=="recover":
        from .sources import recover
        return recover(root)
    if args.action=="supplement":
        from .sources import supplement
        return supplement(root,progress)
    fetch_all(root,phases=(args.action,),progress=progress)


if __name__=="__main__":
    main()
