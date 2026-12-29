from collections import Counter

from .roster_client import decode, membership, require


def rank_summary(rows, states):
    settled = len(rows) - states["queued"] - states["running"]
    sites = sum(row[2] for row in rows)
    site_done = sum(row[2] for row in rows if row[1] not in {"queued", "running"})
    require(all((s == "structure") == (not site) for _, s, site, *_ in rows), "unexpected no-site state")
    require(site_done + states["structure"] == settled, "Wikipedia accounting")
    return dict(total=len(rows), settled=settled, withSite=sites, siteSettled=site_done,
                noSite=len(rows)-sites, states=dict(states), qidDigest=membership(q for q, *_ in rows))


def research_summary(db, seeds):
    outcomes, calls, specs, schools = Counter(), 0, [], set()
    for raw, result in db.execute("select spec,result from tasks"):
        spec = decode(raw)
        qid = spec["qid"]
        schools.add(qid)
        specs.append(qid + "/" + str(spec["year"]))
        value = decode(result) if result is not None else {}
        outcomes[value.get("state", "pending")] += 1
        calls += len(value.get("requests", []))
    return dict(eligible=len(seeds), qidDigest=membership(seeds), schoolYears=len(specs),
                distinctSchoolYears=len(set(specs)), schools=len(schools), schoolYearDigest=membership(specs),
                schoolsOutsideCurrentSeed=len(schools-seeds), execution=dict(outcomes), requests=calls)
