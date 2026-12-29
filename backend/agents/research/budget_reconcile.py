"""Offline reconciliation. Accept only a sanitized, read-only gateway projection."""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

from .store import digest
from .tools import Fault


SCHOOLS = json.loads(Path(__file__).with_name("pilot25.json").read_bytes())
PILOT = ("Q16952", "Q1153539", "Q197543")
YEARS = (2025, 2026)


def spec(qid, year):
    return dict(qid=qid, year=year, metric="school-department-budget", version=1)


def plan():
    tasks = [spec(q, y) for q in SCHOOLS for y in YEARS]
    if (
        digest(tasks) != "a2ec38499d8a955e1ca7aaff820ba4962705255cdd67b03ca59cd4f8b765fde0"
        or digest(SCHOOLS) != "35078c8e6ea828a3feb4c7cafa19898c3ffa7a0deb7901f24e26cf8baada5370"
    ):
        raise Fault("roster-drift")
    return tasks


def reconcile(rows, records, *, expanded=False):
    gateway = {}
    for line in records:
        key, kind, prompt, completion, quota, seconds, status = line.split("|")
        if not re.fullmatch("[a-f0-9]{64}", key) or key in gateway or kind != "2" or status != "ok":
            raise Fault("gateway-record")
        gateway[key] = dict(
            prompt=int(prompt),
            completion=int(completion),
            quota=int(quota),
            seconds=int(seconds),
            status=status,
        )
    remaining = {digest(t) for t in plan()}
    totals = Counter()
    for row in rows:
        task = {k: row[k] for k in ("qid", "year", "metric", "version")}
        if (
            row["key"] != digest(task)
            or row["key"] not in remaining
            or (not expanded and row["qid"] not in PILOT)
        ):
            raise Fault("task-binding")
        remaining.remove(row["key"])
        run = row["execution"]
        if run["state"] not in ("completed", "error") or not run["requests"]:
            raise Fault("session")
        totals.update(skills_loaded=int(run.get("trace", {}).get("loaded_before_read", run["skill"])))
        for request in run["requests"]:
            g = gateway.pop(request["id_sha256"], None)
            t = request["tokens"]
            if (
                not g
                or g["prompt"] != t["input"] + t["cache"]["read"] + t["cache"]["write"]
                or g["completion"] != t["output"] + t["reasoning"]
                or g["prompt"] + g["completion"] != t["total"]
            ):
                raise Fault("gateway-mismatch")
            request["gateway"] = g
            totals.update({k: v for k, v in g.items() if k != "status"})
            totals.update(
                requests=1,
                tokens=t["total"],
                cache_read=t["cache"]["read"],
                reasoning=t["reasoning"],
                output=t["output"],
            )
        totals.update(
            sessions=1,
            tools=len(run["tools"]),
            elapsed_s=run["elapsed_s"],
            evidence_reused=sum(c["reused"] is True for c in run["calls"]),
            web_new=sum(c["reused"] is False for c in run["calls"]),
        )
    if gateway or (not expanded and len(rows) != 6) or not rows:
        raise Fault("coverage")
    totals["elapsed_s"] = round(totals["elapsed_s"], 3)
    return dict(
        totals=dict(totals),
        cost=None,
        states=dict(Counter(r["review"]["state"] for r in rows)),
        remaining=len(remaining),
        projection={
            k: round(totals[k] * len(remaining) / len(rows), 2)
            for k in ("requests", "tokens", "quota", "tools", "elapsed_s")
        },
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("export", type=Path)
    parser.add_argument("gateway", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    rows = json.loads(args.export.read_bytes())
    summary = reconcile(rows, args.gateway.read_text().splitlines())
    args.output.mkdir(exist_ok=True, parents=True)
    for name, value in [("summary", summary)] + [(f"{r['qid']}-{r['year']}", r) for r in rows]:
        (args.output / (name + ".json")).write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(summary)


if __name__ == "__main__":
    main()
