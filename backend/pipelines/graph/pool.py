"""Build an offline institution pool for one explicit Beijing day."""
import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import duckdb

from backend.ranking import institution_eligibility as gate, lifecycle, offline
from backend.ranking.rosters.build import pack
from backend.ranking.rosters.roster_client import QID, decode, digest, require
from . import evidence, project
from .seed_pipeline_common import bind_source, file_sha

VENDORS = dict(zip(("P5586", "P5584", "P5242"), gate.RANKING_ID_FIELDS, strict=True))
UNIT = re.compile(r"\b(department|faculty|branch|campus|constituent college)\b|院系|校区|校區|分校", re.I)


def disposition(schedule, identity, profile, peers, review):
    state, reason = schedule[0][1:]
    if state == "exclude":
        return "closed-or-replaced", reason
    if state == "review":
        return "review", reason
    if review and review["finding"] in ("internal-unit", "overlapping-output"):
        return "out-of-scope", review["finding"]
    explanation = identity["reason"]
    if identity["status"] == "rejected" and explanation != "non-independent-education-institution":
        return "out-of-scope", explanation
    if explanation in ("historical-status-needs-review", "university-system-scope-needs-review"):
        return "review", explanation
    description = profile.get("en_description") or profile.get("zh_description", "")
    if not review and (peers or UNIT.search(description) or explanation == "non-independent-education-institution"):
        return "review", "independence-and-output-scope"
    if identity["status"] != "eligible":
        return "insufficient-identity", explanation
    return "send", explanation


def scope_reviews(path, version, ids):
    if not path:
        return {}
    doc = decode(path.read_bytes())
    require(doc["input"] == version, "scope review for another snapshot or date")
    for q, row in doc["reviews"].items():
        require(q in ids and row["finding"] in ("internal-unit", "overlapping-output", "independent")
                and isinstance(row["reference"], str) and row["reference"].strip(), "invalid scope review")
        if row["finding"] == "independent":
            require(row["periodVerified"] is True and row["nonOverlapping"] is True, "unverified coverage")
    return doc["reviews"]


def assemble(db, projection, extra, output, inputs, day, scope, taxonomy):
    def rows(folder, name, columns="*"):
        return db.read_parquet(str(folder / (name + ".parquet"))).project(columns).fetchall()

    schools = {}
    for q, prop, sid, target, rank, value in rows(projection, "hits"):
        require(QID.fullmatch(q) and rank in lifecycle.ACTIVE, "invalid primary hit")
        entry = schools.setdefault(q, dict(pool="main", hits=[]))
        entry["hits"].append(dict(prop=prop, sid=sid, rank=rank, value=target if prop == "P31" else value))

    medical_ranks = dict(rows(extra, "medical-ranks"))
    claims = evidence.lifecycle_claims(db, extra)
    audited = lifecycle.END | {"P582"}
    active = {sid for sid, r in claims.items() if r["prop"] in audited or r["prop"] == "P31"
              if r["rank"] in lifecycle.ACTIVE and r["snak"] == "value"}
    by_qid, births = defaultdict(list), defaultdict(list)

    def birth(q, data):
        try:
            births[q].append(lifecycle.bounds(data))
        except (ValueError, KeyError, TypeError):
            return

    for row in claims.values():
        if row["prop"] != "P571":
            by_qid[row["q"]].append(row)
        elif row["rank"] in lifecycle.ACTIVE and row["snak"] == "value" and not row["qualifiers"]:
            birth(row["q"], row["data"])
    types, parents, profiles = defaultdict(set), defaultdict(set), defaultdict(dict)
    for src in ("facts", "medical"):
        columns = "qid,property_id,target_entity_id,statement_id,datavalue_json"
        for q, prop, target, sid, value, rank in rows(projection, src, columns + (",rank" if src == "facts" else ",NULL")):
            if src == "medical":
                rank = medical_ranks.pop(sid)
                school = schools.setdefault(q, dict(pool="medical", hits=[]))
                require(school["pool"] == "medical", "overlapping medical supplement")
                if prop == "P31" and target == "Q494230":
                    school["hits"].append(dict(prop=prop, sid=sid, rank=rank, value=target))
            require(q in schools and sid.upper().startswith(q + "$") and rank in lifecycle.ACTIVE,
                    "unbound candidate fact")
            if prop == "P31":
                types[q].add(target)
            elif prop in ("P749", "P361") and target:
                parents[q].add(target)
            elif prop == "P571":
                birth(q, json.loads(value))
            if prop in audited or (prop == "P31" and target in lifecycle.DEFUNCT):
                require(sid in active, "unmatched lifecycle statement")
                row = claims[sid]
                require((row["q"], row["prop"], row["rank"], row["data"])
                        == (q, prop, rank, json.loads(value)), "changed lifecycle statement")
                active.remove(sid)
    require(schools and not active and not medical_ranks and by_qid.keys() <= schools.keys(),
            "incomplete lifecycle projection")
    for q, language, text in rows(extra, "descriptions"):
        profiles[q][language + "_description"] = text
    proposals = defaultdict(set)
    with (extra / "class-proposals.csv").open(encoding="utf-8", newline="") as stream:
        for edge in csv.DictReader(stream):
            if edge["child"] not in taxonomy:
                proposals[edge["child"]].add(edge["parent"])
    (output / "new-classes.json").write_bytes(pack({q: sorted(links) for q, links in proposals.items()}))
    base = digest(pack(inputs))
    reviews = scope_reviews(scope, base, schools)
    if scope:
        inputs["scope"] = file_sha(scope)
    version = digest(pack(inputs))
    candidates, send, extract = [], [], []
    for q, school in sorted(schools.items()):
        hits = sorted(school["hits"], key=lambda h: h["sid"])
        require(hits, "candidate without membership evidence")
        profile = dict(profiles[q], instance_of=sorted(types[q]))
        for hit in hits:
            if hit["prop"] != "P31":
                profile[VENDORS[hit["prop"]]] = hit["value"]
        identity = gate.institution_eligibility(profile)
        schedule = lifecycle.timeline(q, by_qid[q], births, day)
        peers = sorted(parents[q] & schools.keys())
        status, reason = disposition(schedule, identity, profile, peers, reviews.get(q))
        candidates.append(dict(qid=q, pool=school["pool"], hits=hits, schedule=schedule,
                               profile=profile, identity=identity, parents=sorted(parents[q]),
                               review=reviews.get(q), status=status, reason=reason, version=version))
        if schedule[0][1] in ("allow", "future"):
            extract.append(q)
        if status == "send":
            send.append(q)
    offline.write_rows(output / "candidates.jsonl", candidates)
    offline.write_rows(output / "lifecycle.jsonl", (claims[s] for s in sorted(claims)))
    (output / "send.json").write_bytes(pack(send))
    (output / "extract.json").write_bytes(pack(extract))
    counts = dict(total=len(schools), extract=len(extract), send=len(send), newClasses=len(proposals),
                  pools=Counter(r["pool"] for r in candidates),
                  lifecycle=Counter(r["schedule"][0][1] for r in candidates),
                  disposition=Counter(r["status"] for r in candidates),
                  vendorOnly=sum(all(h["prop"] != "P31" for h in r["hits"]) for r in candidates))
    offline.finish(output, inputs, schools, counts)
    return counts


def build(space, manifest_sha256, classes, output, cli, day, taxonomy, scope=None):
    space, classes, cli = space.resolve(), classes.resolve(), cli.resolve()
    source = bind_source(space)
    require(source["root_manifest_sha256"] == manifest_sha256, "changed snapshot")
    manifest = decode((space / "manifest.json").read_bytes())
    require(len(list(space.glob("batches/part-*/statements/*.parquet"))) == manifest["batch_count"],
            "unexpected statement shard count")
    approved = decode(classes.read_bytes())
    decisions = decode(taxonomy.read_bytes())
    classes_by_qid = {r["qid"]: r["scope"] for r in decisions}
    require(approved and all(QID.fullmatch(r["qid"]) and r["scope"] == "institution" for r in approved)
            and len(classes_by_qid) == len(decisions)
            and sorted(r["qid"] for r in approved) == sorted(q for q, s in classes_by_qid.items() if s == "institution"),
            "invalid approved classes")
    inputs = dict(snapshot=source["snapshot_id"], manifest=manifest_sha256, classes=file_sha(classes),
                  classCount=len(approved), taxonomy=file_sha(taxonomy), day=day.isoformat(), timezone="Asia/Shanghai",
                  database=file_sha(space / "query.duckdb"), cli=file_sha(cli), duckdb=duckdb.__version__,
                  identity=gate.ELIGIBILITY_RULE_VERSION,
                  rules={Path(p).name: file_sha(p) for p in (project.__file__, Path(__file__).with_name("candidates.sql"),
                         evidence.__file__, lifecycle.__file__, gate.__file__, __file__)})
    with offline.stage(output) as tmp:
        projection, extra = tmp / "projection", tmp / "evidence"
        project.project_complete(space, manifest_sha256, classes, projection, cli)
        evidence.project_evidence(space, projection, classes, extra, cli)
        require(inputs["taxonomy"] == file_sha(taxonomy) and inputs["classes"] == file_sha(classes)
                and inputs["manifest"] == file_sha(space / "manifest.json")
                and inputs["database"] == file_sha(space / "query.duckdb"), "changed source")
        with duckdb.connect(config={"threads": 3, "memory_limit": "2GB", "temp_directory": ""}) as db:
            counts = assemble(db, projection, extra, tmp, inputs, day, scope, classes_by_qid)
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("space", type=Path)
    parser.add_argument("manifest_sha256")
    parser.add_argument("classes", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--taxonomy", type=Path, required=True)
    parser.add_argument("--as-of", dest="day", type=date.fromisoformat, required=True)
    parser.add_argument("--scope", type=Path)
    build(**vars(parser.parse_args()))
