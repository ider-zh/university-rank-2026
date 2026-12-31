import unittest

from infra.unirank_migration.alumni_photo_union import (
    TERMINAL_STATES, REVIEW_POLICY, PHOTO_BATCH_SIZE, plan_incremental, merge_ledger_entry, ledger_state_counts,
    build_prepare_runner_script, build_prepare_one_script, sanitize_row_text,
)

DV1 = "a" * 64
DV2 = "b" * 64


class UnionIncrementalPlanTest(unittest.TestCase):
    def test_new_school_only_when_not_processed(self):
        plan = plan_incremental(["Q1", "Q10", "Q2"], {}, DV1)
        self.assertEqual([p["schoolQid"] for p in plan], ["Q1", "Q10", "Q2"])
        self.assertEqual({p["action"] for p in plan}, {"new_school"})

    def test_same_data_version_terminal_states_skipped_failed_retried(self):
        ledger = {}
        for st in TERMINAL_STATES:
            ledger = merge_ledger_entry(ledger, f"Q{len(ledger)+1}", DV1, st, "2026-12-31T00:00:00Z")
        ledger = merge_ledger_entry(ledger, "Q50", DV1, "failed", "2026-12-31T00:00:00Z", {"error": "timeout"})
        plan = plan_incremental(["Q1", "Q2", "Q3", "Q4", "Q50", "Q99"], ledger, DV1)
        self.assertEqual([(p["schoolQid"], p["action"]) for p in plan],
                         [("Q50", "retry"), ("Q99", "new_school")])

    def test_data_version_change_marks_data_update(self):
        ledger = merge_ledger_entry({}, "Q13371", DV1, "published", "2026-12-31T00:00:00Z",
                                    {"siteVersion": "v1"})
        plan = plan_incremental(["Q13371", "Q41506"], ledger, DV2)
        by_q = {p["schoolQid"]: p["action"] for p in plan}
        self.assertEqual(by_q["Q13371"], "data_update")
        self.assertEqual(by_q["Q41506"], "new_school")
        # Once DV2 completes, re-running DV2 does nothing
        ledger = merge_ledger_entry(ledger, "Q13371", DV2, "published", "2026-12-31T01:00:00Z")
        self.assertEqual([p["schoolQid"] for p in plan_incremental(["Q13371"], ledger, DV2)], [])

    def test_prefix_qid_collision_safe(self):
        ledger = merge_ledger_entry({}, "Q1", DV1, "published", "t")
        # Q1's prior version must not make Q10 look like a data_update, and must not skip Q1
        plan = plan_incremental(["Q1", "Q10"], ledger, DV2)
        self.assertEqual([(p["schoolQid"], p["action"]) for p in plan],
                         [("Q1", "data_update"), ("Q10", "new_school")])

    def test_merge_does_not_downgrade_published_to_prepared_or_failed(self):
        l = merge_ledger_entry({}, "Q1", DV1, "published", "t1", {"siteVersion": "sv"})
        l = merge_ledger_entry(l, "Q1", DV1, "prepared", "t2", {"peopleCount": 16})
        self.assertEqual(l["Q1:" + DV1]["state"], "published")
        l = merge_ledger_entry(l, "Q1", DV1, "failed", "t3")
        self.assertEqual(l["Q1:" + DV1]["state"], "published")
        self.assertEqual(ledger_state_counts(l, DV1), {"published": 1})


class UnionRunnerScriptTest(unittest.TestCase):
    def test_runner_script_compiles_and_pure_block_self_contained(self):
        script = build_prepare_runner_script()
        compile(script, "run_prepare.py", "exec")
        # Extract pure block region and exec it in an isolated namespace with re imported
        start = script.index("TERMINAL_STATES =")
        end = script.index('UNION_ROSTER = Path(')
        ns = {}
        import re, hashlib
        ns.update(re=re, hashlib=hashlib)
        exec(script[start:end], ns)
        # plan_incremental and merge_ledger_entry work standalone (school_once_key also standalone)
        l = ns["merge_ledger_entry"]({}, "Q1", DV1, "published", "t")
        self.assertEqual(ns["plan_incremental"](["Q1"], l, DV2), [{"schoolQid": "Q1", "action": "data_update"}])
        self.assertEqual(ns["school_once_key"]("Q1", DV1), "Q1:" + DV1)

    def test_prepare_one_script_uses_env_params_and_compiles(self):
        s = build_prepare_one_script()
        self.assertIn('os.environ["ALUMNI_PREPARE_PARAMS"]', s)
        self.assertIn('require_sources_attendance = PARAMS.get("require_sources_attendance", True)', s)
        self.assertIn('manifest_sha256', s)
        compile(s, "prepare_one.py", "exec")
    def test_sanitize_row_text_matches_frozen_text_rules(self):
        from infra.unirank_migration.alumni_photo_media import build_photo_row
        from tests.alumni_photo_publish_test import sample_chosen, sample_media, _sha
        chosen = sample_chosen(2)
        m = sample_media(chosen)
        row = build_photo_row("Q13371", chosen, m, m["sprite"])
        row["agent"]["people"][0]["names"]["zh"] = "  理察\u00a0·\n羅傑斯  "
        row["agent"]["people"][0]["descriptions"]["en"] = "<b>PhD</b>  " + ("very long " * 200)
        row["agent"]["people"][1]["names"]["en"] = "A<B>C"
        row["media"]["credits"][0]["title"] = "File:Weird\x07 name.jpg <ref>"
        row["media"]["credits"][0]["author"] = "  Foo\nBar\u00a0 " + "x" * 1200

        cleaned = sanitize_row_text(row)

        def ok(v):
            return isinstance(v, str) and v.strip() == v and 0 < len(v) <= 1024 \
                and v.isprintable() and "<" not in v and ">" not in v

        for p in cleaned["agent"]["people"]:
            self.assertTrue(all(ok(v) for v in p["names"].values()))
            self.assertTrue(all(ok(v) for v in p["descriptions"].values()) and set(p["descriptions"]) == {"en", "zh", "ja"})
        for c in cleaned["media"]["credits"]:
            self.assertTrue(all(ok(v) for v in c.values()))
        # Original row untouched (pure)
        self.assertIn("<b>PhD</b>", row["agent"]["people"][0]["descriptions"]["en"])
class PolicyUpgradeTest(unittest.TestCase):
    def test_old_policy_published_can_be_reprepared_under_new_policy(self):
        l = merge_ledger_entry({}, "Q16952", DV1, "published", "t1", {"siteVersion": "sv"})
        plan = plan_incremental(["Q16952"], l, DV1, review_policy=REVIEW_POLICY)
        self.assertEqual(plan, [{"schoolQid": "Q16952", "action": "data_update"}])
        # Downgrade protection does not block cross-policy replacement
        l2 = merge_ledger_entry(l, "Q16952", DV1, "prepared", "t2", {"reviewPolicy": REVIEW_POLICY, "peopleCount": 12})
        self.assertEqual(l2["Q16952:" + DV1]["state"], "prepared")
        # Once prepared -> published under current policy, terminal is skipped and downgrade protected
        l3 = merge_ledger_entry(l2, "Q16952", DV1, "published", "t3", {"reviewPolicy": REVIEW_POLICY})
        self.assertEqual(plan_incremental(["Q16952"], l3, DV1, review_policy=REVIEW_POLICY), [])
        l4 = merge_ledger_entry(l3, "Q16952", DV1, "prepared", "t4", {"reviewPolicy": REVIEW_POLICY})
        self.assertEqual(l4["Q16952:" + DV1]["state"], "published")

    def test_default_pool_size_and_photo_batch_size_are_50(self):
        self.assertEqual(PHOTO_BATCH_SIZE, 50)
        script = build_prepare_runner_script()
        self.assertIn("POOL_SIZE = 50", script)
        self.assertIn("photo_batch_size=POOL_SIZE", script)
        self.assertIn("only-qids.json", script)

    def test_prepare_one_agent_review_embedded(self):
        s = build_prepare_one_script()
        compile(s, "prepare_one.py", "exec")
        for token in ("china_politics", "screen_people_approved", "vision_verify_crop",
                      "locate_face_box", "PHOTO_BATCH_SIZE", "review-cache.sqlite3",
                      "wikipedia_en_in_degree_desc"):
            self.assertIn(token, s)


class NoChangeBatchTest(unittest.TestCase):
    def test_no_change_skips_issue(self):
        from unittest.mock import patch
        from infra.unirank_migration.alumni_photo_publish import publish_photo_batch
        row = {"agent": {"schoolQid": "Q13371"}}
        calls = []
        def fake_call(op, host, params, **extra):
            calls.append(op)
            if op == "snapshot":
                return {"anchor": {"seq": 5}, "baseSchools": ["Q13371"]}
            if op == "check":
                return {"version": "v" * 64, "approval": "a" * 64, "changed": []}
            raise AssertionError("unexpected op " + op)
        with patch("infra.unirank_migration.alumni_photo_publish.call_op", side_effect=fake_call):
            r = publish_photo_batch([row], "d" * 64, apply=True)
        self.assertTrue(r["noChange"])
        self.assertNotIn("issue", calls)


if __name__ == "__main__":
    unittest.main()
