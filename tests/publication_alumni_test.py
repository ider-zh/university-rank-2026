import json
import os
import shutil
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from backend.pipelines.publication import alumni, site
from infra.exchange.bundle import File, digest, encode, freeze, publish
from infra.exchange.receiver import acknowledge, receipt

CAT = "catalog-20260101T000000Z"
SAMPLE = "sample-20260101T000000Z"
STAMP = "2026-01-01T00:00:00Z"
COMMIT = "a" * 40


def school(sid, count):
    agent = dict(schoolQid=sid, people=[])
    if not count:
        return dict(agent=agent)
    checksum = digest(sid.encode())
    sprite = dict(key=f"alumni/v1/{sid}/{checksum}.webp", sha256=checksum, width=480,
                  height=150 * ((count + 3) // 4), bytes=256)
    media = dict(universityId=sid, sprite=sprite, people=[], credits=[])
    for i in range(count):
        cell = dict(id=f"Q{100+i}", rank=2*i+1, creditId=digest(f"credit{i}".encode()),
                    originalSha256=digest(f"original{i}".encode()), cropSha256=digest(f"crop{i}".encode()))
        agent["people"].append(dict(**cell, names=dict(en="Example"), relationshipVerified=True,
                                    descriptions=dict(en="Writer", zh="作家", ja="作家")))
        media["people"].append(dict(**cell, rect=dict(x=i % 4 * 120, y=i // 4 * 150, width=120, height=150)))
        media["credits"].append(dict(creditId=cell["creditId"], title="Portrait", author="Example",
                                     sourceUrl="https://commons.wikimedia.org/wiki/File:Example.jpg",
                                     license="CC BY 4.0", licenseUrl="https://creativecommons.org/licenses/by/4.0/",
                                     modifications="Cropped, resized and combined into a WebP image."))
    return dict(agent=agent, media=media, readback=sprite.copy())


class AlumniPublication(TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"UNIRANK_ISOLATED_TEST": "1", "STATUS_ENABLED": "0"}))
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.sender = self.root / "sender"
        self.target = self.root / "target"
        self.site = self.root / "site"
        self.receiver = site.SiteReceiver(self.target, self.site)
        self.receiver.initialize("fixture")
        self.policy = dict(version=1, scope="isolated", catalog=CAT, sample=SAMPLE, withdrawalWatermark=1,
                           withdrawn=[digest(b"withdrawn")], restricted=[digest(b"restricted")])
        self.base = self.root / "base"
        rows = [dict(id=f"Q{i}") for i in range(1, 7)]
        for name, value in {
            "src/data/catalog.json": dict(release=CAT), "src/data/release.json": dict(release=SAMPLE),
            "src/data/site.json": dict(news=[dict(credit="Example")]),
            "src/data/nearby-credits.json": [dict(author="Example")],
            f"public/data/{CAT}/ranking.json": dict(release=CAT, universities=rows),
            f"public/data/{SAMPLE}/ranking/core.json": dict(release=SAMPLE, universities=rows)
        }.items():
            publish(self.base / name, encode(value))
        self.files = [File.inspect(self.base, p.relative_to(self.base).as_posix())
                      for p in self.base.rglob("*.json")]
        self.files.sort(key=lambda f: f.name)
        raw = site.manifest(self.policy, self.files)
        publish(self.base / "manifest.json", raw)
        self.version = digest(raw)
        self.approval = self.root / "decision.json"
        publish(self.approval, encode(self.policy))
        self.first = freeze(self.sender, self.base, ["manifest.json", *(f.name for f in self.files)],
                            **asdict(site.STREAM), version=self.version, upstream=digest(encode(self.policy)),
                            commit=COMMIT, created=STAMP, first=1, last=1, rows=len(self.files), withdrawal=1)
        self.install(self.first, None)

    def install(self, batch, expected):
        packet = self.sender / "exchange/outgoing" / batch.id
        shutil.copytree(packet, self.target / "exchange/incoming" / batch.id)
        receiver = site.SiteReceiver(self.target, self.site, self.approval)
        state = receiver.switch(batch.id, 1, expected)
        self.assertEqual(state.current, batch.version)
        raw = (self.target / f"exchange/ack/{batch.id}.json").read_bytes()
        self.assertEqual(raw, receipt(batch))
        acknowledge(self.sender, batch.id, raw)
        return state

    def build(self, source, rows, seq):
        data = dict(self.policy, alumni=dict(baseVersion=digest((source / "manifest.json").read_bytes()),
                                            schools=rows))
        publish(self.approval, encode(data))
        data["siteVersion"] = site.prepare(source, self.sender, self.approval)
        publish(self.approval, encode(data))
        publish(self.root / (data["siteVersion"] + ".json"), encode(data))
        return site.prepare(source, self.sender, self.approval, seq, COMMIT, STAMP)

    def test_boundaries_preservation_replay_and_rollback(self):
        rows = [school(f"Q{i+1}", n) for i, n in enumerate((0, 1, 4, 5, 15, 16))]
        batch = self.build(self.base, rows, 2)
        self.assertEqual(batch, self.build(self.base, rows, 2))
        state = self.install(batch, self.version)
        status = alumni.progress(json.loads(self.approval.read_bytes()), state.current,
                                 run="trial", start=1, at=2, target=6)
        self.assertNotIn(b"Example", status)
        events = [json.loads(line) for line in status.splitlines()]
        self.assertEqual([event.get("people") for event in events], [None, 1, 4, 5, 15, 16])
        self.assertTrue(all(event["live"] is False for event in events))
        folder = self.site / "releases" / batch.version
        index = json.loads((folder / alumni.INDEX).read_bytes())
        self.assertEqual(set(index), {"schema", "release", "schools"})
        self.assertEqual([len(s["people"]) for s in index["schools"].values()], [1, 4, 5, 15, 16])
        self.assertEqual(set(index["schools"]["Q6"]["people"][0]),
                         {"id", "names", "descriptions", "relationshipVerified", "rect", "creditId"})
        self.assertEqual(batch.rows, len(self.files) + 1)
        for item in self.files:
            self.assertEqual(File.inspect(folder, item.name), item)
        receiver = site.SiteReceiver(self.target, self.site, self.approval)
        self.assertEqual(receiver.switch(batch.id, 1, batch.version), state)
        publish(self.approval, encode(self.policy))
        self.assertEqual(receiver.switch(self.first.id, 1, batch.version, rollback=True).current, self.version)

    def test_shared_photo_withdrawal_and_restart(self):
        rows = [school("Q1", 1), school("Q2", 2)]
        batch = self.build(self.base, rows, 2)
        self.install(batch, self.version)
        source = self.site / "releases" / batch.version
        item = rows[0]["agent"]["people"][0]
        denied = item["originalSha256"]
        sprites = alumni.affected(rows, [denied])
        self.assertEqual(set(sprites), {"Q1", "Q2"})
        self.assertEqual(alumni.affected(rows, [alumni.person_key(item["id"])]), sprites)
        self.assertEqual(alumni.affected(rows, [alumni.person_key(item["id"], "Q1")]), {"Q1": sprites["Q1"]})
        prior = json.loads(self.approval.read_bytes())
        single = dict(self.policy, **alumni.withdrawal(prior, [alumni.person_key(item["id"], "Q1")]))
        alumni.check_base(source, self.approval, single, self.files, upstream=batch.upstream)
        self.assertEqual(list(json.loads(alumni.project(source, single))["schools"]), ["Q2"])
        with self.assertRaisesRegex(ValueError, "wrong prior approval"):
            alumni.check_base(source, self.approval, single, self.files, upstream="0" * 64)
        with self.assertRaisesRegex(ValueError, "unexplained"):
            self.build(source, [], 3)
        self.policy["withdrawn"].append(denied)
        with self.assertRaisesRegex(ValueError, "regression"):
            self.build(source, [], 3)
        self.policy["withdrawalWatermark"] += 1
        with self.assertRaisesRegex(ValueError, "unblocked"):
            self.build(source, [], 3)
        self.policy["withdrawn"] = alumni.withdrawal(prior, [denied])["withdrawn"]
        with self.assertRaisesRegex(ValueError, "denied alumni"):
            self.build(source, rows, 3)
        removal = self.build(source, [], 3)
        self.install(removal, batch.version)
        receiver = site.SiteReceiver(self.target, self.site, self.root / (batch.version + ".json"))
        with self.assertRaisesRegex(ValueError, "stale release"):
            receiver.switch(batch.id, 1, removal.version, rollback=True)
        self.assertEqual(receiver.state().current, removal.version)
        clean = self.site / "releases" / removal.version
        self.assertEqual(json.loads((clean / alumni.INDEX).read_bytes())["schools"], {})
        rows[0]["media"]["sprite"]["sha256"] = "b" * 64
        rows[0]["media"]["sprite"]["key"] = "alumni/v1/Q1/" + "b" * 64 + ".webp"
        rows[0]["readback"] = rows[0]["media"]["sprite"]
        with self.assertRaisesRegex(ValueError, "denied alumni"):
            self.build(clean, rows[:1], 4)

    def test_bad_projection(self):
        for edit in [
            lambda r: r["agent"]["people"][0].update(relationshipVerified=1),
            lambda r: r["agent"]["people"][0]["descriptions"].pop("ja"),
            lambda r: r["media"]["people"].reverse(),
            lambda r: r["media"]["people"][0]["rect"].update(x=False),
            lambda r: r["agent"]["people"][1].update(id="Q100"),
            lambda r: r["agent"]["people"][1].update(rank=1),
            lambda r: r["media"]["credits"][0].update(license="Unknown"),
            lambda r: r["media"]["credits"][0].update(sourceUrl="https://example.org"),
            lambda r: r["media"]["credits"][0].update(secret="private"),
            lambda r: r["media"]["people"][0].update(cropSha256="1"*64),
            lambda r: r["media"].update(universityId="Q2"),
            lambda r: r["readback"].update(bytes=1),
            lambda r: r["media"]["sprite"].update(key="sample/alumni.webp"),
        ]:
            row = school("Q1", 2)
            edit(row)
            with self.assertRaises(ValueError):
                alumni.school_record(row)
        for rows in ([school("Q7", 1)], [school("Q1", 17)], [school("Q1", 0)] * 2):
            with self.assertRaises(ValueError):
                self.build(self.base, rows, 2)
        with self.assertRaisesRegex(ValueError, "legacy"):
            alumni.unchanged([File(f"public/media/{SAMPLE}/alumni/Q1.webp", 5, "1"*64)], SAMPLE)
        (self.base / "src/data/site.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "damaged"):
            self.build(self.base, [school("Q1", 1)], 2)


class Inventory(TestCase):
    def test_full_inventory_and_credit_tamper(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            files = [File(f"public/data/{i}.json", 1, digest(str(i).encode())) for i in range(5298)]
            files.append(File("src/data/nearby-credits.json", 2, digest(b"[]")))
            policy = dict(scope="isolated", catalog=CAT, sample=SAMPLE, withdrawalWatermark=1,
                          withdrawn=[], restricted=[])
            raw = encode(dict(policy, schema=1, files=[asdict(f) for f in files]))
            (root / "manifest.json").write_bytes(raw)
            policy["alumni"] = dict(baseVersion=digest(raw), schools=[])
            files.append(File(alumni.INDEX, 1, digest(b"x")))
            alumni.check_base(root, root / "decision.json", policy, files)
            files[-2] = File("src/data/nearby-credits.json", 2, digest(b"{}"))
            with self.assertRaisesRegex(ValueError, "changed non-alumni"):
                alumni.check_base(root, root / "decision.json", policy, files)
