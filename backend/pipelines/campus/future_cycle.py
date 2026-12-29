"""Verify fresh album Agent receipts without model calls, network access or review jobs."""
from datetime import datetime, timezone
import hashlib
from io import BytesIO
import json
import re
from urllib.parse import parse_qs, unquote, urlsplit

from PIL import Image, ImageOps

from . import review_gate as gate
from .visibility import HOLD, DISPLAY, sealed_read

# The publisher has no network collector installed. Keep this allowlist narrow
# and check parity with the separately installed collector in the tests.
COMMONS = "commons.wikimedia.org"
MEDIA = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
MODE = "future-cycle-v2"
RUN = re.compile(r"cycle-([1-9]\d*)-(\d{8}T\d{12}Z)")
SHA = re.compile("[a-f0-9]{64}")
PROMPT = "96b3e336440dd04b697c04d9f4eec911137a529dd824541559d601afb795609b"


def read(path):
    return json.loads(path.read_bytes())


def require(ok, reason):
    if not ok:
        raise ValueError("cycle evidence: "+reason)


def selection(folder):
    """Keep the exhausted, pinned historical batch in place for rollback.

    The agent subdirectory is installed in one rename under the writer lock.
    A partial activation must never fall back to a different publication path.
    """
    marker = folder/"agent"
    legacy = folder/"approved.json"
    require(not marker.is_symlink(), "agent directory")
    if not marker.exists():
        return folder, gate.active_batch(legacy)
    active = gate.active_batch(marker/"approved.json")
    fields = {"mode", "release", "rankingSha256", "frozenSha256", "legacySha256", "items", "before"}
    require(set(active) == fields and active["mode"] == MODE and active["items"] == {}
            and active["before"] == {} and SHA.fullmatch(active["frozenSha256"])
            and SHA.fullmatch(active["legacySha256"]), "agent selection")
    old = sealed_read(legacy, active["legacySha256"])
    require("mode" not in old and old["release"] == active["release"]
            and old["rankingSha256"] == active["rankingSha256"], "legacy selection")
    return marker, active


def check_activation(folder, active):
    if "legacySha256" in active:
        require(selection(folder.parent) == (folder, active), "concurrent selection")
    else:
        require(active == gate.active_batch(folder/"approved.json"), "concurrent selection")


def verify_intake(stage, row, expected, metadata_sha=None):
    """Bind the exact immutable record and the captions about to leave the writer."""
    key = row["qid"]+"/"+row["hash"]
    require(re.fullmatch(r"Q[1-9]\d*/[a-f0-9]{64}", key), "intake key")
    record = read(stage/"accepted"/(key+".json"))
    require(gate.digest(record) == expected, "intake changed")
    require({**record, "caption": row["caption"]} == row, "outgoing identity")
    evidence = read(stage/"vision"/(row["qid"]+"-"+row["vision"]+".json"))
    require(gate.digest(evidence) == row["visionReceiptSha256"]
            and gate.digest(row["caption"]) == row["captionSha256"]
            and {k:evidence["result"][k] for k in ("zh","en","ja")} == row["caption"],
            "outgoing caption or receipt drift")
    if metadata_sha is not None:
        for path, pin in ((stage/"http"/row["metadataKey"], metadata_sha),
                          (stage/"http"/row["bodyKey"], row["rawHash"]),
                          (stage/"raw"/row["qid"]/(row["rawHash"]+".jpg"), row["rawHash"])):
            require(hashlib.sha256(path.read_bytes()).hexdigest() == pin, "outgoing source drift")


def identities(row):
    for k in ("hash", "rawHash", "sha1", "pageid", "vision", "bodyKey"):
        if row.get(k):
            yield k+":"+str(row[k])
    for k in ("source", "title", "original"):
        if row.get(k):
            name = gate.source_key(row[k]).rsplit("/", 1)[-1].removeprefix("file:")
            if name:
                yield "work:"+name.strip()


def queue_record(folder, qids):
    queue = read(folder/"queue.json")
    queue.setdefault("replay", None)
    require(queue == dict(qids=qids, limit=3, scene_order=True, commons_only=True,
                          media_limit=5, isolated=True, review=False, replay=None), "queue")
    return gate.digest(queue)


def successful_requests(stage, rejected=None):
    with (stage/"requests.jsonl").open("rb") as source:
        for line in source:
            record = json.loads(line)
            url = record.get("url", "")
            key = hashlib.sha256(url.encode()).hexdigest()
            if (record.get("status") == 200 and not record.get("mode")
                    and not record.get("location") and not record.get("error")
                    and record.get("key") == key and SHA.fullmatch(record.get("sha256") or "")
                    and isinstance(record.get("bytes"), int) and record["bytes"] > 0):
                yield record
            elif rejected is not None and urlsplit(url).netloc in MEDIA:
                rejected.add(key)


def validate_downloads(stage, a, receipts):
    for field in ("metadataKey", "bodyKey"):
        key = a[field]
        result = receipts.get(key)
        require(result is not None, "missing request receipt")
        url = urlsplit(result["url"])
        path = unquote(url.path)
        require(result["status"] == 200 and not result.get("error")
                and not result.get("location") and not result.get("mode")
                and hashlib.sha256(result["url"].encode()).hexdigest() == key
                and url.scheme == "https" and ".." not in path.split("/") and "/archive/" not in path,
                "request origin")
        if field == "metadataKey":
            params = parse_qs(url.query)
            require(url.netloc == COMMONS and url.path == "/w/api.php"
                    and params.get("action") == ["query"] and params.get("format") == ["json"],
                    "metadata origin")
        else:
            require(url.netloc in MEDIA and url.path.startswith("/wikipedia/commons/")
                    and result["url"] == a["download"], "media origin")
        body = (stage/"http"/key).read_bytes()
        require(result["bytes"] == len(body) and result["sha256"] == hashlib.sha256(body).hexdigest(),
                "response drift")
        if field == "metadataKey":
            page = json.loads(body)["query"]["pages"][str(a["pageid"])]
            info = page["imageinfo"][0]
            require(page["pageid"] == a["pageid"] and page["title"] == a["title"]
                    and info["descriptionurl"] == a["source"] and info["url"] == a["original"]
                    and info["sha1"] == a["sha1"] and info["thumburl"] == a["download"],
                    "page revision")
        else:
            require(result["sha256"] == a["rawHash"] and
                    ("/thumb/" in path or hashlib.sha1(body).hexdigest() == a["sha1"]), "download")


def unfinished(stage, state):
    active = state.get("active")
    if not active:
        return None
    run, qids = active["run"], active["qids"]
    require(RUN.fullmatch(run) and qids == state["order"][state["offset"]:state["offset"]+len(qids)]
            and 0 < len(qids) <= 31, "active rotation")
    folder = stage/"runs"/run
    report = read(folder/"report.json")
    prior, pending = report["results"], report["pending"]
    require(report["run_id"] == run and pending and [r["qid"] for r in prior]+pending == qids
            and not any((folder/(q+".json")).exists() for q in pending), "pending identity")
    for item in prior:
        require(read(folder/(item["qid"]+".json")) == item, "prior checkpoint")
    return dict(run=run, qids=qids, pending=pending, queue=queue_record(folder, qids),
                report=gate.digest(report), checkpoints={
                    item["qid"]: dict(status=item["status"], digest=gate.digest(item))
                    for item in prior})


def freeze(stage, release, ranking, *, extra=()):
    """Offline only. Include incomplete runs, prior denials and other input channels."""
    state = read(stage/"cycle.json")
    coverage = read(stage/"coverage.json")
    require(state["ranking"] == coverage["ranking_sha256"] == ranking
            and release == coverage["release"], "rotation")
    baseline = read(stage/"baseline.json")
    require(hashlib.sha256((stage/"baseline.json").read_bytes()).hexdigest()
            == coverage["baseline_sha256"], "baseline")
    records, known, signatures, runs = {}, set(), set(), set()

    def remember(row):
        known.update(identities(row))
        if row.get("dhash") is not None:
            signatures.add(int(row["dhash"]))

    for row in baseline:
        remember(row)
    for row in extra:
        remember(row)
    # A cached preview predating activation cannot evidence a fresh decision,
    # including one never written to accepted/ because a run was interrupted.
    for path in (stage/"vision").glob("Q*-*.json"):
        tag = path.stem.rsplit("-", 1)[-1]
        if SHA.fullmatch(tag):
            remember(dict(vision=tag))
    rejected = set()
    for receipt in successful_requests(stage, rejected):
        if urlsplit(receipt["url"]).netloc in MEDIA:
            remember(dict(rawHash=receipt["sha256"], bodyKey=receipt["key"]))
    for key in rejected:
        remember(dict(bodyKey=key))
    for path in sorted((stage/"accepted").glob("Q*/*.json")):
        a = read(path)
        require((path.parent.name, path.stem) == (a["qid"], a["hash"]), "archive path")
        records[a["qid"]+"/"+a["hash"]] = gate.digest(a)
        remember(a)
        runs.add(a["run"])
    for folder in sorted((stage/"runs").iterdir()):
        if not folder.is_dir():
            continue
        runs.add(folder.name)
        report = read(folder/"report.json")
        for item in report["results"]:
            detail = item.get("detail") or {}
            for a in detail.get("photos", []):
                remember(a)
            for d in detail.get("decisions", []):
                remember(d)
    resume = unfinished(stage, state)
    if resume:
        runs.add(resume["run"])
    require(records and baseline and runs and signatures and read(stage/"cycle.json") == state,
            "empty or changing archive")
    return dict(mode=MODE, release=release, rankingSha256=ranking,
                cutoff=datetime.now(timezone.utc).timestamp(), baseline=gate.digest(baseline),
                rotation=state, resume=resume, runs=sorted(runs), records=records,
                rejectedMedia=sorted(rejected),
                known=sorted(known), signatures=sorted(signatures))


def difference(image):
    px = image.convert("L").resize((9, 8), Image.Resampling.LANCZOS).load()
    return sum((px[x, y] > px[x+1, y]) << (x+8*y) for y in range(8) for x in range(8))


def rendition(stage, a):
    """Reproduce the frozen discovery encoder and the image actually scored."""
    q, h = a["qid"], a["hash"]
    raw = (stage/"raw"/q/(a["rawHash"]+".jpg")).read_bytes()
    webp = (stage/"webp"/q/(h+".webp")).read_bytes()
    require(hashlib.sha256(a["download"].encode()).hexdigest() == a["bodyKey"]
            and (stage/"http"/a["bodyKey"]).read_bytes() == raw, "download")
    require(hashlib.sha256(raw).hexdigest() == a["rawHash"] and
            hashlib.sha256(webp).hexdigest() == h and len(webp) == a["bytes"], "bytes")
    with Image.open(BytesIO(raw)) as source:
        require(source.format == "JPEG" and source.width*source.height <= 60000000, "original")
        image = ImageOps.exif_transpose(source).convert("RGB")
    preview = image.copy()
    preview.thumbnail((768, 768), Image.Resampling.LANCZOS)
    buf = BytesIO()
    preview.save(buf, "JPEG", quality=88)
    require(hashlib.sha256(buf.getvalue()).hexdigest() == a["vision"], "preview")
    raw_sig = difference(image)
    image.thumbnail((1440, 960), Image.Resampling.LANCZOS)
    buf = BytesIO()
    image.save(buf, format="WEBP", quality=78)
    require(buf.getvalue() == webp and image.size == (a["width"], a["height"]), "rendition")
    with Image.open(BytesIO(webp)) as im:
        require(difference(im) == a["dhash"], "signature")
    return raw_sig


def completed(stage, barrier, current, review=None):
    """Only committed cycle cursor entries count. A partial report alone never does."""
    first = barrier["rotation"]
    resume = barrier["resume"]
    if review is None:
        review = {}
    awaiting = bool(resume)
    require(current["round"] >= first["round"], "round rollback")
    for n in range(first["round"], current["round"]+1):
        state = current if n == current["round"] else read(stage/"completed"/f"round-{n}.json")
        order = state["order"]
        require(state["ranking"] == barrier["rankingSha256"] and state["round"] == n
                and set(order) == set(first["order"]) and len(set(order)) == len(order), "rotation")
        if n == first["round"]:
            require(order == first["order"] and state["batches"][:len(first["batches"])]
                    == first["batches"], "prior rotation")
        offset = 0
        for batch in state["batches"]:
            run = batch["run"]
            match = RUN.fullmatch(run)
            qids = batch["qids"]
            require(match and int(match[1]) == n and 0 < len(qids) <= 31
                    and order[offset:offset+len(qids)] == qids, "cursor")
            offset += len(qids)
            continuing = bool(resume and run == resume["run"])
            if run in barrier["runs"] and not continuing:
                continue
            stamp = datetime.strptime(match[2], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
            folder = stage/"runs"/run
            queue = queue_record(folder, qids)
            if continuing:
                require(awaiting and resume["queue"] == queue and qids == resume["qids"]
                        and offset-len(qids) == first["offset"] and n == first["round"],
                        "resumed identity")
                awaiting = False
                stamp = datetime.fromtimestamp(barrier["cutoff"], timezone.utc)
            else:
                require(not awaiting and barrier["cutoff"] < stamp.timestamp()
                        <= datetime.now(timezone.utc).timestamp(), "old or future timestamp")
            report = read(folder/"report.json")
            results = report["results"]
            require(all(len(item["detail"]["photos"]) == item["detail"]["selected"] <= 3
                        and sum(x["decision"] == "selected" for x in item["detail"]["decisions"])
                        <= item["detail"]["selected"] for item in results), "school count")
            require(len(results) == report["totals"]["items"]
                    and len(batch["failed"]) == report["totals"]["failed_schools"], "school totals")
            require(report["run_id"] == run and not report.get("pending")
                    and report["status"] == batch["status"]
                    and [r["qid"] for r in results] == qids
                    and [r["qid"] for r in results if r["status"] == "failed"] == batch["failed"]
                    and sum(len(r["detail"].get("photos", [])) for r in results)
                    == report["totals"]["selected"] == batch["selected"], "report")
            for item in results:
                q = item["qid"]
                require(read(folder/(q+".json")) == item, "checkpoint")
                if continuing and q not in resume["pending"]:
                    prior = resume["checkpoints"][q]
                    if prior["status"] in ("succeeded", "no_candidate"):
                        require(gate.digest(item) == prior["digest"], "changed prior checkpoint")
                    # A retried failed school remains ineligible even after success.
                    continue
                if item["status"] == "succeeded" and report["status"] in ("succeeded", "partial"):
                    detail = item["detail"]
                    # school() starts with list(prior) but resets decisions. Never
                    # count those leading rows as new decisions on a retry.
                    selected = [d for d in detail["decisions"] if d["decision"] == "selected"]
                    prefix = len(detail["photos"])-len(selected)
                    for a in detail["photos"][:prefix]:
                        key = q+"/"+a["hash"]
                        require(a["qid"] == q and a["run"] == run and SHA.fullmatch(a["hash"])
                                and read(stage/"accepted"/(key+".json")) == a, "retry intake")
                        review[key] = "prior-without-fresh-selection"
                    for a, d in zip(detail["photos"][prefix:], selected):
                        require(a["run"] == run and a["qid"] == q and not a["campus"]
                                and d["source"] == a["source"] and d["title"] == a["title"]
                                and d["method"] == a["method"] and d["metadata"] == a["metadataKey"]
                                and d["reason"] == "staged for review", "selection")
                        yield a, stamp
        require(offset == state["offset"] and (state is current or offset == len(order)), "offset")
    if awaiting:
        require(current.get("active") == first["active"], "lost unfinished cycle")


def standalone_school(label, title, description, categories, schools):
    """Only automate an unqualified school identity in the work's own metadata."""
    if len(label) < 8 or " " not in label:
        return False
    # Splitting on punctuation alone hides longer names such as a university
    # followed by a hyphenated branch. Inspect the full normalized field too.
    boundary = re.compile(r"(?<!\w)" + re.escape(label) + r"(?!\w)")
    prefix = {"of", "at", "the", "in", "on", "from", "for", "by", "near",
              "campus", "view", "building", "buildings", "library", "entrance", "to"}
    suffix = re.compile(
        r"^(?:(?:junior|senior|middle|high|secondary|elementary|primary|preparatory|"
        r"international|affiliated|laboratory|medical|public|charter|graduate|technical|"
        r"business|law|boarding|demonstration) )*schools?\b|"
        r"^(?:of|university|college|academy|institute|polytechnic|hospital|health system|"
        r"medical cent(?:er|re)|foundation|press|alumni association|bus|billboard)\b")
    found = False
    for value in [re.sub(r"^file:", "", title, flags=re.I), description, *categories.split("|")]:
        text = gate.norm(value)
        for match in boundary.finditer(text):
            left, right = text[:match.start()].split(), text[match.end():].strip()
            if suffix.match(right):
                return False
            # Unknown named qualifiers on either side need human disambiguation.
            if left and left[-1] not in prefix and not left[-1].isdecimal():
                return False
            if re.match(r"^(?:at|in) (?!the (?:main )?campus\b)", right):
                return False
            if right and not re.match(
                    r"^(?:\d+|jpe?g|png|webp|s|the|campus|main|north|south|east|west|"
                    r"library|buildings?|academic|student|courtyard|hall|tower|entrance|"
                    r"exterior|interior|laboratory|complex|gardens?|facade|grounds|"
                    r"quadrangle|walkway|is|was|and|with|from|on|in|at)\b", right):
                return False
            found = True
        if found and any(other != label and " " + label + " " in " " + other + " "
                         and " " + other + " " in " " + text + " " for other in schools.owners):
            return False
    return found


def screen(stage, a, stamp, schools, signatures, receipts):
    q, h = a["qid"], a["hash"]
    key = q+"/"+h
    if (q in HOLD or key in DISPLAY or key in gate.REPLACEMENTS or gate.special_batch(key)
            or h in gate.BLOCKS.get(q, {}) or key in gate.EVIDENCE):
        return "protected"
    require(all(SHA.fullmatch(a[k]) for k in ("hash", "rawHash", "vision", "metadataKey", "bodyKey")),
            "invalid digest")
    if not a.get("visionReceiptSha256") or not a.get("captionSha256"):
        return "unbound-vision"
    validate_downloads(stage, a, receipts)
    page = read(stage/"http"/a["metadataKey"])["query"]["pages"][str(a["pageid"])]
    v = read(stage/"vision"/(q+"-"+a["vision"]+".json"))
    result = v["result"]
    require(v["route"] == "direct" and v["model"].startswith("qwen4-35b-a3b")
            and not v.get("error") and v["ms"] > 0 and v["qid"] == q and v["sha256"] == a["vision"]
            and v["promptHash"] == PROMPT and v["prompt"] in {"scripts/campus/vision.py:prompt", "backend/pipelines/campus/collection/vision.py:prompt"}
            and stamp <= datetime.fromisoformat(v["started"]) <= datetime.now(timezone.utc)
            and a["scores"] == {k: result[k] for k in ("theme", "technical", "composition")}, "vision")
    caption = {k: result[k] for k in ("zh", "en", "ja")}
    require(gate.digest(v) == a["visionReceiptSha256"] and gate.digest(caption) == a["captionSha256"],
            "vision response changed")
    meta = page["imageinfo"][0]["extmetadata"]
    description = gate.plain(meta.get("ImageDescription", {}).get("value", ""))
    if (any(gate.plain(meta.get(k, {}).get("value", "")) for k in
            ("Permission", "Attribution", "Restrictions")) or a["credit"] != a["author"]
            or gate.CONTACT.search(description)
            or re.search(r"©|copyright|licen[sc]|attribut|credit|permission|photo by|photograph by|"
                         r"photographer|署名|著作権|版权", description, re.I)):
        return "rights-review"
    try:
        proof = gate.verify(a, page, result, schools, caption)
    except ValueError as error:
        if str(error) in ("hash", "source", "vision", "evidence drift"):
            raise
        return "review"
    # Require the full ranked name in this work's own metadata, independently of
    # any search/category method. Ambiguous names need a separate human review.
    label = gate.norm(schools.names[q]["en"])
    if (len(label) < 8 or " " not in label or schools.owners[label] != {q}
            or proof["label"] != label
            or not standalone_school(label, a["title"], description,
                                     gate.plain(meta.get("Categories", {}).get("value", "")), schools)):
        return "affiliation"
    raw_signature = rendition(stage, a)
    if any((sig ^ prior).bit_count() <= 6 for sig in (raw_signature, a["dhash"]) for prior in signatures):
        return "near"
    return "ok"


def select(stage, folder, active, baseline, schools, inventory, published, excluded, stats, check,
           review=None, *, metadata_pins=None):
    require(active["mode"] == MODE and active["items"] == {} and active["before"] == {}, "mode")
    barrier = sealed_read(folder/"future.json", active["frozenSha256"])
    require(barrier["mode"] == MODE and barrier["rankingSha256"] == active["rankingSha256"]
            and barrier["release"] == active["release"] and gate.digest(baseline) == barrier["baseline"]
            and barrier["records"] and barrier["known"] and barrier["signatures"], "barrier")
    current = read(stage/"cycle.json")
    if review is None:
        review = {}
    resume = barrier["resume"]
    check_activation(folder, active)
    known = set(barrier["known"])
    signatures = set(barrier["signatures"])
    records = {}
    for path in sorted((stage/"accepted").glob("Q*/*.json")):
        a = read(path)
        key = a["qid"]+"/"+a["hash"]
        require(path.parent.name == a["qid"] and path.stem == a["hash"], "archive path")
        if key in barrier["records"]:
            require(gate.digest(a) == barrier["records"][key], "archive drift")
        if (resume and a["run"] == resume["run"] and a["qid"] in resume["checkpoints"]
                and resume["checkpoints"][a["qid"]]["status"] == "failed"):
            review[key] = "prior-failure"
        records[key] = a
        if key not in barrier["records"]:
            review.setdefault(key, "unconfirmed-cycle")
    require(barrier["records"].keys() <= records.keys(), "lost archive")
    entrants = list(completed(stage, barrier, current, review))
    eligible = {a["qid"]+"/"+a["hash"] for a, _ in entrants}
    needed = {a[k] for a, _ in entrants if a["hash"] not in published for k in ("metadataKey", "bodyKey")}
    receipts = {r["key"]: r for r in successful_requests(stage) if r["key"] in needed} if needed else {}
    for key, a in records.items():
        if key not in eligible and key not in barrier["records"]:
            known.update(identities(a))
            signatures.add(a["dhash"])
    selected = {}
    for a, stamp in entrants:
        q, h = a["qid"], a["hash"]
        k = q+"/"+h
        require(k in records and records[k] == a, "intake mismatch")
        ids = set(identities(a))
        if ids & known or h in published or (q, h) in excluded:
            reason = "prior"
        elif len(inventory[q]) >= gate.LIMIT:
            reason = "limit"
        else:
            reason = screen(stage, a, stamp, schools, signatures, receipts)
            if reason == "ok":
                reason = check(dict(a), schools.names)
        known.update(ids)
        signatures.add(a["dhash"])
        if reason == "ok":
            inventory[q].add(h)
            selected[k] = gate.digest(a)
            if metadata_pins is not None:
                metadata_pins[k] = receipts[a["metadataKey"]]["sha256"]
            review.pop(k, None)
        else:
            stats[reason] += 1
            if h in published:
                review.pop(k, None)
            else:
                review[k] = reason
    require(read(stage/"cycle.json") == current, "concurrent rotation")
    check_activation(folder, active)
    return selected
