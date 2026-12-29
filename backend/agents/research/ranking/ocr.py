"""Re-read already archived scanned PDFs, without network or model dispatch.

OCR is a diagnostic. It never changes the original receipt, the signed packet,
or an outcome. Only a separately verified document may supply an observation.
"""

import re

from backend.ranking.rosters.roster_client import decode, require
from ..store import atomic, digest
from .acquire import archive, exclusive, save_json
from .sandbox import parse, raster
from .selection import pin
from .sources import reports

LIMIT = 60
FILES = ("tesseract", "leptonica", "tesseract-data-ara", "tesseract-data-fra")


def verified_engine(directory):
    require(directory.resolve() == directory, "indirect OCR tools")
    manifest = decode((directory / "versions.json").read_bytes())
    require(set(manifest) == set(FILES), "incorrect OCR bundle")
    seen = set()
    for item in manifest.values():
        require(re.fullmatch("[a-f0-9]{64}", item["sha256"]), "package hash")
        for name, h in item["files"].items():
            require(
                re.fullmatch(
                    r"tesseract|(?:ara|fra)\.traineddata|lib(?:tesseract|leptonica)\.so\.\d+", name
                ),
                "bad reader filename",
            )
            f = directory / name
            require(
                f.resolve() == f and name not in seen and digest(f.read_bytes()) == h,
                "unverified OCR engine",
            )
            seen.add(name)
    require(
        {"tesseract", "ara.traineddata", "fra.traineddata"} <= seen and len(seen) == 5,
        "incomplete language data",
    )
    require(
        all(
            f.name in seen or f.name == "versions.json" or (f.suffix == ".pkg" and f.stem in FILES)
            for f in directory.iterdir()
        ),
        "foreign OCR library",
    )
    return digest(manifest)


def native_page(doc, page, directory):
    pixels = raster(doc, page, 2400)
    data = parse(
        "tesseract",
        ["stdin", "stdout", "-l", "ara+fra", "--psm", "3"],
        pixels=pixels,
        tools=directory,
        timeout=90,
        limit=160000,
    )
    data.decode("utf-8")
    return data


def read_scanned(root, step):
    require(
        step["action"] == "download"
        and step["resolution"] == "failed"
        and step["code"] == "parse.ocr-required",
        "only scanned receipts",
    )
    key = step["responseDigest"]
    require(re.fullmatch("[a-f0-9]{64}", key), "source digest")
    obj = archive(root, step["qid"]) / "web-ledger" / "raw" / key
    require(obj.resolve() == obj and obj.is_file() and digest(obj.read_bytes()) == key, "source copy")
    tools = root / "checks/reader-tools"
    engine = verified_engine(tools)
    info = parse("pdfinfo", ["-"], document=obj, timeout=20)
    count = int(re.search(rb"Pages:\s+(\d+)", info)[1])
    require(0 < count <= LIMIT and re.search(rb"Encrypted:\s+no", info), "document budget")
    out = archive(root, step["qid"]) / "diagnostics/ocr" / key / engine
    require(out.resolve() == out, "indirect diagnostic path")
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    receipts = []
    for i in range(1, count + 1):
        marker = out / f"{i:03d}.json"
        require(marker.resolve() == marker, "indirect page")
        if marker.exists():
            summary = decode(marker.read_bytes())
            require(re.fullmatch("[a-f0-9]{64}", summary["text"]), "unsafe page pointer")
            text = (out / summary["text"]).read_bytes()
        else:
            text = native_page(obj, i, tools)
            summary = {"page": i, "text": digest(text), "size": len(text), "nonblank": bool(text.strip())}
            dst = out / summary["text"]
            require(dst.resolve() == dst, "indirect page text")
            if not dst.exists():
                atomic(dst, text)
            require(dst.read_bytes() == text, "OCR page collision")
            save_json(marker, summary)
        require(
            summary == {"page": i, "text": digest(text), "size": len(text), "nonblank": bool(text.strip())},
            "page receipt mismatch",
        )
        receipts.append(summary)
    check = {
        "state": "inspection_only",
        "document": key,
        "step": step["stepId"],
        "engine": engine,
        "languages": ["ara", "fra"],
        "pages": count,
        "readable": sum(r["nonblank"] for r in receipts),
        "coverage": digest(receipts),
        "webRequests": 0,
        "modelRequests": 0,
        "observations": 0,
    }
    final = out / "inspection.json"
    if final.exists():
        require(decode(final.read_bytes()) == check, "diagnostic drift")
    else:
        save_json(final, check)
    return check


def inspect(root, qid):
    with exclusive(root):
        matching = [s for s in pin(root)["schools"] if s["qid"] == qid]
        require(len(matching) == 1, "unknown school")
        steps = [s for s in reports(root, matching[0]) if s.get("code") == "parse.ocr-required"]
        require(steps, "no scanned document")
        return {"qid": qid, "inspections": [read_scanned(root, s) for s in steps]}
