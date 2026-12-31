import hashlib
import json
import unittest

from infra.unirank_migration import alumni_photo_media as media
from infra.unirank_migration import alumni_photo_publish as pub


def _sha(n):
    return hashlib.sha256(f"seed-{n}".encode()).hexdigest()


def sample_chosen(n=4):
    out = []
    for i in range(n):
        out.append({
            "id": f"Q{1000 + i}", "rank": i * 2 + 1,
            "names": {"en": f"Name {i}", "zh": f"姓名{i}", "ja": f"名前{i}"},
            "descriptions": {"en": f"Desc {i}", "zh": f"简介{i}", "ja": f"説明{i}"},
            "originalSha256": _sha(10 + i), "cropSha256": _sha(20 + i),
            "creditId": _sha(30 + i),
        })
    return out


def sample_media(chosen):
    sha = _sha(99)
    sprite = {"key": f"alumni/v1/Q13371/{sha}.webp", "sha256": sha, "bytes": 12345,
              "width": 480, "height": 150 * ((len(chosen) + 3) // 4)}
    credits = [{
        "creditId": c["creditId"], "title": f"File:photo{c['id']}.jpg",
        "sourceUrl": f"https://commons.wikimedia.org/wiki/File:photo{c['id']}.jpg",
        "author": "Author", "license": "CC BY-SA 4.0",
        "licenseUrl": "https://creativecommons.org/licenses/by-sa/4.0/",
        "modifications": media.MODIFICATIONS,
    } for c in chosen]
    return media.build_media("Q13371", chosen, sprite, credits)


class AlumniPhotoMediaTest(unittest.TestCase):
    def test_ranked_union_qids(self):
        a = {"universities": [{"id": "Q2"}, {"id": "Q1"}]}
        b = {"universities": [{"id": "Q1"}, {"id": "Q3"}]}
        self.assertEqual(media.ranked_union_qids([a, b]), ["Q1", "Q2", "Q3"])
        with self.assertRaises(ValueError):
            media.ranked_union_qids({"universities": [{"id": "bad"}]})

    def test_once_per_data_version(self):
        state = {}
        key = media.school_once_key("Q13371", "a" * 64)
        self.assertFalse(media.already_processed(state, "Q13371", "a" * 64))
        state[key] = {"dataVersion": "a" * 64, "siteVersion": "b" * 64}
        self.assertTrue(media.already_processed(state, "Q13371", "a" * 64))
        self.assertFalse(media.already_processed(state, "Q13371", "c" * 64))
        with self.assertRaises(ValueError):
            media.school_once_key("Q13371", "short")

    def test_face_crop_box_focuses_face_and_stays_in_bounds(self):
        w, h, face = 1200, 900, (550, 150, 120, 140)
        l, t, cw, ch = media.face_crop_box(w, h, face)
        self.assertGreaterEqual(l, 0)
        self.assertGreaterEqual(t, 0)
        self.assertLessEqual(l + cw, w)
        self.assertLessEqual(t + ch, h)
        self.assertAlmostEqual(cw / ch, 120 / 150, places=2)
        fx = face[0] + face[2] / 2
        fy = face[1] + face[3] / 2
        # Face center x lands near center of crop; y around 42%
        self.assertAlmostEqual((fx - l) / cw, 0.5, delta=0.02)
        self.assertAlmostEqual((fy - t) / ch, 0.42, delta=0.02)

    def test_face_crop_box_clamps_edge_face(self):
        l, t, cw, ch = media.face_crop_box(400, 400, (0, 0, 30, 30))
        self.assertEqual((l, t), (0, 0))
        self.assertLessEqual(l + cw, 400)
        self.assertLessEqual(t + ch, 400)

    def test_normalize_license(self):
        self.assertEqual(media.normalize_license("CC0"),
                         ("CC0", "https://creativecommons.org/publicdomain/zero/1.0/"))
        self.assertEqual(media.normalize_license("Public domain", None)[1],
                         "https://creativecommons.org/publicdomain/mark/1.0/")
        self.assertEqual(media.normalize_license("CC BY-SA 4.0", "http://creativecommons.org/licenses/by-sa/4.0/deed.en"),
                         ("CC BY-SA 4.0", "https://creativecommons.org/licenses/by-sa/4.0/"))
        self.assertIsNone(media.normalize_license("Some Non Free License"))

    def test_build_photo_row_and_merge_preserves_other_schools(self):
        chosen = sample_chosen(5)
        m = sample_media(chosen)
        row = media.build_photo_row("Q13371", chosen, m, m["sprite"])
        self.assertNotIn("reviewedThrough", row["agent"])
        self.assertEqual(set(row["agent"]["people"][0]["descriptions"].keys()), {"en", "zh", "ja"})

        prior_text = {"agent": {"schoolQid": "Q13371", "people": [{"id": "Q9"}], "reviewedThrough": 1}}
        other_text = {"agent": {"schoolQid": "Q16952", "people": [{"id": "Q10"}], "reviewedThrough": 1}}
        merged, changed = media.merge_photo_school_rows([prior_text, other_text], [row], ["Q13371"])
        self.assertEqual(changed, ["Q13371"])
        self.assertEqual([r["agent"]["schoolQid"] for r in merged], ["Q13371", "Q16952"])
        self.assertIn("media", merged[0])
        with self.assertRaises(ValueError):
            media.merge_photo_school_rows([prior_text, other_text], [row], ["Q16952"])

    def test_build_photo_row_rejects_missing_descriptions_or_readback_mismatch(self):
        chosen = sample_chosen(2)
        chosen[0]["descriptions"] = {"en": "only en"}
        m = sample_media(chosen)
        with self.assertRaises(ValueError):
            media.build_photo_row("Q13371", chosen, m, m["sprite"])
        chosen = sample_chosen(2)
        with self.assertRaises(ValueError):
            media.build_photo_row("Q13371", chosen, m, dict(m["sprite"], bytes=1))


class RelaxCreditRuleTest(unittest.TestCase):
    def test_relaxed_credit_accepts_non_commons_source_and_custom_license(self):
        from backend.pipelines.publication.alumni import credit
        cid = _sha(123)
        value = {
            "creditId": cid, "title": "Portrait", "sourceUrl": "https://en.wikipedia.org/wiki/Example_File.jpg",
            "author": "Photographer", "license": "Public domain",
            "licenseUrl": "https://example.org/license", "modifications": media.MODIFICATIONS,
        }
        out = credit(value, cid)
        self.assertEqual(out["sourceUrl"], value["sourceUrl"])


class AlumniSimplifiedZhTest(unittest.TestCase):
    def _convert(self, batch):
        table = {
            "約翰·亞當斯": "约翰·亚当斯",
            "第2任美國總統": "第2任美国总统",
            "甘迺迪": "肯尼迪",
        }
        return [table.get(x, x) for x in batch]

    def test_simplify_people_zh_only_touches_zh(self):
        people = media.build_photo_row("Q13371", sample_chosen(2), sample_media(sample_chosen(2)), sample_media(sample_chosen(2))["sprite"])["agent"]["people"]
        people[0]["names"]["zh"] = "約翰·亞當斯"
        people[0]["descriptions"]["zh"] = "第2任美國總統"
        orig = json.loads(json.dumps(people))
        out = media.simplify_people_zh(people, self._convert)
        self.assertEqual(people, orig)  # input not mutated
        self.assertEqual(out[0]["names"]["zh"], "约翰·亚当斯")
        self.assertEqual(out[0]["descriptions"]["zh"], "第2任美国总统")
        self.assertEqual(out[0]["names"]["en"], orig[0]["names"]["en"])
        self.assertEqual(out[0]["names"]["ja"], orig[0]["names"]["ja"])
        self.assertEqual(out[0]["creditId"], orig[0]["creditId"])

    def test_simplify_row_zh_keeps_media_and_sprite(self):
        m = sample_media(sample_chosen(2))
        row = media.build_photo_row("Q13371", sample_chosen(2), m, m["sprite"])
        out = media.simplify_row_zh(row, self._convert)
        self.assertEqual(out["media"], row["media"])
        self.assertEqual(out["readback"], row["readback"])
        self.assertEqual(media.simplify_row_zh(out, self._convert), out)

    def test_non_converging_converter_rejected(self):
        calls = []

        def bad(batch):
            calls.append(len(batch))
            return [x + "x" if len(calls) > 1 else x for x in batch]

        with self.assertRaises(ValueError):
            media.simplify_people_zh(sample_chosen(1), bad)

    def test_opencc_real_converter(self):
        from pathlib import Path
        for cand in (r"G:\Users\ider\UniRank-253\tools\opencc", "/data/unirank/tools/opencc"):
            if Path(cand).is_dir():
                out = media.opencc_batch_convert(
                    ["約翰·亞當斯", "羅伯特·弗朗西斯·甘迺迪", "第44任美國總統"], cand)
                self.assertEqual(out, ["约翰·亚当斯", "罗伯特·弗朗西斯·肯尼迪", "第44任美国总统"])
                m = sample_media(sample_chosen(2))
                row = media.build_photo_row("Q13371", sample_chosen(2), m, m["sprite"])
                row["agent"]["people"][0]["names"]["zh"] = "羅伯特·弗朗西斯·甘迺迪"
                row["agent"]["people"][0]["descriptions"]["zh"] = "第44任美國總統"
                srow = media.simplify_row_with_opencc(row, cand)
                self.assertEqual(srow["agent"]["people"][0]["names"]["zh"], "罗伯特·弗朗西斯·肯尼迪")
                self.assertEqual(srow["agent"]["people"][0]["descriptions"]["zh"], "第44任美国总统")
                return
        self.skipTest("opencc-js dir not available")


if __name__ == "__main__":
    unittest.main()
