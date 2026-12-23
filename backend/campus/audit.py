"""Offline acceptance report. Reads worker artifacts, never connects to a DB."""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .fetch import sha
from .fingerprints import Index, signature, source_id
from .stage import NEAR, process_image
from .worker import load_ranking


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)


def contact(root, qid, name, rows, font):
    canvas = Image.new("RGB", (1500, 128 + 284 * ((len(rows) + 2) // 3)), "#f4f2eb")
    draw = ImageDraw.Draw(canvas)

    def face(size):
        return ImageFont.truetype(font, size) if font else ImageFont.load_default(size=size)

    draw.text((32, 18), name, font=face(37), fill="#15372e")
    draw.text(
        (34, 73),
        f"{qid}    /    Campus photography    /    {len(rows)} images",
        font=face(20),
        fill="#476257",
    )
    for i, row in enumerate(rows):
        x, y = 30 + (i % 3) * 488, 120 + (i // 3) * 284
        with Image.open(root / row["webp"]) as im:
            im.thumbnail((462, 220), Image.Resampling.LANCZOS)
            canvas.paste(im, (x + (462 - im.width) // 2, y + (220 - im.height) // 2))
        draw.text(
            (x, y + 226),
            f"{i + 1:02}    {row['campus']}    /    {row['hash'][:8]}",
            font=face(15),
            fill="#163d33",
        )
    canvas.save(root / "contacts" / (qid + ".jpg"), quality=90)


def audit(root: Path, first, repeat, font=None):
    baseline = json.loads((root / "baseline.json").read_bytes())
    report = json.loads((root / "runs" / first / "report.json").read_bytes())
    replay = json.loads((root / "runs" / repeat / "report.json").read_bytes())
    names = {u["id"]: u["names"]["en"] for u in load_ranking()}
    current = Counter(r["qid"] for r in baseline if r.get("set") == "current")
    old = Counter(r["qid"] for r in baseline if r.get("set") == "live-f65cfe6")
    peers = []
    rows = []
    totals = []
    (root / "contacts").mkdir(exist_ok=True)
    base = Index(baseline)
    ids = set()
    for result in report["results"]:
        q = result["qid"]
        album = []
        for p in result["detail"]["photos"]:
            item = dict(p)
            item["fileNo"] = len(album) + 1
            item["raw"] = f"raw/{q}/{p['rawHash']}.jpg"
            item["webp"] = f"webp/{q}/{p['hash']}.webp"
            item["review"] = f"vision/{q}-{p['vision']}.json"
            jpg = (root / item["raw"]).read_bytes()
            webp = (root / item["webp"]).read_bytes()
            vision = json.loads((root / item["review"]).read_bytes())
            out = process_image(jpg)
            keys = {p["hash"], p["rawHash"], source_id(p["source"]), p["sha1"], str(p["pageid"])}
            if (
                keys & ids
                or sha(jpg) != p["rawHash"]
                or sha(webp) != p["hash"]
                or out["webp"] != webp
                or sha(out["preview"]) != vision["sha256"]
                or vision["qid"] != q
                or vision["result"]["image"] is not True
                or vision.get("error")
            ):
                raise ValueError(f"bad evidence or duplicate {p['source']}")
            ids.update(keys)
            fingerprints = [signature(b) for b in (jpg, webp)]
            item["baselineDistance"], item["baselineClosest"] = min(
                base.nearest(s) for s in fingerprints
            )
            peers.append((item, fingerprints))
            item["model"] = vision["model"]
            item["visual"] = vision["result"]["en"]
            item.update(item.pop("scores"))
            album.append(item)
        if album:
            contact(root, q, names[q], album, font)
        rows.extend(album)
        rerun = next(r["detail"] for r in replay["results"] if r["qid"] == q)
        totals.append(
            {
                "qid": q,
                "school": names[q],
                "snapshot": old[q],
                "current": current[q],
                "added": len(album),
                "offlineCombined": current[q] + len(album),
                "rerunAdded": rerun["selected"],
                "rerunDuplicates": rerun["duplicate"],
            }
        )
        if rerun["selected"] or rerun["duplicate"] != len(album):
            raise ValueError("repeat mismatch " + q)
    for item, sigs in peers:
        others = Index([s for row, prints in peers if row != item for s in prints])
        item["peerDistance"], item["peerClosest"] = min(others.nearest(s) for s in sigs)
        if min(item["peerDistance"], item["baselineDistance"]) <= NEAR:
            raise ValueError("near match " + item["source"])
    write_csv(root / "photos.csv", rows)
    write_csv(root / "schools.csv", totals)
    print(
        json.dumps(
            {
                "photos": len(rows),
                "schools": len(totals),
                "baselineMin": min(r["baselineDistance"] for r in rows),
                "peerMin": min(r["peerDistance"] for r in rows),
            }
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("first")
    parser.add_argument("repeat")
    parser.add_argument("--font")
    audit(**vars(parser.parse_args()))
