"""Build a private evidence set, review tables and two minimal projections."""

import csv
import gzip
import io
import re
import sys
from collections import Counter, defaultdict
from datetime import date

from accounts import eligible, identity, legacy_values, unpack, validity
from collect import PROPS, catalog, SPEC, Path, encode, json, put
from extract import DIRECTORY, pages
from legacy import COMMIT
from sites import host
from snapshot import universe


def table(headers, rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out)
    writer.writerow(headers.split())
    for row in rows:
        writer.writerow(
            [
                ("'" + s if s.lstrip().startswith(("=", "+", "-", "@")) else s)
                if isinstance(s, str)
                else s
                for s in row
            ]
        )
    return out.getvalue().encode("utf-8-sig")


def read_cache(cache):
    path = cache / "wd.json.gz"
    return json.loads(gzip.decompress(path.read_bytes()))


def match_school(
    q, url, sources, prominent, other, host_match, shared, multiple, blocked
):
    if blocked or shared:
        return "conflict", "unknown"
    if other or not host_match or not prominent:
        return "candidate", "unknown"
    if multiple and "site" in sources:
        return "candidate", "unknown"
    # A school profile and a direct link must agree. Only individually inspected first
    # pages are eligible with a site-only link.
    reviewed = q == "Q581046" and url in {
        "https://www.instagram.com/fukuoka_university",
        "https://www.youtube.com/channel/UCcELCxTQvJAFxeX0X9q1ecg",
    }
    if "site" in sources and ("wd" in sources or reviewed):
        return "candidate", "institution"
    return "candidate", "unknown"


def project(q, accounts, preview=False):
    result = []
    for a in accounts:
        if preview:
            if a["verification_status"] != "candidate" or a["scope"] != "institution":
                continue
            if not any(
                e["source_kind"] == "official-html"
                and e["observed_value"] == a["canonical_url"]
                for e in a["evidence"]
            ):
                continue
        elif not eligible(a):
            continue
        p, key, value = unpack(a["canonical_url"])
        if a["platform"] != p or a.get(key) != value:
            raise ValueError("identity mismatch")
        result.append(dict(platform=p, canonical_url=a["canonical_url"]))
    return result


def merge(current, prior, withdrawn):
    """Prior must come from the trusted reviewed store, never from candidate imports."""
    records = {a["canonical_url"]: dict(a) for a in prior}
    for a in current:
        u = a["canonical_url"]
        old = records.get(u)
        if old:
            keep = old["verification_status"] in ("rejected", "revoked") or (
                old["verification_status"] in ("verified", "conflict")
                and a["verification_status"] == "candidate"
            )
            a = dict(
                old if keep else a,
                evidence=list(
                    {encode(e): e for e in old["evidence"] + a["evidence"]}.values()
                ),
            )
        records[u] = a
    for u in withdrawn:
        if u in records:
            records[u]["verification_status"] = "revoked"
            for key in ("verified_at", "primary_for"):
                records[u].pop(key, None)
    return list(records.values())


def build(cache, dest, today):
    schools = universe(cache)
    wd = read_cache(cache)
    archive = json.loads(gzip.decompress((cache / "legacy.gz").read_bytes()))
    if archive["ref"] != COMMIT:
        raise ValueError("Unexpected legacy source")
    old = {r["qid"]: r for r in archive["rows"]}
    if set(old) != {r["id"] for r in schools} or len(old) != len(archive["rows"]):
        raise ValueError("Ambiguous legacy rows")
    missed = (
        json.loads((cache / "missing.json").read_bytes())["entities"]
        if (cache / "missing.json").exists()
        else {}
    )
    if set(wd) | set(missed) != set(old) or set(wd) & set(missed):
        raise ValueError("Missing or ambiguous Wikidata coverage")
    if any(
        row["snapshot"] != "20261207" or row["entity"]["id"] != q
        for q, row in wd.items()
    ):
        raise ValueError("Mismatched Wikidata snapshot")
    evidence = defaultdict(list)
    sources = defaultdict(set)
    groups = defaultdict(lambda: defaultdict(set))
    holders = defaultdict(set)
    domains = defaultdict(set)
    p856 = defaultdict(set)
    invalid, statements, pages_log, clues, direct, conflicts, details, coverage = (
        [] for _ in range(8)
    )
    suspended, other, prominent, agreed = set(), set(), set(), set()
    flagged = set()
    page_ok = set()
    school_count = {}
    redirects = {}
    index = {r["id"]: i for i, r in enumerate(schools, 1)}

    def add(q, url, source, ev):
        key = (q, url)
        if ev not in evidence[key]:
            evidence[key].append(ev)
        sources[key].add(source)
        groups[q][source].add(url)
        holders[url].add(q)

    for r in schools:
        q = r["id"]
        if host(r.get("website") or ""):
            domains[host(r["website"])].add(q)
        obj = wd.get(q, {})
        row = obj.get("entity", {})
        if row.get("id") != q or row.get("redirect"):
            redirects[q] = missed.get(q, {}).get("id", "")
            flagged.add(q)
        claims = row.get("claims", {})
        for prop, values in claims.items():
            if prop not in PROPS and prop not in ("P856", "P576", "P1366"):
                continue
            for s in values:
                value = s["mainsnak"].get("datavalue", {}).get("value")
                state = validity(s, today)
                if prop in ("P576", "P1366"):
                    if state == "active":
                        flagged.add(q)
                    continue
                if prop == "P856":
                    domain = host(value or "")
                    if state == "active" and domain:
                        p856[q].add(domain)
                        domains[domain].add(q)
                    continue
                platform = PROPS[prop]
                url = identity(platform, value)
                if not url and state == "active":
                    state = "invalid"
                qual = s.get("qualifiers", {})

                def dates(key, qual=qual):
                    return "|".join(
                        str(v.get("datavalue", {}).get("value", {}).get("time", "?"))
                        + "/"
                        + str(
                            v.get("datavalue", {})
                            .get("value", {})
                            .get("precision", "?")
                        )
                        for v in qual.get(key, [])
                    )

                refs = [ref.get("hash", "") for ref in s.get("references", [])]
                literal = (
                    value
                    if isinstance(value, str)
                    and re.fullmatch(r"(?:u/)?[\w.@-]{1,100}", value)
                    else ""
                )
                statements.append(
                    [
                        q,
                        prop,
                        s.get("id"),
                        literal,
                        s["rank"],
                        dates("P580"),
                        dates("P582"),
                        state,
                        url,
                        len(refs),
                        "|".join(refs),
                        row["lastrevid"],
                        row["modified"],
                        obj["captured_at"],
                        row.get("entity_sha256"),
                        "https://www.wikidata.org/w/index.php?oldid="
                        + str(row["lastrevid"]),
                    ]
                )
                if state != "active":
                    invalid.append([q, prop, platform, url, state])
                    if url:
                        suspended.add((q, url))
                    continue
                add(
                    q,
                    url,
                    "wd",
                    dict(
                        source_kind="wikidata",
                        url="https://www.wikidata.org/wiki/" + q,
                        locator=prop,
                        observed_value=unpack(url)[2],
                        captured_at=obj["captured_at"],
                        rank=s["rank"],
                    ),
                )
        raw = old[q]
        for src, p, u in legacy_values(raw):
            if not u:
                invalid.append([q, src, p, None, "invalid"])
                continue
            when = (
                raw.get(p + "_at")
                if src.endswith("_official")
                else raw.get(
                    {"ranking_dev": "dev_modified", "social_medias": "modified"}.get(
                        src, "updated"
                    )
                )
            )
            locator = (
                src
                + " "
                + (str(when) if src not in ("main", "v20250601") else "snapshot")
            )
            add(
                q,
                u,
                src,
                dict(
                    source_kind="other",
                    url="https://github.com/ider-zh/university-rank-2025/blob/"
                    + COMMIT
                    + "/src/server/api/routers/university.ts",
                    locator=locator,
                    observed_value=u,
                    captured_at=archive["captured_at"],
                ),
            )
            groups[q]["legacy"].add(u)
            if src.endswith("_official") or (
                src == "social_media" and not raw.get(p + "_official")
            ):
                groups[q]["route"].add(u)

    owners = defaultdict(set)
    for r in schools[:1000]:
        q = r["id"]
        if r.get("website"):
            owners[host(r["website"])].add(q)
    owners["english.pku.edu.cn"].add("Q16952")
    for o in sorted(
        pages(cache), key=lambda x: bool(DIRECTORY.search(x.get("final_url", "")))
    ):
        domain = host(o["url"])
        for q in sorted(owners[domain]):
            final = o.get("final_url", "")
            ok = o["status"] == "ok" and host(final) == domain
            host_ok = ok and domain in p856[q] and domains[domain] == {q}
            pages_log.append(
                [
                    q,
                    o["url"],
                    final,
                    o["status"],
                    o["captured_at"],
                    o.get("sha256"),
                    int(host_ok),
                ]
            )
            if not ok:
                continue
            page_ok.add(q)
            for e in o["links"]:
                url = e["url"]
                if not url:
                    clues.append([q, final, e["locator"], e["raw"], "unsupported"])
                    continue
                key = (q, url)
                # School directories also list people, labs, clubs and teams. Preserve
                # their locators without attributing every outbound link to the school.
                if DIRECTORY.search(final) and not sources.get(key):
                    clues.append([q, final, e["locator"], e["raw"], "directory_scope"])
                    continue
                # Only the specific PKU English homepage is a separately inspected exception.
                reviewed = final in (
                    "https://english.pku.edu.cn",
                    "https://www.fukuoka-u.ac.jp",
                    "https://www.harvard.edu/about",
                    "https://www.harvard.edu/about/history",
                )
                if e["other"]:
                    other.add(key)
                if e["prominent"] or reviewed:
                    prominent.add(key)
                if host_ok:
                    agreed.add(key)
                add(
                    q,
                    url,
                    "site",
                    dict(
                        source_kind="official-html",
                        url=final,
                        locator=e["locator"],
                        captured_at=o["captured_at"],
                        observed_value=url,
                    ),
                )
                direct.append(
                    [
                        q,
                        unpack(url)[0],
                        url,
                        final,
                        e["locator"],
                        e["raw"],
                        o["captured_at"],
                        o["sha256"],
                        int(host_ok),
                        int(e["prominent"]),
                        int(e["other"]),
                    ]
                )

    public, preview, records = {}, {}, []
    columns = "wd route legacy social_media main v20250601 social_medias ranking_dev youtube_official bilibili_official weibo_official site corroborated wd_site legacy_site both_site intersection wd_only legacy_only conflict preview public".split()
    for r in schools:
        q = r["id"]
        g = groups[q]
        g["intersection"] = g["wd"] & g["legacy"]
        g["wd_only"] = g["wd"] - g["legacy"]
        g["legacy_only"] = g["legacy"] - g["wd"]
        g["corroborated"] = g["site"] & (g["legacy"] | g["wd"])
        g["wd_site"] = g["site"] & g["wd"]
        g["legacy_site"] = g["site"] & g["legacy"]
        g["both_site"] = g["site"] & g["intersection"]
        urls = g["site"] | g["legacy"] | g["wd"]
        counts = Counter(unpack(u)[0] for u in urls)
        multi = {p for p, c in counts.items() if c > 1}
        divergence = set()
        accounts = []
        for u in sorted(urls):
            p, k, v = unpack(u)
            key = q, u
            src = sources[key]
            w = {x for x in g["wd"] if unpack(x)[0] == p}
            historical = {x for x in g["legacy"] if unpack(x)[0] == p}
            if w and historical and w != historical:
                divergence.add(p)
            reasons = []
            if len(holders[u]) > 1:
                reasons.append("shared")
            if q in flagged:
                reasons.append("entity_review")
            if key in suspended:
                reasons.append("inactive_claim")
            if p in multi:
                reasons.append("multiple")
            if p in divergence:
                reasons.append("source_disagreement")
            if key in other:
                reasons.append("scope_review")
            if "site" in src and key not in agreed:
                reasons.append("domain_review")
            status, scope = match_school(
                q,
                u,
                src,
                key in prominent,
                key in other,
                key in agreed,
                len(holders[u]) > 1,
                p in multi,
                bool(reasons),
            )
            if reasons:
                conflicts.append(
                    [
                        q,
                        p,
                        u,
                        "|".join(reasons),
                        "|".join(sorted(holders[u])),
                        "|".join(sorted(src)),
                    ]
                )
                g["conflict"].add(u)
            a = dict(
                platform=p,
                canonical_url=u,
                scope=scope,
                verification_status=status,
                evidence=evidence[key],
                **{k: v},
            )
            accounts.append(a)
            details.append(
                [q, p, u, "|".join(sorted(src)), scope, status, "|".join(reasons)]
            )
        accounts = merge(accounts, [], [])
        records.append(dict(qid=q, social_accounts=accounts))
        for projection, mode, name in [
            (public, False, "public"),
            (preview, True, "preview"),
        ]:
            result = project(q, accounts, mode)
            if result:
                projection[q] = result
                g[name] = {a["canonical_url"] for a in result}
        school_count[q] = dict(
            divergence=bool(divergence),
            direct=q in page_ok,
            wd_read=q in wd,
            directory=old[q]["directory"],
            course_count=old[q]["course_count"] or 0,
        )
        coverage.append(
            [
                index[q],
                q,
                r["names"]["en"],
                r["countryCode"],
                int(q in wd),
                redirects.get(q, ""),
                int(old[q]["directory"]),
                old[q]["course_count"],
                int(q in page_ok),
                "|".join(sorted(divergence)),
                *[len(g[c]) for c in columns],
            ]
        )

    def stats(items):
        qs = [r["id"] for r in items]
        out = {"total": len(qs)}
        for key in school_count[qs[0]]:
            out[key] = sum(school_count[q][key] for q in qs)
        for key in columns:
            vals = [groups[q][key] for q in qs]
            out[key] = {
                "schools": sum(bool(v) for v in vals),
                "accounts": sum(map(len, vals)),
                "distinct": len(set().union(*vals)),
            }
        out["by_platform"] = {
            p: {
                key: sum(unpack(u)[0] == p for q in qs for u in groups[q][key])
                for key in (
                    "wd",
                    "legacy",
                    "route",
                    "intersection",
                    "site",
                    "corroborated",
                    "preview",
                )
            }
            for p in SPEC
        }
        for label, condition in {
            "both": lambda a, b: a and b,
            "only_wd_school": lambda a, b: a and not b,
            "only_legacy_school": lambda a, b: b and not a,
            "neither": lambda a, b: not (a or b),
            "same_set": lambda a, b: a and a == b,
        }.items():
            out[label] = sum(
                bool(condition(groups[q]["wd"], groups[q]["legacy"])) for q in qs
            )
        return out

    summary = {
        "release": catalog().name,
        "as_of": today.isoformat(),
        "snapshot": "20261207",
        "historical_capture": archive["captured_at"],
        "legacy_revision": COMMIT,
        "redirects": redirects,
        "top": stats(schools[:1000]),
        "extended": stats(schools[1000:]),
        "all": stats(schools),
    }
    files = {
        "schools.csv": table(
            "order qid school country wd_read redirected_to dev_directory courses page_ok divergence "
            + " ".join(columns),
            coverage,
        ),
        "accounts.csv": table(
            "qid platform canonical_url sources scope status reasons", details
        ),
        "official.csv": table(
            "qid platform canonical_url page locator href captured_at sha256 domain_ok prominent scope_risk",
            direct,
        ),
        "pages.csv": table(
            "qid requested page status captured_at sha256 domain_ok", pages_log
        ),
        "clues.csv": table("qid page locator href reason", clues),
        "conflicts.csv": table(
            "qid platform canonical_url reasons qids sources", conflicts
        ),
        "excluded.csv": table("qid input platform canonical_url reason", invalid),
        "claims.csv": table(
            "qid pid guid literal rank start_precision end_precision state canonical_url refs reference_hashes revision modified captured_at entity_sha256 permalink",
            statements,
        ),
        "social_accounts.jsonl": b"".join(encode(r) + b"\n" for r in records),
        "summary.json": json.dumps(summary, indent=2).encode(),
    }
    for label, mapping in [("public", public), ("preview", preview)]:
        files[f"social-{label}.json"] = encode(dict(schema_version=1, by_qid=mapping))
    for name, data in files.items():
        put(dest / name, data)
    print(summary["top"]["preview"], summary["all"]["legacy"], len(conflicts))


if __name__ == "__main__":
    build(Path(sys.argv[1]), Path(sys.argv[2]), date.fromisoformat(sys.argv[3]))
