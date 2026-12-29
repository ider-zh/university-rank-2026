"""Rebind every selected quote to a checked page and a specific local model call."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from backend.pipelines.wiki.pilot.extract import pages_for
from backend.pipelines.wiki.adapters import PINNED_MODEL
from backend.pipelines.wiki.live_tags import candidates
from backend.pipelines.wiki.tags import load_dictionary
from backend.pipelines.wiki.validate import read_jsonl
from backend.pipelines.wiki.pipeline import write_json


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return Path(path).read_text(encoding="utf-8")


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def text_receipt(meta, seen=None):
    # A verified session export is not a CLI text event.
    mode = meta["retrieval"]
    require(mode in {"cli_text_checked", "text_event_recorded_export_verified",
                     "session_export_recovered"}, "unverified retrieval")
    present = mode != "session_export_recovered"
    require((seen is None or seen == present) and meta.get("cli_text_seen", present) is present
            and meta.get("export_text_verified", True) is True, "wrong text provenance")
    return dict(cli_text_seen=present, export_text_verified=True)


def verify_call(kind, binding, cache, history):
    matches = [(path, data) for path in (cache / kind).glob("*.json")
               if (data := json.loads(read(path)))["pages"] == binding]
    require(len(matches) == 1, "non-unique model selection")
    path, data = matches[0]
    require(path.stem == data["key"] and data["model"] == PINNED_MODEL, "wrong model")
    meta = data.get("provenance") or json.loads(read(history / path.name))
    require(meta["answer_sha256"] == sha(json.dumps({kind: data["selections"]}, sort_keys=True)),
            "unverified answer")
    if meta["retrieval"] == "harness":
        require("cli_events" not in data and len(meta["request_id"]) == 64, "invalid harness receipt")
        return dict(meta, kind=kind, request_sha256=path.stem)
    require((meta["retrieval"] == "session_export_recovered") == ("text" not in data["cli_events"]),
            "CLI text evidence mismatch")
    require(meta["ended_ms"] >= meta["started_ms"] and len(meta["call_id"]) == 64, "bad call binding")
    return {**meta, "kind": kind, "request_sha256": path.stem,
                **text_receipt(meta, "text" in data["cli_events"])}


def bind_quote(page, quote, offset, call):
    require(quote and offset >= 0 and page["body"].startswith(quote, offset), "verbatim mismatch")
    return dict(lang=page["language"], pageid=page["page_id"], revision=page["revision_id"],
                body_sha256=page["body_sha256"], quote_sha256=sha(quote), offset=offset, length=len(quote),
                call_id=call["call_id"], retrieval=call["retrieval"])


def audit(batch, run, tags, output, historical=False):
    records = read_jsonl(run / "records.jsonl")
    evidence = {r["id"]: r for r in records if r["kind"] == "Evidence"}
    checked = []
    page_proofs = []
    calls = {}
    dictionary = load_dictionary("fixtures/tags/label-dictionary.json")
    for item in batch["items"]:
        qid = item["qid"]
        if historical:
            from backend.pipelines.wiki.live_tags import pages_for as historical_pages
            pages = historical_pages(run, qid)
        else:
            pages = pages_for(item, run / "cache")
        by_lang = {p["language"]: p for p in pages}
        binding = [[p["language"], p["title"], p["revision_id"], p["body_sha256"]] for p in pages]
        for p in pages:
            page_proofs.append({k: p[k] for k in ("qid", "language", "title", "revision_id", "page_id",
                                                 "revision_timestamp", "retrieved_at", "body_sha256")})
        model = {}
        for kind in ("facts", "tags"):
            if kind == "tags" and not candidates(pages, dictionary["labels"]):
                continue
            call = verify_call(kind, binding, run/"cache", Path("verified-history"))
            require(call["call_id"] not in calls, "reused model identity")
            model[kind] = call
            calls[call["call_id"]] = dict(call, qid=qid)
        for obs in records:
            if obs["kind"] != "Observation" or obs["entity_id"] != "uni." + qid:
                continue
            ev = evidence[obs["evidence_ids"][0]]
            page = by_lang[ev["language"]]
            require(ev["sha256"] == page["body_sha256"] and ev["revision_id"] == page["revision_id"]
                    and ev["page_id"] == page["page_id"], "wrong fact revision")
            quote = ev["excerpt"]
            bound = bind_quote(page, quote, page["body"].index(quote), model["facts"])
            require(any(v["kind"] == "Review" and v["candidate_id"] == obs["id"] and v["verdict"] == "hold"
                        for v in records), "not held")
            checked.append(dict(qid=qid, record=obs["id"], **bound))
        for row in tags:
            if row["qid"] != qid:
                continue
            for channel in row["wikipedia_evidence"]:
                for ev in channel["evidence"]:
                    page = by_lang[ev["language"]]
                    require(ev["subject"] == qid and ev["title"] == page["title"]
                            and ev["sha256"] == page["body_sha256"]
                            and ev["page_id"] == page["page_id"] and ev["revision_id"] == page["revision_id"],
                            "wrong tag revision")
                    bound = bind_quote(page, ev["quote"], ev["offset"], model["tags"])
                    checked.append(dict(qid=qid, record=row["record_id"], **bound))
    write_json(output/"bindings.json", dict(pages=page_proofs, excerpts=checked, calls=list(calls.values()),
                                            retrieval=dict(Counter(c["retrieval"] for c in calls.values()))))
    return list(calls.values())
