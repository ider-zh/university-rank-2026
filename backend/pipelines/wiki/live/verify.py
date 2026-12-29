"""Run from the wiki package after 'accept' and 'labels'. Fails closed on mismatches."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

from backend.pipelines.wiki.cli import build_parser, snapshot
from backend.pipelines.wiki.live_tags import load_snapshot
from backend.pipelines.wiki.validate import read_jsonl, validate_output

SOURCE = Path("accept")
LABELS = Path("labels")
EXPECTED = {"POS-IVY-HARVARD-01": "dual_source", "POS-985-PKU-01": "dual_source",
            "POS-211-PKU-02": "dual_source", "NEG-IVY-MIT-01": "unknown",
            "UNK-IVY-TSINGHUA-01": "unknown"}


def check(value, detail):
    if not value:
        raise ValueError(detail)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def cmd(*argv):
    args = build_parser().parse_args(list(map(str, argv)))
    with contextlib.redirect_stdout(io.StringIO()):
        check(args.func(args) == 0, argv[0])


def no_network(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen", "os.system"}:
        raise RuntimeError("network or process during replay")


def verify():
    sys.addaudithook(no_network)
    source = validate_output(SOURCE)
    check(source["ok"] and not source["errors"], "Wikipedia validation")
    manifest = read(SOURCE / "manifest.json")
    check(manifest["adapter_versions"]["wikipedia"] == "http-220-content-v2", "fixture contamination")
    projection = load_snapshot("live/snapshot.json")
    gateway = read(SOURCE / "gateway.json")
    check(sum(row[1] == 200 for row in gateway) == 13 and all(row[1] in (200, 429) for row in gateway),
          "use a cold 227 run")
    with TemporaryDirectory() as tmp:
        warm, replay, lab = (Path(tmp) / n for n in ("warm", "replay", "labels"))
        shutil.copytree(SOURCE / "cache", warm / "cache")
        cmd("run", "--input", "live/input.json", "--adapter", "http", "--extractor", "harness",
            "--out", warm, "--no-resume")
        check(read(warm / "gateway.json") == [], "warm run used gate")
        check(read(warm / "manifest.json")["cache_hits"] == 8, "incomplete warm cache")
        cmd("replay", "--input", "live/input.json", "--source-cache", SOURCE / "cache", "--out", replay)
        for run in (warm, replay):
            cmd("idempotency", "--a", SOURCE, "--b", run)
        cmd("tags", "--enabled", "--live-run", replay, "--out", lab, "--offline")
        for name in ("tag-records.jsonl", "tag-report.json", "tag-query.json"):
            check((lab / name).read_bytes() == (LABELS / name).read_bytes(), "label replay")
    records = read_jsonl(SOURCE / "records.jsonl")
    evidence = {r["id"]: r for r in records if r["kind"] == "Evidence"}
    pages = {}
    for file in sorted((SOURCE / "cache/wikipedia").glob("*/*.json")):
        p = read(file)
        pages[p["qid"], p["language"]] = p
    check(len(pages) == 8, "page count")
    facts = []
    for r in records:
        if r["kind"] == "Observation":
            ev = evidence[r["evidence_ids"][0]]
            qid = r["entity_id"].split(".")[-1]
            check(ev["excerpt"] in pages[qid, ev["language"]]["wikitext"], "fact subject")
            check(any(v["kind"] == "Review" and v["candidate_id"] == r["id"] and v["verdict"] == "hold"
                      for v in records), "unreviewed observation")
            facts.append(dict(qid=qid, metric=r["metric"], value=r["value"], year=r["period"]["year"],
                              excerpt=ev["excerpt"], uri=ev["uri"]))
    check(len(facts) == 6, "unexpected fact count")
    report = read(LABELS / "tag-report.json")
    check(report["fixture"]["count"] == 0 and report["total"] == 15, "tag population")
    cases = {}
    additional = {}
    for r in report["cases"]:
        qid = r["qid"]
        wd = r["wikidata"]
        check(wd["snapshot_verified"] and wd["lastrevid"] == projection["entities"][qid]["lastrevid"],
              "snapshot version")
        keep = []
        for ev in r["wikipedia"]["evidence"]:
            p = pages[qid, ev["language"]]
            check(ev["subject"] == qid and ev["title"] == p["title"] and ev["page_id"] == p["page_id"]
                  and ev["revision_id"] == p["revision_id"] and ev["sha256"] == p["body_sha256"]
                  and p["wikitext"].startswith(ev["quote"], ev["offset"]), "tag quote binding")
            if ev["status"] != "mention" or r["evidence_state"] == "unknown":
                keep.append({k: ev[k] for k in ("language", "status", "quote", "offset", "uri")})
        if r["case_id"] in EXPECTED:
            cases[r["case_id"]] = dict(qid=qid, label=r["stable_id"], status=r["evidence_state"],
                                      wikidata=wd, quotes=keep, period_verified=r["period_verified"],
                                      revisions=r["wikipedia"]["checked_revisions"])
        else:
            additional[r["case_id"]] = r["evidence_state"]
    check({k: v["status"] for k, v in cases.items()} == EXPECTED, "item 103")
    events = {}
    for kind in ("facts", "tags"):
        events[kind] = {read(f)["pages"][0][1]: read(f).get("cli_events")
                        for f in sorted((SOURCE / "cache" / kind).glob("*.json"))}
    return dict(validation=source, manifest=read(SOURCE / "manifest.json"),
                idempotent_files=sorted(snapshot(SOURCE)), replay_network_and_processes_blocked=True,
                warm_page_hits=8, warm_gate_requests=0, gateway=gateway, opencode_events={k: {q: v for q, v in values.items() if v is not None}
                for k, values in events.items()},
                pages=[{k: p[k] for k in ("qid", "language", "title", "page_id", "revision_id",
                                          "revision_timestamp", "retrieved_at", "body_sha256")}
                       for p in pages.values()], observations=facts, item103=cases, additional=additional,
                labels_replay_identical=True,
                tag_records_sha256=hashlib.sha256((LABELS / "tag-records.jsonl").read_bytes()).hexdigest())


if __name__ == "__main__":
    print(json.dumps(verify(), ensure_ascii=False, indent=2, sort_keys=True))
