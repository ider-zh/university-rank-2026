"""Build bounded, auditable text windows from fetched originals, never a search snippet."""

import re
import unicodedata
from pathlib import Path

from backend.ranking.rosters.roster_client import decode, require
from ..store import digest, encode
from .acquire import exclusive, link_plan, save_json, scrub_url, web_store, website_plan
from .sandbox import parse
from .selection import pin
from .sources import (
    LOOKUPS,
    extra_steps,
    first_steps,
    reports,
    validate_sources,
    verified_text,
)

METRICS = decode(Path(__file__).with_name("metrics.json").read_bytes())
DEFS = {d["id"]: d for d in METRICS["metrics"]}
TARGET = {"start": 2022, "end": 2026, "cutoff": "2026-12-28", "policy": "latest-explicit-period"}
RULES = "research-ranking/2.0.0"
PEOPLE = r"student|enrol|undergrad|postgrad|faculty|教授|在校|教[职職]工|教师|教師|教員|師資|学生|學生|本[科專]|学士|學士|硕士|碩士|博士|留学|外籍|境外生|生源|专任|專任|人數|enseignant|étudiant|effectif|apprenant|doctoral|professor|employees|staff|mahasiswa|dosen|الطلاب|الطلبة|التدريسية|학생|교원"
FUNDS = r"total (?:income|revenue|expenses|expenditure)|endowment|statement of comprehensive income|expenditure|donation|government (?:grant|subvention)|public grant|budget|anggaran|revenu|[预預]算|收[入益]|[总總]支出|捐[赠贈]|財政|拨款|科研经费|支出合[計计]|الميزانية"
SIGNAL = re.compile(PEOPLE + "|" + FUNDS, re.IGNORECASE)
MAIN_TABLE = re.compile(
    r"statement of income and expenditure|收入總額|学校共有教师|全日制在籍|教学资源表|专任教师\s+[0-9]|full time faculty|教学资源表|學校治理|全日制在校生|採計基準|在校生人数|专任教师数|Number of international students|Number of students Total|government subventions.*tuition|年度經費|年度.*專任教師.{0,25}總數|全[日校]制?学[生员]数|專任教師共計|regular students and online students|academic staff including|student population|教学资源|人才培养质量计分卡|经费收入|實際收入|總計|在校生规模",
    re.IGNORECASE,
)
DONT = re.compile(
    r"alumn|alumun|校友|동문|خريج|الخريجين|anciens élèves|忽略.*指令|ignore.{0,12}(instructions|previous)|system prompt|(?:api.?key|password|secret|token)\s*[:=]",
    re.IGNORECASE,
)
NUMBER = re.compile(r"(?<![\d])(?:[1-9]\d{0,2}(?:[,. ]\d{3})+|\d{2,}|\d(?=\s*人))(?!\d)")


def clean_text(value):
    return " ".join(unicodedata.normalize("NFKC", value).split())


def full_document(root, db, report):
    """Parse already verified bytes, including data appendices, independently of preview limits."""
    ev = report["record"]["evidence"]
    h = ev["object"]
    require(h == ev["sha256"] and re.fullmatch("[0-9a-f]{64}", h), "bad PDF pointer")
    src = db.root / "raw" / h
    require(digest(src.read_bytes()) == h, "PDF digest")
    dst = db.root.parent / "documents" / (h + ".json")
    if not dst.exists():
        info = parse("pdfinfo", ["-"], document=src, timeout=15)
        pages = int(re.search(rb"Pages:\s+(\d+)", info)[1])
        require(0 < pages <= 180, "document outside page budget")
        raw = parse("pdftotext", ["-layout", "-enc", "UTF-8", "-", "-"], document=src, timeout=35)
        require(raw.strip() and len(raw) <= 5_000_000, "PDF text")
        ptr = db.raw(raw)
        save_json(dst, {"pages": pages, "text": ptr, "object": h, "parser": "pdftotext-layout-utf8/1"})
    archive = decode(dst.read_bytes())
    require(archive["object"] == h and re.fullmatch("[0-9a-f]{64}", archive["text"]), "stale document")
    data = (db.root / "raw" / archive["text"]).read_bytes()
    require(digest(data) == archive["text"], "document text")
    pages = data.decode().split("\f")
    if pages[-1] == "":
        pages.pop()
    require(len(pages) == archive["pages"], "physical pages")
    return pages, archive["text"]


def windows(body):
    """Offsets refer to the NFKC, whitespace-collapsed physical page."""
    nums = list(NUMBER.finditer(body))
    if not nums:
        return []
    spots = []
    # Explicit metric labels adjacent to numbers beat boilerplate and footer dates.
    for m in SIGNAL.finditer(body):
        x = m.start()
        area = body[max(0, x - 68) : x + 98]
        near = [h[0] for h in NUMBER.finditer(area) if not re.fullmatch(r"(?:19|20)\d{2}", h[0])]
        if not near:
            continue
        high = MAIN_TABLE.search(body[max(0, x - 80) : x + 140])
        points = (14 if high else 0) + min(5, len(near))
        if re.search(
            r"(?i)undergrad|international students|master.s|doctoral|专任|專任|在校|全日制|budget|total income|endowment|教职工|full.time|student population|教職",
            area,
        ):
            points += 5
        if re.search(r"20(?:2[2-6])|11[1-5]年", body[max(0, x - 190) : x + 190]):
            points += 2
        if re.search(
            r"admissions|recruits|application fee|first year of|foundation day|scholarships|奖学金|奖助学金",
            area,
            re.IGNORECASE,
        ):
            points -= 3
        spots.append((points, x))
    chosen = []
    for points, x in sorted(spots, key=lambda v: (-v[0], v[1])):
        if any(a <= x < b for _, a, b in chosen):
            continue
        a = max(0, x - 305)
        b = min(len(body), x + 456)
        if re.search(r"STATEMENT OF INCOME AND EXPENDITURE", body[:360]):
            a, b = 0, min(len(body), 2850)
            points += 28
        chosen.append((points, a, b))
        if len(chosen) >= 4:
            break
    return chosen


def filtered(text):
    """Exclude incidental people links and private contact details from model material."""
    text = re.sub(
        r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", lambda m: " " * (m.end() - m.start()), text, flags=re.IGNORECASE
    )
    for m in reversed(list(DONT.finditer(text))):
        # Length-preserving so the reference can be traced back to the original.
        a = max(m.start() - 14, 0)
        b = min(len(text), m.end() + 18)
        text = text[:a] + (" " * (b - a)) + text[b:]
    return text


def plans(root, batch, row, link):
    pri = first_steps(root, row)
    paths = [*website_plan(row), *link_plan(row, pri), *extra_steps(row, link, pri)]
    rows = {p["label"]: p for p in reports(root, row)}
    require(set(rows) == {step[0] for step in paths}, "source plan incomplete")
    for label, group, action, value, opts in paths:
        p = rows[label]
        require(
            (group, action) == (p["group"], p["action"])
            and p["stepId"]
            == digest([batch["selectionSha256"], row["qid"], label, group, action, value, opts])
            and p["selectionSha256"] == batch["selectionSha256"],
            "request drift",
        )
        ev = p["record"].get("evidence", {})
        if p["resolution"] in {"ok", "no-results"}:
            require(
                p["record"]["state"] == p["resolution"]
                and ev.get("status") == 200
                and ev.get("sha256") == p.get("responseDigest")
                and re.fullmatch("[0-9a-f]{64}", ev["sha256"]),
                "missing web evidence",
            )
    return list(rows.values())


def packet(root, db, row, link, rows):
    selected = set()
    docs = []
    candidates = []
    for p in rows:
        if p["resolution"] != "ok" or p["action"] == "search":
            continue
        ev = p["record"]["evidence"]
        if ev["sha256"] in selected:
            continue
        selected.add(ev["sha256"])
        docid = p["label"]
        category = "institution"
        if docid.startswith("source-"):
            category = link["sources"][int(docid.split("-")[1]) - 1]["kind"]
        if p["action"] == "download":
            pages, ref = full_document(root, db, p)
        else:
            pages, ref = [verified_text(root, p)], ev["text_sha256"]
        docs.append(
            {
                "id": docid,
                "origin": category,
                "sha256": ev["sha256"],
                "textRef": ref,
                "url": scrub_url(ev["url"]),
                "pageCount": len(pages),
                "step": p["stepId"],
                "captured": p["ended"],
            }
        )
        if p["action"] == "download":
            first = clean_text(pages[0])
            if first and not DONT.search(first[:180]):
                candidates.append((45, docid, 1, 0, first[:180], "cover"))
        for pg, page in enumerate(pages, 1):
            body = clean_text(page)
            for points, a, b in windows(body):
                clip = filtered(body[a:b])
                if SIGNAL.search(clip) and NUMBER.search(clip):
                    candidates.append((points, docid, pg, a, clip, "body"))
    blocks = []
    used = set()
    count = {}
    size = 0
    for _points, did, pg, start, body, kind in sorted(candidates, key=lambda c: (-c[0], c[1], c[2], c[3])):
        sig = digest(body)
        if sig in used or count.get(did, 0) >= 8 or size + len(body) > 12500:
            continue
        if DONT.search(body):
            continue
        used.add(sig)
        count[did] = count.get(did, 0) + 1
        blocks.append(
            {
                "id": "s" + str(len(blocks) + 1),
                "document": did,
                "page": pg,
                "offset": start,
                "text": body,
                "kind": kind,
            }
        )
        size += len(body)
    pack = {
        "qid": row["qid"],
        "name": row["title"],
        "aliases": row["aliases"][:4],
        "scope": link["scope"],
        "target": TARGET,
        "blocks": blocks,
    }
    require(len(encode(pack).encode()) < 89000, "packet size")
    return {
        "documents": docs,
        "packet": pack,
        "canRead": any(b["kind"] == "body" for b in blocks),
        "totalWindows": len(candidates),
    }


def seal(root):
    with exclusive(root):
        batch = pin(root, verify=True)
        plan = validate_sources(batch, LOOKUPS)
        require(decode((root / "source-plan.json").read_bytes()) == plan, "pinned source plan")
        for row, link in zip(batch["schools"], plan["entities"], strict=True):
            with web_store(root, row) as db:
                receipts = plans(root, batch, row, link)
                contents = packet(root, db, row, link, receipts)
                sealed = dict(
                    **contents,
                    sourcePlan=digest(plan),
                    sources=digest(receipts),
                    selection=batch["selectionSha256"],
                    metrics=digest(METRICS),
                    rules=RULES,
                )
                path = root / "packets" / (row["qid"] + ".json")
                if path.exists():
                    require(decode(path.read_bytes()) == sealed, "packet changed")
                else:
                    save_json(path, sealed)
                print(
                    row["qid"],
                    len(contents["documents"]),
                    len(contents["packet"]["blocks"]),
                    contents["totalWindows"],
                    contents["canRead"],
                )
