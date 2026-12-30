import json
import os
import sqlite3
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from backend.pipelines.video import ownership, youtube
from backend.pipelines.video.quota import Bucket, Deferred, Grant, Ledger
from backend.pipelines.video.workflow import exclusive, jsonlines, rows, run

DAY = datetime(2026, 7, 16, 7, tzinfo=UTC)
CHANNEL = "UC" + "a" * 22
A, B, C = ("a" * 11, "b" * 11, "c" * 11)
LIST = "PL0123456789"
ACCOUNT = dict(qid="Q1", name="University", platform="youtube", account_id=CHANNEL,
               url="https://www.youtube.com/channel/" + CHANNEL, status="verified",
               scope="institution", verified_at="2026-07-15T00:00:00Z", expires_at="2027-07-15T00:00:00Z",
               required_reviews=1, review_refs=["review"],
               evidence_refs=["site:school.edu", "wd:P2397"], is_primary=True)
BILI = dict(ACCOUNT, platform="bilibili", account_id="42", url="https://space.bilibili.com/42")
PUBLIC = dict(privacyStatus="public")


def response(items, **extra):
    return httpx.Response(200, json=dict(items=items, **extra))


class Youtube:
    def __init__(self):
        self.calls = []
        self.hide = set()
        self.unavailable = False

    def __call__(self, method, params, fallback):
        self.calls.append((method, params))
        if self.unavailable:
            raise httpx.ReadTimeout("sensitive")
        if method == "channels":
            return response([dict(id=CHANNEL, contentDetails=dict(relatedPlaylists=dict(uploads="uploads")),
                                  status=PUBLIC)])
        if method == "playlistItems":
            if params["playlistId"] == LIST:
                ids = [A, B, C]
            elif "pageToken" in params:
                ids = [A, C]
            else:
                return response([dict(contentDetails=dict(videoId=A))], nextPageToken="opaque")
            return response([dict(contentDetails=dict(videoId=i)) for i in ids])
        if method == "videos":
            return response([dict(id=i, contentDetails=dict(duration="PT1H2M3S"),
                                  snippet=dict(title=i, channelId="someone" if i == C else CHANNEL,
                                               publishedAt="2025-01-01T00:00:00Z"),
                                  status=dict(**PUBLIC, uploadStatus="processed", embeddable=False))
                             for i in params["id"].split(",") if i not in self.hide])
        if method == "playlists":
            return response([dict(id=LIST, status=PUBLIC, contentDetails=dict(itemCount=3),
                                  snippet=dict(title="物理講義", channelId=CHANNEL))])
        raise AssertionError(method)


class Video(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = patch.dict(os.environ, STATUS_ENABLED="0", VIDEO_220_PROXY="",
                              UNIRANK_MODEL_INDEX=str(self.root / "index.db"), UNIRANK_MODEL_INDEX_ID="")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.source = self.root / "accounts.jsonl"
        self.now = DAY
        self.youtube = Youtube()
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def execute(self, accounts=(ACCOUNT,), **kw):
        self.source.write_text(jsonlines(accounts), encoding="utf8")
        return run(self.root, self.source, pilot=True, clock=lambda: self.now, transport=self.youtube, **kw)

    def output(self, name="videos"):
        return list(rows(self.root / "video" / (name + ".jsonl")))

    def test_real_entry_pagination_dedup_and_withdrawal(self):
        first = self.execute()
        self.assertEqual((first["videos_new"], first["series_count"]), (2, 1))
        group, = self.output("series")
        self.assertEqual([x["id"] for x in group["episodes"]], [A, B])
        card, = self.output()[0]["items"]
        self.assertEqual((card["kind"], card["duration_seconds"], card["embeddable"]), ("series", 3723, False))
        before = len(self.youtube.calls)
        self.now += timedelta(minutes=2)
        self.assertEqual(self.execute(), first)
        self.assertEqual(before, len(self.youtube.calls))
        self.now += timedelta(days=1)
        self.youtube.hide.add(B)
        self.assertEqual(self.execute()["videos_removed"], 1)
        self.assertEqual(self.output("series"), [])
        self.assertEqual(self.output()[0]["items"][0]["kind"], "single")
        self.assertEqual(self.execute([dict(ACCOUNT, status="inactive")])["videos_removed"], 2)
        self.assertEqual(self.output(), [])

    def test_stale_deadline_and_timeout(self):
        self.execute()
        self.now += timedelta(days=1)
        self.youtube.unavailable = True
        failed = self.execute()
        self.assertEqual((failed["state"], failed["read_used"], failed["channels_synced"]), ("degraded", 1, 0))
        self.assertEqual(self.execute(), failed)
        self.assertTrue(self.output())
        self.now += timedelta(days=28)
        self.execute()
        self.assertFalse(self.output())
        self.assertNotIn(b"sensitive", (self.root / "ledger.sqlite").read_bytes())

    def test_unapproved_shared_and_conflicts(self):
        self.execute([dict(ACCOUNT, status="candidate"), dict(ACCOUNT, qid="Q2")])
        self.execute([dict(ACCOUNT, is_primary=False)])
        self.execute([dict(ACCOUNT, signed_off=False)])
        self.execute([dict(ACCOUNT, active=False)])
        self.execute([dict(ACCOUNT, scope="department")])
        self.execute([dict(ACCOUNT, required_reviews=2, review_refs=["one", "one"])])
        self.execute([dict(ACCOUNT, expires_at="2026-07-16T06:59:59Z")])
        self.execute([dict(ACCOUNT, evidence_refs=[])])
        self.assertFalse(self.youtube.calls)
        self.assertFalse(self.output())
        with self.assertRaises(ValueError):
            ownership.normalize(dict(ACCOUNT, url="https://youtube.com.evil/channel/" + CHANNEL))

    def test_pt_midnight_and_budget(self):
        limit = Bucket(limit=5, other_used=4, allocation=2)
        grant = Grant(project="shared", day_pt="2026-07-16", expires_at=DAY+timedelta(days=1),
                      search=limit, read=limit)
        ledger = Ledger(self.db, grant, clock=lambda: self.now, transport=self.youtube)
        ledger.get("channels", part="snippet", id=CHANNEL)
        ledger.get("channels", part="snippet", id=CHANNEL)
        with self.assertRaises(Deferred):
            ledger.get("channels", part="snippet", id="other")
        self.assertEqual(ledger.metrics()["read_used"], 1)
        self.assertEqual(ledger.metrics()["search_limit"], 1)
        prev = Ledger(self.db, grant, clock=lambda: DAY-timedelta(seconds=1))
        self.assertEqual(prev.day, "2026-07-15")
        self.assertIsNone(prev.metrics()["read_limit"])
        self.assertIsNone(Ledger(self.db).metrics()["search_limit"])

    def test_only_connection_failure_can_fallback(self):
        calls = []
        def send(method, params, fallback):
            calls.append(fallback)
            if not fallback:
                raise httpx.ConnectError("offline")
            return response([])
        policy = Bucket(limit=10000, other_used=20, allocation=9000)
        grant = Grant(project="one", day_pt="2026-07-16", expires_at=DAY+timedelta(days=1),
                      read=policy, search=policy)
        with patch.dict(os.environ, VIDEO_220_PROXY="1"):
            ledger = Ledger(self.db, grant, clock=lambda: DAY, transport=send)
            ledger.get("channels", part="snippet", id=CHANNEL)
            ledger.get("channels", part="snippet", id=CHANNEL)
            self.assertEqual(calls, [0, 1])
            self.assertEqual(ledger.metrics(), dict(proxy_fallbacks=1, search_limit=60, search_used=0,
                                                   read_used=2, read_limit=3000))
            ledger.transport = lambda *args: httpx.Response(403)
            with self.assertRaises(Deferred):
                ledger.get("channels", part="snippet", id="other")
            with self.assertRaises(Deferred):
                ledger.get("search", q="anything")
            self.assertEqual(ledger.metrics()["read_used"], 3)
            self.assertEqual(ledger.metrics()["search_used"], 0)

    def test_redacted_google_errors(self):
        from backend.pipelines.video.quota import diagnostic
        error = {"status": "INVALID_ARGUMENT", "message": "sensitive", "url": "private",
                 "errors": [{"reason": "invalidFilters"}, {"reason": "sensitive"}],
                 "details": [{"reason": "API_KEY_INVALID", "metadata": {"key": "sensitive"}}]}
        ledger = Ledger(self.db, pilot=True, transport=lambda *args: httpx.Response(400, json={"error": error}))
        with self.assertRaises(Deferred):
            ledger.get("channels", part="snippet,contentDetails", id=CHANNEL)
        safe = self.db.execute("SELECT diagnosis FROM failures").fetchone()[0]
        self.assertEqual(json.loads(safe), dict(http_status=400, status="INVALID_ARGUMENT",
                         reasons=["API_KEY_INVALID", "invalidFilters", "unknown"]))
        self.assertNotIn("sensitive", safe)
        self.assertEqual(diagnostic(400, b"x"*16385)["reasons"], ["unknown"])
        with self.assertRaises(Deferred):
            ledger.get("channels", part="snippet", id=CHANNEL)
        self.assertEqual(ledger.metrics()["read_used"], 1)
        tomorrow = ledger.clock() + timedelta(days=1)
        cap = Bucket(limit=5, other_used=0, allocation=1)
        from backend.pipelines.video.quota import PT
        grant = Grant(project="test", day_pt=tomorrow.astimezone(PT).date().isoformat(),
                      expires_at=tomorrow+timedelta(hours=1), read=cap, search=cap)
        resumed = Ledger(self.db, grant, clock=lambda: tomorrow, transport=self.youtube)
        with self.assertRaisesRegex(Deferred, "credential_paused"):
            resumed.get("channels", part="snippet", id=CHANNEL)
        self.assertEqual(resumed.metrics()["read_used"], 0)
        grant.credential_restored_at = tomorrow
        resumed.get("channels", part="snippet", id=CHANNEL)
        self.assertEqual(resumed.metrics()["read_used"], 1)

    def test_offline_release_checks_input_and_emits_deterministic_hashes(self):
        from backend.pipelines.video.release import assemble, checksum
        from backend.pipelines.video.articles import PICKS
        for file in ("accounts.jsonl", "public.jsonl", "ranked.jsonl", "articles.jsonl"):
            (self.root / file).touch()
        files = {p.name:checksum(p) for p in self.root.glob("*.jsonl")}
        summary = dict(files=files, public=0, schools_verified=0, schools_total=0,
                       accounts_pending=0, conflicts=0)
        (self.root / "summary.json").write_text(json.dumps(summary), encoding="utf8")
        mapping = self.root / "mapping.json"
        mapping.write_text(json.dumps(dict(qid="Q39913", platform="youtube",
             account_id="UCJ_3L5ElVq7fI0AAB91tfng", id="PLXY68w-grSxuuZTVuHufEYzLlV0pHzDDc",
             url="https://en.snu.ac.kr/snunow/snu_media/news?bbsidx=138633&md=v",
             original_url="https://people.snu.ac.kr/69/10", published_date="2022-11-07",
             links=["https://youtu.be/"+v for v, _ in PICKS], sha256="a"*64,
             original_sha256="b"*64, review_digest="d"*64, observed_at="2026-07-16T06:00:00Z",
             expires_at="2026-07-16T08:00:00Z")), encoding="utf8")
        def package(folder):
            return assemble(self.root, files["accounts.jsonl"], self.root / "articles.jsonl",
                            mapping, self.root / folder, observed="2020-01-01T01:02:03Z")
        self.assertEqual(package("a"), package("b"))
        self.source.write_text("changed", encoding="utf8")
        with self.assertRaises(ValueError):
            package("c")

    def test_handle_and_channel_search(self):
        calls = []
        def search(method, params, fallback):
            calls.append((method, params))
            if method == "channels":
                return response([dict(id=CHANNEL)])
            return response([dict(id=dict(channelId=CHANNEL))] * 8)
        ledger = Ledger(self.db, pilot=True, transport=search)
        self.assertEqual(youtube.discover(ledger, [], "@school"), [CHANNEL])
        self.assertEqual(youtube.discover(ledger, ["某大学", "School"]), [CHANNEL])
        self.assertEqual(calls, [("channels", dict(part="id", forHandle="@school")),
                                 ("search", dict(part="snippet", q="某大学", type="channel", maxResults=5))])

    def test_mutex(self):
        with exclusive(self.root), self.assertRaises(sqlite3.OperationalError):
            self.execute()

    def test_school_post_is_bound_expires_and_never_counts_as_sync(self):
        from backend.pipelines.video.articles import APPROVED
        (qid, platform, channel, work), = APPROVED
        url, directory, linked, day = APPROVED[qid, platform, channel, work]
        ref = dict(qid=qid, account_id=channel, id=work, platform=platform, review_digest="d"*64,
                   source_kind="university_article", title="학교 소식", url=url, channel_directory=directory,
                   linked_url=linked, hostname="www.snu.ac.kr", published_date=day, sha256="a"*64,
                   directory_digest="b"*64, observed_at="2026-07-16T06:00:00Z", expires_at="2026-07-16T08:00:00Z")
        path = self.root / "posts.jsonl"
        account = dict(ACCOUNT, qid=qid, account_id=channel, review_digest="d"*64,
                       url="https://www.youtube.com/channel/" + channel)

        def process(row, approved=account):
            self.source.write_text(jsonlines([approved]), encoding="utf8")
            path.write_text(jsonlines([row]), encoding="utf8")
            return run(self.root, self.source, articles=path, clock=lambda: self.now, transport=self.youtube)

        process(ref, dict(account, status="candidate"))
        self.assertFalse(self.output())
        for key in ("url", "linked_url", "channel_directory", "id", "hostname"):
            process(dict(ref, **{key: ref[key]+".invalid"}))
            self.assertFalse(self.output())
        status = process(ref)
        self.assertEqual((status["channels_synced"], status["videos_new"]), (0, 0))
        card, = self.output()[0]["items"]
        self.assertEqual((card["url"], card["published_date"], card["published_at"], card["embeddable"]),
                         (url, "2024-03-06", None, False))
        self.assertEqual(json.loads((self.root / "sources.json").read_bytes())["university_articles"], 1)
        self.now += timedelta(seconds=30)
        self.assertEqual(process(ref), status)
        self.now += timedelta(hours=1)
        process(ref)
        self.assertFalse(self.output())
        self.assertFalse(self.youtube.calls)

    def test_status_replay_and_private_payload(self):
        outbox = self.root / "metrics"
        with patch.dict(os.environ, STATUS_ENABLED="1", STATUS_OUTBOX=str(outbox)):
            self.execute()
            self.execute()
        events = [json.loads(p.read_bytes()) for p in (outbox / "pending").glob("*.json")]
        self.assertEqual({e["kind"] for e in events}, {"heartbeat", "task", "output"})
        self.assertEqual(sum(e.get("count", 0) for e in events), 2)
        self.assertNotIn(CHANNEL, json.dumps(events))

    def test_article_selection_never_infers_series_total_or_platform_dates(self):
        from backend.pipelines.video.articles import PICKS
        channel = "UCJ_3L5ElVq7fI0AAB91tfng"
        account = dict(ACCOUNT, qid="Q39913", account_id=channel, review_digest="d"*64,
                       url="https://www.youtube.com/channel/" + channel)
        ref = dict(qid="Q39913", platform="youtube", account_id=channel,
                   url="https://en.snu.ac.kr/snunow/snu_media/news?bbsidx=138633&md=v",
                   original_url="https://people.snu.ac.kr/69/10", published_date="2022-11-07",
                   id="PLXY68w-grSxuuZTVuHufEYzLlV0pHzDDc", links=["https://youtu.be/"+v for v,_ in PICKS],
                   review_digest="d"*64, sha256="a"*64, original_sha256="b"*64,
                   observed_at="2026-07-16T06:00:00Z", expires_at="2026-07-16T08:00:00Z")
        path = self.root / "selection.json"

        def publish(row, approved=account):
            self.source.write_text(jsonlines([approved]), encoding="utf8")
            path.write_text(json.dumps(row), encoding="utf8")
            return run(self.root, self.source, selection=path, clock=lambda: self.now)

        status = publish(ref)
        self.assertEqual((status["videos_new"], status["series_count"], status["channels_synced"]), (0, 0, 0))
        card, = self.output()[0]["items"]
        detail, = self.output("series")
        self.assertIsNone(card["episode_count"])
        self.assertEqual(card["selected_count"], 4)
        self.assertEqual([i["id"] for i in detail["episodes"]], [v for v, _ in PICKS])
        for item in detail["episodes"]:
            self.assertFalse(item["embeddable"])
            self.assertIsNone(item["published_at"])
            self.assertNotIn("published_date", item)
        publish(ref, dict(account, status="inactive"))
        self.assertEqual(self.output("series"), [])
        publish(dict(ref, links=ref["links"][::-1]))
        self.assertEqual(self.output(), [])
        publish(dict(ref, review_digest="c"*64))
        self.assertEqual(self.output(), [])
        self.now += timedelta(hours=1)
        publish(ref)
        self.assertEqual(self.output(), [])

    def test_batch_discovery_no_publish_no_repeat(self):
        self.execute([dict(ACCOUNT, status="candidate", is_primary=False)], discover=True)
        self.assertEqual(len(self.youtube.calls), 1)
        self.assertEqual(list(rows(self.root / "changes.jsonl"))[0]["resolved"], [CHANNEL])
        self.assertFalse(self.output())

    def test_budget_resume_with_cached_successful_pages(self):
        grant = self.root / "grant.json"
        policy = Bucket(limit=100, other_used=10, allocation=3)
        original = Grant(project="one", day_pt="2026-07-16", expires_at=DAY+timedelta(days=1),
                         read=policy, search=policy)
        grant.write_text(original.model_dump_json(), encoding="utf8")
        self.assertEqual(self.execute(grant=grant)["state"], "degraded")
        self.assertEqual(len(self.youtube.calls), 3)
        original.read.allocation = 30
        grant.write_text(original.model_dump_json(), encoding="utf8")
        self.assertEqual(self.execute(grant=grant)["state"], "ok")
        self.assertEqual(sum(m == "channels" for m, _ in self.youtube.calls), 1)
        self.assertEqual(len(self.output("series")), 1)

    def test_bili_multipart_authorization_and_restricted(self):
        archive = self.root / "authorized.jsonl"
        item = dict(uid="42", bvid="BV1234567890", title="数学", public=True, authorized=True,
                    grant_ref="approved", school_page="https://school.edu/courses",
                    linked_url="https://www.bilibili.com/video/BV1234567890",
                    published_at="2025-03-01T00:00:00Z", expires_at="2026-07-18T00:00:00Z",
                    pages=[dict(cid=i, part=i, title=str(i), duration_seconds=60) for i in (1, 2)])
        archive.write_text(jsonlines([item]), encoding="utf8")
        self.execute([BILI], archives=archive)
        self.assertEqual([i["cid"] for i in self.output("series")[0]["episodes"]], [1, 2])
        season = dict(item, season_id="60", season_title="课程", season_position=1)
        next_item = dict(season, bvid="BV0123456789", linked_url="https://www.bilibili.com/video/BV0123456789",
                         season_position=2, pages=[dict(cid=3, part=1, title="3", duration_seconds=10)])
        archive.write_text(jsonlines([season, next_item]), encoding="utf8")
        self.execute([BILI], archives=archive)
        self.assertEqual(self.output("series")[0]["id"], "bili_60")
        self.assertEqual(self.output()[0]["items"][0]["episode_count"], 3)
        archive.write_text(jsonlines([dict(item, school_page="https://other.edu")]), encoding="utf8")
        self.execute([BILI], archives=archive)
        self.assertFalse(self.output())
        self.assertEqual(list(rows(self.root / "withheld.jsonl"))[0]["reason"], "account_only")
        self.assertFalse(self.youtube.calls)

    def test_agent_requires_invoice_and_independent_evidence(self):
        from backend.pipelines.video import billing
        from harness_test import invoice, response as mock_response
        account = ownership.normalize(dict(ACCOUNT, status="candidate", evidence_refs=["legacy"]))
        calls = []
        def gateway(request):
            calls.append(1)
            return mock_response('{"owner":"institution","evidence":"site_and_wikidata"}')
        receipt = ownership.assess(self.root, account, mock=gateway)
        self.assertEqual(receipt, dict(decision="unsettled", calls=1))
        self.assertEqual(list(billing.pending(self.root)), [])
        with self.assertRaises(ValueError):
            billing.apply(self.root, invoice())
        from backend.harness.jobs import Task, settle
        settle(self.root, Task.model_validate(ownership.request(account)["task"]).key, invoice())
        self.assertEqual(ownership.assess(self.root, account, mock=gateway)["decision"], "unknown")
        self.assertEqual(calls, [1])

    def test_strict_advice_envelope(self):
        answer = '{"owner":"unknown","evidence":"insufficient"}'
        self.assertEqual(ownership.parse_advice(answer), ownership.parse_advice(f"```json\n{answer}\n```"))
        for invalid in (answer + answer, "text " + answer, answer.replace("unknown", "verified")):
            with self.assertRaises(ValueError):
                ownership.parse_advice(invalid)
