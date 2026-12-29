"""Reviewed page regions over a frozen source. No model, network, or ranking writes.

The verified reading is a separate receipt. We deliberately do not rewrite
the original parse error, text packet, model session, or billing evidence.
"""

import re

from backend.ranking.rosters.roster_client import decode
from ..store import digest
from .acquire import archive, exclusive, save_json
from .contract import SCHEMA, expect, resolve_period, validate_observation
from .evidence import DEFS, TARGET
from .ocr import read_scanned
from .sandbox import parse, raster
from .selection import pin
from .sources import LOOKUPS, reports


def cell(doc, directory, roi, scale):
    page, x, y, w, h = roi
    pixels = raster(doc, page, 1520 * scale, [n * scale for n in (x, y, w, h)])
    result = (
        parse(
            "tesseract",
            ["stdin", "stdout", "-l", "fra", "--psm", "7", "-c", "tessedit_char_whitelist=0123456789/"],
            pixels=pixels,
            tools=directory,
            timeout=20,
            limit=160000,
        )
        .decode()
        .strip()
    )
    return {"scale": scale, "pixels": digest(pixels), "text": result}


# Page, x, y, width, height in the page rendered with its long side at 1520.
# Layout pins identify reviewed columns, never school values or a fallback answer.
REGIONS = {
    "undergrad": [20, 486, 1186, 74, 29],
    "master": [20, 608, 1186, 77, 29],
    "base": [20, 825, 1186, 87, 29],
    "med": [22, 766, 331, 69, 33],
    "med1": [22, 589, 331, 66, 34],
    "med2": [22, 589, 380, 66, 34],
    "med3": [22, 589, 431, 66, 34],
    "teachers": [22, 765, 1161, 69, 34],
    "all": [22, 758, 1232, 76, 33],
    "enrolled": [23, 927, 263, 85, 37],
    "col": [23, 913, 190, 116, 35],
    "chart": [23, 768, 636, 81, 24],
    "staff": [23, 981, 838, 65, 37],
    "t0": [23, 158, 838, 65, 35],
    "t1": [23, 287, 838, 65, 35],
    "t2": [23, 407, 838, 65, 35],
    "t3": [23, 532, 838, 65, 35],
    "t4": [23, 644, 838, 65, 35],
    "t5": [23, 754, 838, 65, 35],
    "t6": [23, 877, 838, 65, 35],
}


def measure(root, check):
    doc = archive(root, SUBJECT) / "web-ledger/raw" / check["document"]
    bundle = root / "checks/reader-tools"
    return {
        "schema": "research.scan-grid/1",
        "document": check["document"],
        "step": check["step"],
        "engine": check["engine"],
        "coverage": check["coverage"],
        "cells": {
            k: {"region": roi, "reads": [cell(doc, bundle, roi, n) for n in (2, 3)]}
            for k, roi in REGIONS.items()
        },
    }


DOCUMENT = "d65f5cbf0d0450d07ebb010f3ecef1132faa671f5fd8833ef7bf6dfbf5c1788b"
VERIFIED = "971b28a0cf7547258379a731db1b6b09444d91f80f1b3cae1f4788561bcb36aa"
SUBJECT = "Q30294244"
LINK = next(e["sources"][0]["url"] for e in LOOKUPS["entities"] if e["qid"] == SUBJECT)
TARGET_CELLS = {
    "enrolled": "students.headcount",
    "undergrad": "students.undergraduate",
    "master": "students.masters",
    "staff": "faculty.headcount",
}


def values(grid):
    expect(set(grid["cells"]) == set(REGIONS), "cell-count")
    data = {}
    for name, roi in REGIONS.items():
        part = grid["cells"][name]
        reads = part["reads"]
        expect(
            part["region"] == roi
            and [r["scale"] for r in reads] == [2, 3]
            and reads[0]["text"] == reads[1]["text"],
            "cell-read-disagreement",
        )
        v = reads[0]["text"]
        pattern = r"20[0-9]{2}/20[0-9]{2}" if name in {"col", "chart"} else "[0-9]{1,8}"
        expect(isinstance(v, str) and re.fullmatch(pattern, v), "cell-format")
        data[name] = v
    expect(data["col"].split("/") == data["chart"].split("/")[::-1], "academic-span")
    period = resolve_period(data["chart"], data["chart"])
    expect(period and TARGET["start"] <= period["endYear"] <= TARGET["end"], "academic-span")
    total = int(data["all"])

    def add(keys):
        return sum(int(data[k]) for k in keys)

    expect(total == int(data["enrolled"]) == add(["base", "med", "teachers"]), "total-disagreement")
    expect(int(data["staff"]) == add(f"t{i}" for i in range(7)), "ranks-disagreement")
    gaps = {
        "levels": int(data["base"]) - add(["undergrad", "master"]),
        "medicine": int(data["med"]) - add(["med1", "med2", "med3"]),
    }
    return data, period, gaps


def confirmed(grid, qid, step):
    expect(
        qid == SUBJECT
        and step["action"] == "download"
        and step["code"] == "parse.ocr-required"
        and step["status"] == 200
        and step["resolution"] == "failed"
        and step["reference"] == LINK
        and grid["document"] == step["responseDigest"] == DOCUMENT
        and grid["step"] == step["stepId"]
        and digest(grid) == VERIFIED,
        "unverified-reading",
    )
    return values(grid)


def receipt(root):
    p = archive(root, SUBJECT) / "diagnostics/ocr" / DOCUMENT / (VERIFIED + ".json")
    expect(p.resolve() == p, "indirect-cells")
    return p


def diagnose(root, qid):
    with exclusive(root):
        expect(qid == SUBJECT, "unmapped-scan")
        row = next(s for s in pin(root)["schools"] if s["qid"] == qid)
        step = next(s for s in reports(root, row) if s.get("responseDigest") == DOCUMENT)
        check = read_scanned(root, step)
        expect(check["pages"] == check["readable"] and check["pages"] >= 23, "incomplete-scan")
        grid = measure(root, check)
        f = receipt(root)
        _, _, gaps = confirmed(grid, qid, {**step, "status": step["record"]["evidence"]["status"]})
        if not f.exists():
            save_json(f, grid)
        expect(decode(f.read_bytes()) == grid, "reading-drift")
        return {
            "qid": qid,
            "document": DOCUMENT,
            "reading": VERIFIED,
            "agreed": len(REGIONS),
            "discrepancies": gaps,
            "webRequests": 0,
            "modelRequests": 0,
            "approved": 0,
        }


def attach_reading(root, record):
    if record["row"]["qid"] != SUBJECT:
        return
    file = receipt(root)
    if not file.exists():
        return
    doc = archive(root, SUBJECT) / "web-ledger/raw" / DOCUMENT
    expect(doc.resolve() == doc and digest(doc.read_bytes()) == DOCUMENT, "scanned-copy-changed")
    grid = decode(file.read_bytes())
    step = next(s for s in record["steps"] if s["stepId"] == grid["step"])
    confirmed(grid, SUBJECT, step)
    record["reading"] = grid


def locator(name):
    p, x, y, w, h = REGIONS[name]
    return {
        "receipt": VERIFIED,
        "cell": name,
        "box": [x, y, w, h],
        "height": 1520,
        "section": 3 if p == 20 else (6 if name == "enrolled" else 7),
    }


def verify_pointer(obj):
    ev = obj["evidence"]
    ptr = ev["scan"]
    name = ptr.get("cell") if isinstance(ptr, dict) else None
    expect(
        type(name) is str
        and name in TARGET_CELLS
        and ptr == locator(name)
        and obj["qid"] == SUBJECT
        and obj["metric"] == TARGET_CELLS[name]
        and obj["scope"] == "institution"
        and obj["unit"] == "person"
        and obj["quality"] == "exact"
        and obj["scale"] == 1
        and obj["raw"] == ev["quote"]
        and "scanned-table" in obj["flags"]
        and ev["origin"] == "institution"
        and ev["sha256"] == DOCUMENT
        and ev["url"] == LINK
        and ev["page"] == REGIONS[name][0]
        and ev["textSha256"] == VERIFIED
        and ev["offset"] == 0
        and (bool(obj["period"]) == (name == "enrolled"))
        and "support" not in ev,
        "scan-pointer",
    )


def observations(record):
    if "reading" not in record:
        return []
    grid = record["reading"]
    step = next((s for s in record["steps"] if s["stepId"] == grid.get("step")), None)
    expect(step and record["evidence"]["packet"]["scope"] == "institution", "reading-step")
    q = record["row"]["qid"]
    data, period, gaps = confirmed(grid, q, step)
    out = []
    for name, metric in TARGET_CELLS.items():
        p = REGIONS[name][0]
        dated = name == "enrolled"
        flags = ["scanned-table"]
        if name != "staff" and any(gaps.values()):
            flags.append("subtotals-disagree")
        if dated:
            flags.append("includes-affiliates")
        else:
            flags.extend(["period-missing", "faculty-subset" if name == "staff" else "limited-scope"])
        ev = {
            "sha256": DOCUMENT,
            "textSha256": VERIFIED,
            "url": LINK,
            "origin": "institution",
            "page": p,
            "block": "s" + str(len(record["evidence"]["packet"]["blocks"]) + 1 + len(out)),
            "offset": 0,
            "quote": data[name],
            "step": step["stepId"],
            "captured": step["ended"],
            "scan": locator(name),
        }
        obs = {
            "schema": SCHEMA,
            "qid": q,
            "metric": metric,
            "definition": DEFS[metric]["version"],
            "scope": "institution",
            "period": period if dated else None,
            "periodRaw": data["chart"] if dated else "",
            "value": int(data[name]),
            "raw": data[name],
            "unit": "person",
            "scale": 1,
            "currency": None,
            "accountingBasis": None,
            "evidence": ev,
            "quality": "exact",
            "review": "hold",
            "flags": sorted(flags),
        }
        obs["id"] = "ob." + digest(obs)
        out.append(validate_observation(obs))
    return out
