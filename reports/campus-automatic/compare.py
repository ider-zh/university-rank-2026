"""Post-run verification only. Neither the reference nor these results feed discovery."""

import csv
import hashlib
import json
from pathlib import Path

SRC = Path("archives/ten")
RUN = Path("archives/automatic")
OUT = Path(__file__).resolve().parent


def read(path):
    return json.loads(path.read_bytes())


def rows(name):
    with (SRC / (name + ".csv")).open(encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def save(name, records):
    with (OUT / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def by_school(name):
    report = read(RUN / (name + ".json"))
    print(name, report["status"], report["totals"], report.get("staged_this_invocation"))
    if name not in ("live",):
        assert report["new_photos"] == report["model_calls"] == report["http_requests"] == 0
    return {r["qid"]: r["detail"] for r in report["results"]}


def verify(root, q, p):
    assert p == read(RUN / root / "accepted" / q / (p["hash"] + ".json"))
    for folder, key, ext in [("raw", "rawHash", ".jpg"), ("webp", "hash", ".webp")]:
        data = (RUN / root / folder / q / (p[key] + ext)).read_bytes()
        assert hashlib.sha256(data).hexdigest() == p[key]
    cache = RUN / "live" if root in ("live", "livecheck") else SRC
    assert hashlib.sha256((cache / "http" / p["bodyKey"]).read_bytes()).hexdigest() == p["rawHash"]
    rec = read(cache / "vision" / (q + "-" + p["vision"] + ".json"))
    assert rec["qid"] == q and rec["sha256"] == p["vision"] and rec["route"] == "direct"
    assert all(rec["result"][k] == v for k, v in p["scores"].items())
    assert p["author"] and p["licenseUrl"]
    assert any(
        page["title"] == p["title"] and page["imageinfo"][0]["thumburl"] == p["download"]
        for page in read(cache / "http" / p["metadataKey"])["query"]["pages"].values()
        if page.get("imageinfo")
    )


def photos(detail):
    data = {p["hash"]: p for p in detail["photos"]}
    assert len(data) == detail["selected"]
    return data


def main():
    refs = rows("photos")
    schools = {r["qid"]: r for r in rows("schools")}
    held = {r["rawHash"]: r["reason"] for r in rows("held")}
    first = by_school("matrix")
    limited = by_school("limited")
    expanded = by_school("expanded")
    resume = by_school("resume")
    assert resume == limited and read(RUN / "resume.json")["staged_this_invocation"] == 0
    repeat = by_school("limited-repeat")
    exhausted = by_school("exhausted")
    expanded_repeat = by_school("expanded-repeat")
    assert set(limited) == set(expanded) == set(schools)
    summary = []
    details = []
    for q, d in limited.items():
        ref = {p["hash"]: p for p in refs if p["qid"] == q}
        full = photos(expanded[q])
        top = photos(d)
        earlier = photos(first[q])
        extra = photos(repeat[q])
        assert not top.keys() & extra.keys() and top.keys() | extra.keys() == full.keys()
        assert not photos(exhausted[q]) and not photos(expanded_repeat[q])
        for key in full.keys() & ref.keys():
            assert all(str(full[key][k]) == ref[key][k] for k in ("pageid", "source", "rawHash", "sha1"))
        for key, p in full.items():
            verify("expanded", q, p)
            verify("limited", q, top.get(key, extra.get(key)))
        for i, key in enumerate(list(full) + sorted(ref.keys() - full.keys()), 1):
            p = full.get(key, ref.get(key))
            details.append(
                {
                    "qid": q,
                    "pageid": p["pageid"],
                    "title": p["title"],
                    "manual": int(key in ref),
                    "first10": int(key in top),
                    "automaticRank": i if key in full else "",
                    "nextRun": int(key in extra),
                    "priorHoldReason": held.get(p["rawHash"], ""),
                    "rawHash": p["rawHash"],
                    "hash": key,
                    "source": p["source"],
                    "method": p["method"],
                    "vision": p["vision"],
                    "author": p["author"],
                    "license": p["license"],
                    "licenseUrl": p["licenseUrl"],
                }
            )
        summary.append(
            {
                "qid": q,
                "school": schools[q]["school"],
                "current": schools[q]["current"],
                "initialAuto": len(earlier),
                "initialHits": len(ref.keys() & earlier.keys()),
                "manual": len(ref),
                "auto10": len(top),
                "hits10": len(top.keys() & ref.keys()),
                "outside10": len(top.keys() - ref.keys()),
                "miss10": len(ref.keys() - top.keys()),
                "autoExpanded": len(full),
                "hitsExpanded": len(full.keys() & ref.keys()),
                "outsideExpanded": len(full.keys() - ref.keys()),
                "missExpanded": len(ref.keys() - full.keys()),
                "priorExclusionsSelected": sum(
                    held[p["rawHash"]] != "not selected for the ten views"
                    for key, p in full.items()
                    if key not in ref
                ),
                "resumeAdded": 0,
                "nextRunDistinct": len(extra),
                "nextRunReaccepted": len(top.keys() & extra.keys()),
                "exhaustedAdded": exhausted[q]["selected"],
                "expandedRepeatAdded": expanded_repeat[q]["selected"],
                "expandedRepeatDuplicates": expanded_repeat[q]["duplicate"],
                "expandedInputMiss": expanded[q]["uncached"],
                "expandedSourceErrors": len(expanded[q]["errors"]),
                "newPhotos": 0,
            }
        )
    for key in ("hash", "rawHash", "source", "pageid", "vision"):
        assert len({r[key] for r in details}) == len(details)
    for root in ["limited", "expanded"]:
        for folder in ("accepted", "raw", "webp"):
            assert len(list((RUN / root / folder).glob("Q*/*"))) == len(details)
    for run in ("live", "livecheck"):
        q = "Q336264"
        p = by_school(run)[q]["photos"][0]
        verify(run, q, p)
        assert any(r["rawHash"] == p["rawHash"] and r["hash"] == p["hash"] for r in refs)
    assert (
        read(RUN / "service.json")["code"] == 1
        and len(read(RUN / "service.json")["report"]["pending"]) == 31
    )
    save("schools", summary)
    save("comparison", details)
    print({k: sum(int(s[k]) for s in summary) for k in list(summary[0])[2:]})


if __name__ == "__main__":
    main()
