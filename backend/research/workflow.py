"""Chinese unit budgets, exact-name and table verification. All outputs stay candidates."""
from decimal import Decimal
import io
import json
from pathlib import Path
import re

from .store import digest
from .reconciliation import UNKNOWN
from .tools import check_url, Fault, ModelTimeout, Moli, Registry, review, MAX_BYTES


def compact(text):
    return re.sub(r"\s+", "", text or "")


def snippet_candidates(page, name, year):
    """Conservative Chinese budget matches. A search query cannot supply missing evidence."""
    ev = page.get("evidence", {})
    if not all(ev.get(k) for k in ("engine", "query", "at")):
        return []
    school = re.escape(compact(name))
    period = str(year) + r"年(?:度)?"
    # Keep the annual figure separate from any preceding multi-year aggregate.
    subject = (school + r"(?:近[一二三四五六七八九十\d]+年经费合计[\d.]+亿元?[,，])?" + period
               + "|" + period + school)
    pattern = re.compile(
        rf"(?:{subject})(?:的)?(?P<scope>单年度预算|经费预算|预算经费|预算总收入|收支总预算|预算)"
        r"(?:为|达|是|[:：])?(?P<value>\d{1,15}(?:\.\d{1,6})?)(?P<unit>亿元|万元|元|亿)"
        r"(?!元|多|左右|以上|以下|余|至|到|[-~～])")
    candidates = []
    for hit in page.get("results", []):
        title, snippet, url = (hit.get(k, "") for k in ("title", "snippet", "url"))
        if not title or not snippet or not url:
            continue
        match = pattern.search(compact(snippet))
        if not match:
            continue
        date = re.search(r"((?:19|20)\d{2})[年./-]\d{1,2}[月./-]\d{1,2}", snippet)
        candidates.append(dict(
            name=name, fiscal_year=year, **match.groupdict(), includes_affiliated_hospitals=None,
            grade="search-unverified", original_checked=False, independence="unknown",
            published_year=int(date[1]) if date else None, source_url=url, title=title, snippet=snippet,
            engine=ev["engine"], query=ev["query"], retrieved_at=ev["at"],
            text_sha256=ev.get("text_sha256")))
    for item in candidates:
        amounts = {Decimal(x["value"]) * {"亿元": 10**8, "亿": 10**8, "万元": 10000, "元": 1}[x["unit"]]
                   for x in candidates if x["scope"] == item["scope"]}
        item["conflict"] = "conflicting" if len(amounts) > 1 else "none-observed"
    return candidates


def extract_pdf(raw, name, year):
    if not raw.startswith(b"%PDF-"):
        raise Fault("not-pdf")
    import pdfplumber

    body, totals, units = [], [], []
    header = None
    pattern = re.compile(re.escape(name) + str(year) + r"年收支总预算([0-9,]+\.\d{2})万元")
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            if not 1 <= len(pdf.pages) <= 100:
                raise Fault("pdf-pages")
            readable = False
            for page in pdf.pages:
                n = page.page_number
                text = compact(page.extract_text())
                readable |= bool(text)
                for amount in pattern.findall(text):
                    body.append((n, amount))
                if ("公开表1" in text and f"{year}年省级单位收支预算总表" in text
                        and "单位名称：" + name in text and "单位：万元" in text):
                    header = n
                is_income = (f"{year}年省级单位收入预算总表" in text
                             and "公开表2" in text and "单位：万元" in text)
                if is_income or (header and n <= header + 1):
                    for table in page.extract_tables():
                        for index, values in enumerate(table, 1):
                            row = [compact(v) for v in values]
                            if is_income and len(row) >= 2 and row[0] == name:
                                units.append((n, index, row[1]))
                            elif (header and n <= header + 1 and len(row) == 4
                                  and row[0] == "收入总计" and row[2] == "支出总计"):
                                totals.append((n, index, row[1], row[3]))
                page.close()
    except Fault:
        raise
    except Exception:
        raise Fault("pdf-parse") from None
    if not readable:
        raise Fault("ocr-required")
    if not body and not totals and not units:
        raise Fault("unsupported-layout")
    if len(body) != 1 or len(totals) != 1 or len(units) != 1:
        raise Fault("incomplete-evidence")
    page, amount = body[0]
    total_page, total_row, income, expenditure = totals[0]
    unit_page, unit_row, unit_amount = units[0]
    if (not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2}", amount)
            or not amount == income == expenditure == unit_amount):
        raise Fault("table-mismatch")
    return dict(value=str(Decimal(amount.replace(",", ""))),
                pages=list(dict.fromkeys([page, header, total_page, unit_page])),
                locator=f"p{page} 收支总预算；p{header} 公开表1 表头；"
                        f"p{total_page} 表格行{total_row} 收入总计、支出总计；"
                        f"p{unit_page} 公开表2 表格行{unit_row} 单位总计")


def news_rows(store, page, year):
    text = page["text"]
    if f"{year}年预算" not in page["title"] or "预算总收入" not in text:
        return []
    # Retain only the cited paragraph, avoiding unrelated scripts, navigation and changing counters.
    paragraph = next((s for s in text.splitlines() if s.startswith("预算总收入超过")), "")
    if not paragraph:
        return []
    sha = store.raw(paragraph.encode())
    rows = []
    for name, amount in re.findall(r"(?:还有|、)([\u4e00-\u9fff]{2,32})（(\d{1,12}\.\d{2})亿元）", paragraph):
        if amount.startswith("0") and not amount.startswith("0."):
            continue
        ev = dict(url=page["url"], sha256=sha, pages=[], locator=name + "（" + amount + "亿元）")
        rows.append((dict(qid=None, name=name, metric="budget_income", year=year,
                          value=amount, unit="亿元", scope="新闻汇总的预算总收入", evidence=ev), "news"))
    return rows


def official(store, plan, name, tools, offline):
    year, url = plan["year"], plan["pdf"]
    if offline:
        if offline.stat().st_size > MAX_BYTES:
            raise Fault("size")
        raw = offline.read_bytes()
    else:
        index = tools.call("browse", plan["index"])
        if not any(u == plan["notice"] and name in t and str(year) in t and "预算" in t
                   for t, u in index["links"]):
            raise Fault("notice-link")
        page = tools.call("browse", plan["notice"])
        if not any(u == url and name in t and str(year) in t and t.endswith(".pdf")
                   for t, u in page["links"]):
            raise Fault("attachment-link")
        raw = tools.call("download", url, referrer=plan["notice"])
    sha = store.raw(raw)
    if sha != plan["sha256"]:
        raise Fault("document-changed")
    verified = tools.call("pdf", raw, name, year)
    value = verified.pop("value")
    return dict(qid=plan["qid"], name=name, metric="budget_total", year=year,
                value=value, unit="万元", scope="单位综合预算收支总计（含结转结余）",
                evidence=dict(url=url, sha256=sha, **verified))


def run(store, plan, batch, *, host="", offline=None, runtime=False, tools=None):
    qid, year = plan["qid"], plan["year"]
    if len(store.schools.get(qid, ())) != 1 or type(year) is not int or not 1900 <= year <= 2100:
        raise Fault("invalid-plan")
    name, = store.schools[qid]
    if len({check_url(plan[k]) for k in ("index", "notice", "pdf")}) != 1:
        raise Fault("official-host")
    spec = dict(role="budget", plan=plan, batch=batch, offline=bool(offline), runtime=runtime)
    if tools is None:
        browser = Moli(host, [plan[k] for k in ("news", "index", "notice", "pdf")]) if not offline else None
        tools = Registry("budget", search=browser and browser.search, browse=browser and browser.browse,
                         download=browser and browser.fetch, pdf=extract_pdf, review=review)
    key, token, prior = store.claim(spec)
    if prior:
        if prior["state"] == UNKNOWN:
            return dict(prior, reused=False)
        store.project(qid)
        return dict(prior, reused=True)
    issues, rows, usage = {}, [], None
    result = dict(issues=issues, donation_income="not_observed", task=key)
    if not offline:
        try:
            search = tools.call("search", f"{name} {year}年 预算")
            result["search_hit"] = name in search["text"] and "亿" in search["text"]
            result["search_candidates"] = snippet_candidates(search, name, year)
        except Fault as error:
            issues["search"] = str(error)
        try:
            rows = news_rows(store, tools.call("browse", plan["news"]), year)
        except Fault as error:
            issues["news"] = str(error)
    try:
        fact = official(store, plan, name, tools, offline)
        rows.append((fact, "official"))
        result.update(state="candidate", budget_total="verified")
        if runtime:
            proposal = {k: fact[k] for k in ("qid", "year", "value", "metric", "unit")}
            proposal["pages"] = fact["evidence"]["pages"]
            try:
                store.dispatch(key, token)
                result["opencode"], usage = tools.call("review", proposal, store.memory(qid))
            except Fault as error:
                issues["opencode"] = str(error)
                if isinstance(error, ModelTimeout):
                    result["diagnostics"] = error.diagnostics
    except (Fault, OSError, ImportError) as error:
        issues["official"] = str(error) if isinstance(error, Fault) else "local-dependency"
        if any(r["name"] == name for r, _ in rows) or result.get("search_candidates"):
            result.update(state="candidate", budget_total="not_observed", official_verified=False)
        else:
            result.update(state="lead" if result.get("search_hit") else "error",
                          budget_total="execution_error")
    completed = store.finish(key, token, result, rows, usage)
    store.project(qid)
    return dict(completed, reused=False)


def admission(row):
    """Adapter for the existing exact QID data. Preserve dimensions and suppressions."""
    if (row["qid_status"] != "exact-name" or not row["qid"] or row["conflict"]
            or row["score_status"] != "numeric" or row["line_type"] != "投档线"):
        return None
    dimensions = ("province", "campus", "batch", "subject_category", "subject_requirement",
                  "special_group", "admission_type", "line_type")
    scope = json.dumps([row[k] for k in dimensions], ensure_ascii=False)
    return dict(qid=row["qid"], name=row["school_name_raw"], metric="admission_cutoff",
                year=row["statistics_year"], value=str(row["score_min"]), unit="分", scope=scope,
                evidence=dict(url=row["source_url"], sha256=row["source_sha256"],
                              pages=[row["source_page"]], locator=f"表格行{row['source_row']}"))


def ingest(store, path: Path, batch, role, gaokao=False, qid=None):
    data = path.read_bytes()
    spec = dict(role=role, batch=batch, document=digest(data), gaokao=gaokao, filter=qid)
    key, token, prior = store.claim(spec)
    if prior:
        store.project()
        return dict(prior, reused=True)
    tools = Registry(role, receive=store.receive)
    counts, ids = {}, set()
    try:
        with store.write():
            for line in data.splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                if qid and row.get("qid") != qid:
                    continue
                if gaokao:
                    row = admission(row)
                    if row is None:
                        continue
                receipt = tools.call("receive", row, role)
                status = receipt["status"]
                if receipt["fact_id"]:
                    ids.add(receipt["fact_id"])
                counts[status] = counts.get(status, 0) + 1
            completed = store.finish(key, token, dict(state="received", counts=counts, candidates=ids))
    except (Fault, KeyError, TypeError, ValueError, AttributeError) as error:
        if isinstance(error, Fault) and str(error) == "lease-lost":
            raise
        completed = store.finish(key, token, dict(state="error", reason="invalid-input"))
    store.project()
    return dict(completed, reused=False)
