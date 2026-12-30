"""Replay archived scores against an explicit offline pool, without publishing."""
import argparse
import os
import re
from collections import Counter
from pathlib import Path

from backend.pipelines.graph.seed_pipeline_common import file_sha
from . import catalog, institution_eligibility as gate, offline
from .rosters.build import pack
from .rosters.roster_client import require


def compare(before, after, decisions):
    old = {r["entity_id"]: r["siteRank"] for r in before}
    new = {r["entity_id"]: r["siteRank"] for r in after}
    return [dict(qid=q, before=old.get(q), after=new.get(q),
                 reason=decisions[q]["result"] if q in decisions else "outside-pool")
            for q in sorted(old.keys() | new.keys()) if old.get(q) != new.get(q)]


def evaluate(pool, groups, oa, candidates):
    legacy = catalog.admit(groups, oa, candidates)
    admitted = {row["id"]: row for row in legacy.decisions}
    before = gate.assign_site_ranks(legacy.eligible)
    decisions, eligible = {}, []
    for q, school in pool.items():
        old = admitted.get(q)
        source = catalog.profile(q, oa, candidates)
        status = school["status"]
        quality = gate.institution_quality(source)
        score = "missing" if q not in groups else "valid" if old else "conflicting-or-invalid"
        if status == "send":
            if score != "valid":
                status = score + "-scores"
            elif old["status"] != "eligible" and old["reason"] != "insufficient-higher-education-evidence":
                status = "identity-conflict"
            elif not all(quality.values()):
                status = "profile-gaps"
            else:
                status = "qualified"
                eligible.append(min(groups[q], key=lambda row: row["rank"]))
        decisions[q] = dict(qid=q, poolStatus=school["status"], reason=school["reason"],
                            result=status, score=score, quality=quality, legacy=old)
    after = gate.assign_site_ranks(eligible)
    for row in after:
        decisions[row["entity_id"]]["result"] = "selected"
    changes = compare(before, after, decisions)
    counts = dict(legacy=dict(entities=len(groups), validScores=len(admitted),
                              admitted=sum(r["status"] == "eligible" for r in admitted.values()),
                              quality=len(legacy.eligible), selected=len(before)),
                  pool=len(pool), send=sum(r["status"] == "send" for r in pool.values()),
                  scored=sum(q in groups for q in pool), outside=len(groups.keys() - pool.keys()),
                  sentWithValidScores=sum(r["poolStatus"] == "send" and r["score"] == "valid"
                                          for r in decisions.values()),
                  coverage=Counter(r["score"] for r in decisions.values()),
                  results=Counter(r["result"] for r in decisions.values()),
                  quality=len(eligible), selected=len(after),
                  added=sum(r["before"] is None for r in changes),
                  removed=sum(r["after"] is None for r in changes),
                  moved=sum(None not in (r["before"], r["after"]) for r in changes))
    return before, after, decisions, changes, counts


def run(pool, dist, snapshot, output):
    require(re.fullmatch("[0-9]{8}", snapshot), "invalid score snapshot")
    with offline.stage(output) as tmp:
        manifest_sha, schools = offline.load_pool(pool)
        paths = [dist / f"university_{part}_{snapshot}.parquet"
                 for part in ("final_scores", "link_openalex", "candidate_data_union")]
        inputs = dict(pool=manifest_sha, snapshot=snapshot, scores={p.name: file_sha(p) for p in paths},
                      rules={Path(p).name: file_sha(p) for p in (catalog.__file__, gate.__file__, __file__)})
        height, groups, oa, candidates = catalog.read_sources(dist, snapshot)
        require(groups and all(file_sha(p) == inputs["scores"][p.name] for p in paths), "changed or empty scores")
        before, after, decisions, changes, counts = evaluate(schools, groups, oa, candidates)
        counts["legacy"]["rows"] = height
        offline.write_rows(tmp / "decisions.jsonl", decisions.values())
        for name, data in (("legacy", before), ("ranking", after), ("changes", changes)):
            (tmp / (name + ".json")).write_bytes(pack(data))
        offline.finish(tmp, inputs, schools, counts)
    print(pack(counts).decode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pool", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--snapshot", default=catalog.SNAPSHOT)
    args = parser.parse_args()
    run(args.pool, Path(os.environ["UNIRANK_DIST"]), args.snapshot, args.output)
