"""Run on the gateway host. Reads one model and sends numeric aggregates over SSH."""
import json
import os
import shlex
import subprocess
import time
from pathlib import Path

# Each gateway request has one terminal state. Avoid summing retries of a log entry.
SQL = """
WITH calls AS (
 SELECT DISTINCT ON (request_id) request_id, created_at, type,
        prompt_tokens + completion_tokens AS tokens
 FROM logs WHERE type IN (2,5) AND model_name='qwen4-35b-a3b'
 AND request_id IS NOT NULL AND request_id <> ''
 ORDER BY request_id, (type=2) DESC, id DESC
)
SELECT created_at/3600 AS hour,
       min(created_at),max(created_at) FILTER(WHERE type=2),
       count(*),count(*) FILTER(WHERE type=2),
       coalesce(sum(tokens) FILTER(WHERE type=2),0)
FROM calls GROUP BY 1 ORDER BY 1
"""
FACTS = """
import polars as p, json, os
a,b = ('dist/'+x+'_20251201.parquet' for x in ('university_final_scores','llm_extract_wiki'))
ids = p.read_parquet(a,columns=['entity_id']).drop_nulls().unique()
fields = ['established_year','student_count','faculty_count','institution_type','academic_focus','endowment_usd']
facts = p.read_parquet(b,columns=['entity_id',*fields]).join(ids,on='entity_id',how='semi')
assert facts.n_unique('entity_id')==facts.height
def present(f):
    if facts.schema[f] == p.Int64:
        return p.col(f).is_not_null().sum()
    valid = p.element().str.strip_chars().str.to_lowercase().is_in(['','null','nan','none','unknown']).not_()
    return p.col(f).list.eval(valid).list.any().sum()
n=sum(facts.select([present(f) for f in fields]).row(0))
print(json.dumps([ids.height,n,int(max(os.stat(a).st_mtime,os.stat(b).st_mtime))]))
"""


def run(args, data=None):
    return subprocess.check_output(args, input=data, text=True, timeout=12,
                                   stderr=subprocess.DEVNULL)


def usage():
    raw = run(["sudo", "-n", "docker", "exec", "-i", "new-api-postgres", "sh", "-c",
               'PGOPTIONS="-c default_transaction_read_only=on -c statement_timeout=5000" '
               'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At'], SQL)
    rows = [[int(v) if v else None for v in line.split("|")] for line in raw.splitlines()]
    now = int(time.time())
    day = (now+28800)//86400
    by_hour = {r[0]: r for r in rows}
    today = [r for r in rows if (r[0]+8)//24 == day]
    return dict(at=now, start=rows[0][1], last=max(r[2] for r in rows if r[2]),
                total=sum(r[5] for r in rows), tasks=sum(r[3] for r in today),
                ok=sum(r[4] for r in today), d0=sum(r[5] for r in today),
                **{f"h{i}": by_hour.get(now//3600-i, [0]*6)[5]
                   for i in range(24) if now//3600-i >= rows[0][0]})


SSH = ["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=5"]


def send(name, result):
    run([*SSH, os.environ["STATUS_SSH"], "python3 ~/.local/share/unirank/current/backend/status/sources.py "+name],
        json.dumps(result))


def main():
    try:
        send("model", usage())
    except Exception:
        print("model unavailable")
    stamp = Path.home()/".local/share/unirank-status-facts"
    if not stamp.exists() or time.time()-stamp.stat().st_mtime > 300:
        try:
            schools, facts, last = json.loads(run([*SSH, os.environ["DATA_SSH"],
                "cd -- "+shlex.quote(os.environ["STATUS_FACTS_DIR"])+
                " && POLARS_MAX_THREADS=2 .venv/bin/python -"], FACTS))
            send("catalog", dict(at=int(time.time()), schools=schools, facts=facts, last=last))
            stamp.touch()
        except Exception:
            print("catalog unavailable")


if __name__ == "__main__":
    main()
