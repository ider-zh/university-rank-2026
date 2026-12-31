import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.ranking.rosters.build import pack
from backend.social_media.project import ARTICLES, PICKS, SELECTION, SNU, project, public_identity
from backend.social_media.release import SocialReceiver, compare, emit, monitor, prepare, seal
from backend.status.metrics import record, validate
from infra.exchange.bundle import digest, encode
from infra.exchange.receiver import acknowledge

CHANNEL = "UC" + "a" * 22
ACCOUNT = dict(qid="Q1", platform="youtube", account_id=CHANNEL, status="verified", is_primary=True,
               scope="institution", expires_at="2099-12-31T00:00:00Z",
               verified_at="2025-01-01T00:00:00Z", review_refs=["1" * 64], required_reviews=1,
               url="https://www.youtube.com/channel/" + CHANNEL, name="大学", evidence_refs=["sensitive"])
VIDEO = dict(platform="youtube", id="aaaaaaaaaaa", title="Lecture", url="https://www.youtube.com/watch?v=aaaaaaaaaaa",
             public=True, authorized=True, published_at="2025-01-03T00:00:00Z", expires_at="2099-01-01T00:00:00Z",
             kind="single", account_id=CHANNEL, duration_seconds=101, embeddable=True,
             thumbnail_url="https://example.org/private", trace="sensitive")
CREATED = "2025-02-01T00:00:00Z"


def video(letter, day, **fields):
    key = letter * 11
    return dict(VIDEO, id=key, url="https://www.youtube.com/watch?v=" + key,
                published_at=f"2025-01-0{day}T00:00:00Z", **fields)


class Social(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        env = patch.dict(os.environ, UNIRANK_ISOLATED_TEST="1", STATUS_ENABLED="0",
                         UNIRANK_DATA_ROOT=str(self.root), PROFILE_RELEASE="catalog-20260913T072051Z")
        env.start()
        self.addCleanup(env.stop)
        self.sender = self.root / "sender"
        self.receiver = SocialReceiver(self.root / "receiver", self.root / "api")
        self.receiver.initialize("social-media")
        self.accounts = [ACCOUNT, dict(ACCOUNT, qid="Q2", platform="x", account_id="example", url="https://x.com/example")]
        self.group = dict(VIDEO, kind="series", id="yt:PL_example", title="日本語")
        self.episodes = [VIDEO, video("b", 1, embeddable=False), video("c", 4, public=False),
                         video("d", 5, account_id="another"), video("e", 6, qid="Q2"),
                         video("f", 7, expires_at="2025-01-09T00:00:00Z")]
        self.items = [self.group, video("g", 2), video("g", 2)]

    def packet(self, previous=None, public=None, *, feeds=None, metrics=None, evidence=None):
        seq = previous.last + 1 if previous else 1
        created = f"2025-02-0{seq}T00:00:00Z"
        if public is None:
            public = [public_identity(a) for a in self.accounts if a["status"] == "verified"]
        strong = [r for r in self.accounts if r.get("sources") and r["status"] == "candidate"]
        files = {}
        for file, records in (
            ("accounts/accounts.jsonl", self.accounts),
            ("accounts/public.jsonl", public),
            ("accounts/corroborated.jsonl", strong),
            ("video/videos.jsonl", feeds if feeds is not None else [dict(qid="Q1", updated_at=created, items=self.items)]),
            ("video/series.jsonl", [dict(self.group, qid=self.group.get("qid", "Q1"), episodes=self.episodes)]),
        ):
            target = self.root / file
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(b"".join(encode(r) + b"\n" for r in records))
            if file.startswith("accounts/"):
                files[target.name] = digest(target.read_bytes())
        summary = dict(accounts=len(self.accounts), schools_total=4, public=len(public), files=files, batch="b" * 64)
        (self.root / "accounts/summary.json").write_bytes(encode(summary))
        root = self.root / "video"
        stats = dict(updated_at=created, search_used=0, secrets="sensitive", **(metrics or {}))
        (root / "status.json").write_bytes(encode(stats))
        binding = dict(accounts_sha256=files["accounts.jsonl"])
        (root / "sources.json").write_bytes(encode(binding))
        for key, record in (evidence or {}).items():
            (root / key).write_bytes(encode(record))
        files = {f.name: digest(f.read_bytes()) for f in root.iterdir() if f.name != "summary.json"}
        (root / "summary.json").write_bytes(encode(dict(binding, updated_at=created, files=files)))
        batch = prepare(self.sender, self.root, created, "a" * 40, previous.id if previous else None)
        packet = self.sender / "exchange/outgoing" / batch.id
        destination = self.receiver.data / "exchange/incoming" / batch.id
        shutil.copytree(packet, destination, dirs_exist_ok=True)
        return batch

    def test_youtube_thumbnail_uses_wsrv_proxy(self):
        from backend.social_media.project import media_record, utc
        now = utc(CREATED)
        row = dict(VIDEO, thumbnail_url=None)
        item = media_record(row, now, qid="Q1")
        expected = "https://wsrv.nl/?url=https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg"
        self.assertEqual(item["thumbnail_url"], expected)
        self.assertEqual(media_record(item, now, qid="Q1"), item)
        custom = media_record(dict(VIDEO, thumbnail_url="https://i.ytimg.com/vi/aaaaaaaaaaa/hqdefault.jpg"),
                              now, qid="Q1")
        self.assertEqual(custom["thumbnail_url"], expected)

    def test_gateway_and_live_withdrawal(self):
        first = self.packet()
        self.receiver.switch(first.id, None, 1)
        self.accounts[0] = dict(ACCOUNT, status="rejected")
        second = self.packet(first)
        self.assertEqual(second.rows, 0)
        self.assertNotIn(b"sensitive", (self.receiver.releases / first.id / "delta.json").read_bytes())
        subprocess.run(["node", "tests/social-http.mjs", self.receiver.data, self.receiver.root, first.id, second.id],
                       check=True, timeout=180, env=dict(os.environ, SOCIAL_TEST_PYTHON=sys.executable))
        self.assertEqual(self.receiver.state().current, second.id)
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.receiver.switch(first.id, second.id, 1, rollback=True)

    def test_increment_replay_damage_stale_writer_and_independent_rollback(self):
        first = self.packet()
        state, changes = self.receiver.switch(first.id, None, 1)
        self.assertEqual(changes, {"added": 2})
        self.assertEqual(self.receiver.switch(first.id, None, 1), (state, {}))
        self.accounts[0] = dict(ACCOUNT, name="Updated")
        second = self.packet(first)
        self.assertEqual(second.rows, 1)
        with self.assertRaises(ValueError):
            self.receiver.switch(second.id, None, 1)
        with self.assertRaises(ValueError):
            self.receiver.switch(second.id, first.id, 2)
        changed = self.receiver.data / "exchange/incoming" / second.id / "payload/delta.json"
        changed.write_bytes(b"{}")
        with self.assertRaises(ValueError):
            self.receiver.switch(second.id, first.id, 1)
        self.assertEqual(self.receiver.state(), state)
        self.assertEqual(self.packet(first).id, second.id)
        self.assertEqual(self.receiver.switch(second.id, first.id, 1)[1], {"updated": 1})
        self.assertEqual(self.receiver.switch(first.id, second.id, 1, rollback=True)[0].current, first.id)
        self.assertEqual(self.receiver.switch(second.id, first.id, 1)[0].current, second.id)
        third = self.packet(second)
        self.assertEqual(third.rows, 0)
        self.assertFalse(self.receiver.switch(third.id, second.id, 1)[1])

    def test_unapproved_inventory_and_mixed_scopes(self):
        first = self.packet()
        with patch.dict(os.environ, UNIRANK_ISOLATED_TEST="0", UNIRANK_SOCIAL_APPROVAL="0" * 64):
            with self.assertRaisesRegex(ValueError, "unapproved"):
                self.packet()
            receiver = SocialReceiver(self.receiver.data, self.root / "production")
            receiver.initialize("social-media")
            with self.assertRaisesRegex(ValueError, "wrong stream"):
                receiver.switch(first.id, None, 1)
            os.environ["UNIRANK_SOCIAL_APPROVAL"] = digest((self.root / "accounts/accounts.jsonl").read_bytes())
            public = self.packet()
            receiver.switch(public.id, None, 1)

    def test_seal_and_acknowledge_inventory(self):
        self.accounts.append(dict(ACCOUNT, qid="Q3", status="candidate", account_id="x", is_primary=False))
        self.accounts.append(dict(ACCOUNT, qid="Q4", status="conflict", account_id="y", is_primary=False))
        batch = self.packet()
        data = self.root / "sealed"
        receiver = SocialReceiver(data, self.root / "archive")
        receiver.initialize("social-media")
        for _ in range(2):
            seal(data, self.receiver.data, batch.id)
            receiver.switch(batch.id, None, 1)
            ack = (data / "exchange/ack" / (batch.id + ".json")).read_bytes()
            acknowledge(self.sender, batch.id, ack)
        status = receiver.index(batch)["status"]
        self.assertEqual((status["schools_total"], status["accounts_pending"], status["conflicts"]), (4, 2, 1))
        with self.assertRaises(ValueError):
            acknowledge(self.sender, batch.id, b"{}")
        (self.root / "accounts/public.jsonl").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "summary mismatch"):
            prepare(self.sender, self.root, CREATED, "a" * 40)

    def test_public_inventory_withdrawal_and_separate_comparison(self):
        first = self.packet()
        self.receiver.switch(first.id, None, 1)
        second = self.packet(first, public=[])
        self.receiver.switch(second.id, first.id, 1)
        self.assertEqual(self.receiver.index(second)["schools"], {})
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.receiver.switch(first.id, second.id, 1, rollback=True)
        self.accounts = [dict(ACCOUNT, status="candidate", is_primary=False, scope="unknown",
                              sources=["official", "wikidata"], reasons=[])]
        third = self.packet(second, public=[public_identity(ACCOUNT)])
        self.receiver.switch(third.id, second.id, 1)
        self.assertEqual(self.receiver.index(third)["schools"], {})
        self.assertEqual(compare(self.root)["candidates"], 1)
        with patch.dict(os.environ, UNIRANK_ISOLATED_TEST="0"):
            with self.assertRaisesRegex(ValueError, "isolated comparison"):
                compare(self.root)

    def test_six_exact_platforms_and_account_conflicts(self):
        for platform, key, prefix in (
            ("youtube", CHANNEL, "https://www.youtube.com/channel/"),
            ("x", "example", "https://x.com/"),
            ("facebook", "example", "https://www.facebook.com/"),
            ("instagram", "example", "https://www.instagram.com/"),
            ("bilibili", "123", "https://space.bilibili.com/"),
            ("weibo", "123", "https://weibo.com/u/"),
        ):
            a = dict(ACCOUNT, platform=platform, account_id=key, url=prefix + key)
            self.assertIn("Q1", project([a], [], [], {}, CREATED)[0])
            for invalid in (dict(a, scope="faculty"), dict(a, is_primary=False), dict(a, signed_off=False),
                            dict(a, scope=None), dict(a, expires_at=None), dict(a, status="candidate"),
                            dict(a, review_refs=[]), dict(a, required_reviews=2, review_refs=["1" * 64] * 2),
                            dict(a, evidence_refs=[]), dict(a, status="conflict"),
                            dict(a, status="inactive"), dict(a, url=a["url"] + "?next=bad"),
                            dict(a, url=prefix + "other"), dict(a, expires_at=CREATED)):
                self.assertFalse(project([invalid], [], [], {}, CREATED)[0])
            for other in (dict(a, qid="Q2"), dict(a, account_id="other"), dict(a, status="conflict", is_primary=False)):
                self.assertFalse(project([a, other], [], [], {}, CREATED)[0])

    def test_agent_ownership_requires_independent_current_evidence(self):
        agent = dict(ACCOUNT, verification_method="agent", verification_policy="institution-255-v1",
                     verification_actor="social-accounts-agent", reasons=[], sources=["official", "wikidata"],
                     evidence_refs=["a" * 64, "b" * 64], review_digest="c" * 64,
                     evidence_at="2024-12-28T00:00:00Z")
        result = project([agent], [dict(VIDEO, qid="Q1")], [], {}, CREATED)[0]
        self.assertEqual(len(result["Q1"]["videos"]), 1)
        self.assertNotIn(b"social-accounts-agent", encode(result))
        for invalid in (dict(sources=["official"]), dict(verification_method="machine"),
                        dict(evidence_at="2025-01-03T00:00:00Z"), dict(review_digest=""),
                        dict(review_refs=["a" * 64]), dict(verification_actor=""), dict(verification_policy=""),
                        dict(status="conflict"), dict(status="rejected"), dict(withdrawn=True),
                        dict(expires_at=CREATED), dict(reasons=["multiple"]), dict(required_reviews=2)):
            self.assertFalse(project([dict(agent, **invalid)], [], [], {}, CREATED)[0])

    def test_article_and_atom_have_distinct_rights_and_counts(self):
        (qid, platform, channel, key), (url, day, title) = next(iter(ARTICLES.items()))
        a = dict(ACCOUNT, qid=qid, platform=platform, account_id=channel,
                 url="https://www.youtube.com/channel/" + channel, verification_method="agent",
                 verification_policy="institution-255-v1", verification_actor="social-accounts-agent",
                 evidence_refs=["a" * 64, "b" * 64], review_digest="c" * 64, evidence_at="2024-12-29T00:00:00Z",
                 sources=["official", "wikidata"], reasons=[])
        a["review_digest"] = digest(pack(["b" * 64, (qid, platform, a["url"]), a["name"], a["evidence_refs"], []]))
        article = dict(VIDEO, qid=qid, platform=platform, account_id=channel, id=key, url=url, title=title,
                       expires_at="2025-02-06T00:00:00Z",
                       source_kind="university_article", published_date=day, published_at=None, embeddable=False)
        atom = dict(VIDEO, qid=qid, account_id=channel, channel_id=channel, source_kind="youtube_atom")
        for change in (dict(id="bbbbbbbbbbb"), dict(published_date="2024-03-07"), dict(embeddable=True),
                       dict(published_at=CREATED), dict(title="unbound"), dict(authorized=False),
                       dict(url=url + "&next=redirect"), dict(url=url.replace(".kr/", ".kr.evil/")),
                       dict(url=url.replace(".kr/", ".kr:443/")), dict(url=url.replace("www.", "x@www."))):
            self.assertFalse(project([a], [dict(article, **change)], [], {}, CREATED)[0][qid]["videos"])
        self.assertFalse(project([dict(a, qid="Q9")], [dict(article, qid="Q9")], [], {}, CREATED)[0]["Q9"]["videos"])
        self.assertFalse(project([a], [dict(atom, channel_id=CHANNEL)], [], {}, CREATED)[0][qid]["videos"])
        self.accounts = [a]
        feeds = [dict(qid=qid, updated_at=CREATED, items=[article, atom])]
        proof = dict(article, review_digest=a["review_digest"], sha256="f" * 64, directory_digest="e" * 64,
                     observed_at=CREATED, linked_url="https://youtu.be/" + key, hostname="www.snu.ac.kr",
                     channel_directory="https://www.snu.ac.kr/snunow/snu_media/social_media")
        first = self.packet(feeds=feeds, metrics=dict(channels_synced=0, youtube_api_error="API_KEY_INVALID"),
                            evidence={"article-evidence.jsonl": proof})
        self.receiver.switch(first.id, None, 1)
        index = self.receiver.index(first)
        status = index["status"]
        self.assertEqual((status["platform_videos"], status["university_articles"], status["youtube_atom_items"]),
                         (0, 1, 1))
        self.assertEqual((status["state"], status["youtube_api_state"], status["channels_synced"],
                          status["last_success_at"]), ("degraded", "restricted", 0, None))
        videos = self.receiver.objects(index)[qid]["videos"]
        self.assertTrue(all(not item["embeddable"] and item["thumbnail_url"] is None for item in videos))
        self.assertIsNone(next(item for item in videos if item["id"] == key)["published_at"])
        self.accounts = [dict(a, status="inactive", is_primary=False)]
        second = self.packet(first, feeds=feeds)
        self.receiver.switch(second.id, first.id, 1)
        self.assertEqual(self.receiver.index(second)["schools"], {})
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.receiver.switch(first.id, second.id, 1, rollback=True)

    def test_editorial_selection_does_not_publish_private_inputs_or_guess_dates(self):
        qid, p, channel = SNU
        url, day, title = ARTICLES[(*SNU, SELECTION)]
        self.accounts = [dict(ACCOUNT, qid=qid, account_id=channel, review_digest="a" * 64,
                              url="https://www.youtube.com/channel/" + channel)]
        card = dict(qid=qid, platform=p, account_id=channel, id=SELECTION, kind="series", title=title,
                    source_kind="university_article", url=url, published_date=day, selected_count=4,
                    episode_count=None, embeddable=False, published_at=None, public=True, authorized=True,
                    expires_at="2025-02-06T00:00:00Z")
        self.group = card
        self.episodes = [dict(card, kind="single", id=key, title=name, url="https://www.youtube.com/watch?v=" + key,
                              published_date=None) for key, name in PICKS]
        mapping = dict(card, original_url="https://people.snu.ac.kr/69/10", sha256="f" * 64,
                       original_sha256="e" * 64, review_digest="a" * 64, observed_at=CREATED,
                       links=["https://youtu.be/" + key for key, _ in PICKS])
        feeds = [dict(qid=qid, updated_at=CREATED, items=[card])]
        for change in (dict(review_digest="b" * 64), dict(links=mapping["links"][::-1]),
                       dict(original_url=mapping["original_url"] + "?redirect=1")):
            with self.assertRaises(ValueError):
                self.packet(feeds=feeds, evidence={"mapping.json": dict(mapping, **change)})
        first = self.packet(feeds=feeds, evidence={"mapping.json": mapping})
        self.receiver.switch(first.id, None, 1)
        index = self.receiver.index(first)
        self.assertEqual(index["status"]["university_articles"], 1)
        self.assertEqual(index["status"]["platform_videos"], 0)
        videos = sorted(self.receiver.objects(index)[qid]["videos"], key=lambda v: v["position"])
        self.assertEqual([(v["id"], v["title"]) for v in videos], list(PICKS))
        self.assertTrue(all(not v["embeddable"] and v["published_at"] is None for v in videos))
        self.episodes[0]["authorized"] = False
        self.episodes[1]["public"] = False
        self.episodes[2]["url"] += "&redirect=1"
        self.episodes[3]["title"] = "unbound"
        second = self.packet(first, feeds=feeds)
        self.receiver.switch(second.id, first.id, 1)
        self.assertFalse(self.receiver.objects(self.receiver.index(second))[qid]["videos"])
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.receiver.switch(first.id, second.id, 1, rollback=True)
        (self.root / "video/videos.jsonl").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "video summary"):
            prepare(self.sender, self.root, CREATED, "a" * 40)

    def test_videos_and_bilibili_parts(self):
        for v in (dict(VIDEO, authorized=False), dict(VIDEO, public=False), dict(VIDEO, visibility="private"),
                  dict(VIDEO, url="javascript:alert(1)"), dict(VIDEO, deleted=True), dict(VIDEO, expires_at=None),
                  dict(VIDEO, account_id="other"), dict(VIDEO, url=VIDEO["url"] + "&key=private")):
            self.assertFalse(project([ACCOUNT], [dict(v, qid="Q1")], [], {}, CREATED)[0]["Q1"]["videos"])
        self.assertFalse(project([ACCOUNT], [dict(VIDEO, qid=q) for q in ("Q1", "Q2")],
                                 [], {}, CREATED)[0]["Q1"]["videos"])
        a = dict(ACCOUNT, platform="bilibili", account_id="123", url="https://space.bilibili.com/123")
        group = dict(VIDEO, qid="Q1", id="course", account_id="123", platform="bilibili")
        parts = [dict(group, id="BV1234567890", url=f"https://www.bilibili.com/video/BV1234567890?p={n}",
                      series_id="course", part=n, cid=100+n) for n in (1, 2)]
        school = project([a], parts, [group], {}, CREATED)[0]["Q1"]
        self.assertEqual(len(school["series"]), 1)
        self.assertEqual({v["cid"] for v in school["videos"]}, {"101", "102"})
        parts[0]["cid"] = "9007199254740993"
        school = project([a], parts, [group], {}, CREATED)[0]["Q1"]
        self.assertIn("9007199254740993", {v["cid"] for v in school["videos"]})

    def test_event_replay_privacy_and_degraded_outbox(self):
        with patch.dict(os.environ, STATUS_ENABLED="1", STATUS_OUTBOX=str(self.root / "events")):
            for _ in range(2):
                with monitor("sensitive"):
                    emit("output", "sensitive", action="added", count=2)
            events = [json.loads(f.read_bytes()) for f in (self.root / "events/pending").glob("*.json")]
            self.assertEqual(sum(e["kind"] == "task" for e in events), 1)
            self.assertEqual({e["kind"] for e in events}, {"task", "heartbeat", "output"})
            self.assertNotIn("sensitive", json.dumps(events))
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            for e in events:
                validate(e, e["at"])
                self.assertEqual(record(db, e, e["at"]), 1)
                self.assertEqual(record(db, e, e["at"] + 86400), 0)
            os.environ["STATUS_OUTBOX"] = str(self.receiver.ledger)
            with monitor("unavailable"):
                self.packet()
