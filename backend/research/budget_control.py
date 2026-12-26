"""Local serial controller for the frozen 44. Reconcile every delivery before advancing."""

import argparse
import json
from pathlib import Path
import re
import subprocess
import time

from .budget_batch import plan
from .budget_review import audit
from .budget_reconcile import reconcile
from .store import atomic, digest, encode
from .tools import Fault

CACHE = Path(".cache/budget50")
PREFIX = "cd ~/.local/share/unirank-research/budget25/workspace && STATUS_ENABLED=0 python3 -B -m backend.research.budget_batch "
LIMIT = 35_000_000
PRIOR_ID = "7abf22d8e571a5cf295dac611c672909b5f1c5e26ffd2f1b1d6010712cfd797a"
QUERY = """
import subprocess
subprocess.run(["sudo", "-n", "docker", "exec", "-i", "new-api-postgres", "sh", "-c",
'PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=5000" psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At'],input=SQL,text=True,check=True)
"""


def ssh(host, command, stdin=b""):
    for attempt in range(4):
        p = subprocess.run(
            [
                "ssh",
                "-v",
                "-T",
                "-oBatchMode=yes",
                "-oStrictHostKeyChecking=yes",
                "-oConnectTimeout=10",
                "-oServerAliveInterval=20",
                "192.168.1." + host,
                command,
            ],
            input=stdin,
            capture_output=True,
            timeout=2000,
        )
        if not p.returncode:
            return p.stdout.decode()
        # Only repeat after rejection before authentication. An uncertain launch is never retried.
        if (
            p.returncode != 255
            or b"Authenticated to" in p.stderr
            or p.stdout
            or b"kex_exchange_identification" not in p.stderr
        ):
            raise Fault("remote-" + host + "-" + str(p.returncode))
        time.sleep(2**attempt)
    raise Fault("ssh-preauth")


def gateway(ids, threshold):
    if not 0 <= threshold <= LIMIT or any(not re.fullmatch("[a-f0-9]{64}", key) for key in ids):
        raise Fault("gateway-input")
    selected = "','".join(ids)
    sql = f"""with recent as (
       select user_id, token_id, encode(sha256(convert_to(request_id,'UTF8')),'hex') h,
              type,prompt_tokens,completion_tokens,quota,use_time,other
       from logs where created_at>=1798283060 and model_name='qwen4-35b-a3b'),
    own as (select distinct user_id,token_id from recent where h='{PRIOR_ID}'),
    ok as (select p.user_id,p.token_id from own p join users u on p.user_id=u.id
       join tokens t on p.token_id=t.id and t.user_id=p.user_id where u.status=1 and t.status=1 and
       (t.expired_time=-1 or t.expired_time>extract(epoch from now())) and u.quota>={threshold}
       and (t.unlimited_quota or t.remain_quota>={threshold}))
    select h,type,prompt_tokens,completion_tokens,quota,use_time,other::jsonb->'stream_status'->>'status'
    from recent join ok using(user_id,token_id) where h in ('{selected}') order by h;"""
    for delay in (0, 3, 8):
        time.sleep(delay)
        result = ssh("220", "python3 -", ("SQL=" + repr(sql) + "\n" + QUERY).encode()).splitlines()
        if len(result) == len(ids):
            return result
    raise Fault("quota-or-gateway-gap")


def download():
    return json.loads(ssh("227", PREFIX + "export"))


def check(rows, records):
    tasks = plan()
    if len(rows) < 6 or [r["key"] for r in rows] != [digest(t) for t in tasks[: len(rows)]]:
        raise Fault("non-contiguous")
    if digest(rows[:6]) != "d8548b97b4a1652bc9da4b2b8ee3ac446f95ea0ea562b1484a3c9d935e3ba953":
        raise Fault("pilot-changed")
    for row in rows[6:]:
        run = row["execution"]
        if (
            not run["trace"]["loaded_before_read"]
            or not run["calls"]
            or not all(c["state"] == "ok" and c["tool"] == "fetch" and c["reused"] for c in run["calls"])
        ):
            raise Fault("tool-failure")
        if any(s.get("access") != "cached-tool" for s in row["review"]["sources"]):
            raise Fault("incomplete-source-read")
        audit(row)
        if len(run["requests"]) > 5 or sum(r["tokens"]["total"] for r in run["requests"]) > 25000:
            raise Fault("usage")
    return reconcile(rows, records, expanded=True)


def cost(rows):
    return sum(q["gateway"]["quota"] for r in rows[6:] for q in r["execution"]["requests"])


def ids(rows):
    return [req["id_sha256"] for r in rows for req in r["execution"]["requests"]]


def save(rows, records):
    summary = check(rows, records)
    atomic(CACHE / "gateway.txt", ("\n".join(records) + "\n").encode())
    atomic(CACHE / "verified.json", encode(rows).encode())
    return summary


def validate_pair(proof, rows):
    keys = [r["key"] for r in rows[:8]]
    if len(keys) != 8 or proof["before"] != proof["after"] or proof["before"]["ledger"] != [8, 8]:
        raise Fault("check-first-pair")
    if [r["key"] for r in proof["replay"] if r["reused"]] != keys:
        raise Fault("check-first-pair")
    # Strip the gateway extension added locally after the isolated projection.
    pair = json.loads(encode(rows[:8]))
    for row in pair:
        for req in row["execution"]["requests"]:
            req.pop("gateway", None)
    if digest(pair) != proof["before"]["all_export"]:
        raise Fault("pair-hash")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--through", type=int, required=True, choices=range(8, 51))
    args = parser.parse_args()
    rows = download()
    records = gateway(ids(rows), 0)
    save(rows, records)
    for pos in range(len(rows) + 1, args.through + 1):
        if pos > 8:
            validate_pair(json.loads((CACHE / "wuhan-replay.json").read_bytes()), rows)
        remaining = LIMIT - cost(rows)
        if remaining < 1_000_000:
            raise Fault("quota-reserve")
        gateway([PRIOR_ID], remaining)
        msg = json.loads(ssh("227", PREFIX + "extend --position " + str(pos)))
        result = msg["result"]
        if result["state"] != "completed":
            raise Fault("delivery-" + result["state"])
        rows = download()
        if len(rows) != pos or rows[-1]["execution"]["requests"] != result["requests"]:
            raise Fault("unexpected-ledger")
        records += gateway(ids(rows[-1:]), 0)
        save(rows, records)
        print(
            encode(
                dict(
                    position=pos,
                    school=rows[-1]["name"],
                    year=rows[-1]["year"],
                    reused=result["reused"],
                    seconds=result["elapsed_s"],
                    calls=len(result["requests"]),
                    review=audit(rows[-1])["issues"],
                    extension_quota=cost(rows),
                )
            ),
            flush=True,
        )
    print(encode(dict(verified=len(rows), extension_quota=cost(rows))), flush=True)


if __name__ == "__main__":
    main()
