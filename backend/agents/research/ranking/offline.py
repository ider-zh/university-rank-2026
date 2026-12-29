"""Offline differential test against the original sealed first twenty. No live switch."""

import argparse
import base64
import html
import socket
from collections import Counter
from functools import partial
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import httpx

from backend.ranking.rosters.roster_client import decode, require
from ..store import digest, encode
from . import inbox, inference
from .acquire import exclusive, save_json

SNAPSHOT = "d402c5ba4fce0fedfd91d80f06697efc6d738ca73c4737c2b5f7df2eb52bd267"


class Gateway:
    def __init__(self, packet, original):
        self.packet = packet
        self.original = original
        self.bills = []

    def __call__(self, request):
        qid = self.packet["qid"]
        data = decode(request.content)
        msgs = data["messages"]
        seq = len(self.bills) + 1
        require(
            str(request.url) == "https://replay.invalid/v1/chat/completions"
            and request.headers["authorization"] == "Bearer offline"
            and seq <= 2
            and data["model"] == inference.MODEL,
            "gateway",
        )
        if seq == 1:
            require(
                [m["role"] for m in msgs] == ["system", "user"] and qid in msgs[-1]["content"],
                "context leak",
            )
            call = {
                "id": "call_1",
                "type": "function",
                "function": {"name": "read_school_packet", "arguments": encode({"qid": qid})},
            }
            msg = {"role": "assistant", "content": None, "tool_calls": [call]}
            finish = "tool_calls"
        else:
            require(
                msgs[-1]["role"] == "tool" and decode(msgs[-1]["content"].encode()) == self.packet,
                "wrong tool result",
            )
            value = self.original.get("result")
            msg = {"role": "assistant", "content": encode(value) if value else ""}
            finish = "stop" if value else "length"
        key = f"offline-{qid}-{seq}"
        self.bills.append(digest(key.encode()) + "|2|100|10|0|1|ok")
        return httpx.Response(
            200,
            headers={"x-oneapi-request-id": key},
            json={
                "id": "chatcmpl-" + key,
                "object": "chat.completion",
                "created": 1,
                "model": inference.MODEL,
                "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
            },
        )


def probe_routes(root, cohort, records):
    """Exercise the real skill readers with reconstructed HTML, away from settlement."""
    from .acquire import acquire, web_store, website_plan

    row = records[0]["row"]
    packet = records[0]["evidence"]["packet"]
    clip = next(b for b in packet["blocks"] if b["kind"] == "body")
    doc = next(d for d in records[0]["evidence"]["documents"] if d["id"] == clip["document"])
    url = doc["url"]
    search = next(r for r in website_plan(row) if r[2] == "search")
    fetch = ("probe", "both", "fetch", url, {"language": row["language"], "mode": "http"})
    hits = []

    def transport(spec):
        hits.append(spec["mode"])
        if spec["mode"] == "browser":
            data = f'<li class="b_algo"><h2><a href="{html.escape(url)}">{html.escape(row["title"])}</a></h2></li>'
        else:
            require(spec["url"] == url, "URL drift")
            data = "<article><p>" + html.escape(clip["text"]) + "</p></article>"
        return {
            "state": "ok",
            "data": base64.b64encode(data.encode()).decode(),
            "url": spec["url"],
            "status": 200,
            "hops": [],
            "attempts": [],
        }

    with web_store(root, row) as db:
        found = acquire(root, cohort, db, row, search, transport)
        require(found["record"]["results"][0]["url"] == url, "search route")
        read = acquire(root, cohort, db, row, fetch, transport)
        require(
            read["resolution"] == "ok" and read["record"]["text"].strip() == clip["text"].strip()[:1600],
            "fetch route",
        )
        for route, report in [(search, found), (fetch, read)]:
            require(acquire(root, cohort, db, row, route, transport) == report, "route replay")
            h = report["responseDigest"]
            require(digest((db.root / "raw" / h).read_bytes()) == h, "source not archived")
    require(hits == ["browser", "http"], "reader call count")
    return {"qid": row["qid"], "transport": "reconstructed-html", "search": 1, "fetch": 1, "cacheHits": 2}


def replay(snapshot, root):
    require(snapshot.name == SNAPSHOT and snapshot.resolve() == snapshot.absolute(), "wrong snapshot")
    inbox.replay(snapshot)

    def load(name):
        return decode((snapshot / (name + ".json")).read_bytes())

    source, base, corrections = load("source"), load("baseline"), load("corrections")
    before = load("results")
    for archived in source["records"]:
        require(
            archived["session"]["spec"]
            == inference.specification(archived["row"], archived["evidence"], legacy=True)[1],
            "legacy specification",
        )
    cohort = source["selection"]
    rows = []
    patches = {}
    root.mkdir(parents=True, exist_ok=True)
    tools = probe_routes(root / "route-test", cohort, source["records"])
    with exclusive(root):
        for record in source["records"]:
            row = record["row"]
            qid = row["qid"]
            original = record["session"]["execution"]
            doc = record["evidence"]
            mock = Gateway(doc["packet"], original)
            text, spec = inference.specification(row, doc)
            step = partial(inference.execute, root, cohort, doc, text, spec, mock=mock)
            start = perf_counter()
            run = step()
            new = inference.stored(root, qid)
            ex = new["execution"]
            require(
                ex["state"] == original["state"] and ex.get("result") == original.get("result"),
                "gateway simulation mismatch "
                + qid
                + " "
                + str({k: ex.get(k) for k in ("state", "reason", "error", "frames")}),
            )
            if ex["state"] == "error":
                require(
                    ex["reason"] == "model.invalid-response" and len(mock.bills) == 2, "missing failure"
                )
            if mock.bills:
                table = inference.commit_meter(root, new, mock.bills, packet=doc["packet"])
                require(table == inference.settlement(root, qid, new), "meter replay")
            n = len(mock.bills)
            if row["position"] == 1:
                # Simulate losing just the regenerable projection, keeping the sealed attempt.
                (root / "runs" / (qid + ".json")).unlink()
            require(step()["reused"] and len(mock.bills) == n, "duplicate charge")
            record.update(session=new, meter=inference.settlement(root, qid, new))
            for i, value in enumerate(ex.get("result", {}).get("rows", [])):
                # Rebind archived independent corrections only after exact decoded result equality.
                old_key = digest([qid, original["answer_sha256"], i, value])
                if old_key in corrections:
                    patches[digest([qid, ex["answer_sha256"], i, value])] = corrections[old_key]
            rows.append(
                {
                    "qid": qid,
                    "position": row["position"],
                    "title": row["title"],
                    "original": original.get("reason", original["state"]),
                    "state": run["state"],
                    "toolReads": run["calls"],
                    "mockPosts": n,
                    "seconds": round(perf_counter() - start, 3),
                }
            )
    require(len(patches) == len(corrections), "unbound correction")
    after = inbox.calculate(source, patches, base)
    original_scores = load("scoring")
    for old, new in zip(original_scores["decisions"], after["scoring"]["decisions"], strict=True):
        if old["state"] == "failed" and old["reason"] in {"gateway.stream-error", "harness.memory-limit"}:
            require(new["reason"] == "model.invalid-response", "failure disposition")
            old["reason"] = new["reason"]
    require(after["scoring"] == original_scores, "ranking changed")
    reason_differences = 0
    for item, old, new in zip(rows, before["schools"], after["results"]["schools"], strict=True):

        def fields(school):
            return [(f["metric"], f["state"], f["observations"], f["leads"]) for f in school["results"]]

        require(fields(old) == fields(new) and old["observations"] == new["observations"], "field drift")
        changed = [
            (x["reason"], y["reason"])
            for x, y in zip(old["results"], new["results"], strict=True)
            if x["reason"] != y["reason"]
        ]
        require(
            all(
                x in {"gateway.stream-error", "harness.memory-limit"} and y == "model.invalid-response"
                for x, y in changed
            ),
            "unexpected outcome reason",
        )
        reason_differences += len(changed)
        item.update(
            reasonDifferences=len(changed),
            states=dict(Counter(f["state"] for f in new["results"])),
            evidence=len(new["observations"]),
        )
    folder = root / "snapshots" / digest(after)
    for name, value in after.items():
        save_json(folder / (name + ".json"), value)
    inbox.replay(folder)
    return {
        "tools": tools,
        "reasonDifferences": reason_differences,
        "snapshot": SNAPSHOT,
        "selection": cohort["selectionSha256"],
        "order": cohort["orderSha256"],
        "schools": rows,
        "summary": after["results"]["summary"],
        "mockPosts": sum(r["mockPosts"] for r in rows),
        "original": before["summary"],
        "extraCharges": 0,
        "liveRequests": 0,
        "secondPassPosts": 0,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    root = args.work.resolve()
    require(not root.exists(), "use a new offline workspace")
    connect = socket.socket.connect

    def local_only(sock, address):
        require(address[0] in ("127.0.0.1", "::1"), "external network disabled")
        return connect(sock, address)

    with (
        patch.object(socket.socket, "connect", local_only),
        patch("socket.getaddrinfo", side_effect=AssertionError("DNS disabled")),
    ):
        start = perf_counter()
        report = replay(args.snapshot.resolve(), root)
        report["seconds"] = round(perf_counter() - start, 3)
        report["bytes"] = sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
        import psutil

        memory = psutil.Process().memory_info()
        report["cpuSeconds"] = round(sum(psutil.Process().cpu_times()[:2]), 3)
        report["peakWorkingSetBytes"] = getattr(memory, "peak_wset", None)
        save_json(root / "comparison.json", report)
        print(encode(report["summary"]))


if __name__ == "__main__":
    main()
