"""Reversible suppression for streamed photos. Never alter the archive or storage."""
import hashlib
import json
from .config import POLICY_DIR, WORK_DIR
import re
from html.parser import HTMLParser


HOLD = frozenset("Q49117 Q201492 Q604470 Q2738646 Q162684 Q772421 Q1859178 Q83259 Q143451 Q1574185".split())
STREAM = WORK_DIR/"stream"
# A release must explicitly install the reviewed key -> decision digest map.
DISPLAY = json.loads((POLICY_DIR/"stream_changes.json").read_bytes())
CREDIT_PIN = "561e3cc4332c2bfe4cfe1f530f503524e78e971a932152b9bb512f7cb46be358"


class _ArtistLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.labels = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.active = bool(dict(attrs).get("href"))

    def handle_endtag(self, tag):
        if tag == "a":
            self.active = False

    def handle_data(self, data):
        if self.active and data.strip():
            self.labels.append(data.strip())


def display_change(folder, q, photo):
    """One reversible display correction. Missing or stale authority hides only that key."""
    from . import review_gate as gate
    key = q+"/"+photo["hash"]
    if key not in DISPLAY:
        return photo
    try:
        stage = folder.parent/"stage"
        def read(p):
            return json.loads(p.read_bytes())
        decision = read(folder/"display"/(key+".json"))
        if (gate.digest(decision) != DISPLAY[key] or decision["id"] != key
                or decision["priorHash"] != gate.digest(photo)):
            return None
        a = read(stage/"accepted"/(key+".json"))
        if (a["qid"] != q or a["hash"] != photo["hash"] or gate.digest(a) != decision["record"]
                or a["rawHash"] != decision["rawHash"] or a["pageid"] != decision["pageid"]
                or not re.fullmatch("[0-9a-f]{64}", a["metadataKey"])):
            return None
        page = read(stage/"http"/a["metadataKey"])["query"]["pages"][str(a["pageid"])]
        info = page["imageinfo"][0]
        c, = photo["credits"]
        if (gate.digest(page) != decision["page"] or a["source"] != info["descriptionurl"]
                or a["original"] != info["url"] or a["sha1"] != info["sha1"]
                or any(c[k] != a[k] for k in ("title","source","license","licenseUrl"))):
            return None
        action = decision["action"]
        if action == "withdraw":
            return None
        if action in ("caption", "permission"):
            auth = sealed_read(folder/"display-authorization.json")
            if (auth["action"] != "publish" or not re.fullmatch("msg_[0-9a-f]+",auth["authority"])
                    or auth["items"].get(key) != DISPLAY[key]):
                return None
            first, second = decision["decisions"]
            if (first["reviewer"] == second["reviewer"] or any(
                    r["id"] != key or r["decision"] != "approve" or not r["reviewer"].strip()
                    or not r["evidence"].strip() or not r["reviewedAt"]
                    or r["caption"] != decision["caption"] for r in (first,second))):
                return None
            if not gate.caption_ok(decision["caption"]):
                return None
            captions = [decision["caption"][lang] for lang in ("zh","en","ja")]
            if action == "caption":
                return dict(photo, caption=captions)
            if captions != photo["caption"]:
                return None
            if first["credit"] != "M. Holland" or second["credit"] != first["credit"]:
                return None
        meta = info["extmetadata"]
        artist = meta["Artist"]["value"]
        if gate.plain(artist) != a["author"] or a["author"] != c["author"]:
            return None
        if action in ("exact-field", "exact-role"):
            auth = sealed_read(folder/"permission-authorization.json")
            if (auth["action"] != "publish" or not re.fullmatch("msg_[0-9a-f]+",auth["authority"])
                    or auth["items"].get(key) != DISPLAY[key]
                    or decision["field"] not in ("Permission","ImageDescription")):
                return None
            value = meta[decision["field"]]["value"]
            if hashlib.sha256(value.encode()).hexdigest() != decision["fieldSha256"]:
                return None
            source = gate.plain(value)
            author = decision["proposed"]
            if action == "exact-role":
                if (a["pageid"] != 35241457 or "Photographer/Fotograf: Sissel Riibe" not in source
                        or "mention NVE as the source" not in source
                        or author != "Photo by Sissel Riibe / Source: NVE"):
                    return None
            elif author not in source:
                return None
            safe = gate.credit(dict(author=author,credit=author))
            revised = dict(photo,credits=[dict(c,author=safe)])
            return revised if gate.digest(revised) == decision["afterHash"] else None
        att = gate.plain(meta.get("Attribution",{}).get("value",""))
        links = _ArtistLinks()
        links.feed(artist)
        if action == "author-anchor" and a["pageid"] == 1911229 and not att:
            author = links.labels[0]
        elif (action == "author-and-alias" and a["pageid"] == 103391293 and not att
              and len(links.labels) == 2 and re.fullmatch(r"[\w-]+",links.labels[1])
              and "[user: "+links.labels[1]+" ," in a["author"]):
            author = links.labels[0]+" ("+links.labels[1]+")"
        elif (action == "designated" and a["pageid"] == 1427 and att == a["credit"]
              and a["author"].startswith("© 2004 ") and links.labels[0] in att):
            author = "© 2004 "+att
        elif (action == "permission" and a["title"] == "File:Keele Library 0850.jpg"
              and gate.plain(meta["Permission"]["value"]) ==
              'Licensed as below: please attribute as "M. Holland". Thank you.'):
            author = "M. Holland"
        else:
            return None
        if hashlib.sha256(author.encode()).hexdigest() != decision["proposedAuthorSHA256"]:
            return None
        safe = gate.credit(dict(author=author,credit=author))
        return dict(photo,credits=[dict(c,author=safe)])
    except (AttributeError, IndexError, OSError, KeyError, TypeError, ValueError):
        return None


def reviewed_group_evidence(folder, key, proof, decision, decision_hash):
    """Bind separate publication authority to original review lines and the exact work."""
    from . import review_gate as gate
    group = gate.GROUP_BY_KEY[key]
    if (not group["decision"] or decision_hash != group["decision"]
            or decision.get("ledgerSha256") != group["ledger"]
            or decision.get("items") != {k: v["proof"] for k, v in group["items"].items()}):
        return False
    q, h = key.split("/")
    root = folder/"individual-review"
    entry = json.loads((root/(key+".json")).read_bytes())
    extra = proof["supplement"]
    provenance = gate.review_provenance(extra)
    if (gate.digest(entry) != group["items"][key]["entry"]
            or gate.digest(entry["detail"]) != extra["contextSha256"]):
        return False
    for side in ("first", "second"):
        vote = entry[side]
        pin = provenance[side]
        line = (root/(key+"."+side)).read_bytes()
        if (hashlib.sha256(line).hexdigest() != pin["line"] or json.loads(line) != vote
                or gate.digest(vote) != pin["record"] or vote["publish"] is not False
                or vote["id"] != key or vote["webpSHA256"] != h
                or vote["caption"] != proof["caption"] or vote["credit"] != entry["credit"]
                or vote["decision"] not in ("approve", "support")):
            return False
    stage = folder.parent/"stage"
    a = json.loads((stage/"accepted"/(key+".json")).read_bytes())
    if (gate.digest(a) != proof["recordSha256"] or a["qid"] != q or a["hash"] != h
            or a["rawHash"] != entry["rawHash"] or a["source"] != entry["source"]
            or a["original"] != entry["original"] or a["license"] != entry["license"]
            or a["licenseUrl"] != entry["licenseUrl"]):
        return False
    page = json.loads((stage/"http"/a["metadataKey"]).read_bytes())["query"]["pages"][str(a["pageid"])]
    vision = json.loads((stage/"vision"/(q+"-"+a["vision"]+".json")).read_bytes())
    if (gate.digest(page) != proof["pageSha256"] or gate.digest(vision["result"]) != proof["visionSha256"]
            or vision["qid"] != q or vision["sha256"] != a["vision"]
            or gate.reviewed_credit(a, page, extra) != entry["credit"]
            or hashlib.sha256((stage/"raw"/q/(a["rawHash"]+".jpg")).read_bytes()).hexdigest() != a["rawHash"]
            or hashlib.sha256((stage/"webp"/(key+".webp")).read_bytes()).hexdigest() != h):
        return False
    if q in HOLD:
        return entry["detail"]["prior"]["decision"] == "hold"
    # An incomplete cycle grants nothing. Bind this one successful checkpoint
    # and its original vision receipt, never a later replacement or a failed peer.
    checkpoint = json.loads((stage/"runs"/a["run"]/(q+".json")).read_bytes())
    receipt = entry["detail"]["receipt"]
    return (checkpoint["status"] == "succeeded" and checkpoint["qid"] == q
            and gate.digest(checkpoint) == receipt["school"] == provenance["prior"]["record"]
            and a in checkpoint["detail"]["photos"] and gate.digest(vision) == receipt["vision"])


def authorized_grants(folder, release, *, only=None):
    """Review proofs alone are inert. Each activation can be withdrawn independently."""
    from . import review_gate as gate
    try:
        proofs = json.loads((folder/"individual-grants.json").read_bytes())
    except (OSError, ValueError):
        return {}
    allowed = {}
    for key, expected in (gate.INDIVIDUAL | gate.SUPPLEMENTAL | gate.PLACEMENT | gate.GROUP_PROOFS).items():
        if only is not None and only != key:
            continue
        if not isinstance(proofs, dict) or gate.digest(proofs.get(key)) != expected:
            continue
        path = folder/"individual-activation"/(key+".json")
        try:
            data = path.read_bytes()
            if hashlib.sha256(data).hexdigest() != path.with_suffix(".sha256").read_text().strip():
                continue
            row = json.loads(data)
            if not re.fullmatch("msg_[0-9a-f]+", row["authority"]):
                continue
            record = (folder/"individual-authority"/(row["authority"]+".json")).read_bytes()
            decision = json.loads(record)
            if key in gate.GROUP_BY_KEY and not reviewed_group_evidence(
                    folder, key, proofs[key], decision, hashlib.sha256(record).hexdigest()):
                continue
            if key in gate.PLACEMENT:
                if (hashlib.sha256(record).hexdigest() != gate.PLACEMENT_DECISION
                        or decision["items"] != gate.PLACEMENT):
                    continue
                receipt = sealed_read(folder/"placement.json",decision["placementSha256"])
                if (receipt["id"] != key or receipt["batch"] != gate.PLACEMENT_BATCH
                        or receipt["release"] != release or receipt["pageid"] != 15287315
                        or receipt["author"] != "Joe Ravi" or receipt["license"] != "CC-BY-SA 3.0"
                        or set(receipt["verified"]) != {l+"-"+p for l in ("zh","en","ja")
                                                        for p in ("gallery","lightbox")}
                        or any(not re.fullmatch("[a-f0-9]{64}",v) for v in receipt["verified"].values())):
                    continue
                if any(hashlib.sha256((folder/"placement-proof"/name).read_bytes()).hexdigest() != expected
                       for name, expected in receipt["files"].items()):
                    continue
            if (hashlib.sha256(record).hexdigest() == row["decisionSha256"]
                    and decision["authority"] == row["authority"] and decision["publish"] is True
                    and decision["release"] == release and decision["items"][key] == expected
                    and decision["batchSha256"] == row["batchSha256"] == gate.special_batch(key)
                    and row["id"] == key and row["release"] == release and row["publish"] is True
                    and row["proofSha256"] == expected and row["action"] == "activate"
                    and re.fullmatch("[0-9a-f]{64}", row["decisionSha256"])):
                allowed[key] = proofs[key]
        except (OSError, KeyError, TypeError, ValueError, IndexError, AttributeError):
            continue
    return allowed


def export_author(folder, qid, row, release, *, with_caption=False):
    """Export only a currently displayed stream row. Never fall back to raw Artist."""
    from . import review_gate as gate
    corrections = current_credits(folder)
    if not (folder/"public").is_dir() or not next((folder/"public").glob("Q*.json"), None):
        raise ValueError("missing stream projection")
    try:
        h = row["sha256"]
        key = qid+"/"+h
        if (row["publish_status"] != "published" or row["rights_status"] != "licensed"
                or not re.fullmatch(r"Q[1-9]\d*", qid)
                or not re.fullmatch("[0-9a-f]{64}", h)):
            return None
        album = json.loads((folder/"public"/(qid+".json")).read_bytes())
        if album["id"] != qid or album["release"] != release:
            return None
        photo, = [p for p in album["photos"] if p["hash"] == h]
        c, = photo["credits"]
        if key in DISPLAY:
            original = dict(photo, caption=[row["caption"][k] for k in ("zh","en","ja")],
                            credits=[dict(c,author=row["author"])])
            if display_change(folder,qid,original) != photo:
                return None
            row = dict(row, author=c["author"], caption=dict(zip(("zh","en","ja"),photo["caption"])))
        if (photo["caption"] != [row["caption"][lang] for lang in ("zh","en","ja")]
                or (c["title"],c["source"],c["license"],c["licenseUrl"])
                != (row["title"],row["commons_page"],row["license"],row["license_url"])):
            return None
        if qid in HOLD or gate.special_batch(key):
            grants = authorized_grants(folder, release, only=key)
            proof = grants.get(key)
            if (not gate.individually_reviewed(key, proof, grants)
                    or gate.digest(proof) != row["evidence"]["reviewSha256"]):
                return None
        correction = corrections.get(key)
        if correction:
            prior = dict(photo, credits=[dict(c,author=row["author"])])
            if (row["author"] != correction["prior"] or correction["public"] != gate.digest(prior)
                    or c["author"] != correction["designated"]):
                return None
        elif c["author"] != row["author"]:
            return None
        if with_caption:
            return dict(author=c["author"], caption=row["caption"])
        return c["author"]
    except (AttributeError, OSError, KeyError, TypeError, ValueError):
        return None


def load_exclusions(path=POLICY_DIR/"stream_exclusions.json"):
    records = json.loads(path.read_bytes())
    excluded = set()
    for qid, items in records.items():
        if not re.fullmatch(r"Q[1-9]\d*", qid):
            raise ValueError("invalid exclusion school")
        for digest, item in items.items():
            if not re.fullmatch("[0-9a-f]{64}", digest):
                raise ValueError("exclusions require a full WebP digest")
            if item["reason"] not in {"wrong-school", "privacy", "credit", "duplicate", "subject"}:
                raise ValueError("invalid exclusion reason")
            if not item["evidence"].strip() or not isinstance(item["pageid"], int) or item["pageid"] <= 0:
                raise ValueError("missing exclusion evidence")
            excluded.add((qid, digest))
    return frozenset(excluded)


def preview(albums, exclusions, release):
    """Validate exact targets against a snapshot. Empty deltas yield a 404."""
    result = dict(albums)
    for qid in {q for q, _ in exclusions}:
        current = albums[qid]
        hashes = {p["hash"] for p in current["photos"]}
        remove = {h for q, h in exclusions if q == qid}
        if (current["id"] != qid or current["release"] != release
                or len(hashes) != len(current["photos"]) or not remove <= hashes):
            raise ValueError(f"unexpected stream projection for {qid}")
        keep = [p for p in current["photos"] if p["hash"] not in remove]
        if keep:
            result[qid] = dict(current, photos=keep)
        else:
            del result[qid]
    return result


def current_credits(folder):
    return reviewed_credits(folder, expected=CREDIT_PIN)


def reviewed_credits(folder, *, expected=None):
    """Private review decisions affect the public credit only. Keep both source rows."""
    path = folder/"credit-corrections.json"
    result = {}
    for row in sealed_read(path, expected):
        key = row["id"]
        if (not re.fullmatch(r"Q[1-9]\d*/[0-9a-f]{64}", key) or key in result
                or row["action"] != "designated" or row["qid"] != key.split("/")[0]):
            raise ValueError("credit scope")
        result[key] = row
    return result


def sealed_read(path, expected=None):
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if (actual != path.with_suffix(".sha256").read_text(encoding="ascii").strip()
            or (expected is not None and actual != expected)):
        raise ValueError("selection drift")
    return json.loads(data)
