"""Offline comparison with the sealed pilot. No model, fetch, metrics or in-place migration."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator
from backend.pipelines.wiki.live.verify import no_network
from backend.pipelines.wiki.pilot.audit import audit, read, require, sha
from backend.pipelines.wiki.pilot.verify import tags
from backend.pipelines.wiki.live_tags import PROJECTS, chinese_membership, chinese_subject, unresolved_it
from backend.pipelines.wiki.pipeline import write_json
from backend.pipelines.wiki.tags import aggregate, query
from backend.pipelines.wiki.validate import read_jsonl


def validate_reports(before, after, refs):
    legacy = Draft202012Validator(json.loads(read(refs/"afd83f7.json")))
    tom = Draft202012Validator(json.loads(read(refs/"f74df60.json")))
    local = Draft202012Validator(json.loads(read("schemas/tag-output.schema.json")))
    legacy.validate(before)
    local.validate(after)
    tom.validate(after)
    require(local.schema == tom.schema, "schema drift")
    require(after["vocabulary"] == json.loads(read(refs/"tom-report.json"))["vocabulary"], "vocabulary drift")
    # The old schema closes vocabulary. Project only these two additive metadata fields.
    projected = deepcopy(after)
    for key in ("period_forms", "integration_vocabulary"):
        projected["vocabulary"].pop(key)
    legacy.validate(projected)
    require(projected["vocabulary"] == before["vocabulary"], "legacy vocabulary changed")
    require(not legacy.is_valid(after) and not tom.is_valid(before), "expected incompatible vocabulary shapes")


def compare(before, after):
    require(len(before) == len(after) == 93, "incomplete")
    require(len({(r["qid"], r["label"]) for r in before}) == 93, "duplicate key")
    changes = []
    for old, new in zip(before, after, strict=True):
        require(old["record_id"] == new["record_id"] and new["period"]["verified"] is False
                and not new["fixture"], "unexpected key, period or fixture")
        if old == new:
            continue
        label = new["label"]
        require(label in PROJECTS and (old["decision"], old["evidence_state"]) == ("conflict", "review")
                and (new["decision"], new["evidence_state"]) == ("supported", "dual_source"), "unexpected change")
        [wd] = new["wikidata_evidence"]
        [claim] = wd["claims"]
        require(wd["asserted"] and wd["property"] == "P1416" and claim["object"] == wd["object"]
                and claim["claim_id"].startswith(new["qid"] + "$"), "unbound claim")
        restored = deepcopy(new)
        restored.update(decision=old["decision"], evidence_state=old["evidence_state"])
        [wiki] = restored["wikipedia_evidence"]
        [previous] = old["wikipedia_evidence"]
        require(wiki["status"] == "positive" and previous["status"] == "conflict", "bad summary")
        wiki["status"] = previous["status"]
        refs = []
        for old_ev, ev in zip(previous["evidence"], wiki["evidence"], strict=True):
            if ev["status"] == "positive":
                require(ev["language"] == "zh" and chinese_subject(ev["title"], ev["quote"])
                        and chinese_membership(label, ev["quote"]), "missing direct Chinese statement")
                reason = "exact_title" if ev["quote"].startswith(ev["title"]) else "roundtrip_title"
            elif ev["status"] == "ambiguous":
                require(unresolved_it(ev, label) and old_ev == ev, "unexpected unresolved subject")
                reason = "unresolved_it"
            else:
                require(ev["status"] == "mention" and old_ev == ev, "mention changed")
                reason = "mention"
            refs.append(dict(language=ev["language"], revision=ev["revision_id"], offset=ev["offset"],
                             quote_sha256=sha(ev["quote"]), before=old_ev["status"], after=ev["status"], reason=reason))
            ev["status"] = old_ev["status"]
        require(restored == old, "source payload or non-verdict field changed")
        changes.append(dict(record_id=new["record_id"], qid=new["qid"], label=label, claim=claim["claim_id"],
                            target=wd["object"], before=[old["decision"], old["evidence_state"]],
                            after=[new["decision"], new["evidence_state"]], sentences=refs))
    require(len(changes) == 6 and sum(r["reason"] == "roundtrip_title" for c in changes
                                    for r in c["sentences"]) == 2, "unexpected delta")
    return changes


def main():
    sys.addaudithook(no_network)
    baseline, run, refs = Path("baseline"), Path("run"), Path("refs")
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    proof = json.loads(read(baseline/"proof.json"))
    require(sha(read(baseline/"tag-records.jsonl")) == proof["tag_sha256"] and
            sha(read(baseline/"bindings.json")) == proof["binding_sha256"], "baseline changed")
    tags(run, out)
    with TemporaryDirectory() as tmp:
        again = Path(tmp)
        tags(run, again)
        for name in ("tag-records.jsonl", "tag-report.json", "tag-query.json"):
            require((out/name).read_bytes() == (again/name).read_bytes(), "unstable replay")
        before, after = [read_jsonl(p/"tag-records.jsonl") for p in (baseline, out)]
        original, reviewed = [json.loads(read(p/"tag-report.json")) for p in (baseline, out)]
        validate_reports(original, reviewed, refs)
        for report, rows in [(original, before), (reviewed, after)]:
            require(aggregate(report["cases"]) == rows, "report mismatch")
        changes = compare(before, after)
        calls = audit(json.loads(read("pilot/input.json")), run, after, again)
        require(read(again/"bindings.json") == read(baseline/"bindings.json"), "quotation bindings changed")
        for row in after:
            require(query(out, row["qid"], row["label"]) == [row], "query mismatch")
    write_json(out/"changes.json", changes)
    summary = dict(before=original["real"], after=reviewed["real"], changes=len(changes),
                   identical_records=len(after)-len(changes), offline_replays=2, identical_files=3,
                   checked_queries=len(after), cached_calls_verified=len(calls),
                   bindings_unchanged=True, binding_sha256=proof["binding_sha256"],
                   schemas=["local", "f74df60", "afd83f7 (metadata projection only)"],
                   old_sha256=proof["tag_sha256"], new_sha256=sha(read(out/"tag-records.jsonl")),
                   report_sha256=sha(read(out/"tag-report.json")))
    write_json(out/"review.json", summary)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
