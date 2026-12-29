"""Create the private pilot outputs and independently replay them with networking disabled."""
import csv
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from backend.pipelines.wiki.live.verify import cmd, no_network
from backend.pipelines.wiki.pilot.audit import read, sha, require, audit
from backend.pipelines.wiki.cli import snapshot
from backend.pipelines.wiki.pipeline import write_json
from backend.pipelines.wiki.tags import query
from backend.pipelines.wiki.validate import read_jsonl, validate_output

LABELS = ["ivy_league", "project_985", "project_211"]


def compare(rows, schools, output):
    references = json.loads(read("pilot/references.json"))["matches"]
    all_rows = []
    for school in schools:
        qid = school["qid"]
        record = dict(qid=qid, school=school["school"], cohort=school["cohort"])
        for label in LABELS:
            [row] = [r for r in rows if r["qid"] == qid and r["label"] == label]
            require(not row["fixture"] and row["period"]["verified"] is False, "bad tag period or fixture")
            state = row["evidence_state"]
            require({"unknown": "unknown", "single_source": "supported", "dual_source": "supported",
                     "review": "conflict"}[state] == row["decision"], "invalid state")
            record[label] = row["decision"] + "/" + state
            record[label + "_reference"] = "listed" if qid in references[label] else ""
        all_rows.append(record)
    with (output/"schools.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(all_rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(all_rows)
    result = {}
    for cohort in ("item95", "control"):
        ids = {s["qid"] for s in schools if s["cohort"] == cohort}
        group = [r for r in rows if r["qid"] in ids]
        result[cohort] = dict(schools=len(ids), rows=len(group),
                              decisions=dict(Counter(r["decision"] for r in group)),
                              evidence_states=dict(Counter(r["evidence_state"] for r in group)),
                              by_label={k: dict(Counter(r["evidence_state"] for r in group if r["label"] == k))
                                        for k in LABELS},
                              reference_matches=sum(r["qid"] in references[r["label"]] for r in group),
                              listed_but_unresolved=[r["record_id"] for r in group
                                                     if r["qid"] in references[r["label"]] and r["decision"] != "supported"],
                              supported_not_listed=[r["record_id"] for r in group
                                                    if r["qid"] not in references[r["label"]] and r["decision"] == "supported"])
    return result


def tags(run, out):
    cmd("tags", "--enabled", "--live-run", run, "--snapshot", "pilot/snapshot.json", "--offline", "--out", out)


def main():
    sys.addaudithook(no_network)
    root = Path("run")
    output = Path("result")
    output.mkdir(exist_ok=True)
    batch = json.loads(read("input.json"))
    schools = json.loads(read("pilot/roster.json"))
    require([r["qid"] for r in batch["items"]] == [s["qid"] for s in schools], "incomplete roster")
    require(len(schools) == 31 and sum(len(i["revisions"]) for i in batch["items"]) == 39, "page count")
    require(not list(Path("isolated").glob("*.json")), "review isolated page subjects")
    cmd("run", "--adapter", "http", "--extractor", "harness", "--input", "input.json",
        "--out", root, "--no-resume")
    validation = validate_output(root)
    require(validation["ok"], "failed output schema")
    tags(root, output)
    rows = read_jsonl(output / "tag-records.jsonl")
    require(len(rows) == 93, "missing tags")
    calls = audit(batch, root, rows, output)
    coverage = compare(rows, schools, output)
    for row in rows:
        require(query(output, row["qid"], row["label"]) == [row], "query mismatch")
    for label in LABELS:
        require(len(query(output, label=label)) == 31, "label count")
    for school in schools:
        require(len(query(output, qid=school["qid"])) == 3, "school count")
    with TemporaryDirectory() as tmp:
        replay, lab = Path(tmp)/"replay", Path(tmp)/"labels"
        cmd("replay", "--source-cache", root/"cache", "--out", replay, "--input", "input.json")
        cmd("idempotency", "--a", root, "--b", replay)
        tags(replay, lab)
        for name in ("tag-records.jsonl", "tag-report.json", "tag-query.json"):
            require((output/name).read_bytes() == (lab/name).read_bytes(), "tag replay differs")
    proof = dict(coverage=coverage, queries_checked=127, offline_replay=True, tag_files_identical=3,
                 validated=validation, manifest=json.loads(read(root/"manifest.json")),
                 files_compared=len(snapshot(root)), calls_verified=len(calls),
                 tag_sha256=sha(read(output/"tag-records.jsonl")),
                 binding_sha256=sha(read(output/"bindings.json")))
    write_json(output/"proof.json", proof)
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    main()
