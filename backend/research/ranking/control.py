"""Operator side. Proceed in seed order, never resubmit an unknown model call."""
import argparse
import json
import shlex
import sys

from ..budget_control import PRIOR_ID,gateway,ssh
from ..roster_client import require,decode
from ..store import encode
from .sources import LOOKUPS
from .inference import MAX_QUOTA,MIN_RESERVE,checked_meter

PREFIX=('b="$HOME/.local/share/unirank-research/ranking-v2/first20-20261228" && '
        'cd "$b/workspace" && PYTHONPATH="$b/../../budget25/venv" STATUS_ENABLED=0 '
        'python3 -B -m backend.research.ranking ')


def remote(*args):
    return decode(ssh("227",PREFIX+shlex.join(args)))


def advance(live=False,through=20):
    require(1<=through<=20 and len(LOOKUPS["entities"])==20,"fixed cohort")
    cost=0
    ids=set()
    if live:
        gateway([PRIOR_ID],MAX_QUOTA)
    for i,entry in enumerate(LOOKUPS["entities"][:through],1):
        q=entry["qid"]
        if live:
            require(cost+MIN_RESERVE<=MAX_QUOTA,"reserve")
            r=remote("infer",q,"--live")
        else:
            r=remote("replay",q)
        require(r["qid"]==q and r["state"] in {"completed","skipped","error"},"unresolved delivery")
        row=dict(position=i,qid=q,state=r["state"],reason=r.get("reason"),reused=r["reused"],
                 rows=r["rows"],requests=len(r["requests"]),skill=r["skill"],calls=r["calls"])
        if r["requests"]:
            hashes=[v["id_sha256"] for v in r["requests"]]
            require(not ids.intersection(hashes),"duplicate gateway charge")
            ids.update(hashes)
            if live:
                raw=gateway(hashes,0)
                table=checked_meter(r,raw)
                closed=remote("settle",q,"--receipts",*raw)
                used=sum(v["quota"] for v in table.values())
                require(closed==dict(qid=q,count=len(raw),quota=used),"remote metering mismatch")
                cost+=used
                row.update(quota=used,cumulativeQuota=cost)
            row.update(tokens=sum(v["tokens"]["total"] for v in r["requests"]))
        print(encode(row),flush=True)
        if r["state"]=="error" and r["reason"] in {"harness.preflight","skill.not-loaded-before-read","harness.packet-access"}:
            raise RuntimeError("inspect runtime before continuing")
    print(encode(dict(schools=through,requests=len(ids),quota=cost if live else None)),flush=True)


def close(qid):
    require(qid in {s["qid"] for s in LOOKUPS["entities"]},"outside cohort")
    prior=remote("replay",qid)
    require(prior["state"]=="execution_unknown" and prior["requestIds"],"not pending")
    lines=gateway(prior["requestIds"],0)
    r=remote("close-error",qid,"--receipts",*lines)
    bill=remote("settle",qid,"--receipts",*lines)
    require(bill["quota"]==r["quota"],"meter changed")
    print(encode(r))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--live",action="store_true",help="enable metered OpenCode calls for unprocessed public originals")
    p.add_argument("--through",type=int,default=20,help="stop after this prefix position")
    p.add_argument("--close-stream-error",metavar="QID",help="reconcile a confirmed billed stream failure without a retry")
    args=p.parse_args()
    if args.close_stream_error:
        require(not args.live,"separate reconciliation from inference")
        close(args.close_stream_error)
        raise SystemExit(0)
    advance(args.live,args.through)
