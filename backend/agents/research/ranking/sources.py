"""Versioned alternate names and allowed institution/regulator URLs for one cohort.

A search index may supply a URL, never the evidence for a published number.
The limited second lookup is by a known local or English name on the same
service. Never use it after a denial, a timeout or a confirmed empty page.
"""

import re
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from backend.ranking.rosters.roster_client import decode, require
from ..store import digest
from ..web import safe
from .acquire import (
    EXCLUDE,
    acquire,
    archive,
    exclusive,
    save_json,
    web_store,
    website_plan,
)
from .selection import pin

BASE = Path(__file__).parent
LOOKUPS = decode((BASE / "sources.json").read_bytes())
LOCALIZED = {
    "fr": ("Aucun résultat pour", "Vérifiez l’orthographe ou essayez d’autres mots clés"),
    "id": ("Tidak ada hasil untuk", "Periksa ejaan atau coba kata kunci yang berbeda"),
    "ko": ("다음에 대한 결과가 없음", "철자를 확인하거나 다른 키워드를 입력하세요"),
    "ro": ("Nu există rezultate pentru", "Verificați-vă ortografia sau încercați cuvinte cheie diferite"),
    "ar": ("لا توجد نتائج لـ", "التحقق من التهجية لديك أو تجربة كلمات أساسية أخرى"),
}
RESTRICTED_QUERY = {
    "nces.ed.gov": {"unitId"},
    "www.studyinkorea.go.kr": {"majorCd", "courseCd", "tab", "univCd"},
}


def verified_text(root, report):
    ev = report["record"]["evidence"]
    h = ev["text_sha256"]
    require(re.fullmatch("[0-9a-f]{64}", h), "bad text reference")
    body = (archive(root, report["qid"]) / "web-ledger" / "raw" / h).read_bytes()
    require(digest(body) == h, "snapshot digest")
    return body.decode("utf-8")


def local_miss(report, text):
    """Allow only the exact Bing no-results template surrounding the exact query."""
    rec = report["record"]
    ev = rec.get("evidence", {})
    if (
        report["action"] != "search"
        or rec.get("reason") != "unparsed"
        or ev.get("engine") != "bing"
        or ev.get("status") != 200
        or rec.get("results")
        or not ev.get("query")
        or report["reference"] != ev["query"]
        or ev.get("language") not in LOCALIZED
        or urlsplit(ev.get("url", "")).hostname not in {"www.bing.com", "cn.bing.com", "bing.com"}
    ):
        return False
    header, help_line = LOCALIZED[ev["language"]]
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return lines.count(header) == 1 and lines[lines.index(header) : lines.index(header) + 3] == [
        header,
        ev["query"],
        help_line,
    ]


def interpret(root, report):
    """Add a correction as a separate output. Never overwrite an old receipt."""
    if report.get("code") != "parse.unparsed" or not report["record"].get("evidence", {}).get(
        "text_sha256"
    ):
        return report
    if local_miss(report, verified_text(root, report)):
        return dict(
            report,
            resolution="no-results",
            recovery="verified-local-no-results/1",
            record={**report["record"], "state": "no-results"},
        )
    return report


def validate_sources(selection, plan):
    require(plan["selectionSha256"] == selection["selectionSha256"], "wrong supplement")
    require([x["qid"] for x in plan["entities"]] == [r["qid"] for r in selection["schools"]], "wrong order")
    for link in plan["entities"]:
        require(
            link["scope"] in {"unit", "institution"} and re.fullmatch("[a-z]{2}", link["language"]), "scope"
        )
        require(
            1 <= len(link["aliasQuery"]) <= 220 and not EXCLUDE.search(link["aliasQuery"]), "alternate name"
        )
        require(len(link["sources"]) <= 5, "URL budget")
        require(len({x["url"] for x in link["sources"]}) == len(link["sources"]), "duplicate source")
        for x in link["sources"]:
            url = x["url"]
            p = urlsplit(safe(url))
            require(not EXCLUDE.search(url) and len(url) <= 500 and not p.fragment, "unsafe source")
            require(
                x["kind"] in {"institution", "authority", "repository"}
                and x["group"] in {"people", "finance", "both"},
                "unknown source",
            )
            if p.query:
                pairs = parse_qsl(p.query, strict_parsing=True)
                require(
                    {a for a, b in pairs} == RESTRICTED_QUERY.get(p.hostname)
                    and len({a for a, b in pairs}) == len(pairs)
                    and all(re.fullmatch(r"[a-zA-Z0-9-]{1,30}", b) for a, b in pairs),
                    "unexpected query",
                )
    return plan


def first_steps(root, row):
    return [
        interpret(root, decode((root / "web" / row["qid"] / (k + ".json")).read_bytes()))
        for k, *_ in website_plan(row)
    ]


def extra_steps(row, link, first):
    searches = [p for p in first if p["action"] == "search"]
    if len(searches) == 2 and all(p["resolution"] == "ok" for p in searches):
        language = link["language"]
        yield (
            "alt-name",
            "both",
            "search",
            link["aliasQuery"],
            {"language": language, "site": searches[0]["source"]},
        )
    for i, spec in enumerate(link["sources"], 1):
        url = spec["url"]
        opts = {"language": row["language"]}
        tool = "download" if urlsplit(url).path.lower().endswith(".pdf") else "fetch"
        if tool == "fetch":
            opts["mode"] = "http"
        yield f"source-{i}", spec["group"], tool, url, opts


def supplement(root, progress=None):
    with exclusive(root):
        batch = pin(root, verify=True)
        plan = validate_sources(batch, LOOKUPS)
        frozen = root / "source-plan.json"
        if frozen.exists():
            require(decode(frozen.read_bytes()) == plan, "source plan changed")
        else:
            save_json(frozen, plan)
        for row, link in zip(batch["schools"], plan["entities"], strict=True):
            with web_store(root, row) as db:
                first = first_steps(root, row)
                more = [acquire(root, batch, db, row, step) for step in extra_steps(row, link, first)]
                if progress:
                    progress(row, first + more)


def recover(root):
    """Replay parse-only failures against already settled web objects. No transport."""
    from .acquire import host, now, official, pdf_text

    with exclusive(root):
        batch = pin(root)
        plan = validate_sources(batch, LOOKUPS)
        for row, link in zip(batch["schools"], plan["entities"], strict=True):
            with web_store(root, row) as db:
                qid = row["qid"]
                for path in sorted((root / "web" / qid).glob("*.json")):
                    p = decode(path.read_bytes())
                    if not p.get("code"):
                        continue
                    out = root / "recovery" / qid / path.name
                    if out.exists():
                        require(decode(out.read_bytes())["original"] == digest(p), "recovery changed")
                        continue
                    replacement = interpret(root, p)
                    if (
                        p["action"] == "download"
                        and p.get("error") == "KeyError"
                        and p.get("responseDigest")
                        and p["label"].startswith("source-")
                    ):
                        value = link["sources"][int(p["label"].split("-")[1]) - 1]["url"]
                        opts = {"language": row["language"]}
                        key = digest(
                            {
                                "role": "web",
                                "action": "download",
                                "input_hash": digest([value, opts, batch["selectionSha256"]]),
                            }
                        )
                        item = db.db.execute("SELECT result FROM tasks WHERE id=?", (key,)).fetchone()
                        require(item and item[0], "unsettled document")
                        old = decode(item[0].encode())
                        ev = old["evidence"]
                        require(
                            old["state"] == "ok"
                            and ev["requested"] == value
                            and ev["object"] == ev["sha256"] == p["responseDigest"],
                            "wrong receipt",
                        )
                        if not official(row, ev["url"]) and host(ev["url"]) != host(value):
                            continue
                        rec = pdf_text(root, db, old)
                        if rec["state"] == "ok":
                            replacement = dict(
                                p,
                                resolution="ok",
                                record=dict(rec, reused=True),
                                recovery="pdf-evidence-url/1",
                            )
                    if replacement.get("recovery"):
                        fix = {
                            "original": digest(p),
                            "stepId": p["stepId"],
                            "after": replacement["resolution"],
                            "resolution": replacement["recovery"],
                            "record": replacement["record"],
                            "ended": now(),
                            "networkRequests": 0,
                        }
                        save_json(out, fix)
                        print(qid, p["label"], fix["resolution"])


def reports(root, row):
    result = []
    for path in sorted((root / "web" / row["qid"]).glob("*.json")):
        p = decode(path.read_bytes())
        require(p["qid"] == row["qid"] and p["label"] == path.stem, "wrong report")
        fix = root / "recovery" / row["qid"] / path.name
        if fix.exists():
            new = decode(fix.read_bytes())
            require(
                new["stepId"] == p["stepId"]
                and new["original"] == digest(p)
                and new["after"] in {"ok", "no-results"},
                "invalid correction",
            )
            p = dict(
                p,
                record=new["record"],
                resolution=new["after"],
                recovery=new["resolution"],
                recoveredAt=new["ended"],
            )
        result.append(p)
    return result
