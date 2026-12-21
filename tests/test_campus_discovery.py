"""Offline regression tests, no live database, network or inference."""

import io
import json
from collections import Counter
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

import pytest
import requests
from PIL import Image

from backend.campus import discover, fetch, sources, stage, worker
from backend.campus.fetch import Capture, Paused, save, sha
from backend.campus.fingerprints import Index, source_id


def page():
    fields = {
        "Artist": "<b>A &amp; B</b>",
        "LicenseShortName": "CC BY-SA 4.0",
        "LicenseUrl": "https://creativecommons.org/licenses/by-sa/4.0/",
        "Categories": "Buildings of Kyoto University",
    }
    return {
        "title": "File:Library.jpg",
        "imageinfo": [
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "width": 1280,
                "height": 800,
                "mime": "image/jpeg",
                "url": "https://upload.wikimedia.org/wikipedia/commons/a/a1/Library.jpg",
                "thumburl": "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/a1/Library.jpg/1280px-Library.jpg",
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:Library.jpg",
                "descriptionshorturl": "https://commons.wikimedia.org/wiki/Special:Redirect/page/55",
                "sha1": "a" * 40,
                "extmetadata": {k: {"value": v} for k, v in fields.items()},
            }
        ],
    }


def test_identity_rights():
    c = discover._page_to_candidate("Q336264", page())
    assert c.author == "A & B" and c.metadata["pageid"] == 55
    assert discover.decide(c, ["Kyoto University"])[0] == "selected"
    assert discover.decide(c, ["Columbia University"])[0] == "rejected"
    c.license_url = "https://creativecommons.org/licenses/by/4.0/"
    assert discover.rights_issue(c)
    c.license = "CC0"
    c.license_url = "http://creativecommons.org/publicdomain/zero/1.0/deed.en"
    assert not discover.rights_issue(c)
    c.author = "Unknown"
    assert discover.rights_issue(c)


def test_source_and_perceptual():
    assert source_id("https://commons.wikimedia.org/wiki/File:Main_Hall.jpg?test=1") == source_id(
        "File:Main%20Hall.jpg"
    )
    idx = Index([{"pageid": "55", "hash": "abc", "dhash": 0}])
    assert idx.known(discover._page_to_candidate("Q336264", page()))
    assert idx.nearest({"hash": "abc", "dhash": 123}) == (0, "abc")
    assert idx.nearest({"hash": "xyz", "dhash": 63})[0] == stage.NEAR


def test_rotate():
    assert worker.rotate(["Q1", "Q2", "Q3", "Q4"], Counter(Q1=8, Q3=1), {"Q2": 100}) == [
        "Q4",
        "Q3",
        "Q1",
        "Q2",
    ]


def test_429_is_persistent_and_scoped(tmp_path):
    assert fetch.delay("Thu, 01 Jan 1970 00:02:00 GMT", 30) == 90
    with patch.object(requests.Session, "get") as get:
        response = get.return_value.__enter__.return_value
        response.status_code = 429
        response.headers = {"Retry-After": "3600"}
        args = (fetch.API, {"action": "query", "format": "json"})
        with pytest.raises(Paused):
            Capture(tmp_path).get(*args)
        cap = Capture(tmp_path)
        with pytest.raises(Paused):
            cap.get(*args)
        assert get.call_count == 1
        assert (
            json.loads((tmp_path / "pause-commons.wikimedia.org.json").read_bytes())["until"]
            > fetch.time.time() + 3500
        )
        response.status_code = 200
        response.headers = {}
        response.iter_content.return_value = [b"{}"]
        assert cap.get(fetch.WIKI, args[1])[0] == b"{}"
        assert get.call_count == 2


def test_timeout_breaker(tmp_path):
    with (
        patch.object(requests.Session, "get", side_effect=requests.Timeout) as get,
        patch.object(fetch.time, "sleep") as sleep,
    ):
        c = Capture(tmp_path)
        for _ in range(2):
            with pytest.raises(Paused):
                c.get(fetch.API, {"action": "query", "format": "json"})
        assert get.call_count == 2
        assert any(args[0][0] > 4 for args in sleep.call_args_list)


def test_category_fallback(tmp_path):
    cap = MagicMock(root=tmp_path)

    def query(url, params):
        if params.get("generator") == "search":
            return b'{"error":{"code":"cirrussearch-too-busy-error"}}', "x"
        if params.get("cmtitle") == "Category:Universiteit Utrecht":
            return (
                b'{"query":{"categorymembers":[{"title":"Category:Buildings at the Universiteit Utrecht"}]}}',
                "y",
            )
        if params.get("gcmtitle") == "Category:Buildings at the Universiteit Utrecht":
            return json.dumps({"query": {"pages": {"1": page()}}}).encode(), "z"
        return b"{}", "empty"

    cap.get.side_effect = query
    plan = {
        "aliases": ["Universiteit Utrecht"],
        "categories": ["Utrecht University"],
        "scenes": ["campus"],
        "landmarks": ["Academiegebouw"],
    }
    errors = []
    rows = [
        p for b in sources.batches(cap, "Q221653", {"en": "Utrecht University"}, plan, errors) for p in b
    ]
    assert len(rows) == 1 and rows[0][1] == "z" and "busy" in errors[0]


def invoke(tmp_path, extra):
    report = tmp_path / "result.json"
    with redirect_stdout(io.StringIO()):
        rc = worker.main(["--dry-run", "--staging-dir", str(tmp_path), "--report", str(report), *extra])
    return rc, json.loads(report.read_bytes())


def test_outage_and_resume(tmp_path):
    with (
        patch.object(stage.inference, "plan", return_value={"aliases": []}),
        patch.object(stage.sources, "batches") as batches,
    ):

        def outage(capture, *args):
            capture.stopped.add(fetch.COMMONS)
            raise Paused("commons")

        batches.side_effect = outage
        rc, r = invoke(tmp_path, ["--run-id", "broken", "--qids", "Q49088,Q34433"])
        assert rc == 1 and r["status"] == "failed" and r["pending"] == ["Q34433"]
        assert r["totals"]["failed_schools"] == 1
        batches.side_effect = None
        batches.return_value = []
        rc, r = invoke(tmp_path, ["--run-id", "broken", "--resume"])
        assert rc == 0 and r["totals"]["no_candidate"] == 2
        batches.reset_mock()
        rc, r = invoke(tmp_path, ["--run-id", "broken", "--resume"])
        batches.assert_not_called()


def test_live_adapter_then_repeat(tmp_path):
    buf = io.BytesIO()
    Image.new("RGB", (1024, 768), "blue").save(buf, "JPEG")
    raw = buf.getvalue()
    q = "Q336264"

    def vision(root, qid, jpeg, remote):
        return {
            "route": "direct",
            "model": "qwen4-35b-a3b",
            "sha256": sha(jpeg),
            "qid": qid,
            "result": {"image": True, "theme": 30, "technical": 21, "composition": 15},
        }

    with (
        patch.object(stage.inference, "plan", return_value={"aliases": []}),
        patch.object(stage.sources, "batches", return_value=[[(page(), "key", "campus")]]),
        patch.object(stage.inference, "invoke", side_effect=vision) as calls,
        patch.object(Capture, "get", return_value=(raw, "body")) as get,
        patch.object(worker.config, "load_dotenv", side_effect=AssertionError),
    ):
        rc, r = invoke(tmp_path, ["--qids", q, "--per-qid-limit", "1"])
        assert rc == 0 and r["totals"]["selected"] == 1
        rc, r = invoke(tmp_path, ["--qids", q])
        assert rc == 0 and r["totals"]["duplicate"] == 1 and r["totals"]["selected"] == 0
        assert get.call_count == calls.call_count == 1
        assert len(list(tmp_path.rglob("*.webp"))) == 1


def test_timer_probes_before_inference(tmp_path):
    with (
        patch.object(Capture, "probe", side_effect=Paused("timeout")) as probe,
        patch.object(stage.inference, "plan") as plan,
    ):
        code, report = invoke(tmp_path, ["--trigger", "timer", "--scope", "core"])
        assert code == 1 and report["status"] == "failed" and len(report["pending"]) == 31
        assert probe.call_count == 2
        plan.assert_not_called()


def test_review_replay_without_inference_or_transport(tmp_path):
    q = "Q336264"
    p = page()
    buf = io.BytesIO()
    Image.new("RGB", (1024, 768), "blue").save(buf, "JPEG")
    raw = buf.getvalue()
    url = p["imageinfo"][0]["thumburl"]
    body = sha(url.encode())
    key = "0" * 64
    metadata = json.dumps({"query": {"pages": {"55": p}}}).encode()
    fetch.atomic(tmp_path / "http" / body, raw)
    fetch.atomic(tmp_path / "http" / key, metadata)
    for k, data in [(key, metadata), (body, raw)]:
        Capture(tmp_path).log(status=200, key=k, sha256=sha(data))
    save(
        tmp_path / "capture" / f"{q}-001.json",
        {"body": body, "key": key, "page": p, "label": "category"},
    )
    preview = sha(stage.process_image(raw)["preview"])
    save(
        tmp_path / "vision" / f"{q}-{preview}.json",
        {
            "sha256": preview,
            "qid": q,
            "route": "direct",
            "model": "qwen4-35b-a3b",
            "result": {"image": True, "theme": 28, "technical": 21, "composition": 16},
        },
    )
    save(
        tmp_path / "reviewed.json",
        {q: [{"capture": q + "-001", "title": p["title"], "sha256": sha(raw), "campus": "Yoshida"}]},
    )
    save(tmp_path / "baseline.json", [])
    flags = [
        "--review-file",
        str(tmp_path / "reviewed.json"),
        "--baseline",
        str(tmp_path / "baseline.json"),
    ]
    with patch.object(stage.inference, "invoke") as model, patch.object(Capture, "get") as network:
        code, report = invoke(tmp_path, flags)
        assert code == 0 and report["totals"]["selected"] == 1
        code, report = invoke(tmp_path, flags)
        assert code == 0 and report["totals"]["selected"] == 0 and report["totals"]["duplicate"] == 1
        fetch.atomic(tmp_path / "http" / key, b"{}")
        code, report = invoke(tmp_path, flags)
        assert code == 1 and "changed" in report["error"]
        model.assert_not_called()
        network.assert_not_called()
