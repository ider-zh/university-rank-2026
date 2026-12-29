"""Offline contract tests using only identities from the frozen prefix.

The text/receipt mutations here are assertions, never empirical observations.
"""

import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from backend.agents.research.ranking import (
    acquire,
    context,
    contract,
    incidents,
    inference,
    scan,
    selection,
    selector,
    settlement,
    triage,
)
from backend.agents.research.ranking.sources import LOOKUPS, validate_sources
from backend.agents.research.store import digest

IDS = [e["qid"] for e in LOOKUPS["entities"]]
Q = IDS[0]
AT = "2026-12-28T06:00:00Z"
Y = {"precision": "year", "year": 2024, "endYear": 2024}
KEY = digest(IDS)
METRIC = "students.headcount"
FINANCE = "finance.endowment_balance"
PROOF = {"complete": True, "schoolSearched": False}
OK = ("ok", "model-read")


def sample(text="2024 all students 0", **overrides):
    spec = {
        "metric": METRIC,
        "block": "s1",
        "quote": text,
        "raw": "0",
        "period": "2024",
        "scale": 1,
        "currency": "",
        "quality": "exact",
    }
    spec.update(overrides)
    packet = {
        "qid": Q,
        "scope": "institution",
        "blocks": [{"id": "s1", "kind": "body", "document": "d", "text": text, "offset": 0, "page": 1}],
    }
    doc = {
        "id": "d",
        "url": LOOKUPS["entities"][0]["sources"][0]["url"],
        "origin": "institution",
        "captured": AT,
        "sha256": KEY,
        "textRef": digest(text),
        "step": digest("test"),
    }
    return contract.validate_observation(contract.observation(spec, doc, packet))


def step(i, matched=0, **kw):
    s = {
        "action": "search",
        "group": "both",
        "resultCount": 0,
        "matched": matched,
        "inputDigest": digest(i),
        "responseDigest": digest([i]),
        "status": 200,
        "resolution": "no-results",
        "stepId": str(i),
    }
    return dict(s, **kw)


def proof(*steps, identified=False):
    x = {
        "row": {"websites": []},
        "identified": ["home"] if identified else [],
        "steps": list(steps),
        "evidence": {"documents": [], "totalWindows": 0, "packet": {"blocks": []}},
    }
    return settlement.proof(x, METRIC)


def state(*obs, cov=PROOF, run=OK, errors=()):
    return settlement.field_status(cov, run, obs, errors)[:2]


class Prefix(unittest.TestCase):
    def test_exact_unsorted_prefix(self):
        self.assertEqual((selection.FIRST, len(IDS), len(set(IDS))), (20, 20, 20))
        self.assertEqual(KEY, "f8129d6745b4efa7dad40e664d1ec37679a775d8cf3a39fa10cfb3d55290f99b")
        plan = {"selectionSha256": LOOKUPS["selectionSha256"], "schools": [{"qid": q} for q in IDS]}
        validate_sources(plan, LOOKUPS)
        # Replacing a failed school with the next, a duplicate, or a sorted set is forbidden.
        for ids in (IDS[:-1], sorted(IDS), IDS[:19] + IDS[:1]):
            with self.assertRaises(ValueError):
                validate_sources(dict(plan, schools=[{"qid": q} for q in ids]), LOOKUPS)
        with self.assertRaises(ValueError):
            validate_sources(dict(plan, selectionSha256="a" * 64), LOOKUPS)

    def test_dictionary_and_queries(self):
        self.assertEqual(len(contract.DEFS), 20)
        self.assertEqual(set(selector.INPUTS), {k for k, d in contract.DEFS.items() if d["rankingInput"]})
        self.assertEqual(
            {k for k in contract.DEFS if k.startswith("students.")},
            {
                "students." + k
                for k in (
                    "headcount",
                    "masters",
                    "postgraduate",
                    "doctoral",
                    "international",
                    "undergraduate",
                    "fte",
                )
            },
        )
        for text in (
            json.dumps(contract.DEFS, ensure_ascii=False),
            json.dumps(LOOKUPS, ensure_ascii=False),
            str(acquire.SEARCH),
        ):
            self.assertNotRegex(text.lower(), "alumn|校友|동문")
        bad = deepcopy(LOOKUPS)
        bad["entities"][0]["aliasQuery"] = "alumni"
        with self.assertRaises(ValueError):
            validate_sources(
                {"selectionSha256": LOOKUPS["selectionSha256"], "schools": [{"qid": q} for q in IDS]}, bad
            )

    def test_identity_whitelist(self):
        row = {
            "qid": Q,
            "title": LOOKUPS["entities"][0]["aliasQuery"].split('"')[1],
            "aliases": [],
            "country": "LR",
            "hasWikipedia": True,
            "pool": "seed",
        }
        result = selection.named(
            row,
            {
                "qid": Q,
                "links": {},
                "claims": [
                    ["other", {"property_id": "P69", "rank": "normal", "value": {"value": "private"}}]
                ],
            },
        )
        self.assertNotIn("private", str(result))
        self.assertEqual(result["websites"], [])
        with self.assertRaises(ValueError):
            selection.named(row, {"qid": IDS[-1]})

    def test_policy_keys(self):
        def key(m=METRIC, scope="institution", rev="one"):
            return contract.policy_key(LOOKUPS["selectionSha256"], Q, m, scope, rev)

        self.assertEqual(key(), key())
        self.assertEqual(4, len({key(), key("faculty.headcount"), key(scope="unit"), key(rev="two")}))


class Value(unittest.TestCase):
    def test_zero_is_never_missing(self):
        self.assertEqual(sample()["value"], 0)
        self.assertNotIn("missing_reason", sample())
        self.assertEqual(state(sample()), ("submitted", "candidate"))
        n = sample("2024 all students not reported", raw=None, quality="unknown")
        self.assertEqual((n["value"], n["missing_reason"]), (None, "unknown"))
        self.assertEqual(state(n), ("submitted", "disclosed_missing"))
        for obj in (
            dict(sample(), missing_reason="unknown"),
            dict(n, value=0),
            dict(n, quality="suppressed"),
        ):
            with self.assertRaises(contract.Invalid):
                contract.validate_observation(obj)
        with self.assertRaises(contract.Invalid):
            sample(raw=None, quality="unknown")

    def test_normalization_and_period(self):
        self.assertEqual(
            contract.number("eighteen thousand, seven hundred and fifty three", 1, "person"), 18753
        )
        self.assertEqual(contract.number("3,502.92", 10000, "money"), 35029200)
        self.assertEqual(contract.number("1.5", 1, "fte"), 1.5)
        for a in ("1.3", "33%", "-1", "NaN", "", None, "9,007,199,254,740,992", False):
            with self.assertRaises(contract.Invalid):
                contract.number(a, 1, "person")
        self.assertEqual(contract.resolve_period("2023/24", "2023/24")["endYear"], 2024)
        self.assertEqual(
            contract.resolve_period("30 June 2025", "30 June 2025", "reported_actual")["date"], "2025-06-30"
        )
        for raw in ("2021/24", "2025-02-29", "2023 and 2024"):
            with self.assertRaises(contract.Invalid):
                contract.resolve_period(raw, raw)
        self.assertIsNone(contract.resolve_period("", "No year supplied"))

    def test_anchors_and_scope(self):
        for args in (
            {"raw": "4"},
            {"quote": "2024 all students 100"},
            {"metric": "alumni"},
            {"currency": "USD"},
            {"period": "2022"},
            {"scale": 1000},
        ):
            with self.subTest(args=args), self.assertRaises(contract.Invalid):
                sample(**args)
        with self.assertRaises(contract.Invalid):
            sample("2024 international students 0%", metric="students.international")
        self.assertEqual(state(sample("2024 international students 0")), ("no_data", "scope_not_found"))
        self.assertEqual(state(sample("2024 FTE students 0")), ("no_data", "scope_not_found"))
        self.assertEqual(
            state(sample("2024 full-time faculty 0", metric="faculty.headcount")),
            ("no_data", "scope_not_found"),
        )
        self.assertEqual(
            state(sample("2024 faculty 0 masters", metric="students.masters")), ("no_data", "scope_not_found")
        )
        self.assertEqual(state(sample("all students 0", period="")), ("no_data", "period_not_found"))
        self.assertEqual(
            state(sample("2024 all students 1", raw="1"), sample()), ("submitted", "review_conflict")
        )

    def test_currency_stock_and_flow(self):
        a = sample("2024 endowment market value USD 0", metric=FINANCE, currency="USD")
        self.assertEqual(a["accountingBasis"], "end_of_period")
        self.assertEqual(state(a), ("submitted", "candidate"))
        b = sample("2024 interest income from endowment USD 0", metric=FINANCE, currency="USD")
        self.assertIn("stock-not-shown", b["flags"])
        self.assertNotEqual(state(b)[0], "submitted")
        c = sample("2024 budget revenue USD 0", metric="finance.revenue", currency="USD")
        self.assertIn("budget-mix", c["flags"])
        self.assertEqual(
            state(sample("2024 revenue 0", metric="finance.revenue")), ("blocked", "source_needs_review")
        )


class Outcomes(unittest.TestCase):
    def test_both_absences_require_real_search(self):
        miss = step(1)
        nonmatching = step(2, resultCount=10, resolution="ok")
        self.assertEqual(state(cov=proof(miss, nonmatching)), ("no_data", "school_not_found"))
        self.assertEqual(state(cov=proof(miss, identified=True)), ("no_data", "metric_not_found"))
        for other in (
            miss,
            step(2, status=429),
            step(2, responseDigest=None),
            step(2, resultCount=3),
            step(2, matched=1),
            step(2, resolution="retry"),
            step(2, resolution="ok"),
        ):
            self.assertEqual(state(cov=proof(miss, other))[0], "blocked")
        self.assertEqual(state(cov=proof(step(2, action="fetch"), identified=True))[0], "blocked")

    def test_technical_errors_keep_their_own_state(self):
        for disposition in ("blocked", "failed", "retry", "execution_unknown"):
            why = "fetch.failed"
            event = {"disposition": disposition, "code": why}
            self.assertEqual(state(errors=[event]), (disposition, why))
        for status in ("execution_unknown", "pending", "running"):
            self.assertEqual(state(sample(), run=(status, "active")), (status, "active"))
        self.assertEqual(state(run=("failed", "harness.exception")), ("failed", "harness.exception"))
        self.assertEqual(state(sample(), run=("failed", "gateway.stream-error")), ("submitted", "candidate"))
        self.assertEqual(state(errors=[{"disposition": "recovered"}]), ("no_data", "metric_not_found"))

    def test_handoff_and_accounting(self):
        self.assertEqual(settlement.session_state({"session": None})[0], "pending")
        self.assertEqual(
            settlement.session_state({"session": {"execution": {"state": "completed", "requests": [1]}}})[0],
            "execution_unknown",
        )
        for status in ("submitted", "no_data"):
            self.assertEqual(settlement.outcome_group([{"state": status}]), "complete")
            self.assertEqual(settlement.outcome_group([{"state": status}, {"state": "failed"}]), "partial")
        self.assertEqual(settlement.outcome_group([{"state": "blocked"}]), "unresolved")
        self.assertEqual(settlement.outcome_group([{"state": "running"}]), "pending")

    def test_recovery_paths(self):
        for code, stage, disposition in (
            ("timeout", "search", "retry"),
            ("http-503", "search", "retry"),
            ("http-403", "fetch", "blocked"),
            ("http-429", "fetch", "blocked"),
            ("ocr-required", "parse", "failed"),
        ):
            self.assertEqual(acquire.error_stage(stage, code), stage)
            self.assertEqual(acquire.classify(code), disposition)
        self.assertEqual(settlement.checkpoint("parse", "failed"), "replay_saved_evidence")
        self.assertEqual(settlement.checkpoint("fetch", "execution_unknown"), "reconcile_request")
        self.assertEqual(settlement.checkpoint("persist", "failed"), "resume_from_receipt")


class Scoring(unittest.TestCase):
    def setUp(self):
        self.spec = {
            "qid": Q,
            "metric": METRIC,
            "unit": "person",
            "identity_version": "pinned",
            "definition": contract.DEFS[METRIC]["version"],
            "period": Y,
            "scope": "institution",
            "currency": None,
            "scoring_version": "archived",
        }
        self.outcome = {"qid": Q, "metric": METRIC, "state": "no_data"}
        self.base = dict(
            self.spec, accepted=True, review_id="r.base", id="f.base", value=1, source="wikidata"
        )

    def test_every_state_preserves_fallback(self):
        for s in contract.OUTCOMES:
            entry = dict(self.outcome, state=s)
            for src in ("wikidata", "wikipedia", "other"):
                result = selector.select_fact(self.spec, entry, [dict(self.base, source=src)])
                self.assertEqual(result["picked"], {"source": src, "id": "f.base", "value": 1})
                self.assertFalse(result["requiresRecompute"])
            self.assertIsNone(selector.select_fact(self.spec, entry)["picked"])

    def test_subject_year_definition_approval_and_unit(self):
        for kw in (
            {"qid": IDS[-1]},
            {"identity_version": "other"},
            {"revoked": True},
            {"value": None},
            {"period": dict(Y, year=2025)},
            {"unit": "fte"},
            {"definition": "prior"},
            {"scope": "unit"},
            {"accepted": False},
            {"value": False},
            {"source": "research"},
        ):
            with self.subTest(kw=kw):
                self.assertIsNone(
                    selector.select_fact(self.spec, self.outcome, [dict(self.base, **kw)])["picked"]
                )
        for metric in (
            "finance.budget_total",
            "finance.donation_income",
            "staff.headcount",
            "students.masters",
        ):
            with self.assertRaises(contract.Invalid):
                selector.select_fact(dict(self.spec, metric=metric), self.outcome)
        with self.assertRaises(contract.Invalid):
            selector.select_fact(self.spec, dict(self.outcome, qid=IDS[-1]))
        with self.assertRaises(contract.Invalid):
            selector.decide_inputs([self.spec], [self.outcome] * 2, {}, {})

    def test_approval_requires_signed_review_and_intent(self):
        o = sample()
        r = {
            "id": "r",
            "kind": "Review",
            "schema_version": contract.DRAFT,
            "candidate_id": o["id"],
            "verdict": "accept",
            "reviewer": "unit-test",
            "policy_version": "isolated",
            "reason": "contract boundary",
            "decided_at": AT,
        }
        f = {
            "id": "f",
            "kind": "Fact",
            "schema_version": contract.DRAFT,
            "review_id": "r",
            "observation_id": o["id"],
            "recorded_at": AT,
            "supersedes": "f.base",
        }
        key = Q, METRIC
        candidate = dict(self.outcome, state="submitted", reason="candidate", observations=[o["id"]])

        def decide(review=r, fact=f, row=candidate):
            return selector.decide_inputs([self.spec], [row], {key: [self.base]}, {key: [(o, review, fact)]})[
                key
            ]

        self.assertEqual(decide()["picked"]["value"], 0)
        self.assertTrue(decide()["requiresRecompute"])
        for kw in (
            {"review": dict(r, reviewer="policy.research-v2")},
            {"review": dict(r, verdict="hold")},
            {"fact": dict(f, revoked=True)},
            {"fact": dict(f, supersedes=None)},
            {"fact": dict(f, observation_id="different")},
            {"fact": dict(f, value=77)},
            {"row": dict(candidate, reason="review_conflict")},
            {"row": self.outcome},
        ):
            with self.subTest(kw=kw):
                d = decide(**kw)
                self.assertEqual(d["picked"]["id"], "f.base")
                self.assertFalse(d["requiresRecompute"])

    def test_conflicting_research_retains_archived_fact(self):
        a = dict(self.base, source="research", observation_id="o", supersedes="f.base", id="r1")
        b = dict(a, id="r2", value=0, observation_id="p")
        status = dict(self.outcome, state="submitted", reason="candidate", observations=["o", "p"])
        d = selector.select_fact(self.spec, status, [self.base], [a, b])
        self.assertEqual(d["picked"]["id"], "f.base")
        self.assertEqual(d["excluded"], [["r1", "conflict"], ["r2", "conflict"]])


class Replay(unittest.TestCase):
    def test_bounded_model_output(self):
        answer = {"qid": Q, "rows": []}
        self.assertEqual(inference.read_json(Q, json.dumps(answer)), answer)
        for bad in (
            json.dumps(dict(answer, qid=IDS[-1])),
            json.dumps(dict(answer, rows=[{}] * 26)),
            '{"qid":"' + Q + '","rows":[],"r\\u006fws":[]}',
            json.dumps(dict(answer, score=1)),
        ):
            with self.assertRaises(ValueError):
                inference.read_json(Q, bad)

    def test_gateway_disambiguation_and_uniqueness(self):
        req = {
            "id_sha256": KEY,
            "tokens": {
                "input": 7,
                "cache": {"read": 2, "write": 3},
                "output": 4,
                "reasoning": 5,
                "total": 21,
            },
        }
        x = {"state": "completed", "requests": [req]}
        ok = KEY + "|2|12|9|30|5|ok"
        self.assertEqual(inference.checked_meter(x, [ok])[KEY]["quota"], 30)
        for lines in (
            [],
            [ok, ok],
            [ok.replace("|12|", "|11|")],
            [ok.replace("ok", "error")],
            [ok.replace(KEY, digest("wrong"))],
        ):
            with self.assertRaises(ValueError):
                inference.checked_meter(x, lines)
        with self.assertRaises(ValueError):
            inference.checked_meter(dict(x, requests=[req, req]), [ok, ok])
        y = {
            "state": "error",
            "reason": "gateway.stream-error",
            "requests": [dict(req, accounting="gateway-only", tokens={"total": 21})],
        }
        with self.assertRaises(ValueError):
            inference.checked_meter(y, [ok])
        self.assertEqual(inference.checked_meter(y, [ok.replace("ok", "error")])[KEY]["stream"], "error")

    def test_guard_requires_local_exit_after_upstream_close(self):
        g = {
            "reason": "harness.memory-limit",
            "qid": Q,
            "afterSeq": 1,
            "upstreamClosed": True,
            "lastEvent": "end",
            "signal": "SIGTERM",
            "at": 5,
            "memoryKiB": 2 * 1024**2,
        }
        ticks = [{"kind": "end", "at": 3}, {"kind": "exit", "at": 6, "code": -15}]
        inference.validate_guard(g, Q, 1, [1], [], ticks)
        for kw in (
            {"at": 7},
            {"upstreamClosed": False},
            {"memoryKiB": 0},
            {"qid": IDS[1]},
            {"afterSeq": 2},
        ):
            with self.assertRaises(ValueError):
                inference.validate_guard(dict(g, **kw), Q, 1, [1], [], ticks)
        with self.assertRaises(ValueError):
            inference.validate_guard(g, Q, 1, [1], [1], ticks)

    def test_no_live_after_unreconciled_or_duplicate(self):
        root = None
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            batch = {"schools": [{"qid": q} for q in IDS]}
            stored = {"execution": {"state": "completed", "requests": [{}]}}
            for bill in (None, {KEY: {"quota": 10}}, {KEY: {"quota": inference.MAX_QUOTA}}):
                with (
                    patch.object(inference, "stored", return_value=stored),
                    patch.object(inference, "settlement", return_value=bill),
                    self.assertRaises(ValueError),
                ):
                    inference.reserve(root, batch)
            sent = root / "jobs" / Q / "audit" / "dispatched"
            sent.parent.mkdir(parents=True)
            sent.touch()
            with patch.object(inference, "stored", return_value=None), self.assertRaises(ValueError):
                inference.reserve(root, batch)

    def test_replayable_error_never_copies_command_or_url_secret(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for stage in sorted(settlement.STEP_STAGES):
                with (
                    self.assertRaisesRegex(RuntimeError, "test-secret"),
                    incidents.capture(root, stage, "recover", subject=Q, ref=KEY),
                ):
                    raise RuntimeError("test-secret https://example.test?q=do-not-store")
            rows = [json.loads(p.read_bytes()) for p in (root / "incident-log").glob("*.json")]
            self.assertEqual({r["stage"] for r in rows}, settlement.STEP_STAGES)
            self.assertTrue(all(r["qid"] == Q and r["reference"] == KEY and r["frames"] for r in rows))
            self.assertNotRegex(json.dumps(rows), "test-secret|example.test|do-not-store")
            self.assertEqual(
                acquire.scrub_url("https://somebody@example.test/a?k=b#f"), "https://example.test/a"
            )


class ArchivedEvidence(unittest.TestCase):
    """No new empirical sample. Mutations only touch copies of prefix receipts."""

    def setUp(self):
        self.grid = json.loads(
            (Path(__file__).parent / "fixtures/research-ranking-v2/scan-grid.json").read_bytes()
        )
        src = {
            "stepId": self.grid["step"],
            "action": "download",
            "reference": scan.LINK,
            "responseDigest": scan.DOCUMENT,
            "code": "parse.ocr-required",
            "resolution": "failed",
            "status": 200,
            "ended": AT,
        }
        self.record = {
            "row": {"qid": IDS[13]},
            "steps": [src],
            "reading": self.grid,
            "evidence": {"packet": {"scope": "institution", "blocks": []}},
        }

    def test_duplicate_read_and_independent_total(self):
        readings, period, gaps = scan.values(self.grid)
        self.assertEqual((period["startYear"], period["endYear"]), (2025, 2026))
        self.assertEqual(gaps, {"levels": 40, "medicine": 4})
        self.assertEqual(readings["enrolled"], "22651")
        items = scan.observations(self.record)
        self.assertEqual(len(items), 4)
        self.assertEqual([v["value"] for v in items], [22651, 15661, 5597, 1006])
        for item in items:
            self.assertEqual(item["review"], "hold")
            self.assertEqual(item["evidence"]["textSha256"], digest(self.grid))
            self.assertFalse(contract.draft(item, KEY, AT))
            expected = "submitted" if item["metric"] == METRIC else "failed"
            self.assertEqual(state(item, run=("failed", "harness.memory-limit"))[0], expected)

    def test_untrusted_scan_changes_are_rejected(self):
        for field, value in (
            ("qid", Q),
            ("stepId", KEY),
            ("responseDigest", KEY),
            ("reference", scan.LINK + "?other"),
        ):
            rec = deepcopy(self.record)
            (rec["row"] if field == "qid" else rec["steps"][0])[field] = value
            with self.assertRaises(contract.Invalid):
                scan.observations(rec)
        for key in ("height", "section", "cell", "receipt", "box"):
            o = deepcopy(scan.observations(self.record)[0])
            o["evidence"]["scan"][key] = None
            o["id"] = "ob." + digest({k: v for k, v in o.items() if k != "id"})
            with self.assertRaises(contract.Invalid):
                contract.validate_observation(o)
        corrupt = deepcopy(self.record)
        corrupt["reading"]["cells"]["staff"]["reads"][0]["pixels"] = KEY
        with self.assertRaises(contract.Invalid):
            scan.observations(corrupt)
        del corrupt["reading"]
        self.assertEqual(scan.observations(corrupt), [])

    def test_one_bad_cell_cannot_be_silently_replaced(self):
        for col, val, count in [
            ("enrolled", "20000", 1),
            ("all", "10000", 2),
            ("chart", "2024/2026", 2),
            ("col", "2025/2026", 2),
            ("t1", "", 2),
            ("staff", "1060", 2),
        ]:
            change = deepcopy(self.grid)
            for r in change["cells"][col]["reads"][:count]:
                r["text"] = val
            with self.assertRaises(contract.Invalid):
                scan.values(change)

    def test_year_anchor_requires_same_document_and_prior_page(self):
        text = "本学年学生总人数 0"
        value = sample(text, period="")
        value["evidence"]["page"] = 2
        ref = {
            "block": "s1",
            "role": "academic_year",
            "sha256": KEY,
            "page": 1,
            "offset": 5,
            "quote": "2022-2023 学年",
        }
        amended = context.attach({"context": [ref]}, value)
        self.assertEqual(amended["period"]["endYear"], 2023)
        self.assertIn("report-period-context", amended["flags"])
        self.assertFalse(contract.draft(amended, KEY, AT))
        for patch_row in ({"sha256": digest(Q)}, {"page": 3}, {"quote": "2023 年度"}, {"offset": -1}):
            with self.assertRaises(contract.Invalid):
                context.attach({"context": [dict(ref, **patch_row)]}, value)

    def test_missing_school_has_auditable_all_route_count(self):
        cases = [step(1, group="finance"), step(2, group="people", resultCount=10, resolution="ok")]
        r = proof(*cases)
        self.assertEqual((r["searches"], r["noResults"], len(r["required"])), (2, 1, 2))
        self.assertEqual(state(cov=r), ("no_data", "school_not_found"))
        # Explicit failure in a different route must block a school-wide miss.
        self.assertFalse(proof(*cases, step(3, resolution="failed", group="finance"))["complete"])

    def test_incidents_are_not_dispatches(self):
        issue = {
            "id": "err." + KEY,
            "qid": Q,
            "metrics": [METRIC, FINANCE],
            "code": "fetch.timeout",
            "stage": "fetch",
            "disposition": "retry",
            "retryable": True,
            "checkpoint": "retry_fetch",
            "stepId": KEY,
            "session": KEY,
            "evidenceDigest": None,
            "recovery": None,
            "diagnostics": {"inputDigest": KEY, "secret": "not-exported"},
        }
        fields = [
            {
                "taskId": str(i),
                "qid": Q,
                "metric": m,
                "state": s,
                "reason": "fetch.timeout",
                "errors": [issue["id"]],
                "route": "web-reader",
                "rankingAction": "preserve_existing",
            }
            for i, (m, s) in enumerate(((METRIC, "submitted"), (FINANCE, "retry")))
        ]
        event = {
            "summary": {"events": 1, "recovered": 0},
            "schools": [{"qid": Q, "position": 1, "results": fields, "errors": [issue]}],
        }
        idx = triage.index(event)
        self.assertEqual((idx["uniqueTasks"], len(idx["items"])), (1, 1))
        repair = idx["items"][0]
        self.assertEqual(repair["retained"], 1)
        self.assertEqual(repair["pending"], ["1"])
        self.assertTrue(repair["sourceRetryEligible"])
        self.assertFalse(repair["automaticDispatch"])
        self.assertNotIn("not-exported", json.dumps(triage.inspect_incident(event, issue["id"])))
        with self.assertRaises(contract.Invalid):
            triage.inspect_incident(dict(event, repairs=idx), "err.invalid")

    def test_usage_is_shared_and_unknown_never_means_free(self):
        record = {"session": {"key": KEY, "execution": {"state": "execution_unknown", "requestsStarted": 1}}}
        self.assertIsNone(triage.session_usage(record)["quota"])
        record["session"]["execution"].update(state="error", requests=[{"id_sha256": KEY}])
        self.assertEqual(triage.session_usage(record)["state"], "unreconciled")
        record["meter"] = {KEY: {"input": 10, "output": 3, "quota": 4}}
        used = triage.session_usage(record)
        self.assertEqual(
            (used["state"], used["verified"], used["tokens"], used["quota"]), ("verified", 1, 13, 4)
        )
        self.assertFalse(used["automaticDispatch"])
        self.assertEqual(
            triage.session_usage({"session": {"execution": {"state": "skipped"}}})["state"], "not_called"
        )
        record["meter"] = {digest(Q): next(iter(record["meter"].values()))}
        with self.assertRaises(contract.Invalid):
            triage.session_usage(record)


if __name__ == "__main__":
    unittest.main()
