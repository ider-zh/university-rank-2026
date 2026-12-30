"""Run pinned Research slices serially under the pool and Research stage locks."""
import argparse
from collections import Counter
from contextlib import closing, contextmanager
from itertools import islice
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

import httpx

from backend.agents.research import status
from backend.agents.research.ranking import acquire, agent, evidence, freeze, incidents, inference, selection, sources
from backend.agents.research.store import Store
from backend.harness import gateway
from backend.harness.receipts import checked_meter, decode, digest, save_json
from .common import direct, environment, mode, require
from .research_pool_runner import chunk_name, locked, preflight

NEW_API = "http://192.168.1.220:13499/v1"
TERMINAL = ("completed", "error", "skipped")


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode(parser)
    for name in ("bundle", "queue-db", "state-root"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--model-runtime", type=Path)
    parser.add_argument("--gateway-config", type=Path, default=Path("/home/ider/.config/opencode/opencode.jsonc"))
    parser.add_argument("--completed-history", type=Path, action="extend", nargs="+", default=[])
    parser.add_argument("--chunk-size", type=int, default=20)
    parser.add_argument("--max-chunks", type=int, default=1)
    parser.add_argument("--offset", type=int, default=0, help="first eligible seed position (zero based)")
    parser.add_argument("--concurrency", type=int, choices=(1,), default=1, help="exclusive batch ledger")
    return parser.parse_args(argv)


def live_environment(args):
    require(args.model_runtime, "missing model runtime")
    runtime = direct(args.model_runtime)
    index = direct(runtime / "index/model-index.sqlite")
    identity = direct(runtime / "identity").read_text().strip()
    require(index.is_file() and re.fullmatch("[0-9a-f]{32}", identity), "model runtime")
    with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True)) as db:
        require(db.execute("SELECT id FROM index_identity").fetchall() == [(identity,)], "index identity")
    config = direct(args.gateway_config)
    with config.open("rb") as file:
        info = os.fstat(file.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and not info.st_mode & 0o077 and info.st_size <= 65536, "private gateway file")
        data = decode(file.read(65536))
    # integration-src's gateway takes the URL/host/key triple, unlike the wiki release.
    provider = data["provider"]["newapi"]
    options = provider["options"]
    require(data["model"] == data["small_model"] == "newapi/" + gateway.MODEL
            and data["enabled_providers"] == ["newapi"] and provider["npm"] == "@ai-sdk/openai-compatible"
            and set(options) == {"baseURL", "apiKey"} and options["baseURL"] == NEW_API
            and isinstance(options["apiKey"], str) and options["apiKey"].strip(), "gateway provider")
    return dict(UNIRANK_MODEL_INDEX=index, UNIRANK_MODEL_INDEX_ID=identity, UNIRANK_HARNESS_LIVE="1",
                RESEARCH_GATEWAY_CONFIG=config, RESEARCH_GATEWAY_URL=NEW_API,
                RESEARCH_GATEWAY_HOST="192.168.1.220", RESEARCH_GATEWAY_KEY=options["apiKey"])


def stored(root, qid):
    for name in ("runs", "resolutions", "metered"):
        direct(root / name / (qid + ".json"))
    for name in ("manifest", "receipt", "packet"):
        direct(root / "jobs" / qid / "attempts/0001" / (name + ".json"))
    record = inference.stored(root, qid)
    if record:
        require(record["spec"]["qid"] == qid and record["key"] == digest(record["spec"]), "receipt drift")
    return record


def completed_history(paths: list[Path], ids: list[str]) -> tuple[set[str], dict]:
    done: set[str] = set()
    directories = []
    for path in paths:
        root = direct(path)
        runs = direct(root / "runs")
        require(runs.is_dir(), "history runs")
        states = Counter()
        for file in sorted(runs.glob("*.json")):
            qid = file.stem
            require(re.fullmatch(r"Q[1-9][0-9]*", qid), "history identifier")
            rec = stored(root, qid)
            ex = rec["execution"]
            if ex.get("simulated", False) is not False:
                continue
            require(ex["state"] in TERMINAL, "history needs reconciliation")
            states[ex["state"]] += 1
            done.add(qid)
        directories.append(dict(path=str(root), count=sum(states.values()), states=dict(states)))
    report = dict(directories=directories, union=len(done), pool=len(ids), intersection=len(done.intersection(ids)))
    return done, report


def source_plan(plan):
    # The packaged LOOKUPS belongs to first20. Use only pinned names and the built-in
    # official website and discovery routes. No hand-curated extra URLs for new slices.
    entities = []
    for row in plan["schools"]:
        name = next((s for s in row["aliases"] if not acquire.EXCLUDE.search(s)), row["qid"])
        entities.append(dict(qid=row["qid"], language=row["language"],
                             scope="unit" if row["subjectCheck"] == "unit" else "institution",
                             aliasQuery=f'"{name[:180]}" enrollment financial report', sources=[]))
    return sources.validate_sources(plan, dict(version="pool-web/1", selectionSha256=plan["selectionSha256"],
                                               entities=entities))


def persist(path, data):
    if direct(path).exists():
        require(decode(path.read_bytes()) == data, "frozen data changed")
    else:
        save_json(path, data)


def seal_school(root, plan, row, lookup, *, replay):
    qid = row["qid"]
    link = lookup["entities"][row["position"] - 1]
    direct(root / "web" / qid)
    direct(root / "recovery" / qid)
    target = direct(root / "packets" / (qid + ".json"))
    with acquire.web_store(root, row) as db:
        if not replay:
            first = [acquire.acquire(root, plan, db, row, route) for route in acquire.website_plan(row)]
            for route in acquire.link_plan(row, first):
                acquire.acquire(root, plan, db, row, route)
            for route in sources.extra_steps(row, link, sources.first_steps(root, row)):
                acquire.acquire(root, plan, db, row, route)
        receipts = evidence.plans(root, plan, row, link)
        packet = evidence.packet(root, db, row, link, receipts)
    doc = dict(**packet, sourcePlan=digest(lookup), sources=digest(receipts), selection=plan["selectionSha256"],
               metrics=digest(evidence.METRICS), rules=evidence.RULES)
    freeze.bound(root, row, doc, [freeze.project_step(row, p) for p in receipts])
    persist(target, doc)
    return doc


def invoices(execution: dict) -> list[str]:
    url, key = gateway.endpoint("RESEARCH")
    require(url == NEW_API, "unexpected endpoint")
    wanted = {r["id_sha256"] for r in execution["requests"]}
    for delay in (0, 2, 5):
        if delay:
            time.sleep(delay)
        response = httpx.get(url.removesuffix("/v1") + "/api/log/token", trust_env=False, timeout=15,
                             headers={"Authorization": "Bearer " + key})
        response.raise_for_status()
        logs = response.json()
        require(logs["success"] is True and isinstance(logs["data"], list), "gateway logs")
        records = []
        for item in logs["data"]:
            identifier = digest(item.get("request_id", "").encode())
            if identifier in wanted:
                require(item["model_name"] == gateway.MODEL and item["is_stream"] is False
                        and item["type"] == 2, "gateway log mismatch")
                records.append("|".join([identifier, "2", str(item["prompt_tokens"]), str(item["completion_tokens"]),
                                         str(item["quota"]), str(item["use_time"]), ""]))
        if len(records) >= len(wanted):
            checked_meter(execution, records)
            return records
    raise TimeoutError("invoice pending")


def run_school(root: Path, plan: dict, row: dict, lookup: dict, seen: set[str]) -> dict:
    qid = row["qid"]
    prior = stored(root, qid)
    doc = seal_school(root, plan, row, lookup, replay=bool(prior))
    text, spec = inference.specification(row, doc)
    if not prior:
        # infer/selected/probe close over first20. execute is the locked live API
        # accepting an explicit verified cohort, evidence packet and specification.
        inference.execute(root, plan, doc, text, spec, live=True)
    rec = prior or stored(root, qid)
    require(rec and rec["spec"] == spec, "receipt binding")
    ex = rec["execution"]
    require(ex["simulated"] is False, "simulated execution")
    if ex["state"] == inference.UNKNOWN:
        return dict(state="error", reason="execution_unknown", pending=True)
    require(ex["state"] in TERMINAL, "unresolved execution")
    requests = ex.get("requests", [])
    require(ex["state"] != "completed" or requests, "missing gateway requests")
    proof = {}
    if requests:
        proof = inference.settlement(root, qid, rec)
        if not proof:
            claim = inference.model_claim(root, spec, doc["packet"], live=True)
            try:
                records = claim.proof() or invoices(ex)
            except (TimeoutError, httpx.HTTPError):
                return dict(state="error", reason="invoice-pending", pending=True, calls=len(requests))
            inference.commit_meter(root, rec, records, packet=doc["packet"])
            proof = inference.settlement(root, qid, rec)
        require(proof and not seen.intersection(proof), "missing or duplicate settlement")
        seen.update(proof)
    result = dict(state=ex["state"], reused=bool(prior), calls=len(requests),
                  tokens=sum(r["tokens"]["total"] for r in requests), settled=len(proof),
                  rows=len(ex.get("result", {}).get("rows", [])))
    if ex.get("reason"):
        reason = ex["reason"]
        result["reason"] = reason if re.fullmatch(r"[a-z][a-z.-]{1,60}", reason) else "redacted"
    return result


@contextmanager
def monitored(root):
    ledger = Store(root / "model-ledger", {})
    with closing(ledger.db), status.heartbeat(ledger):
        yield


def execute_batch(root: Path, plan: dict) -> dict:
    for name in ("stage.lock", "jobs", "web", "model-ledger/research.db", "restrictions",
                 "checks/runtime.json", "recovery", "web-ledger", "incident-log"):
        direct(root / name)
    with acquire.exclusive(root), monitored(root):
        lookup = source_plan(plan)
        persist(root / "source-plan.json", lookup)
        agent.skill()
        persist(root / "checks/runtime.json", dict(agent.environment(), skill_sha256=inference.SKILL, gateway=0))
        results = []
        seen: set[str] = set()
        prefix = 0
        blocked = False
        for row in plan["schools"]:
            start = time.monotonic()
            try:
                if blocked:
                    outcome = dict(state="skipped", reason="awaiting-reconciliation")
                else:
                    with incidents.capture(root, "harness", "research-live", subject=row["qid"]):
                        outcome = run_school(root, plan, row, lookup, seen)
                    blocked = outcome.get("pending", False)
                    if not blocked and prefix == len(results):
                        prefix += 1
            except Exception as exc:
                # An interrupted dispatch or a rejected invoice must be reconciled
                # before reserve() can admit another school in this ledger.
                blocked = (root / "jobs" / row["qid"] / "attempts").exists()
                outcome = dict(state="error", reason=type(exc).__name__, pending=blocked)
            results.append(dict(qid=row["qid"], seconds=round(time.monotonic()-start, 3), **outcome))
        counts = Counter(r["state"] for r in results)
        return dict(schools=results, counts={state: counts[state] for state in TERMINAL},
                    settled_prefix=prefix, pending=blocked)


def pending(args, bundle, ids, excluded, chunks):
    reserved = set()
    resume = []
    for batch in sorted(chunks.glob("chunk-*")):
        direct(batch / "selection.json")
        plan = selection.pin(direct(batch))
        start = plan.get("offset", 0)
        size = plan.get("size", selection.FIRST)
        qids = [r["qid"] for r in plan["schools"]]
        require(batch.name == chunk_name(start, size) and plan["release"] == bundle[0].name
                and plan["file"] == bundle[2]["file"] and qids == ids[start:start+size]
                and not reserved.intersection(qids), "batch drift")
        reserved.update(qids)
        summary = direct(batch / "runner.json")
        if summary.exists():
            saved = decode(summary.read_bytes())
            require(saved["selectionSha256"] == plan["selectionSha256"], "summary drift")
            if not saved.get("pending"):
                continue
        require(not excluded.intersection(qids), "history overlaps unfinished batch")
        resume.append((start, size))
    yield from resume
    yield from selection.remaining_pool_chunks(bundle, excluded | reserved | set(ids[:args.offset]), args.chunk_size)


def schedule(args):
    root, queue, bundle_path = map(direct, (args.state_root, args.queue_db, args.bundle))
    require(args.chunk_size > 0 and args.max_chunks > 0 and args.offset >= 0, "invalid limits")
    require(queue.is_file() and bundle_path.is_dir(), "missing inputs")
    with locked(root, args.apply), environment(RESEARCH_QUEUE=queue, UNIRANK_SEED_BUNDLE=bundle_path):
        bundle = selection.read_seed_bundle()
        ids = list(selection.seed_records(bundle))
        preflight(queue, ids)
        excluded, history = completed_history(args.completed_history, ids)
        chunks = direct(root / "chunks")
        results = []
        with environment(**(live_environment(args) if args.apply else {})):
            if args.apply:
                gateway.endpoint("RESEARCH")
            for offset, size in islice(pending(args, bundle, ids, excluded, chunks), args.max_chunks):
                batch = direct(chunks / chunk_name(offset, size))
                start = time.monotonic()
                if args.apply:
                    direct(batch / "selection.json")
                    plan = selection.pin(batch, verify=True, offset=offset, size=size)
                else:
                    plan = selection.validate(selection.make_plan(offset=offset, size=size))
                qids = [r["qid"] for r in plan["schools"]]
                require(qids == ids[offset:offset+size] and plan["release"] == bundle[0].name
                        and plan["file"] == bundle[2]["file"], "selection changed")
                item = dict(offset=offset, size=size, qids=qids, path=str(batch),
                            selectionSha256=plan["selectionSha256"])
                if args.apply:
                    item.update(execute_batch(batch, plan), seconds=round(time.monotonic()-start, 3))
                    save_json(direct(batch / "runner.json"), item)
                results.append(item)
                if item.get("pending"):
                    break
        return dict(mode="apply" if args.apply else "dry-run", history=history, batches=results)


def main(argv=None):
    os.umask(0o077)
    args = parse(argv)
    try:
        result = schedule(args)
    except BlockingIOError:
        result = dict(state="skipped", reason="locked")
    except Exception as exc:
        print(json.dumps(dict(state="error", reason=type(exc).__name__)))
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
