#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Convert an OLD cached school output into a school-profile-v1-shaped candidate.

This is only a self-test input, NOT a real new trilingual output. It exists so
the acceptance tool can be exercised against real cached data (not invented
school facts): the old cache has zh/en descriptions and infobox fields but no
ja content, which the tool must report as an omission.

Reads only committed cache files in this worktree. No network, no model.

Usage:
    python qa/selftest/make_old_profile.py --qid Q13371
    python qa/selftest/make_old_profile.py --all
"""

from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
RELEASE = "catalog-20260913T072051Z"
OUT_DIR = os.path.join(HERE, "fixtures")


def read_json(path: str):
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def convert(qid: str) -> dict:
    cat = read_json(os.path.join(ROOT, "public", "data", RELEASE, "universities", f"{qid}.json"))
    ov = read_json(os.path.join(ROOT, "public", "overviews", RELEASE, f"{qid}.json"))
    ct_path = os.path.join(ROOT, "public", "content", RELEASE, f"{qid}.json")
    ct = read_json(ct_path) if os.path.exists(ct_path) else None

    locales = {}
    for loc in ("zh", "en"):
        # Prefer the short content intro; fall back to the original lead paragraph.
        intro = ""
        if ct and loc in ct.get("introductions", {}):
            intro = ct["introductions"][loc].get("text", "")
        if not intro:
            paras = ov.get("paragraphs", {}).get(loc, [])
            intro = paras[0] if paras else ""
        fields = []
        for item in cat.get("profiles", {}).get(loc, {}).get("infobox", []):
            fields.append({
                "key": item.get("key"),
                "label": item.get("label"),
                "valueMd": item.get("value", ""),
            })
        website = cat.get("profiles", {}).get(loc, {}).get("website")
        if website and not any(f["key"] == "website" for f in fields):
            fields.append({"key": "website", "label": "官网", "valueMd": website})
        locales[loc] = {"descriptionMd": intro, "infobox": fields}

    # The old cache has no ja content. Leave it empty so the tool reports the omission.
    locales["ja"] = {"descriptionMd": "", "infobox": []}

    return {
        "_note": "旧版缓存转换示例（非真实新产出）；用于验收工具自测，不作为真实校情。",
        "_source": f"public/content/{RELEASE}/{qid}.json + public/overviews/{RELEASE}/{qid}.json + public/data/{RELEASE}/universities/{qid}.json",
        "schemaVersion": "school-profile-v1",
        "release": RELEASE,
        "qid": qid,
        "locales": locales,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--qid", help="single QID")
    ap.add_argument("--all", action="store_true", help="all 12 fixed QIDs")
    args = ap.parse_args()
    if not args.qid and not args.all:
        ap.error("需 --qid 或 --all")
    qids = ["Q13371", "Q49088", "Q34433", "Q16952", "Q16955", "Q11942",
            "Q738236", "Q336264", "Q15570", "Q221653", "Q152838", "Q632558"] if args.all else [args.qid]
    os.makedirs(OUT_DIR, exist_ok=True)
    for qid in qids:
        out = os.path.join(OUT_DIR, f"old_{qid}.json")
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(convert(qid), fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
