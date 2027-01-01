"""Research-only, public HTTPS reader. Engine routes adapted from moli-websearch (LICENSE-moli-MIT)."""
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

from . import remote_web
from .tools import Fault, MAX_BYTES, Registry

ENGINES = json.loads(Path(__file__).with_name("engines.json").read_bytes())
REVERSE = json.loads(Path(__file__).with_name("reverse.json").read_bytes())
SELECTORS = {
    "baidu": "#content_left h3 a, .result h3 a, .c-container h3 a",
    "bing": "li.b_algo h2 a", "360": "li.res-list h3 a, .res-title a",
    "brave": "a.result-header, .snippet a[href].heading, .snippet a[href].l1, a.heading-serp, .snippet a.heading",
    "duckduckgo-html": "a.result__a", "duckduckgo-lite": "a.result-link",
    "sogou-weixin": ".news-box h3 a, .txt-box h3 a", "sogou": ".vrwrap h3 a, .rb h3 a",
    "naver": "a.link_tit, a.title_link, a.api_txt_lines", "google": "a:has(h3)",
    "searx": "article.result h3 a", "wiby": "a.tlink", "toutiao": "a[href]:has(h3), .result-content a",
}
GENERIC = "h3 a, h2 a, a:has(h3), .result a.title, a.result-title, a.title_link, .snippet a"
AUTO_CHAIN = ("yahoo-us", "bing-intl", "yahoo-uk")
AUTO_ROUTES = frozenset(ENGINES) | {"bing-intl", "searx"}
STOPWORDS = frozenset({
    "university", "universite", "universitat", "universidad", "universita", "college", "school",
    "institute", "institut", "institution", "faculty", "students", "student", "facts", "figures",
    "annual", "report", "reports", "financial", "budget", "revenue", "endowment", "enrolment",
    "enrollment", "undergraduate", "undergraduates", "graduate", "chiffres", "effectifs", "etudiants",
    "studierende", "lehrende", "profil", "jumlah", "alunos", "docentes", "professores", "numero",
})
PROXY_MODES = ("auto", "preferred", "off")


def local_read(_host, spec):
    return remote_web.execute(spec)


def safe(url):
    try:
        remote_web.public_host(url)
    except (ValueError, TypeError, AttributeError):
        raise Fault("url-denied") from None
    return url


def clean(value):
    value = remote_web.SENSITIVE.sub("[redacted]", value)
    return re.sub(r"\S*%\S*", lambda m: "[redacted]" if remote_web.sensitive(m[0]) else m[0], value)


def unwrap_search_url(url):
    u = urlsplit(url)
    host = (u.hostname or "").lower()
    if (host == "bing.com" or host.endswith(".bing.com")) and u.path.startswith("/ck/a"):
        raw = parse_qs(u.query).get("u", [""])[0]
        if raw.startswith("a1"):
            b64 = raw[2:]
            b64 += "=" * (-len(b64) % 4)
            try:
                decoded = base64.urlsafe_b64decode(b64.encode()).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                decoded = ""
            if decoded.startswith("https://"):
                return decoded
        elif raw.startswith("http"):
            return unquote(raw)
    if host == "r.search.yahoo.com" or host.startswith("r.search.yahoo."):
        m = re.search(r"(?:^|/)RU=([^/]+)", u.path)
        if m:
            return unquote(m.group(1))
    if (host == "google.com" or host.endswith(".google.com")) and u.path == "/url":
        qs = parse_qs(u.query)
        target = (qs.get("q") or qs.get("url") or [""])[0]
        if target.startswith("https://"):
            return target
    return url


def search_relevant(query, page, domain=None):
    host = (urlsplit(page.get("url") or "").hostname or "").lower()
    if domain and (host == domain or host.endswith("." + domain)):
        return True
    results = page.get("results") or []
    if domain:
        for h in results[:10]:
            hhost = (urlsplit(h["url"]).hostname or "").lower()
            if hhost == domain or hhost.endswith("." + domain):
                return True
    terms = [t for t in re.findall(r"[a-z0-9][a-z0-9'-]{3,}", query.lower())
             if t not in STOPWORDS and not t.isdigit()]
    terms += [t for t in re.findall(r"[\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]{3,}", query)]
    if not terms:
        return True
    blob = " ".join((h.get("title", "") + " " + h["url"] + " " + h.get("snippet", "")).lower()
                    for h in results[:10])
    return any(t in blob for t in terms)


def search_url(query, site, language="zh", domain=None):
    key = site.lower().replace(".", "-").replace(" ", "-")
    key = {"duckduckgo": "duckduckgo-html", "yahoo": "yahoo-us", "yandex": "yandex-com"}.get(key, key)
    if not query.strip() or len(query) > 300 or remote_web.sensitive(query) or re.search(r"[\x00-\x1f]", query):
        raise Fault("invalid-query")
    if not remote_web.LANGUAGE.fullmatch(language):
        raise Fault("invalid-language")
    if domain:
        if not re.fullmatch("[a-z0-9.-]+", domain):
            raise Fault("invalid-domain")
        safe("https://" + domain)
        if not query.lower().startswith("site:" + domain + " "):
            query = "site:" + domain + " " + query
    if key == "searx":
        origin = os.getenv("RESEARCH_SEARX", "").rstrip("/")
        if not origin or urlsplit(origin).path or "?" in origin:
            raise Fault("searx-config")
        template, wait = safe(origin) + "/search?q={query}&language=" + language, "done"
    elif key == "bing-intl":
        market = {"zh": "zh-CN", "ja": "ja-JP", "ko": "ko-KR"}.get(language, "en-US")
        template = "https://www.bing.com/search?q={query}&cc=us&mkt=" + market
        key, wait = "bing", "domcontentloaded"
    elif key in ENGINES:
        template, wait = ENGINES[key]
    else:
        raise Fault("unknown-engine")
    return key, safe(template.format(query=quote(query, safe=""))), wait


def remote(host, spec):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]*", host):
        raise Fault("ssh-alias")
    # Ship a reviewed, fixed reader. Data is never interpolated into a shell command.
    program = Path(remote_web.__file__).read_text(encoding="utf8") + "\nmain(json.loads(" + repr(json.dumps(spec)) + "))\n"
    # Retry only if OpenSSH positively identifies a pre-banner close. Once the
    # server has announced its protocol, delivery is uncertain. Never replay it.
    for attempt in range(2):
        try:
            proc = subprocess.run(["ssh", "-v", "-T", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes",
                                   "-oConnectTimeout=6", host, "timeout 115s python3 -I -B -"],
                                  input=program.encode(), capture_output=True, timeout=125)
        except subprocess.TimeoutExpired:
            raise Fault("timeout") from None
        except OSError:
            raise Fault("ssh-missing") from None
        if not proc.returncode:
            break
        log = (proc.stderr or b"").lower()
        if (proc.returncode == 255 and not proc.stdout and b"local version string" in log
                and b"remote protocol version" not in log and b"authenticated to " not in log
                and b"sending command:" not in log
                and (b"connection closed" in log or b"exceeded maxstartups" in log
                     or b"kex_exchange_identification: banner line 0: not allowed at this time" in log)):
            if not attempt:
                time.sleep(2)
                continue
            raise Fault("ssh-preauth-closed")
        if b"permission denied" in log or b"host key verification failed" in log:
            raise Fault("ssh-auth-or-host-key")
        raise Fault("timeout" if proc.returncode == 124 else "ssh-error")
    try:
        response = json.loads(proc.stdout)
        if not isinstance(response, dict) or "state" not in response:
            raise ValueError()
        if attempt:
            response["ssh_preauth_closes"] = attempt
        return response
    except ValueError:
        raise Fault("remote-protocol") from None


def parse_html(raw, final, engine=None, *, status=200, row=None):
    from bs4 import BeautifulSoup

    if (re.search(r"/(?:captcha|recaptcha)(?:/|$)", urlsplit(final).path, re.I)
            or status == 202 and b"waf" in raw[:16384].lower()):
        return dict(state="challenge")
    soup = BeautifulSoup(raw.decode("utf8", errors="replace"), "html.parser")
    for node in soup.select("script,style,template,noscript,svg"):
        node.decompose()
    title = clean(soup.title.get_text(" ", strip=True)[:240]) if soup.title else ""
    body = soup.body or soup
    # Paragraph-only article extraction silently discarded tables embedded in articles.
    paragraphs = [] if body.select_one("table") else body.select("article p")
    text = clean("\n".join(t.get_text("", strip=False).strip() for t in paragraphs) or
                 body.get_text("\n", strip=True))[:30000]
    sample = (title + "\n" + text[:1600]).lower()
    blocked = [
        ("challenge", r"unusual traffic|captcha|verify you are human|just a moment\.\.\.|security verification|百度安全验证|请输入验证码|此验证码用于确认|验证码[：:]|人机验证|are you a robot|select all squares"),
        ("rate-limit", r"too many requests|rate limit exceeded|访问过于频繁"),
        ("auth-required", r"sign in to continue|access key required|请先登录|登录后继续|^sign in [|–-]"),
        ("forbidden", r"access denied|403 forbidden|无权访问"),
        ("consent", r"before you continue to|consent\.yahoo\.com|accept cookies to continue"),
    ]
    for code, pattern in blocked:
        if re.search(pattern, sample):
            return dict(state=code)
    if engine and re.search(r"no results (?:found|for)|did not match any documents|没有找到与|未找到相关结果|找不到和您查询", sample):
        return dict(state="no-results")
    links, hits, seen = [], [], set()
    for a in body.select("a[href]")[:700]:
        label = clean(a.get_text(" ", strip=True))[:260]
        if not label:
            continue
        try:
            target = urljoin(final, a["href"]).split("#", 1)[0]
            if engine in ("duckduckgo-html", "duckduckgo-lite"):
                target = parse_qs(urlsplit(target).query).get("uddg", [target])[0]
            safe(target)
        except (Fault, ValueError):
            continue
        links.append([label, target])
    for embed in body.select("iframe[src], embed[src], object[data]")[:20]:
        try:
            target = safe(urljoin(final, embed.get("src") or embed.get("data")).split("#", 1)[0])
            if urlsplit(target).path.lower().endswith(".pdf"):
                links.append(["PDF", target])
        except (Fault, ValueError):
            continue
    if not text and (engine or not links):
        return dict(state="empty")
    if engine:
        for a in body.select(SELECTORS.get(engine, GENERIC)):
            if not a.has_attr("href"):
                continue
            label = clean(a.get_text(" ", strip=True))[:260]
            try:
                dest = urljoin(final, a["href"]).split("#", 1)[0]
                if engine == "baidu":
                    parent = a.find_parent(attrs={"mu": True})
                    if not parent or "/baidu.php" in dest:
                        continue
                    dest = parent["mu"].split("#", 1)[0]
                else:
                    dest = unwrap_search_url(dest)
                if engine.startswith("duckduckgo-"):
                    dest = parse_qs(urlsplit(dest).query).get("uddg", [dest])[0]
                safe(dest)
                if (not label or dest in seen or dest == final or
                        urlsplit(dest).hostname == urlsplit(final).hostname and
                        (urlsplit(dest).path in ("/", "/search", "/s", "/web") or engine == "google")):
                    continue
            except (Fault, ValueError):
                continue
            seen.add(dest)
            container = parent if engine == "baidu" else a.find_parent(["article", "li"]) or a.parent
            if engine == "bing" and container:
                container = container.select_one(".b_caption p") or container
            if engine.startswith("duckduckgo-"):
                box = a.find_parent(class_="result")
                if box:
                    container = box.select_one(".result__snippet") or box
            snippet = clean(container.get_text(" ", strip=True))[:800] if container else ""
            hits.append(dict(title=label, url=dest, snippet=snippet))
            if len(hits) == 20:
                break
    page = dict(state="unparsed" if engine and not hits else "ok", text=text, title=title,
                links=links[:300], results=hits)
    if row:
        page["table_matches"] = []
        for index, table in enumerate(body.find_all("table", limit=50), 1):
            first = []
            for number, tr in enumerate(table.find_all("tr", limit=3000), 1):
                if tr.find_parent("table") is not table:
                    continue
                cells = [clean(c.get_text(" ", strip=True))[:200]
                         for c in tr.find_all(["th", "td"], recursive=False, limit=24)]
                if row in cells:
                    page["table_matches"].append(dict(table=index, row=number, cells=cells, first=first[:]))
                    if len(page["table_matches"]) == 5:
                        return page
                elif len(first) < 3:
                    first.append(cells)
    return page


class Web:
    def __init__(self, host, store=None, *, transport=None):
        self.host, self.store = host, store
        self.transport = transport or (local_read if host in ("", "local") else remote)

    def search(self, query, site="auto", language="zh", domain=None, engines=None, proxy=None):
        if site != "auto" and engines is None:
            engine, url, wait = search_url(query, site, language, domain)
            extra = {"proxy": proxy} if proxy is not None else {}
            page = self.fetch(url, language=language, wait=wait, engine=engine, **extra)
            page["evidence"].update(query=query, domain=domain)
            page["site"] = site
            return page
        if engines is not None:
            chain = ([site] if site != "auto" else []) + [e for e in engines if e != site]
        else:
            chain = list(AUTO_CHAIN)
        ordered = []
        for key in chain:
            if key not in AUTO_ROUTES:
                raise Fault("unknown-engine")
            if key not in ordered:
                ordered.append(key)
        chain = ordered[:5]
        if not chain:
            raise Fault("unknown-engine")
        search_url(query, chain[0], language, domain)
        proxy_mode = proxy or "preferred"
        tried, last = [], dict(state="empty", evidence={})
        for key in chain:
            engine, url, wait = search_url(query, key, language, domain)
            try:
                page = self.fetch(url, language=language, wait="domcontentloaded",
                                  engine=engine, proxy=proxy_mode)
            except Fault as error:
                page = dict(state=str(error), evidence={})
            state = page["state"]
            if state == "ok":
                final_host = (urlsplit(page.get("url") or page.get("evidence", {}).get("url", "")).hostname or "").lower()
                if (key == "bing-intl" and final_host != "www.bing.com") or not search_relevant(query, page, domain):
                    state = page["state"] = "unrelated"
            entry = {"site": key, "state": state}
            if state == "ok":
                entry["hits"] = len(page.get("results", []))
            tried.append(entry)
            last = page
            if state in ("ok", "no-results"):
                last["site"] = key
                break
        last.setdefault("evidence", {}).update(query=query, domain=domain, search_sites=tried)
        return last

    def reverse(self, image_url, site, language="en"):
        if site not in REVERSE:
            raise Fault("unknown-engine")
        encoded = quote(safe(image_url), safe="")
        url = REVERSE[site].replace("ENC", encoded).replace("RAW", encoded)
        result = self.fetch(url, language=language)
        result["evidence"].update(engine=site, image_match="unverified")
        return result

    def fetch(self, url, *, language="zh", wait="done", engine=None, mode="browser", referrer=None, row=None,
              proxy="auto", delay_ms=None):
        if row is not None and (not 1 <= len(row) <= 120 or remote_web.sensitive(row)):
            raise Fault("invalid-row")
        if mode not in ("browser", "document", "http"):
            raise Fault("invalid-mode")
        if proxy not in PROXY_MODES:
            raise Fault("invalid-proxy")
        if delay_ms is not None and (type(delay_ms) is not int or not 0 <= delay_ms <= 3000):
            raise Fault("invalid-delay")
        if not remote_web.LANGUAGE.fullmatch(language):
            raise Fault("invalid-language")
        if wait not in remote_web.WAITS or (mode == "http" and wait != "done"):
            raise Fault("invalid-wait")
        if engine is not None and engine != "searx" and engine not in ENGINES:
            raise Fault("unknown-engine")
        spec = dict(url=safe(url), language=language, wait=wait, mode=mode)
        if proxy != "auto":
            spec["proxy"] = proxy
        if delay_ms:
            spec["delay_ms"] = delay_ms
        if referrer:
            if urlsplit(safe(referrer)).hostname != urlsplit(url).hostname:
                raise Fault("referrer-denied")
            spec["referrer"] = referrer
        result = self.transport(self.host, spec)
        evidence = dict(requested=url, mode=mode, engine=engine, language=language, wait=wait,
                        attempts=result["attempts"], status=result.get("status"),
                        at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        if referrer:
            evidence["parent"] = referrer
        if result.get("ssh_preauth_closes"):
            evidence["ssh_preauth_closes"] = result["ssh_preauth_closes"]
        if result["state"] != "ok":
            return dict(state=result["state"], evidence=evidence)
        raw = base64.b64decode(result["data"], validate=True)
        if not 0 < len(raw) <= MAX_BYTES:
            raise Fault("size")
        # Verification redirects may contain IP addresses and opaque identifiers.
        dest = result["url"]
        if re.search(r"/(?:captcha|recaptcha)(?:/|$)", urlsplit(dest).path, re.I):
            dest = dest.split("?", 1)[0].split("#", 1)[0]
        final = safe(dest)
        evidence.update(url=final, hops=result["hops"], bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        if mode == "document":
            if not raw.startswith(b"%PDF-") or b"%%EOF" not in raw[-4096:]:
                if b"<html" in raw[:1024].lower():
                    state = parse_html(raw, final, status=result["status"])["state"]
                    if state != "ok":
                        return dict(state=state, evidence=evidence)
                return dict(state="not-pdf", evidence=evidence)
            if self.store:
                evidence["object"] = self.store.raw(raw)
            return dict(state="ok", data=raw, evidence=evidence)
        page = parse_html(raw, final, engine, status=result["status"], row=row)
        if self.store and page.get("text"):
            evidence["text_sha256"] = self.store.raw(page["text"].encode())
        return dict(page, url=final, evidence=evidence)

    def download(self, url, referrer=None, language="zh", proxy="auto"):
        return self.fetch(url, mode="document", referrer=referrer, language=language, proxy=proxy)


def read_task(store, host, action, value, options, batch, *, transport=None):
    """Keep command receipts in the existing Harness, outside fact and memory tables."""
    from .store import digest
    client = Web(host, store, transport=transport)
    registry = Registry("web", search=client.search, fetch=client.fetch,
                        download=client.download, reverse=client.reverse)
    key, token, prior = store.claim({"role": "web", "action": action,
                                     "input_hash": digest([value, options, batch])})
    if prior:
        return dict(prior, reused=True)
    page = options.get("page")
    try:
        result = registry.call(action, value, **{k: v for k, v in options.items() if k != "page"})
        data = result.pop("data", None)
        if data and page is not None:
            from .ranking.sandbox import parse
            try:
                if type(page) is not int or not 1 <= page <= 60:
                    raise Fault("page-range")
                document = store.root / "raw" / result["evidence"]["object"]
                info = parse("pdfinfo", ["-"], document=document).decode()
                pages = int(re.search(r"(?m)^Pages:\s+(\d+)", info)[1])
                if page > pages:
                    raise Fault("page-range")
                raw = parse("pdftotext", ["-f", str(page), "-l", str(page), "-", "-"], document=document)
                text = clean(raw.decode().strip())[:30000]
                result["evidence"].update(page=page, pages=pages)
                if text:
                    result["text"] = text
                    result["evidence"]["page_sha256"] = store.raw(text.encode())
                else:
                    result["state"] = "ocr-required"
            except Fault as error:
                result["state"] = str(error)
            except (OSError, subprocess.SubprocessError, TypeError, ValueError):
                result["state"] = "pdf-parse"
        if result["state"] not in ("ok", "no-results"):
            result.update(reason=result["state"], state="error")
        if result.get("text"):
            result["text"] = result["text"][:1600]
        if action == "search":
            result.pop("links", None)
        elif "links" in result:
            links = result["links"]
            relevant = [row for row in links if re.search(
                "预算|决算|财务|信息公开|附件|下载|\\.pdf", " ".join(row), re.I)]
            result["links"] = (relevant + [row for row in links if row not in relevant])[:40]
    except Fault as error:
        result = dict(state="error", reason=str(error))
    result.update(task=key, action=action)
    return dict(store.finish(key, token, result), reused=False)


def web_command(args, store):
    if args.action == "search":
        options = dict(site=args.site or "auto", language=args.language, domain=args.domain)
        raw = getattr(args, "engines", None)
        if raw:
            options["engines"] = [x.strip() for x in raw.split(",") if x.strip()]
    elif args.action == "reverse":
        if not args.site:
            raise Fault("image-engine-required")
        options = dict(site=args.site, language=args.language)
    elif args.action == "download":
        options = dict(referrer=args.referrer, page=args.page, language=args.language)
    else:
        options = dict(mode=args.mode, language=args.language, wait=args.wait)
        if args.row:
            options["row"] = args.row
    return read_task(store, os.getenv("RESEARCH_SSH", ""), args.action, args.value, options, args.batch)
