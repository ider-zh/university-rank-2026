"""Offline staging, transport scoping and rotation tests."""

import json
from collections import Counter
from unittest.mock import patch

import pytest
import requests

from backend.pipelines.campus import cycle, discover, fetch, inference, scenes, worker
from backend.pipelines.campus.fetch import Capture, save, sha


def test_only_commons_receives_proxy(tmp_path, monkeypatch):
    path = tmp_path / ".config/unirank/wiki-proxy.env"
    path.parent.mkdir(parents=True)
    monkeypatch.setenv("CAMPUS_PROXY_HOST", "192.0.2.15")
    addr = "http://192.0.2.15:1234"
    path.write_text("HTTPS_PROXY=discard\nWIKI_HTTPS_PROXY=" + addr + "\n")
    monkeypatch.setattr(fetch.Path, "home", lambda: tmp_path)
    monkeypatch.setenv("HTTPS_PROXY", "discard")
    transport = Capture(tmp_path, commons_only=True)
    with pytest.raises(ValueError, match="outside Commons"):
        transport.probe(fetch.WIKI)
    with pytest.raises(ValueError, match="outside Commons"):
        transport.get("https://www.unirank.net/media/a")
    with (
        patch.object(requests.Session, "get", side_effect=requests.Timeout),
        patch.object(fetch.time, "sleep"),
        pytest.raises(fetch.Paused),
    ):
        transport.probe(fetch.API)
    session = transport.sessions[fetch.COMMONS]
    assert not session.trust_env and session.proxies == {"https": addr}
    assert addr not in (tmp_path / "requests.jsonl").read_text()
    path.write_text("WIKI_HTTPS_PROXY=http://127.0.0.1")
    with pytest.raises(ValueError, match="unavailable"):
        fetch.commons_proxy()
    with (
        patch.object(inference.subprocess, "run", side_effect=ValueError("stop")) as sub,
        pytest.raises(ValueError, match="stop"),
    ):
        inference.invoke(tmp_path, "Q1", prompt="test")
    assert not any(k.lower().endswith("_proxy") for k in sub.call_args.kwargs["env"])
    with pytest.raises(SystemExit):
        worker.main(["--commons-220"])


def test_transit_ambiguity_and_series():
    c = discover.Candidate(
        "Q1",
        "commons",
        "https://commons.wikimedia.org/wiki/File:Campus.jpg",
        "File:Example University Campus Station-Hall.jpg",
        "url",
        1200,
        800,
        50,
        "image/jpeg",
        "artist",
        "CC BY 4.0",
        "https://creativecommons.org/licenses/by/4.0/",
        None,
        "",
        "",
        {},
    )
    assert discover.decide(c, ["Example University"])[0] == "rejected"
    c.title = "File:Example University of Technology.jpg"
    assert discover.decide(c, ["Example University"])[0] == "rejected"
    c.title = "File:Example University research station.jpg"
    assert discover.decide(c, ["Example University"])[0] == "selected"
    names = {"en": "Example University"}
    c.title = "File:Library campus p01.jpg"
    score, group = scenes.score(c, names, {})
    c.title = "File:Library campus p05.jpg"
    assert scenes.score(c, names, {})[1] == group
    c.title = "File:Construction fence.jpg"
    assert scenes.score(c, names, {})[0] < score


def test_all_schools_restart_and_full_round(tmp_path, monkeypatch):
    src = tmp_path / "public/data" / cycle.config.RELEASE / "ranking.json"
    monkeypatch.setattr(cycle.config, "DATA_ROOT", tmp_path)
    qs = [f"Q{i}" for i in range(1, 1001)]
    save(src, {"universities": [{"id": q, "eligibility": {"status": "eligible"}} for q in qs]})
    coverage = {"ranking_sha256": sha(src.read_bytes()), "albums": {q: i % 3 for i, q in enumerate(qs)}}
    assert cycle.catalog(coverage) == qs
    assert [row["id"] for row in worker.load_ranking()] == qs
    with pytest.raises(ValueError):
        cycle.catalog({**coverage, "albums": {"Q1": 0}})
    planned = cycle.rotation(qs, coverage["albums"], Counter())
    seen = []
    for i in range(33):
        state = cycle.select_batch(tmp_path, coverage, 31)
        a = state["active"]
        assert a == cycle.select_batch(tmp_path, coverage, 31)["active"]
        if not i:
            cycle.advance(tmp_path, state, {"results": [], "pending": a["qids"], "run_id": a["run"]})
            assert cycle.select_batch(tmp_path, coverage, 31)["active"] == a
        seen.extend(a["qids"])
        cycle.advance(
            tmp_path,
            state,
            {
                "run_id": a["run"],
                "results": [{"qid": q, "status": "succeeded"} for q in a["qids"]],
                "totals": {"selected": 0},
                "status": "succeeded",
            },
        )
    assert seen == planned and len(set(seen)) == 1000
    assert json.loads((tmp_path / "completed/round-1.json").read_bytes())["offset"] == 1000
    assert cycle.select_batch(tmp_path, coverage, 31)["round"] == 2


@pytest.mark.parametrize("status,selected,pending,expected", [
    ("partial", 58, [], 0), ("partial", 0, [], 1),
    ("partial", 58, ["Q2"], 1), ("failed", 58, [], 1),
])
def test_progressive_cycle_exit(status, selected, pending, expected):
    assert cycle.cycle_exit(dict(status=status, totals={"selected": selected}, pending=pending)) == expected
