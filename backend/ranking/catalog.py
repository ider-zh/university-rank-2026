"""Export the eligible catalog using the archived location and discipline projection."""
import json
import os
import argparse
from pathlib import Path
import hashlib
import io
import math
import sys
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit
import polars as pl
from .infobox_normalize import normalize_infobox, external_rankings
from .institution_eligibility import (
    ELIGIBILITY_RULE_VERSION, SITE_LIMIT, assign_site_ranks, institution_eligibility, institution_quality,
)
from .rosters.build import board_inputs

SNAPSHOT = "20251201"
RELEASE = "catalog-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
METRICS = ["reputation", "academic", "financial", "faculty", "alumnus"]


def web_url(value):
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        parsed = urlsplit(value)
        if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username and not parsed.password:
            return quote(value, safe=":/?#[]@!$&'()*+,;=%")
    except ValueError:
        pass
    return None


def read_sources(dist, snapshot):
    scores = pl.read_parquet(dist / f"university_final_scores_{snapshot}.parquet")
    oa = {r["entity_id"]: r for r in pl.read_parquet(dist / f"university_link_openalex_{snapshot}.parquet").to_dicts()}
    candidates = {r["entity_id"]: r for r in pl.read_parquet(dist / f"university_candidate_data_union_{snapshot}.parquet",
        columns=["entity_id", "en_label", "zh_label", "en_wiki_title", "zh_wiki_title", "en_description", "zh_description", "en_infoboxes", "zh_infoboxes"]).to_dicts()}
    groups = {}
    for row in scores.to_dicts():
        groups.setdefault(row["entity_id"], []).append(row)
    return scores.height, groups, oa, candidates


@dataclass
class Admission:
    excluded: list[dict]
    collapsed: list[dict]
    eligible: list[dict]
    decisions: list[dict]
    failures: list[dict]
    eligibility: dict[str, dict]


def profile(qid, oa, candidates):
    return {**oa.get(qid, {}), **{k:v for k,v in candidates.get(qid, {}).items() if v is not None}}


def admit(groups, oa, candidates):
    excluded, collapsed, eligible = [], [], []
    admission_decisions, quality_failures = [], []
    eligibility_by_id = {}
    for qid, rows in groups.items():
        signatures = {tuple(r[m + "_score"] for m in METRICS) + (r["total_score"],) for r in rows}
        if len(signatures) != 1 or any(v is None or not math.isfinite(v) or not 0 <= v <= 1 for v in next(iter(signatures))):
            excluded.append({"id": qid, "reason": "conflicting-or-invalid-scores", "rows": rows})
            continue
        chosen = min(rows, key=lambda r:r["rank"])
        if len(rows) > 1:
            collapsed.append({"id":qid, "sourceRanks":[r["rank"] for r in rows], "retainedSourceRank":chosen["rank"]})
        source = profile(qid, oa, candidates)
        decision = institution_eligibility(source)
        admission_decisions.append({"id":qid,"name":source.get("en_label"),"sourceRank":chosen["rank"],**decision})
        if decision["status"] != "eligible":
            continue
        quality = institution_quality(source)
        if not all(quality.values()):
            quality_failures.append({"id":qid,"sourceRank":chosen["rank"],"reason":"minimum-profile-quality","quality":quality})
            continue
        eligibility_by_id[qid] = {**decision,"quality":quality}
        eligible.append(chosen)
    return Admission(excluded, collapsed, eligible, admission_decisions, quality_failures, eligibility_by_id)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--news-only", metavar="SNAPSHOT")
    mode.add_argument("--with-news", action="store_true")
    args = parser.parse_args()
    snapshot = args.news_only or SNAPSHOT
    if not re.fullmatch(r"[0-9]{8}", snapshot):
        parser.error("Expected an eight-digit snapshot")
    dist = Path(os.environ["UNIRANK_DIST"])
    print("Reading full ranking universe and infobox snapshots…", file=sys.stderr, flush=True)
    height, groups, oa, candidates = read_sources(dist, snapshot)
    admission = admit(groups, oa, candidates)
    eligible, admission_decisions = admission.eligible, admission.decisions
    excluded, collapsed = admission.excluded, admission.collapsed
    eligibility_by_id, quality_failures = admission.eligibility, admission.failures
    # The private news export uses this exact admission pass before the site cutoff.
    if args.news_only or args.with_news:
        roster = []
        for row in assign_site_ranks(eligible, limit=len(eligible)):
            qid = row["entity_id"]
            c, a = candidates.get(qid, {}), oa.get(qid, {})
            en = c.get("en_label") or c.get("en_wiki_title") or row.get("en_wiki_title") or a.get("en_label") or c.get("zh_label") or a.get("zh_label")
            roster.append({"id":qid, "names":{"en":en, "zh":c.get("zh_label") or c.get("zh_wiki_title") or en},
                           "countryCode":a.get("country_code"), "website":web_url(a.get("websites"))})
        news = {"sourceSnapshot":snapshot, "ruleVersion":ELIGIBILITY_RULE_VERSION, "universities":roster}
    selected = assign_site_ranks(eligible)
    selection = {"policy":"positive-higher-education-top-1000","ruleVersion":ELIGIBILITY_RULE_VERSION,"limit":SITE_LIMIT,
        "eligibleCount":sum(d["status"] == "eligible" for d in admission_decisions),"qualityPassedCount":len(eligible),
        "rejectedCount":sum(d["status"] == "rejected" for d in admission_decisions),
        "quarantinedCount":sum(d["status"] == "quarantined" for d in admission_decisions),
        "qualityFailedCount":len(quality_failures),"belowCutoffCount":max(0,len(eligible)-SITE_LIMIT)}
    if args.news_only:
        audit = {"sourceSnapshot":snapshot, "selection":selection,
                 "admissionDecisions":[{"id":r["id"],"status":r["status"]} for r in admission_decisions],
                 "qualityFailures":[{"id":r["id"]} for r in quality_failures],
                 "selectedIds":[r["entity_id"] for r in selected]}
        sys.stdout.buffer.write(json.dumps({"news":news,"audit":audit}, ensure_ascii=False, allow_nan=False).encode())
        return
    base = Path(os.environ["UNIRANK_FROZEN_CATALOG"])
    subjects = {}
    _, _, original = board_inputs(base, lambda *_: None, capture=subjects)
    archived = json.loads(original)["universities"]
    if [x["entity_id"] for x in selected] != [x["id"] for x in archived]:
        raise ValueError("Changed catalog selection")
    locations = {}
    for score, item in zip(selected, archived, strict=True):
        if (score["siteRank"] != item["siteRank"] or score["rank"] != item["sourceRank"]
                or abs(score["total_score"] - item["sourceScore"]) > 1e-9
                or any(abs(score[key+"_score"] - item["metrics"][key]) > 1e-9 for key in METRICS)):
            raise ValueError("Changed published score or rank")
        locations[item["id"]] = {"country": item["countryCode"], "continent": item["continent"]}
    country_continents = {r["country"]:r["continent"] for r in locations.values() if r["country"] and r["continent"]}
    archive = io.BytesIO()
    entries, universities = [], []
    prefix = f"public/data/{RELEASE}"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
        def write(path, data, inventory=True):
            raw = (json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
            out.writestr(path, raw)
            if inventory:
                entries.append({"path":"/"+path.removeprefix("public/"),"bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()})
        for score in selected:
            qid = score["entity_id"]
            c, a, loc = candidates.get(qid, {}), oa.get(qid, {}), locations.get(qid, {})
            en = c.get("en_label") or c.get("en_wiki_title") or score.get("en_wiki_title") or qid
            zh = c.get("zh_label") or c.get("zh_wiki_title") or en
            country = a.get("country_code") or loc.get("country")
            university = {"id":qid,"names":{"en":en,"zh":zh},"countryCode":country,
                "continent":loc.get("continent") or country_continents.get(country),
                "metrics":{m:score[m+"_score"] for m in METRICS},"sourceScore":score["total_score"],"sourceRank":score["rank"],
                "siteRank":score["siteRank"],"eligibility":eligibility_by_id[qid]}
            universities.append(university)
            profiles = {}
            for locale in ["en", "zh"]:
                desc = c.get(locale+"_description") or c.get("en_description") or ""
                title = c.get(locale+"_wiki_title")
                profiles[locale] = {"name":university["names"][locale],"description":desc,
                    "descriptionLanguage":locale if c.get(locale+"_description") else "en", "website":web_url(a.get("websites")),
                    "wikiUrl":f"https://{locale}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}" if title else None,
                    "infobox":normalize_infobox(c.get("en_infoboxes"),c.get("zh_infoboxes"),locale,a.get("inception")),
                    "externalRankings":external_rankings(c.get("en_infoboxes"),c.get("zh_infoboxes"),locale)}
            write(f"{prefix}/universities/{qid}.json", {"schemaVersion":"1.0.0","release":RELEASE,"sourceSnapshot":snapshot,
                "university":university,"profiles":profiles})
        subject_manifest = []
        for slug, board in subjects.items():
            path = f"{prefix}/subjects/{slug}.json"
            write(path, {**board, "release": RELEASE})
            subject_manifest.append({"id": slug, "name": board["name"], "count": len(board["rows"]),
                                     "url": "/" + path.removeprefix("public/")})
        write(f"{prefix}/ranking.json",{"schemaVersion":"1.0.0","release":RELEASE,"universities":universities})
        audit = {"release":RELEASE,"sourceSnapshot":snapshot,"sourceRows":height,
            "sourceUniversities":len(groups),"includedUniversities":len(universities),"excluded":excluded,"collapsedDuplicates":collapsed,
            "selection":selection,"admissionDecisions":admission_decisions,"qualityFailures":quality_failures,
            "selectedIds":[u["id"] for u in universities],
            "siteRankPolicy":"eligible-quality-passed-source-score-rounded-12-competition-top-1000-stable-id-cutoff",
            "sourceRankPolicy":"preserve-minimum-source-rank-for-identical-metrics",
            "customRankPolicy":"weighted-sum-competition-ties-rounded-to-12-decimals-before-ranking"}
        write(f"reports/{RELEASE}/quality.json",audit,False)
        write(f"{prefix}/manifest.json",{"schemaVersion":"1.0.0","release":RELEASE,"sourceSnapshot":snapshot,"status":"provisional",
            "universityCount":len(universities),"excludedCount":len(excluded),"collapsedDuplicateGroups":len(collapsed),
            "selection":selection,"subjects":subject_manifest,"files":entries},False)
        write("src/data/catalog.json",{"release":RELEASE},False)
        if args.with_news:
            write("private/news.json", news, False)
    print(f"Exported {len(universities)} profiles, {len(subject_manifest)} subjects; excluded {len(excluded)} conflicting universities.",file=sys.stderr,flush=True)
    sys.stdout.buffer.write(archive.getvalue())


if __name__ == "__main__":
    main()
