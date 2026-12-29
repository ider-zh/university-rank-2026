"""File-backed staging. No DB imports, no manifest writes."""

import hashlib
import json
import re
from io import BytesIO

import requests
from PIL import Image, ImageOps

from . import discover, inference, scenes, sources
from .fetch import CacheMiss, atomic, save, sha
from .fingerprints import signature

NEAR = 6


class Undersized(ValueError):
    pass


def process_image(raw):
    with Image.open(BytesIO(raw)) as source:
        if source.format != "JPEG" or source.width * source.height > 60000000:
            raise ValueError("expected bounded JPEG")
        image = ImageOps.exif_transpose(source).convert("RGB")
    if image.width < discover.MIN_WIDTH or image.height < discover.MIN_HEIGHT:
        raise Undersized("decoded dimensions below minimum")
    preview = image.copy()
    preview.thumbnail((768, 768), Image.Resampling.LANCZOS)
    jpg = BytesIO()
    preview.save(jpg, "JPEG", quality=88)
    image.thumbnail((1440, 960), Image.Resampling.LANCZOS)
    buf = BytesIO()
    image.save(buf, format="WEBP", quality=78)
    data = buf.getvalue()
    return {
        "webp": data,
        "preview": jpg.getvalue(),
        "sha256": sha(data),
        "original_hash": sha(raw),
        "width": image.width,
        "height": image.height,
        "bytes": len(data),
    }


def review_batch(root, qid, reviews):
    """Re-open frozen responses, verifying the chosen file, SHA and query evidence."""
    requests_log = (root / "requests.jsonl").read_text(encoding="utf8").splitlines()
    receipts = {r["key"]: r for r in map(json.loads, requests_log) if r.get("status") == 200}
    for entry in reviews[qid]:
        stem = entry["capture"]
        if not re.fullmatch(qid + r"-[0-9]+", stem) or not entry["campus"].strip():
            raise ValueError("invalid review")
        receipt = json.loads((root / "capture" / (stem + ".json")).read_bytes())
        for k in ["key", "body"]:
            if not re.fullmatch("[a-f0-9]{64}", receipt[k]):
                raise ValueError("invalid cache key")
        page = receipt["page"]
        metadata = (root / "http" / receipt["key"]).read_bytes()
        if sha(metadata) != receipts[receipt["key"]]["sha256"]:
            raise ValueError("query response changed")
        url = requests.Request("GET", page["imageinfo"][0]["thumburl"]).prepare().url
        if (
            sha(url.encode()) != receipt["body"]
            or receipts[receipt["body"]]["sha256"] != entry["sha256"]
        ):
            raise ValueError("file evidence mismatch")
        pages = json.loads(metadata)["query"]["pages"]
        if page not in pages.values() or page["title"] != entry["title"]:
            raise ValueError("metadata mismatch")
        yield [(page, receipt["key"], receipt["label"], (entry, receipt))]


def screen(root, qid, c, raw, index, remote, review, replay=None):
    processed = process_image(raw)
    sig = signature(processed["webp"])
    dist, closest = min(index.nearest(sig), index.nearest(signature(raw)))
    if dist <= NEAR:
        return "duplicate", f"dHash {dist} from {closest}", None
    jpeg = processed["preview"]
    tag = sha(jpeg)
    if review:
        rec = json.loads((root / "vision" / f"{qid}-{tag}.json").read_bytes())
    elif replay:
        rec = inference.invoke(root, qid, jpeg=jpeg, replay=replay)
    else:
        rec = inference.invoke(root, qid, jpeg=jpeg, remote=remote)
    v = rec["result"]
    if (
        rec["route"] != "direct"
        or not rec["model"].startswith("qwen4-35b-a3b")
        or rec["qid"] != qid
        or rec["sha256"] != tag
        or v["image"] is not True
    ):
        raise ValueError("vision mismatch")
    if v["theme"] < 16 or v["technical"] < 14 or v["composition"] < 8:
        return "rejected", "visual score", None
    row = dict(
        **sig,
        qid=qid,
        source=c.source_url,
        title=c.title,
        rawHash=sha(raw),
        sha1=c.metadata["sha1"],
        pageid=c.metadata["pageid"],
        author=c.author,
        credit=c.metadata["attribution"] or c.author,
        license=c.license,
        licenseUrl=c.license_url,
        download=c.metadata["thumb"],
        original=c.url,
        width=processed["width"],
        height=processed["height"],
        bytes=processed["bytes"],
        vision=tag,
        distance=dist,
        closest=closest,
        campus=review[0]["campus"] if review else "",
        scores={k: v[k] for k in ("theme", "technical", "composition")},
        transformation="Commons JPEG to resized WebP",
    )
    atomic(root / "webp" / qid / (sig["hash"] + ".webp"), processed["webp"])
    atomic(root / "raw" / qid / (row["rawHash"] + ".jpg"), raw)
    return "selected", "offline review" if review else "staged for review", row


def school(capture, index, qid, names, args, reviews, prior=()):
    root = capture.root
    detail = {
        "candidates": 0,
        "selected": len(prior),
        "rejected": 0,
        "failed": 0,
        "duplicate": 0,
        "uncached": 0,
        "photos": list(prior),
        "decisions": [],
        "errors": [],
    }
    errors = detail["errors"]
    resolved = set()
    budget = root / "runs" / args.run_id / (qid + "-media.json")
    attempts = set(json.loads(budget.read_bytes())) if args.media_limit and budget.exists() else set()
    try:
        if reviews is None:
            plan = inference.plan(root, qid, names, args.remote_227, replay=capture.replay)
            batches = sources.batches(capture, qid, names, plan, errors)
            anchors = [names["en"], names.get("zh", "")] + [
                a for a in plan["aliases"] if " " in a or not a.isascii()
            ]
            if args.scene_order:
                batches = scenes.ranked(
                    batches, capture, index, qid, names, plan, anchors, args.per_qid_limit, args.run_id
                )
        else:
            batches = review_batch(root, qid, reviews)
        for batch in batches:
            for page, key, label, *rest in batch:
                if detail["selected"] >= args.per_qid_limit:
                    break
                c = discover._page_to_candidate(qid, page)
                if c is None:
                    continue
                if c.source_url in resolved:
                    continue
                review = rest[0] if rest else None
                reason = discover.rights_issue(c)
                action = "rejected" if reason else "selected"
                if not review and not reason:
                    action, reason = discover.decide(
                        c, anchors + list(sources.landmark_anchors(plan, names, c.categories))
                    )
                if index.known(c):
                    action, reason = "duplicate", "source ID or original SHA1"
                elif c.mime != "image/jpeg" or not c.metadata["thumb"]:
                    action, reason = "rejected", "JPEG required"
                if action == "selected":
                    if args.media_limit:
                        url = c.metadata["thumb"]
                        if url not in attempts and len(attempts) >= args.media_limit:
                            detail["budget_exhausted"] = True
                            break
                        attempts.add(url)
                        save(budget, sorted(attempts))
                    try:
                        if review:
                            entry, receipt = review
                            body = receipt["body"]
                            raw = (root / "http" / body).read_bytes()
                            if sha(raw) != entry["sha256"]:
                                raise ValueError("raw bytes changed")
                        else:
                            raw, body = capture.get(c.metadata["thumb"])
                        if (
                            "/thumb/" not in c.metadata["thumb"]
                            and hashlib.sha1(raw).hexdigest() != c.metadata["sha1"]
                        ):
                            raise ValueError("original SHA1 mismatch")
                        action, reason, row = screen(
                            root, qid, c, raw, index, args.remote_227, review, capture.replay
                        )
                        if row:
                            row.update(metadataKey=key, bodyKey=body, method=label, run=args.run_id)
                            save(root / "accepted" / qid / (row["hash"] + ".json"), row)
                            index.add(row)
                            detail["photos"].append(row)
                    except CacheMiss as exc:
                        action, reason = "uncached", str(exc)
                    except Undersized as exc:
                        action, reason = "rejected", str(exc)
                    except Exception as exc:  # noqa: BLE001 - isolate failed downloads and inference
                        action, reason = "failed", f"{type(exc).__name__}: {exc}"
                        errors.append(reason)
                if action != "uncached":
                    resolved.add(c.source_url)
                detail["candidates"] += 1
                detail[action] += 1
                detail["decisions"].append(
                    {
                        "source": c.source_url,
                        "title": c.title,
                        "decision": action,
                        "reason": reason,
                        "metadata": key,
                        "method": label,
                    }
                )
                if detail["failed"] >= 3 and not review:
                    break
            if (
                detail.get("budget_exhausted")
                or detail["selected"] >= args.per_qid_limit
                or (detail["failed"] >= 3 and not review)
            ):
                break
    except Exception as exc:  # noqa: BLE001 - leave a resumable school record
        errors.append(f"{type(exc).__name__}: {exc}")
    if args.media_limit:
        detail["media_attempts"] = len(attempts)
    if detail["selected"] >= args.per_qid_limit:
        status = "succeeded"
    elif errors or (detail["uncached"] and not (detail["selected"] or detail["duplicate"])):
        status = "failed"
    else:
        status = "succeeded" if detail["selected"] or detail["duplicate"] else "no_candidate"
    return {"qid": qid, "status": status, "detail": detail}
