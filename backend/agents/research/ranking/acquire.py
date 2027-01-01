"""Bounded public source discovery. Each request has a durable receipt, including misses."""

from __future__ import annotations

import os
import re
import subprocess
import time
from backend.harness.receipts import cause, now, save_json
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .. import remote_web
from backend.ranking.rosters.roster_client import decode, require
from ..store import Store, digest
from ..tools import Fault
from ..web import read_task, safe
from .selection import pin

SEARCH = {
    "zh": ("在校生 本科生 硕士研究生 留学生 专任教师 学校简介", "预算 收入 捐赠基金 财务报告"),
    "fr": ("effectifs étudiants enseignants chiffres clés", "budget ressources rapport financier"),
    "id": ("jumlah mahasiswa dosen profil", "anggaran laporan keuangan"),
    "ko": ("학생 수 학부 대학원 교원 현황", "대학 예산 결산 재정"),
    "ar": ("إحصائيات عدد الطلبة وأعضاء هيئة التدريس", "الميزانية التقرير المالي"),
    "ro": ("număr studenți profesori", "buget raport financiar"),
    "en": (
        "enrolment students undergraduates faculty facts figures",
        "annual financial report endowment revenue",
    ),
}
RELEVANCE = re.compile(
    r"fact.?sheet|quick.?facts|at.a.glance|key.?figures|enrol[lm]|statistics|institutional.research|"
    r"annual.report|budget|[Ff]inancial.(statement|report)|numbers|student.population|record.book|"
    r"chiffres|statistiqu|effectifs|rapport.annuel|profil|jumlah|学校概况|學校概況|校情|数据|數據|"
    r"预决算|預算|决算|财务|財務|學校簡介|学校简介|現況|统计|統計|公示|재정|현황|إحصائيات",
    re.IGNORECASE,
)
ABOUT = re.compile(
    r"\babout\b|overview|profile|discover|introduction|présentation|l'université|关于|關於|简介|簡介|概况|대학소개|نبذة",
    re.IGNORECASE,
)
EXCLUDE = re.compile(
    r"alumn|alumun|校友|خريج|동문|anciens.élèves|donate|/login|sign.?in|/contact|facebook|/privacy|jobs|apply.now",
    re.IGNORECASE,
)
HARD = {
    "challenge",
    "captcha",
    "consent",
    "rate-limit",
    "auth-required",
    "forbidden",
    "proxy-auth",
    "restricted",
    "prior-restriction",
    "private-denied",
    "url-denied",
    "http-401",
    "http-403",
    "http-407",
    "http-429",
    "http-451",
}
TEMP = {
    "timeout",
    "connect-timeout",
    "network-unreachable",
    "connect-failed",
    "proxy-unreachable",
    "process-timeout",
    "transfer-timeout",
    "readiness-timeout",
    "proxy-unavailable",
    "dns-error",
    "http-500",
    "http-502",
    "http-503",
    "http-504",
    "transport-timeout",
}
GROUPS = ("people", "finance")


def scrub_url(url):
    v = urlsplit(url)
    return urlunsplit((v.scheme, v.hostname or "", v.path, "", ""))


def restrict(state):
    return state in HARD or bool(re.search(r"(?:^|[-_])(401|403|407|429|451)$", state))


def restriction_active(stop):
    if not stop.exists():
        return False
    try:
        ttl = max(int(os.getenv("RESEARCH_RESTRICTION_TTL", "900")), 1)
    except ValueError:
        ttl = 900
    try:
        return time.time() - stop.stat().st_mtime < ttl
    except OSError:
        return False


def error_stage(action, reason):
    if reason in {"empty", "unparsed", "pdf-parse", "ocr-required", "invalid-response", "not-pdf"}:
        return "parse"
    if reason in {
        "dependency-unavailable",
        "invalid-mode",
        "invalid-wait",
        "invalid-language",
        "unknown-engine",
    }:
        return "harness"
    return action if action in {"search", "download"} else "fetch"


def classify(reason):
    if restrict(reason):
        return "blocked"
    if reason in TEMP or re.search(r"(?:^|[-_])5\d\d$", reason):
        return "retry"
    return "failed"


@contextmanager
def exclusive(root):
    import os

    with (root / "stage.lock").open("a") as f:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def host(url):
    h = urlsplit(url).hostname or ""
    return h.removeprefix("www.")


NON_INSTITUTIONAL = (
    "facebook.com", "youtube.com", "instagram.com", "twitter.com", "x.com", "linkedin.com",
    "wikipedia.org", "wikimedia.org", "bing.com", "yahoo.com", "t.me", "vk.com", "weibo.com",
)


def non_institutional(domain):
    return (domain.startswith("google.") or domain.startswith("youtube.")
            or any(domain == d or domain.endswith("." + d) for d in NON_INSTITUTIONAL))


def official(row, url):
    domain = host(url)
    return any(domain == host(v) or domain.endswith("." + host(v)) for v in row["websites"])


def trusted_url(row, url, migrated):
    domain = host(url)
    return official(row, url) or any(domain == m or domain.endswith("." + m) for m in migrated)


def migrated_domains(root, row):
    found = set()
    for label in ("home",):
        path = root / "web" / row["qid"] / (label + ".json")
        if path.exists():
            try:
                md = decode(path.read_bytes()).get("record", {}).get("evidence", {}).get("migratedDomain")
            except Exception:
                md = None
            if isinstance(md, str) and md and not non_institutional(md):
                found.add(md)
    return found


def query(row, group):
    lang = row["language"]
    name = row["title"]
    if lang == "zh":
        name = next((n for n in row["aliases"] if re.search(r"[\u4e00-\u9fff]", n)), name)
    if lang in ("ko", "ar", "fr", "id", "ro"):
        name = next(
            (
                n
                for n in row["aliases"]
                if re.search(
                    {
                        "ko": r"[가-힣]",
                        "ar": r"[\u0600-\u06ff]",
                        "fr": r"Universit|Faculté",
                        "id": r"Universitas|Sekolah",
                        "ro": r"Școala",
                    }[lang],
                    n,
                )
            ),
            name,
        )
    return (name + " " + SEARCH.get(lang, SEARCH["en"])[GROUPS.index(group)])[:255]


def website_plan(row):
    for url in row["websites"][:1]:
        yield "home", "both", "fetch", url, {"language": row["language"], "mode": "http"}
    engine = "baidu" if row["language"] == "zh" else "bing"
    for group in GROUPS:
        yield (
            "search-" + group,
            group,
            "search",
            query(row, group),
            {"language": row["language"], "site": engine},
        )


def link_plan(row, receipts, limit=4):
    chosen = {}
    seen = {a for a in row["websites"]}
    migrated = {p.get("record", {}).get("evidence", {}).get("migratedDomain") for p in receipts} - {None}
    migrated = {m for m in migrated if isinstance(m, str) and m and not non_institutional(m)}
    for p in receipts:
        data = p.get("record", {})
        if data.get("state") != "ok":
            continue
        seen.add(data.get("url"))
        for label, url in data.get("links", []) + [[x["title"], x["url"]] for x in data.get("results", [])]:
            if url in seen or not trusted_url(row, url, migrated) or EXCLUDE.search(label + " " + url):
                continue
            try:
                safe(url)
            except Fault:
                continue
            if any(v in url for v in ("?", "@", "#")) or len(url) > 300:
                continue
            score = (
                4 if RELEVANCE.search(label + " " + url) else 2 if ABOUT.search(label + " " + url) else 0
            )
            if p["action"] == "search":
                score += 1
            if score:
                chosen[url] = max(score, chosen.get(url, 0))
    for ix, url in enumerate(
        sorted((v for v in chosen if v not in seen), key=lambda v: (-chosen[v], len(v), v))[:limit]
    ):
        tool = "download" if url.lower().endswith(".pdf") else "fetch"
        options = {"language": row["language"]}
        if tool == "fetch":
            options["mode"] = "http"
        yield f"detail-{ix + 1}", "both", tool, url, options


def pdf_text(root, db, result):
    ev = result["evidence"]
    result["url"] = safe(ev["url"])
    require(re.fullmatch("[0-9a-f]{64}", ev["object"]), "document key")
    obj = db.root / "raw" / ev["object"]
    require(digest(obj.read_bytes()) == ev["sha256"], "different document")
    try:
        from .sandbox import parse

        text = parse(
            "pdftotext",
            ["-layout", "-f", "1", "-l", "60", "-", "-"],
            document=obj,
            timeout=32,
            limit=4_000_000,
        )
    except (OSError, subprocess.SubprocessError, ValueError):
        return dict(result, state="error", reason="pdf-parse")
    if not text.strip():
        return dict(result, state="error", reason="ocr-required")
    ev["text_sha256"] = db.raw(text)
    ev["pageLimit"] = 60
    return result


def school_root(root, qid):
    require(re.fullmatch(r"Q[1-9][0-9]*", qid), "school key")
    folder = root / "jobs" / qid
    require(folder.resolve() == folder.absolute(), "indirect workspace")
    return folder


def archive(root, qid):
    # Legacy shared objects are read-only during replay. New captures have a per-QID store.
    if (root / "web-ledger/research.db").exists():
        return root
    return school_root(root, qid)


@contextmanager
def web_store(root, row):
    folder = archive(root, row["qid"]) / "web-ledger"
    require(folder.resolve() == folder.absolute(), "indirect archive")
    db = Store(folder, {})
    try:
        yield db
    finally:
        db.db.close()


def acquire(root, plan, db, row, route, transport=remote_web.execute):
    label, group, action, value, opts = route
    key = digest([plan["selectionSha256"], row["qid"], label, group, action, value, opts])
    path = root / "web" / row["qid"] / (label + ".json")
    if path.exists():
        prev = decode(path.read_bytes())
        require(prev["stepId"] == key, "immutable route changed")
        return prev
    engine = opts.get("site")
    origin = engine or host(value)
    stop = root / "restrictions" / (digest(origin) + ".json")
    report = {
        "stepId": key,
        "selectionSha256": plan["selectionSha256"],
        "qid": row["qid"],
        "group": group,
        "label": label,
        "action": action,
        "source": origin,
        "reference": value if engine else scrub_url(value),
        "started": now(),
        "inputDigest": digest([value, opts]),
        "attempt": 1,
    }
    start = time.monotonic()

    def read(_, spec):
        res = transport(spec)
        report["attempts"] = res.get("attempts", [])
        if "data" in res:
            import base64

            raw = base64.b64decode(res["data"], validate=True)
            report["responseDigest"] = db.raw(raw)
        return res

    try:
        if restriction_active(stop):
            rec = {"state": "error", "reason": "prior-restriction"}
            report["attempt"] = 0
        else:
            if action == "search":
                call_opts = (dict(opts, site="auto")
                             if os.getenv("RESEARCH_SEARCH_FALLBACK", "1") != "0"
                             else opts)
            elif os.getenv("RESEARCH_FETCH_PROXY", "1") != "0" and os.getenv("RESEARCH_PROXY_PROFILE"):
                call_opts = dict(opts, proxy="preferred")
            else:
                call_opts = opts
            rec = read_task(db, "local", action, value, call_opts, plan["selectionSha256"], transport=read)
            if rec.get("reused") and rec.get("evidence", {}).get("sha256"):
                report["responseDigest"] = rec["evidence"]["sha256"]
            if action == "download" and rec["state"] == "ok":
                rec = pdf_text(root, db, rec)
            if rec["state"] == "ok" and action != "search":
                final_host = host(rec["url"])
                if (not official(row, rec["url"]) and final_host != host(value)
                        and final_host not in migrated_domains(root, row)):
                    if label == "home" and official(row, value) and not non_institutional(final_host):
                        rec = dict(rec, evidence=dict(rec["evidence"], migratedDomain=final_host))
                    else:
                        rec = dict(rec, state="error", reason="identity-redirect")
                elif label == "home" and final_host != host(value) and not non_institutional(final_host):
                    rec = dict(rec, evidence=dict(rec["evidence"], migratedDomain=final_host))
            if rec["state"] == "ok" and action != "search" and not rec["evidence"].get("text_sha256"):
                rec = dict(rec, state="error", reason="empty")
            if restrict(rec.get("reason", "")):
                save_json(stop, {"stepId": key, "state": rec["reason"]})
    except Exception as exc:
        report.update(cause(exc))
        reason = (
            str(exc)
            if isinstance(exc, Fault) and re.fullmatch(r"[a-z0-9-]{1,48}", str(exc))
            else "exception"
        )
        rec = {"state": "error", "reason": reason}
    if rec["state"] == "error":
        stage = "harness" if report.get("error") else error_stage(action, rec["reason"])
        report.update(stage=stage, code=stage + "." + rec["reason"], resolution=classify(rec["reason"]))
    else:
        report.update(stage=action, resolution=rec["state"])
    report.update(record=rec, ended=now(), elapsedMs=int((time.monotonic() - start) * 1000))
    save_json(path, report)
    return report


def fetch_all(root, *, phases=("initial", "follow"), progress=None):
    with exclusive(root):
        cohort = pin(root, verify=True)
        for row in cohort["schools"]:
            with web_store(root, row) as db:
                base = list(website_plan(row))
                receipts = []
                for route in base:
                    p = root / "web" / row["qid"] / (route[0] + ".json")
                    if "initial" in phases:
                        receipts.append(acquire(root, cohort, db, row, route))
                    elif p.exists():
                        receipts.append(decode(p.read_bytes()))
                if "follow" in phases:
                    require(len(receipts) == len(base), "incomplete discovery")
                    for route in list(link_plan(row, receipts)):
                        receipts.append(acquire(root, cohort, db, row, route))
                if progress:
                    progress(row, receipts)
