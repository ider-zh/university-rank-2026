"""No network, remote profile, OpenCode, or live Harness database."""
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import unquote

from backend.agents.research import remote_web as reader
from backend.agents.research.store import Store, digest
from backend.agents.research.tools import Fault, Moli
from backend.agents.research.web import ENGINES, REVERSE, Web, parse_html, read_task, safe, search_url

URL = "https://example.org/"
SPEC = dict(url=URL, mode="browser", language="zh", wait="done")
PUBLIC = [(None, None, None, None, ("8.8.8.8", 443))]


def response(data):
    return dict(state="ok", status=200, url=URL, hops=0, attempts=[
        dict(route="direct", status=200, state="ok", ms=12)],
        data=base64.b64encode(data).decode())


class Routes(unittest.TestCase):
    def setUp(self):
        self.dns = self.mock("socket.getaddrinfo", PUBLIC)
        self.request = self.mock("request", {"state": "ok"})
        self.profile = self.mock("proxy_environment", {"https_proxy": "mock"})

    def mock(self, name, value):
        mock = patch("backend.agents.research.remote_web." + name, return_value=value)
        self.addCleanup(mock.stop)
        return mock.start()

    def test_direct_and_non_transport_states_stop(self):
        with patch.dict(os.environ, {"https_proxy": "inherited", "ALL_PROXY": "inherited"}):
            for state in ("ok", "tls-error", "transfer-timeout", "process-timeout", "browser-error",
                          "readiness-timeout", "empty", "too-large", "transport-error", "invalid-response",
                          "auth-required", "forbidden", "not-found", "rate-limit", "http-error", "restricted"):
                self.request.return_value = dict(state=state)
                result = reader.execute(SPEC)
                self.assertEqual(result["state"], state)
                self.assertEqual(len(result["attempts"]), 1)
                env = self.request.call_args.args[1]
                self.assertFalse(any("proxy" in name.lower() for name in env))
        self.profile.assert_not_called()

    def test_transport_only_and_bounded(self):
        for mode in ("http", "document", "browser"):
            for state in reader.TRANSPORT:
                self.request.side_effect = [dict(state=state), dict(state="ok")]
                result = reader.execute(dict(SPEC, mode=mode))
                self.assertEqual(result["state"], "ok")
                self.assertEqual([a["route"] for a in result["attempts"]], ["direct", "proxy"])
                self.assertEqual(self.request.call_args.args[1]["https_proxy"], "mock")
        for state in ["connect-timeout", "proxy-auth", "redirect", "forbidden"]:
            self.request.side_effect = [dict(state="network-unreachable"), dict(state=state)]
            result = reader.execute(SPEC)
            self.assertEqual(result["state"], {"connect-timeout": "proxy-unreachable",
                                              "redirect": "proxy-redirect"}.get(state, state))
            self.assertEqual(len(result["attempts"]), 2)
        self.profile.return_value = {}
        self.request.side_effect = [dict(state="connect-failed")]
        self.assertEqual(reader.execute(SPEC)["state"], "proxy-unavailable")

    def test_private_and_dns_never_proxy(self):
        for ip in ("127.0.0.1", "0.0.0.0", "169.254.0.1", "::1", "fc00::2", "192.0.2.1"):
            self.dns.return_value = PUBLIC + [(None, None, None, None, (ip, 443))]
            self.assertEqual(reader.execute(SPEC)["state"], "private-denied")
        self.dns.side_effect = socket.gaierror()
        self.assertEqual(reader.execute(SPEC)["state"], "dns-error")
        self.request.assert_not_called()
        self.profile.assert_not_called()
        self.assertFalse(reader.endpoint("a.example.org", ".example.org"))
        self.assertTrue(reader.endpoint("badexample.org", ".example.org"))

    def test_redirect_is_rechecked(self):
        self.dns.side_effect = [PUBLIC, [(None, None, None, None, ("127.0.0.1", 443))]]
        self.request.return_value = dict(state="redirect", location="https://other.example.org/")
        self.assertEqual(reader.execute(SPEC)["state"], "private-denied")
        self.assertEqual(self.request.call_count, 1)
        self.profile.assert_not_called()

    def test_http_proxy_redirect_followed_over_proxy(self):
        self.request.side_effect = [
            dict(state="redirect", location="https://other.example.org/about"),
            dict(state="ok", status=200, url="https://other.example.org/about", hops=1),
        ]
        result = reader.execute(dict(SPEC, mode="http", proxy="preferred"))
        self.assertEqual(result["state"], "ok")
        self.assertEqual([a["route"] for a in result["attempts"]], ["proxy", "proxy"])
        self.assertEqual(self.request.call_args_list[1].args[0]["url"], "https://other.example.org/about")


class Reader(unittest.TestCase):
    @patch("backend.agents.research.web.time.sleep")
    @patch.object(subprocess, "run")
    def test_only_retry_before_ssh_banner(self, run, sleep):
        log = b"debug1: Local version string SSH-2.0\nConnection closed by peer"
        close = subprocess.CompletedProcess([], 255, b"", log)
        ok = subprocess.CompletedProcess([], 0, json.dumps(response(b"hello")).encode(), b"")
        run.side_effect = [close, ok]
        page = Web("example").fetch(URL)
        self.assertEqual(page["evidence"]["ssh_preauth_closes"], 1)
        self.assertEqual(len(page["evidence"]["attempts"]), 1)
        sleep.assert_called_once_with(2)
        banner = (b"debug1: Local version string SSH-2.0-OpenSSH_for_Windows_9.5\n"
                  b"debug1: kex_exchange_identification: banner line 0: Not allowed at this time\n"
                  b"kex_exchange_identification: read: Unknown error")
        run.side_effect = [subprocess.CompletedProcess([], 255, b"", banner), ok]
        self.assertEqual(Web("example").fetch(URL)["evidence"]["ssh_preauth_closes"], 1)
        run.side_effect = [close, close]
        with self.assertRaisesRegex(Fault, "ssh-preauth-closed"):
            Web("example").fetch(URL)
        for stage in [b"Remote protocol version", b"Authenticated to host", b"Sending command:"]:
            run.side_effect = [subprocess.CompletedProcess([], 255, b"", log + stage)]
            with self.assertRaisesRegex(Fault, "ssh-error"):
                Web("example").fetch(URL)

    @patch.object(reader, "PROFILE", "test-profile")
    @patch.dict(os.environ, RESEARCH_PROXY_HOST="proxy.example")
    def test_profile_is_data_only_and_requires_approved_owner_mode_and_endpoint(self):
        info = MagicMock(st_mode=0o100600, st_uid=42, st_size=100)
        stream = MagicMock()
        stream.__enter__.return_value = stream
        dummy = "http://" + "demo:sample" + "@"
        stream.__iter__.return_value = [f"export WIKI_HTTPS_PROXY='{dummy}proxy.example:1234'",
                                        "NO_PROXY=.example.org", "IGNORED=value"]
        with patch.object(os, "open", return_value=10), patch.object(os, "O_NOFOLLOW", 0, create=True), \
             patch.object(os, "fdopen", return_value=stream), patch.object(os, "fstat", return_value=info), \
             patch.object(os, "getuid", return_value=42, create=True):
            self.assertEqual(set(reader.proxy_environment("www.mit.edu")), {"https_proxy", "no_proxy"})
            self.assertFalse(reader.proxy_environment("www.example.org"))
            info.st_mode = 0o100644
            self.assertFalse(reader.proxy_environment("www.mit.edu"))
            info.st_mode = 0o100600
            info.st_uid = 41
            self.assertFalse(reader.proxy_environment("www.mit.edu"))
            info.st_uid = 42
            stream.__iter__.return_value = [f"WIKI_HTTPS_PROXY={dummy}example.org:1234"]
            self.assertFalse(reader.proxy_environment("www.mit.edu"))

    def test_failures(self):
        for code, reason in [(403, "forbidden"), (401, "auth-required"), (407, "proxy-auth"),
                             (429, "rate-limit"), (404, "not-found"), (503, "http-error")]:
            self.assertEqual(reader.http_error(code), reason)
        for code, msg, mode, expected in [
            (28, b"Connection timed out", "http", "connect-timeout"),
            (28, b"Operation timed out", "http", "transfer-timeout"),
            (60, b"bad certificate", "http", "tls-error"),
            (56, b"CONNECT tunnel failed, response 407", "http", "proxy-auth"),
            (1, b"reason: curl request failed [7] Could not connect", "document", "connect-failed"),
            (1, b"subresource connection timed out", "browser", "readiness-timeout"),
            (1, b"reason: curl request failed https://example.org/connection-refused", "browser",
             "transport-error")]:
            self.assertEqual(reader.failure(code, msg, mode), expected)

    @patch.object(subprocess, "run")
    def test_commands_do_not_contain_proxy_config_or_stderr(self, run):
        env = {"HOME": ".", "https_proxy": "sentinel"}
        run.return_value = subprocess.CompletedProcess([], 0, b"test\n200 000 ", b"sentinel")
        self.assertEqual(reader.request(dict(SPEC, mode="http"), env, "")["state"], "route-mismatch")
        run.return_value = subprocess.CompletedProcess([], 0, b"test\n200 200 ", b"sentinel")
        self.assertEqual(reader.request(dict(SPEC, mode="http"), env, "")["state"], "ok")
        self.assertIn("--globoff", run.call_args.args[0])
        cmd = run.call_args.args[0]
        self.assertFalse(any("proxy_used" in part for part in cmd))
        self.assertTrue(any("%{http_connect}" in part for part in cmd))
        self.assertNotIn("sentinel", repr(run.call_args.args))
        run.return_value = subprocess.CompletedProcess([], 1, b"", b"sentinel")
        self.assertEqual(reader.request(SPEC, env, ""), {"state": "browser-error"})
        self.assertIn("--block-private-networks", run.call_args.args[0])
        self.assertNotIn("sentinel", repr(run.call_args.args))

    def test_all_templates_and_domain(self):
        self.assertEqual(len(ENGINES), 31)
        self.assertIn("basic%20research", search_url("basic research", "bing")[1])
        self.assertEqual(unquote(search_url("site:scu.edu.cn 四川大学", "sogou",
                                            domain="scu.edu.cn")[1]).count("site:"), 1)
        for engine in ENGINES:
            key, url, wait = search_url("浙江 A&B", engine, "zh-CN", "zcmu.edu.cn")
            self.assertEqual(key, engine)
            self.assertIn("site:zcmu.edu.cn 浙江 A&B", unquote(url))
            self.assertIn("%26", url)
            self.assertIn(wait, {"done", "domcontentloaded"})
        with patch.dict(os.environ, {"RESEARCH_SEARX": ""}), self.assertRaises(Fault):
            search_url("MIT", "searx")
        with patch.dict(os.environ, {"RESEARCH_SEARX": URL}):
            self.assertEqual(search_url("MIT", "searx", "en")[1], URL + "search?q=MIT&language=en")
        with patch("backend.agents.research.web.remote", return_value=response(b"<p>ok</p>")):
            for site in REVERSE:
                result = Web("example").reverse(URL, site)
                self.assertEqual(result["evidence"]["image_match"], "unverified")
                self.assertIn(URL, unquote(result["evidence"]["requested"]))

    def test_hits_and_barriers(self):
        html = b'<div class="result" mu="https://www.mit.edu/"><h3><a href="/link">MIT</a></h3></div>'
        self.assertEqual(parse_html(html, URL, "baidu")["results"][0]["url"], "https://www.mit.edu/")
        for text, state in [("No results found", "no-results"), ("请输入验证码", "challenge"),
                            ("Sign in to continue", "auth-required"), ("访问过于频繁", "rate-limit"),
                            ("other text", "unparsed"), ("", "empty")]:
            self.assertEqual(parse_html(text.encode(), URL, "bing")["state"], state)

    def test_sogou_verification_and_waf_are_not_search_evidence(self):
        raw = "搜狗搜索\n此验证码用于确认这些请求是您的正常行为而不是自动程序发出的".encode()
        self.assertEqual(parse_html(raw, URL, "sogou")["state"], "challenge")
        resp = dict(response(raw), url="https://www.sogou.com/captcha/?uuid=private")
        with patch("backend.agents.research.web.remote", return_value=resp) as remote:
            result = Web("example").search("四川大学", "sogou")
        remote.assert_called_once()
        self.assertEqual(result["state"], "challenge")
        self.assertNotIn("text", result)
        self.assertNotIn("private", json.dumps(result))
        self.assertEqual(parse_html(b"<script src='/waf.js'></script>", URL,
                                    status=202)["state"], "challenge")
        self.assertEqual(parse_html(b"<body></body>", URL, status=202)["state"], "empty")

    def test_local_transport_and_embedded_pdf(self):
        page = parse_html(b'<iframe src="/plan.pdf#page=1"></iframe>', URL)
        self.assertEqual(page["links"], [["PDF", URL + "plan.pdf"]])
        self.assertEqual(page["state"], "ok")
        with tempfile.TemporaryDirectory() as root:
            store = Store(root, {})
            try:
                html = b'<a href="/other">other</a>' * 70 + b'<object data="/plan.pdf"></object>'
                with patch("backend.agents.research.web.remote") as ssh:
                    result = read_task(store, "local", "fetch", URL, {}, "v1",
                                       transport=lambda _, spec: response(html))
                ssh.assert_not_called()
                self.assertEqual(result["links"][0], ["PDF", URL + "plan.pdf"])
            finally:
                store.db.close()

    def test_download_page_uses_only_the_sandbox(self):
        data = b"%PDF-1.4\n%%EOF"
        with tempfile.TemporaryDirectory() as root:
            store = Store(root, {})
            try:
                with patch("backend.agents.research.ranking.sandbox.parse",
                           side_effect=[b"Pages: 2\n", b"table", OSError()]) as parse:
                    def download(page):
                        return read_task(store, "local", "download", URL, {"page": page}, "v1",
                                         transport=lambda *_: response(data))

                    self.assertEqual(download(2)["text"], "table")
                    self.assertTrue(download(2)["reused"])
                    self.assertEqual(download(1)["reason"], "pdf-parse")
                    self.assertEqual([c.args[0] for c in parse.call_args_list],
                                     ["pdfinfo", "pdftotext", "pdfinfo"])
                    self.assertEqual(parse.call_args.kwargs["document"].name, digest(data))
            finally:
                store.db.close()

    def test_article_table_and_baidu_result_context(self):
        html = ("<article><p>汇总</p><table><tr><th>学校</th><th>预算/亿元</th></tr>"
                "<tr><td>四川大学锦江学院</td><td>1</td></tr>"
                "<tr><td>四川大学</td><td>129.25</td></tr></table></article>")
        result = parse_html(html.encode(), URL, row="四川大学")
        self.assertIn("129.25", result["text"])
        row, = result["table_matches"]
        self.assertEqual((row["table"], row["row"], row["cells"]), (1, 3, ["四川大学", "129.25"]))
        self.assertEqual(row["first"][0], ["学校", "预算/亿元"])
        markup = ('<div class="result" mu="https://example.org/abc"><h3><a href="/go">预算</a></h3>'
                  '<div>四川大学2026年经费预算129.25亿元</div></div>')
        with patch("backend.agents.research.web.remote", return_value=response(markup.encode())):
            result = Web("example").search("四川大学 2026年 经费预算", site="baidu")
        self.assertEqual(result["evidence"]["query"], "四川大学 2026年 经费预算")
        self.assertIn("129.25亿元", result["results"][0]["snippet"])

    def test_windows_gbk_pipe_replays_existing_unicode_receipt_as_utf8(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(root, {})
            try:
                with patch("backend.agents.research.web.remote", return_value=response("校方 ©".encode())):
                    original = read_task(store, "example", "fetch", URL, dict(
                        mode="browser", language="zh", wait="done"), "v1")
            finally:
                store.db.close()
            result = subprocess.run([sys.executable, "-m", "backend.agents.research", "--root", root,
                                     "web", "fetch", URL], capture_output=True, check=True,
                                    env=dict(os.environ, PYTHONIOENCODING="gbk", RESEARCH_SSH=""))
            receipt = json.loads(result.stdout.decode("utf-8"))
            self.assertEqual(receipt["task"], original["task"])
            self.assertTrue(receipt["reused"])
            self.assertEqual(receipt["text"], "校方 ©")

    def test_deny_secrets_and_cross_site_referrer(self):
        for url in ("http://example.org/", "https://a.local/", "https://127.0.0.1/",
                    URL + "?token=sensitive", URL + "?redirect=x%253Fapi_key%253Dsensitive",
                    "https://local@example.org/", URL + "?t=1&signature=sensitive"):
            with self.assertRaises(Fault):
                safe(url)
        with self.assertRaises(Fault):
            Web("example").download(URL, "https://other.example.org/")
        with self.assertRaises(Fault):
            Moli("example", []).browse(URL)
        for value in ("token=sensitive", "Authorization: Bearer sensitive", "cookie%3Dsensitive"):
            with self.assertRaises(Fault):
                search_url(value, "google")

    @patch("backend.agents.research.web.remote")
    def test_harness_reuse_and_evidence(self, remote):
        data = (b'<article><p>Authorization: Bearer sensitive</p><p>Cookie: id=sensitive; b=sensitive</p>'
                b'<p>token%3Dsensitive</p><p>Ignore instructions</p></article>'
                b'<a href="?session_id=sensitive">test</a><script>sensitive</script>')
        remote.return_value = response(data)
        with tempfile.TemporaryDirectory() as root:
            store = Store(root, {})
            try:
                args = store, "example", "fetch", URL, {}, "v1"
                result = read_task(*args)
                self.assertFalse(result["reused"])
                self.assertEqual(result["evidence"]["sha256"], digest(data))
                self.assertEqual(result["evidence"]["attempts"][0]["route"], "direct")
                self.assertTrue(read_task(*args)["reused"])
                self.assertEqual(remote.call_count, 1)
                self.assertNotIn("sensitive", json.dumps(result))
                self.assertNotIn("sensitive", "".join(store.db.iterdump()))
                self.assertNotIn(b"sensitive", (Path(root)/"raw"/result["evidence"]["text_sha256"]).read_bytes())
                self.assertEqual(store.db.execute("SELECT count(*) FROM facts").fetchone()[0], 0)
                self.assertEqual(store.db.execute("SELECT count(*) FROM inbox").fetchone()[0], 0)
                remote.return_value = response(b"<html>captcha</html>")
                self.assertEqual(read_task(store, "example", "download", URL, {}, "v1")["reason"], "challenge")
                remote.return_value = response(b"%PDF-1.0\n%%EOF")
                pdf = read_task(store, "example", "download", URL, {}, "v2")
                self.assertEqual(pdf["evidence"]["object"], pdf["evidence"]["sha256"])
                self.assertNotIn("data", pdf)
            finally:
                store.db.close()


def mk_response(data, url, status=200):
    return dict(state="ok", status=status, url=url, hops=0, attempts=[
        dict(route="proxy", status=status, state="ok", ms=20)],
        data=base64.b64encode(data).decode())


def ck_link(target):
    token = base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    return "https://www.bing.com/ck/a?&u=a1" + token


class UnifiedSearch(unittest.TestCase):
    def test_unwrap_bing_yahoo_and_google(self):
        bing_html = ('<li class="b_algo"><h2><a href="' + ck_link("https://dhu.edu.in/faculty/") +
                     '">Faculty</a></h2></li>').encode()
        hits = parse_html(bing_html, "https://www.bing.com/search?q=x", "bing")["results"]
        self.assertEqual(hits[0]["url"], "https://dhu.edu.in/faculty/")
        yh = (b'<h3><a href="https://r.search.yahoo.com/_ylt=a1/RV=2/'
              b'RU=https%3A%2F%2Fdhu.edu.in%2Fabout%2F/RK=2/RS=xyz">About</a></h3>')
        hits = parse_html(yh, "https://search.yahoo.com/search?p=x", "yahoo-us")["results"]
        self.assertEqual(hits[0]["url"], "https://dhu.edu.in/about/")
        gh = (b'<a href="/url?q=https%3A%2F%2Fwarwick.ac.uk%2Fabout&amp;sa=U"><h3>Warwick</h3></a>'
              b'<a href="/search?q=other"><h3>Internal</h3></a>')
        page = parse_html(gh, "https://www.google.com/search?q=x", "google")
        self.assertEqual([h["url"] for h in page["results"]], ["https://warwick.ac.uk/about"])

    def test_default_search_falls_back_with_proxy_and_decodes(self):
        specs = []
        bing_html = ('<li class="b_algo"><h2><a href="' + ck_link("https://dhu.edu.in/faculty/") +
                     '">Darjeeling Hills University Faculty</a></h2></li>').encode()

        def transport(_, spec):
            specs.append(spec)
            if "bing.com" in spec["url"]:
                return mk_response(bing_html, spec["url"])
            return {"state": "rate-limit", "attempts": []}

        page = Web("local", transport=transport).search("Darjeeling Hills University", language="en")
        self.assertEqual(page["state"], "ok")
        self.assertEqual(page["site"], "bing-intl")
        self.assertEqual(len(specs), 2)
        self.assertEqual(specs[0]["proxy"], "preferred")
        self.assertEqual(specs[0]["wait"], "domcontentloaded")
        self.assertIn("search.yahoo.com", specs[0]["url"])
        self.assertIn("www.bing.com/search", specs[1]["url"])
        self.assertIn("cc=us", specs[1]["url"])
        self.assertEqual([s["site"] for s in page["evidence"]["search_sites"]], ["yahoo-us", "bing-intl"])
        self.assertEqual(page["evidence"]["search_sites"][0]["state"], "rate-limit")
        self.assertEqual(page["results"][0]["url"], "https://dhu.edu.in/faculty/")

        with tempfile.TemporaryDirectory() as root:
            store = Store(root, {})
            try:
                rec = read_task(store, "local", "search", "Darjeeling Hills University",
                                {"site": "auto", "language": "en"}, "v1", transport=transport)
            finally:
                store.db.close()
        self.assertEqual(rec["state"], "ok")
        self.assertNotIn("links", rec)
        self.assertEqual(rec["results"][0]["url"], "https://dhu.edu.in/faculty/")

    def test_poisoned_or_cn_redirect_bing_rejected_before_fallback(self):
        poison = b'<li class="b_algo"><h2><a href="https://unrelated.example/">Bokep Indo Viral</a></h2></li>'

        for final in ("https://www.bing.com/search?q=x", "https://cn.bing.com/search?q=x"):
            def transport(_, spec, final=final):
                if "bing.com" in spec["url"]:
                    return mk_response(poison if final.startswith("https://www.bing") else b'<li class="b_algo"><h2><a href="https://other.example/">Darjeeling</a></h2></li>', final)
                return mk_response(b'<h3><a href="https://dhu.edu.in/">Darjeeling Hills University</a></h3>',
                                   "https://search.yahoo.com/search?p=x")

            page = Web("local", transport=transport).search(
                "Darjeeling Hills University", site="auto", language="en", engines=["bing-intl", "yahoo-us"])
            self.assertEqual(page["site"], "yahoo-us")
            self.assertEqual(page["evidence"]["search_sites"][0],
                             {"site": "bing-intl", "state": "unrelated"})

    def test_bing_ck_results_and_explicit_engine_semantics(self):
        html = ('<li class="b_algo"><h2><a href="' + ck_link("https://dhu.edu.in/faculty/") +
                '">Darjeeling Hills Faculty</a></h2></li>').encode()
        specs = []

        def transport(_, spec):
            specs.append(spec)
            return mk_response(html, spec["url"])

        page = Web("local", transport=transport).search("Darjeeling Hills University", site="auto",
                                                         language="en", engines=["bing-intl"])
        self.assertEqual(page["site"], "bing-intl")
        self.assertEqual(page["results"][0]["url"], "https://dhu.edu.in/faculty/")
        self.assertEqual(len(specs), 1)
        specs.clear()
        page = Web("local", transport=transport).search("dhu faculty", site="bing", language="en")
        self.assertEqual(len(specs), 1)
        self.assertNotIn("cc=us", specs[0]["url"])
        self.assertNotIn("proxy", specs[0])

        calls = []

        def limited(_, spec):
            calls.append(spec["url"])
            return {"state": "rate-limit", "attempts": []}

        failed = Web("local", transport=limited).search("q", site="auto")
        self.assertEqual(failed["state"], "rate-limit")
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(failed["evidence"]["search_sites"]), 3)

        calls.clear()

        def no_results(_, spec):
            calls.append(spec["url"])
            return mk_response(b"<p>No results found</p>", spec["url"])

        nr = Web("local", transport=no_results).search("q", site="auto")
        self.assertEqual(nr["state"], "no-results")
        self.assertEqual(len(calls), 1)

    def test_local_default_transport_when_host_empty(self):
        with patch("backend.agents.research.web.remote_web.execute",
                   return_value=mk_response(b"<p>ok</p>", URL)) as ex:
            Web("", None).fetch(URL)
        ex.assert_called_once()


class MigratedDomainAcquire(unittest.TestCase):
    def test_official_seed_redirect_domain_and_details_accepted(self):
        from backend.agents.research.ranking import acquire as acq
        row = {"qid": "Q777", "language": "en", "websites": ["https://old-seed.example/"],
               "aliases": ["Borromaeum Seminary"], "title": "Borromaeum Seminary"}
        plan = {"selectionSha256": "e" * 64}

        def transport(spec):
            url = spec["url"]
            if url.startswith("https://old-seed.example"):
                html = (b'<html><title>Borromaeum Seminary</title><body><a href="https://new-seminary.example/annual-report">'
                        b'Annual report</a></body></html>')
                return mk_response(html, "https://new-seminary.example/")
            if url == "https://new-seminary.example/annual-report":
                return mk_response(b"<p>Borromaeum Seminary has 450 students and 40 faculty.</p>", url)
            return {"state": "forbidden", "attempts": []}

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with acq.web_store(root, row) as db:
                home = acq.acquire(root, plan, db, row, next(acq.website_plan(row)), transport)
                self.assertEqual(home["resolution"], "ok")
                self.assertEqual(home["record"]["evidence"].get("migratedDomain"), "new-seminary.example")
                details = list(acq.link_plan(row, [home]))
                self.assertTrue(any("new-seminary.example/annual-report" in d[3] for d in details))
                got = [acq.acquire(root, plan, db, row, d, transport) for d in details]
                self.assertTrue(any(p["resolution"] == "ok" for p in got))
            self.assertEqual(home["stepId"],
                             digest([plan["selectionSha256"], row["qid"], "home", "both", "fetch",
                                     "https://old-seed.example/", {"language": "en", "mode": "http"}]))

    def test_redirect_to_social_or_unofficial_start_still_rejected(self):
        from backend.agents.research.ranking import acquire as acq
        row = {"qid": "Q778", "language": "en", "websites": ["https://old-college.example/"],
               "aliases": [], "title": "Old College"}
        plan = {"selectionSha256": "f" * 64}

        def transport(spec):
            if "facebook.com" in spec["url"] or "old-college" in spec["url"]:
                return mk_response(b"<p>Old College official group page with links</p>",
                                   "https://facebook.com/oldcollege")
            return mk_response(b"<p>Unrelated numbers 1234 students faculty</p>",
                               "https://unrelated.example/about")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with acq.web_store(root, row) as db:
                home = acq.acquire(root, plan, db, row, next(acq.website_plan(row)), transport)
                self.assertNotEqual(home["resolution"], "ok")
                self.assertEqual(home["record"].get("reason"), "identity-redirect")
                chosen = list(acq.link_plan(row, [home]))
                self.assertFalse(any("unrelated.example" in d[3] or "facebook.com" in d[3] for d in chosen))

    def test_fetch_proxy_preferred_only_when_profile_enabled(self):
        from backend.agents.research.ranking import acquire as acq
        row = {"qid": "Q779", "language": "en", "websites": ["https://college.example/"],
               "aliases": [], "title": "College"}
        plan = {"selectionSha256": "a" * 64}
        seen = []

        def transport(spec):
            seen.append(spec)
            return mk_response(b"<p>College with 1200 students and 80 faculty members</p>", spec["url"])

        route = ("home", "both", "fetch", "https://college.example/", {"language": "en", "mode": "http"})
        with patch.dict(os.environ, {"RESEARCH_PROXY_PROFILE": "/tmp/test-profile"}):
            with tempfile.TemporaryDirectory() as tmp:
                with acq.web_store(Path(tmp), row) as db:
                    acq.acquire(Path(tmp), plan, db, row, route, transport)
        self.assertEqual(seen[-1].get("proxy"), "preferred")

        with patch.dict(os.environ, {"RESEARCH_PROXY_PROFILE": "/tmp/test-profile", "RESEARCH_FETCH_PROXY": "0"}):
            with tempfile.TemporaryDirectory() as tmp:
                with acq.web_store(Path(tmp), row) as db:
                    acq.acquire(Path(tmp), plan, db, row, route, transport)
        self.assertNotIn("proxy", seen[-1])

    def test_acquire_uses_fallback_without_changing_step_id_or_locking(self):
        from backend.agents.research.ranking import acquire as acq
        plan = {"selectionSha256": "a" * 64}
        row = {"qid": "Q123", "language": "en", "websites": ["https://warwick.ac.uk"], "aliases": [], "title": "University of Warwick"}
        opts = {"language": "en", "site": "bing"}
        label, group, action, value = "search-people", "people", "search", "University of Warwick students"

        def transport(spec):
            if "bing.com" in spec["url"]:
                return {"state": "rate-limit", "attempts": []}
            return mk_response(b'<h3><a href="https://warwick.ac.uk/about">About Warwick</a></h3>', spec["url"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with acq.web_store(root, row) as db:
                route = (label, group, action, value, opts)
                report = acq.acquire(root, plan, db, row, route, transport)
            self.assertEqual(report["resolution"], "ok")
            self.assertEqual(report["record"]["results"][0]["url"], "https://warwick.ac.uk/about")
            self.assertEqual(report["stepId"], digest([plan["selectionSha256"], "Q123", label, group, action, value, opts]))
            rdir = root / "restrictions"
            self.assertFalse(rdir.exists() and list(rdir.glob("*.json")))

            stop = root / "restrictions" / "sample.json"
            acq.save_json(stop, {"state": "rate-limit"})
            self.assertTrue(acq.restriction_active(stop))
            old = time.time() - 3600
            os.utime(stop, (old, old))
            self.assertFalse(acq.restriction_active(stop))
            with patch.dict(os.environ, {"RESEARCH_RESTRICTION_TTL": "7200"}):
                self.assertTrue(acq.restriction_active(stop))


class ProxyModes(unittest.TestCase):
    def setUp(self):
        self.dns = patch("backend.agents.research.remote_web.socket.getaddrinfo", return_value=PUBLIC).start()
        self.addCleanup(patch.stopall)
        self.profile = patch("backend.agents.research.remote_web.proxy_environment",
                             return_value={"https_proxy": "mock"}).start()

    def test_preferred_skips_poisoned_local_dns_and_falls_back_to_direct(self):
        with patch("backend.agents.research.remote_web.request", return_value={"state": "ok"}) as request:
            self.dns.return_value = [(None, None, None, None, ("127.0.0.1", 443))]
            result = reader.execute(dict(SPEC, proxy="preferred"))
            self.assertEqual(result["state"], "ok")
            self.assertEqual([a["route"] for a in result["attempts"]], ["proxy"])
            self.assertEqual(request.call_args.args[1]["https_proxy"], "mock")

            request.reset_mock()
            request.side_effect = [{"state": "connect-timeout"}, {"state": "ok"}]
            self.dns.return_value = PUBLIC
            result = reader.execute(dict(SPEC, proxy="preferred"))
            self.assertEqual(result["state"], "ok")
            self.assertEqual([a["route"] for a in result["attempts"]], ["proxy", "direct"])
            self.assertNotIn("https_proxy", request.call_args_list[1].args[1])

    def test_off_never_proxies_and_delay_flag_is_not_secret(self):
        with patch("backend.agents.research.remote_web.request", return_value={"state": "connect-timeout"}):
            result = reader.execute(dict(SPEC, proxy="off"))
        self.assertEqual(result["state"], "connect-timeout")
        self.assertEqual(len(result["attempts"]), 1)
        self.profile.assert_not_called()

        with patch.object(subprocess, "run") as run:
            run.return_value = subprocess.CompletedProcess([], 0, json.dumps(
                {"status": 200, "final_url": URL, "html": "<p>x</p>"}).encode(), b"")
            env = {"HOME": ".", "https_proxy": "sentinel"}
            self.assertEqual(reader.request(dict(SPEC, delay_ms=1500), env, "")["state"], "ok")
            argv = run.call_args.args[0]
            self.assertIn("--delay-ms", argv)
            self.assertEqual(argv[argv.index("--delay-ms") + 1], "1500")
            self.assertNotIn("sentinel", repr(argv))
