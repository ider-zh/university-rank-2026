import json
import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from backend.pipelines.publication.site import SiteReceiver, prepare, restricted
from infra.exchange.bundle import digest, encode


class SitePublication(TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"UNIRANK_ISOLATED_TEST": "1", "STATUS_ENABLED": "0"}))
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.src = self.root / "dist"
        self.target = self.root / "inbox"
        self.site = self.root / "site"
        self.cat = "catalog-20260101T000000Z"
        self.sample = "sample-20260101T000000Z"
        self.receiver = SiteReceiver(self.target, self.site)
        self.receiver.initialize("fixture")

    def write(self, name, item):
        file = self.src / name
        file.parent.mkdir(parents=True, exist_ok=True)
        data = item if isinstance(item, bytes) else encode(item)
        file.write_bytes(data)
        return dict(path="/" + name, bytes=len(data), sha256=digest(data))

    def source(self, n, denied=(), floor=0, holds=()):
        base = "data/" + self.cat
        row = dict(id="Q1", names=dict(zh="示例", en="Example"), sourceRank=1, siteRank=1,
                   sourceScore=n / 10, metrics=dict.fromkeys(
                       ["reputation", "academic", "faculty", "financial", "alumnus"], n / 10),
                   eligibility={"internal": True})
        profiles = {key: dict(name=name, description=str(n), infobox=[], externalRankings=[])
                    for key, name in row["names"].items()}
        files = [self.write(base + "/ranking.json", dict(release=self.cat, universities=[row])),
                 self.write(base + "/universities/Q1.json",
                            dict(release=self.cat, university=row, profiles=profiles, usage="private"))]
        self.write("data/history.json", {"internal": True})
        item = self.write(base + "/manifest.json", dict(release=self.cat, subjects=[], files=files,
                                                        universityCount=1, excludedCount=0))
        approval = self.root / f"decision-{n}.json"
        approval.write_bytes(encode(dict(version=1, catalog=self.cat, sample=self.sample, scope="isolated",
                                         frozen=dict(catalog=item["sha256"]), withdrawn=list(denied),
                                         restricted=list(holds), withdrawalWatermark=floor)))
        return approval

    def send(self, n, approval):
        batch = prepare(self.src, self.root / "sender", approval, n, "a" * 40, "2026-01-01T00:00:00Z")
        shutil.copytree(self.root / "sender/exchange/outgoing" / batch.id,
                        self.target / "exchange/incoming" / batch.id)
        return batch

    def switch(self, batch, approval, expected, rollback=False):
        return SiteReceiver(self.target, self.site, approval).switch(batch.id, 1, expected, rollback=rollback)

    def current(self):
        return json.loads((self.site / "current.json").read_bytes())["version"]

    def test_update_corruption_retry_and_rollback(self):
        a = self.source(1)
        one = self.send(1, a)
        self.switch(one, a, None)
        self.assertEqual(self.current(), one.version)
        root = self.site / "releases" / one.version
        self.assertFalse((root / "public/data/history.json").exists())
        detail = root / f"public/data/{self.cat}/universities/Q1.json"
        self.assertNotIn(b"private", detail.read_bytes())
        self.assertNotIn(b"eligibility", detail.read_bytes())
        b = self.source(2)
        two = self.send(2, b)
        packet = self.target / "exchange/incoming" / two.id / "payload/manifest.json"
        raw = packet.read_bytes()
        packet.write_bytes(raw + b" ")
        with self.assertRaisesRegex(ValueError, "changed file"):
            self.switch(two, b, one.version)
        self.assertEqual(self.current(), one.version)
        packet.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "wrong publication"):
            self.switch(two, a, one.version)
        self.switch(two, b, one.version)
        self.assertEqual(self.current(), two.version)
        self.switch(one, a, two.version, rollback=True)
        self.assertEqual(self.current(), one.version)
        self.switch(two, b, one.version)
        self.assertEqual(self.current(), two.version)
        with self.assertRaisesRegex(ValueError, "unexpected active"):
            self.switch(one, a, one.version, rollback=True)

    def test_withdrawal_and_holds_survive_restart(self):
        a = self.source(1)
        one = self.send(1, a)
        self.switch(one, a, None)
        hold = digest(b"held")
        denied = digest(b"withdrawn")
        b = self.source(2, [denied], 1, [hold])
        two = self.send(2, b)
        self.switch(two, b, one.version)
        with self.assertRaisesRegex(ValueError, "stale release"):
            self.switch(one, a, two.version, rollback=True)
        for policy in [dict(denied=[denied], floor=1), dict(floor=2, holds=[hold])]:
            c = self.source(3, **policy)
            with self.assertRaisesRegex(ValueError, "withdrawal regression"):
                self.switch(self.send(3, c), c, two.version)
            self.assertEqual(self.current(), two.version)

    def test_same_bytes_blocked_across_roles_and_missing_media(self):
        image = b"RIFF0000WEBPfixture"
        blocked = digest(image)
        media = "media/" + self.cat
        self.write(media + "/campus/Q1.json", dict(id="Q1", release=self.cat, photos=[
            dict(hash=blocked, rightsStatus="pending-rights")]))
        self.write(media + "/manifest.json", dict(release=self.cat, universities=dict(
            Q1=dict(logo=dict(sha256="b" * 64, license="All rights reserved")))))
        holds = restricted(self.src / media)
        self.assertEqual(set(holds), {blocked, "b" * 64})
        decision = self.source(1, holds=holds)
        self.send(1, decision)  # Only the pinned catalog, never the media tree.
        name = f"media/{self.sample}/logos/Q1.{'a' * 16}.webp"
        core = self.write(f"data/{self.sample}/ranking/core.json", dict(
            release=self.sample, universities=[dict(id="Q1", logo=dict(url="/" + name))]))
        manifest = self.write(f"data/{self.sample}/manifest.json", dict(
            release=self.sample, universityIds=["Q1"], files=[core, self.write(name, image)]))
        data = json.loads(decision.read_bytes())
        data["frozen"]["sample"] = manifest["sha256"]
        decision.write_bytes(encode(data))
        with self.assertRaises(subprocess.CalledProcessError):
            self.send(2, decision)
        (self.src / name).unlink()
        with self.assertRaises(subprocess.CalledProcessError):
            self.send(2, decision)

    def test_pinned_school_selection_and_frozen_sections(self):
        approval = self.source(1)
        doc = json.loads(approval.read_bytes())
        index = f"data/{self.sample}"
        core = self.write(index + "/ranking/core.json", dict(release=self.sample, universities=[
            dict(id="Q1", logo={"url": "/media/private.webp"})]))
        header = self.write(index + "/manifest.json", dict(release=self.sample, files=[core], universityIds=["Q1"]))
        doc["frozen"]["featured"] = header["sha256"]
        held = digest(b"held")
        media = f"media/{self.cat}/manifest.json"
        hero = dict(sha256=held, url="/media/held.webp")
        images = self.write(media, dict(release=self.cat, universities=dict(Q1=dict(logo=None, hero=hero))))
        doc["restricted"] = [held]
        doc["site"] = dict(coverId="Q1", display=dict(Q1={held: "clockwise"}))
        live = dict(id="Q1", hash=digest(b"streamed"), author="Example")
        doc["activeCredits"] = [dict(id="Q1", hash=live["hash"])]
        doc["metadata"] = {"nearby-credits": [dict(live, hash=held), live, dict(live, cover=True),
                                             dict(live, hash=digest(b"historical"))]}
        doc["frozen"]["members"] = {media: images["sha256"]}
        approval.write_bytes(encode(doc))
        batch = self.send(1, approval)
        self.switch(batch, approval, None)
        release = self.site / "releases" / batch.version
        self.assertEqual(json.loads((release / "src/data/nearby-credits.json").read_bytes()), [live])
        self.assertEqual(json.loads((release / "src/data/site.json").read_bytes()),
                         dict(coverId=None, display={}, news=[]))
        self.assertEqual(json.loads((release / "public" / index / "ranking/core.json").read_bytes()),
                         dict(release=self.sample, universities=[dict(id="Q1", logo=None)]))
        self.assertFalse(list(release.rglob("*.webp")))
        self.assertFalse(list(release.rglob("alumni.json")))
        doc["frozen"]["members"]["content/private.json"] = digest(b"private")
        approval.write_bytes(encode(doc))
        with self.assertRaises(subprocess.CalledProcessError):
            self.send(2, approval)
        doc["frozen"] = None
        approval.write_bytes(encode(doc))
        with self.assertRaisesRegex(ValueError, "missing frozen catalog"):
            self.send(2, approval)

    def test_scope_and_manifest_tamper(self):
        approval = self.source(1)
        with mock.patch.dict(os.environ, {"UNIRANK_ISOLATED_TEST": "0", "UNIRANK_SITE_APPROVAL": ""}):
            with self.assertRaises(ValueError):
                self.send(1, approval)
        item = self.src / f"data/{self.cat}/ranking.json"
        item.write_bytes(item.read_bytes() + b" ")
        with self.assertRaises(subprocess.CalledProcessError):
            self.send(1, approval)
        self.assertFalse((self.site / "current.json").exists())
