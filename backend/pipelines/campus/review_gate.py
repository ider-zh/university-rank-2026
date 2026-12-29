"""Review evidence used by the offline preview and the incremental publisher."""
import hashlib
import html
import json
import re
import unicodedata
from collections import defaultdict
from .config import POLICY_DIR
from urllib.parse import unquote, urlsplit


def policy(name):
    return json.loads((POLICY_DIR/name).read_bytes())


ALIASES = policy("stream_names.json")
BLOCKS = policy("stream_blocks.json")
EVIDENCE = policy("stream_evidence.json")
INDIVIDUAL = policy("stream_individual.json")
SUPPLEMENTAL = policy("stream_supplement.json")
REPLACEMENTS = policy("stream_replacements.json")
RECHECKS = policy("stream_rechecks.json")
GROUPS = policy("stream_reviewed_groups.json")
GROUP_BY_KEY = {key: group for group in GROUPS.values() for key in group["items"]}
GROUP_PROOFS = {key: group["items"][key]["proof"] for key, group in GROUP_BY_KEY.items()}
if (set(GROUPS) != {"stg", "morning18"} or len(GROUP_BY_KEY) != 19
        or len(GROUPS["stg"]["items"]) != 1 or len(GROUPS["morning18"]["items"]) != 18
        or GROUP_BY_KEY.keys() & (INDIVIDUAL.keys() | SUPPLEMENTAL.keys() | REPLACEMENTS.keys())):
    raise ValueError("invalid reviewed group policy")
PROTECTED_BATCH = "6ee59d57626e09ce49aa7bc2aadeb57ecb0cfce30963f306725ffefcbe773184"
SUPPLEMENT_BATCH = "246306e161b5c22f9f09874d1be577d847dba7e99c435dc9ca28292ccadd3cdc"


PLACEMENT = {'Q659706/8072032617bd5e0f4c382de48b1b1639e83d9ef37662550d24c06d15f1dafa8d': 'b5a966475f24275c81d37338fea744f1caba41d54c5e9c2affb0794eedbc8a13'}
PLACEMENT_BATCH = '99c43b5f210d5f767c969eded777324908642634be6f84018a00af5d5c7592c3'
PLACEMENT_DECISION = "e098790455c96d11c12af3011d12eeebd1bdec087f3b199fe2782f624aef0b73"


def special_batch(key):
    if key in GROUP_BY_KEY:
        return GROUP_BY_KEY[key]["batch"]
    if key in PLACEMENT:
        return PLACEMENT_BATCH
    if key in INDIVIDUAL:
        return PROTECTED_BATCH
    if key in SUPPLEMENTAL:
        return SUPPLEMENT_BATCH
    return None


LIMIT = 10
CONTACT = re.compile(
    r"@|mailto:|(?:(?:e-?)?mail|tel|phone|fax|contact)\s*[:：]|\b(?:at|dot)\s*\]\s*"
    r"|\b\S+\s+\(at\)\s+\S+|(?<!\d)\+?\d(?:[\s.()-]*\d){8,}(?!\d)|联系方式|电话|邮箱", re.I)
PEOPLE = re.compile(
    r"\b(?:people|men|women|man|woman|person|portrait|crowds?|students?|pedestrians?|"
    r"speakers?|players?|audience|athletes?|participants?|group|selfie|children|boys?|girls?)\b"
    r"|行人|人群|人物|合影|学生|男子|女子|人像|游客|路人|一人|几人|两人|人々|歩行者", re.I)
OFF_TOPIC = re.compile(
    r"\b(?:poster|protest|rally|ceremony|logo|map|diagram|illustration|lecture event|"
    r"conference|competition|demolition|patients?|portrait|parade|match|graduation|concert|"
    r"advertisement|statue|sculpture|performance|military|podium|award|festival)\b", re.I)
UNSAFE_CAPTION = re.compile(
    r"https?://|www\.|[<>]|\.webp\b|wikimedia|wikipedia|creative commons|pending.review|"
    r"待审|待核|来源[:：]|机器翻译|出典[:：]|機械翻訳|(?:^|\s)Q\d{3,}\b", re.I)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


if digest(GROUPS) != "b9083573dda39f38f7c6c9fd54f32a403320786baa4c14d531772dd535a40c11":
    raise ValueError("reviewed group policy drift")


def plain(value):
    return " ".join(html.unescape(re.sub("<[^>]*>", " ", value)).split())


def norm(value):
    # Preserve diacritics and complete words, including the location qualifier.
    text = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def source_key(url):
    return unicodedata.normalize("NFC", unquote(urlsplit(url).path).replace("_", " ")).casefold()


class Schools:
    def __init__(self, names):
        self.names = names
        self.owners = defaultdict(set)
        self.labels = {}
        for q, row in names.items():
            values = [row.get("en"), row.get("zh"), *ALIASES.get(q, [])]
            self.labels[q] = [norm(s) for s in values if s]
            for s in self.labels[q]:
                self.owners[s].add(q)

    def match(self, q, a, meta, *, manual=False):
        parts = [a["title"], meta("ImageDescription"), *meta("Categories").split("|")]
        fields = [" "+norm(p)+" " for p in parts if p]
        text = " ".join(fields)
        # A full name may be shared or embedded in the name of another school.
        conflicts = {
            "Q4568903": r"north park|maryland|college park",
            "Q1927705": r"dublin|pune|cambridge|oxford|toronto",
            "Q1311379": r"carmarthen|wales|trinity university college",
            "Q5698693": r"universität heidelberg|heidelberg university library|germany|altstadt",
            "Q151510": r"\bohio\b|\btiffin\b",
            "Q16955": r"national tsing hua|hsinchu|國立清華大學",
            "Q49088": r"british columbia|district of columbia|paraguay",
            "Q336264": r"kyoto (city )?university of (the )?arts|京都芸術大学|京都市立芸術大学",
            "Q1549932": r"punjab colleges?|allama iqbal town",
            "Q3075124": r"nottingham trent|brackenhurst|clifton campus",
            "Q1420038": r"belfast|northern ireland",
            "Q2413375": r"hong kong|ho man tin|jockey club campus",
        }
        if q in conflicts and re.search(conflicts[q], text):
            if manual:
                raise ValueError("school conflict")
            return None
        if q == "Q151510" and re.search(r"\b(neuenheimer feld|heidelberger altstadt|campus altstadt|seminarstraße)\b", text):
            for label in ("heidelberg university", "ruperto carola"):
                if " "+label+" " in text:
                    return label
        for label in self.labels.get(q, []):
            if self.owners[label] != {q}:
                continue
            cjk = bool(re.search(r"[\u3400-\u9fff가-힣]", label))
            if (len(label) < 4 if cjk else (len(label) < 8 or " " not in label)):
                continue
            if label.endswith(" university") and label+" of " in text:
                continue
            if any(" "+label+" " in field for field in fields):
                return label
        return None


def caption_ok(cap, *, reviewed_facility=False):
    if not isinstance(cap, dict) or set(cap) != {"zh", "en", "ja"}:
        return False
    for s in cap.values():
        if (not isinstance(s, str) or not s.strip() or len(s) > 400 or
                CONTACT.search(s) or UNSAFE_CAPTION.search(s) or
                (PEOPLE.search(s) and not reviewed_facility)):
            return False
    return (bool(re.search(r"[\u3400-\u9fff]", cap["zh"]))
            and bool(re.search("[a-zA-Z]", cap["en"]))
            and bool(re.search(r"[ぁ-ヿ\u3400-\u9fff]", cap["ja"])))


def credit(a, designated=None):
    author, preferred = a["author"].strip(), a["credit"].strip()
    if not all((author, preferred)):
        raise ValueError("credit")
    # The digits in this account are the decimal places of pi. Its Artist
    # link and source page are pinned in the signed review, never guessed.
    if (a.get("qid") == "Q624560" and a.get("hash") ==
            "cdf37c7193d1105bb161982f7709c0b68400c77253213a8d84e820cae405c8ce"
            and author == preferred == "Pi.1415926535" and designated is None):
        return author
    # The approved option is a literal author name. Keep the entire upstream
    # template in the source record. Do not infer names from arbitrary prose.
    if (designated and author == preferred and a.get("qid") == "Q1209733"
            and digest(author) == "6b71d46a37adc00b00487953f4c629ac7fcbfe4f0f724cc07a094ae524a5d993"
            and author.startswith("This Photo was taken by "+designated+" . Feel free")):
        return designated
    if any(CONTACT.search(x) or re.search(r"[<>]|https?://|unknown|anonymous|assumed", x, re.I)
           or len(x) > 200 for x in (author, preferred)):
        raise ValueError("credit")
    if designated is not None:
        if (author == preferred and re.fullmatch(r"[\w-]+", designated)
                and re.fullmatch(re.escape(designated)+r" \( talk(?: · contribs)? \)(?: \( Uploads \))?", author)):
            return designated
        if designated not in preferred.split(" or alternatively "):
            raise ValueError("designated credit")
        return designated
    return preferred if author == preferred else preferred+" · "+author


def reviewed_credit(a, page, supplement):
    designated = supplement.get("designated") if supplement else None
    if supplement and "permissionLine" in supplement:
        credit(a)
        meta = page["imageinfo"][0]["extmetadata"]
        line = supplement["permissionLine"]
        if (a["qid"] != "Q659706" or a["pageid"] != 615353
                or line != "© Jeremy Atherton, 2006"
                or plain(meta["Permission"]["value"]) !=
                "Permission is granted for reuse under the terms of the below licence. "
                "The required attribution is: © Jeremy Atherton, 2006. Derivative works must use the same licence"):
            raise ValueError("permission credit")
        return credit(dict(author=line, credit=line))
    if not supplement or "photographer" not in supplement:
        return credit(a, designated)
    names = {
        "27e5ebc591f9ce6328c997adab100eae2458e7eb63b4c62b184d9eb0b67ebce6": "Beatriz Ferraz/Secom UnB",
        "2c2bde32f9262f23b79bc2d9889d3bf2da01d755b123f1e0b4af4711d7fb98e7": "Beto Monteiro",
        "2fe712db637d7a1cd3850eddd2afb21f59e50dca6ccfa7c86543c14e4d02086f": "Beto Monteiro/Secom UnB",
    }
    photographer = supplement["photographer"]
    org = credit(a, designated)
    meta = page["imageinfo"][0]["extmetadata"]
    desc = plain(meta["ImageDescription"]["value"])
    if (a["qid"] != "Q1330634" or not photographer or names.get(a["hash"]) != photographer
            or org != "Universidade de Brasília from Brasília, Brasil"
            or not re.search(r"Foto: " + re.escape(photographer) + r"(?=\.| 25 de Abril de 2011|$)",
                             re.sub(r"\s*/\s*", "/", desc))):
        raise ValueError("photographer")
    return photographer+" · "+org


def review_provenance(extra):
    """Bind the actual reviews separately from earlier holds and supporting documents."""
    chain = extra["provenance"]
    if (not {"prior", "first", "second", "intake"} <= chain.keys()
            or [chain[k]["record"] for k in ("first", "second")] != extra["votes"]
            or len(set(extra["votes"])) != 2
            or any(set(row) != {"record", "file", "line"} or
                   not all(re.fullmatch("[0-9a-f]{64}", x) for x in row.values())
                   for row in chain.values())):
        raise ValueError("review provenance")
    return chain


def verify(a, page, vision, schools, caption, supplement=None):
    q, h = a["qid"], a["hash"]
    if h in BLOCKS.get(q, {}):
        raise ValueError("blocked")
    flags = set()
    fingerprints = dict(recordSha256=digest(a), pageSha256=digest(page), visionSha256=digest(vision))
    if supplement is not None:
        flags = set(supplement["flags"])
        if (supplement["id"] != q+"/"+h or not supplement["evidence"].strip()
                or supplement["captionSha256"] != digest(caption)
                or supplement["school"] != schools.names[q]["en"]
                or not flags <= {"caption", "person", "subject", "affiliation", "peer", "separator"}
                or any(supplement[k] != v for k, v in fingerprints.items())):
            raise ValueError("supplement drift")
    if not caption_ok(caption, reviewed_facility="caption" in flags):
        raise ValueError("caption")
    if not all(re.fullmatch("[0-9a-f]{64}", a[k]) for k in ("hash", "rawHash", "vision", "metadataKey")):
        raise ValueError("hash")
    info = page["imageinfo"][0]
    def meta(k):
        return plain(info["extmetadata"].get(k, {}).get("value", ""))
    if (a["pageid"] != page["pageid"] or a["title"] != page["title"] or
            not a["source"].startswith("https://commons.wikimedia.org/wiki/File:") or
            not a["original"].startswith("https://upload.wikimedia.org/") or
            info["descriptionurl"] != a["source"] or info["url"] != a["original"] or
            info["sha1"] != a["sha1"] or info["thumburl"] != a["download"]):
        raise ValueError("source")
    if meta("Artist") != a["author"] or (meta("Attribution") or a["author"]) != a["credit"]:
        raise ValueError("credit")
    if a["author"] == "Pi.1415926535" and 'href="//commons.wikimedia.org/wiki/User:Pi.1415926535"' not in info["extmetadata"]["Artist"]["value"]:
        raise ValueError("credit")
    reviewed_credit(a, page, supplement)
    if meta("Restrictions") or meta("LicenseUrl") != a["licenseUrl"] or meta("LicenseShortName") != a["license"]:
        raise ValueError("license")
    lic = a["license"].lower()
    if lic == "cc0":
        path = "publicdomain/zero/1.0"
    elif re.fullmatch(r"cc by(-sa)? (2\.0|2\.5|3\.0|4\.0)", lic):
        path = "licenses/"+lic[3:].replace(" ", "/")
    else:
        raise ValueError("license")
    if not re.fullmatch(r"https?://creativecommons\.org/"+re.escape(path)+r"(/deed\.[a-z-]+|/)?", a["licenseUrl"]):
        raise ValueError("license")
    if vision.get("image") is not True or not all(vision.get(k) for k in ("zh", "en", "ja")):
        raise ValueError("vision")
    if any(vision[k] < n for k, n in (("theme",16), ("technical",14), ("composition",8))):
        raise ValueError("score")
    screen = " ".join([a["title"], vision["zh"], vision["en"], vision["ja"]])
    # Commons titles may contain a Flickr identifier, date or camera sequence.
    # Only the bare digit test is omitted for filenames, never for credit text.
    title = a["title"]
    if "separator" in flags and (q, title) in {
            ("Q499911", "File:Campus Luigi Einaudi @ Università degli Studi di Torino @ Turin (49195208386).jpg"),
            ("Q1064071", "File:Stage @ Indonesian Garden, Charles Darwin University.jpg")}:
        title = title.replace(" @ ", " ")
    if CONTACT.search(" ".join(vision[k] for k in ("zh", "en", "ja"))) or re.search(
            r"@|mailto:|(?:phone|mail|tel|fax|contact)\s*[:：]|\+\d{1,3}[- ]", title, re.I):
        raise ValueError("privacy")
    evidence = EVIDENCE.get(q+"/"+h)
    if evidence and not all(evidence[k] == v for k, v in fingerprints.items()):
        raise ValueError("evidence drift")
    exception = evidence["reason"] if evidence else None
    if PEOPLE.search(screen) and exception != "person" and "person" not in flags:
        raise ValueError("person")
    if OFF_TOPIC.search(screen+" "+caption["en"]) and exception != "subject" and "subject" not in flags:
        raise ValueError("subject")
    if min(a["width"], a["height"]) < 400 or max(a["width"], a["height"]) < 800:
        raise ValueError("size")
    if a["distance"] <= 6:
        raise ValueError("near")
    label = schools.match(q, a, meta, manual="affiliation" in flags)
    if exception == "short":
        name = schools.names[q]["en"]
        if (name in meta("Categories").split("|") and name in a["title"] and
                name+" Karlsplatz Campus" in meta("ImageDescription") and "building AS" in a["title"]):
            label = norm(name)
    if not label and "affiliation" in flags:
        anchors = supplement["anchors"]
        fields = {"category": meta("Categories").split("|"),
                  "title": [a["title"]], "description": [meta("ImageDescription")]}
        if (q in {"Q151510", "Q5698693"} or len(anchors) < 2
                or not all(s.strip() and s in fields[k] for k, s in anchors.items())):
            raise ValueError("affiliation evidence")
        label = norm(schools.names[q]["en"])
    if not label:
        raise ValueError("affiliation")
    if supplement is not None:
        fingerprints["supplement"] = supplement
        if "provenance" in supplement:
            evidence = {"legacy": evidence, "provenance": review_provenance(supplement)}
    return dict(**fingerprints, pageid=a["pageid"], label=label, caption=caption,
                evidenceSha256=digest(evidence))


def receipts(folder, ranks):
    """A complete partition replaces its first pass. Never union conflicting votes."""
    result = {}
    for index, (start, end) in enumerate(((1,350), (351,555), (556,760), (761,1000)), 1):
        reviewer = f"review-{index}"
        path = folder/(reviewer+".jsonl")
        if not path.exists():
            path = folder/(reviewer+"-first.jsonl")
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            row = json.loads(line)
            key = row["id"]
            q = key.split("/")[0]
            if (not re.fullmatch(r"Q[1-9]\d*/[0-9a-f]{64}", key) or key in result or
                    not start <= ranks[q] <= end or row["reviewer"] != reviewer or
                    row["decision"] not in {"approve", "hold", "reject"} or
                    not isinstance(row["evidence"], str) or not row["evidence"].strip()):
                raise ValueError(f"invalid or duplicate review: {path.name}")
            result[key] = row
    return result


def individually_reviewed(key, proof, enabled):
    """A held school stays closed. Both the reviewed proof and a live grant are mandatory."""
    expected = INDIVIDUAL.get(key) or SUPPLEMENTAL.get(key) or PLACEMENT.get(key) or GROUP_PROOFS.get(key)
    return (expected is not None and proof is not None and key in enabled
            and digest(proof) == expected == digest(enabled[key]))


def compile_batch(sources, votes, confirmations, selected, schools, before, holds, excluded,
                  ranking_sha, release, denied=(), individual=None):
    """Select exact double-reviewed keys. No implicit substitutions or rolling top-ups."""
    batch = dict(release=release, rankingSha256=ranking_sha, before={}, items={})
    seen = set()
    for key in selected:
        vote, confirm = votes[key], confirmations[key]
        q, h = key.split("/")
        if (not re.fullmatch(r"Q[1-9]\d*/[0-9a-f]{64}", key) or key in denied
                or (q, h) in excluded or key in batch["items"]
                or (q in holds and key not in INDIVIDUAL)):
            raise ValueError("scope")
        if (vote["id"] != key or confirm["id"] != key
                or vote["decision"] != "approve" or confirm["decision"] != "approve"
                or vote["caption"] != confirm["caption"] or not vote["evidence"].strip()
                or not confirm["evidence"].strip() or not vote["reviewer"].strip()
                or not confirm["reviewer"].strip() or confirm["reviewer"] == vote["reviewer"]):
            raise ValueError("review")
        src = sources[key]
        a = src["a"]
        if a["qid"] != q or a["hash"] != h or h in before[q]:
            raise ValueError("identity")
        extra = src.get("supplement")
        if extra is not None and (extra["votes"] != [digest(vote), digest(confirm)]
                                  or extra["evidence"] != confirm["evidence"]):
            raise ValueError("review evidence")
        rec = verify(a, src["page"], src["v"], schools, vote["caption"], extra)
        if (q in holds or special_batch(key)) and not individually_reviewed(key, rec, individual or {}):
            raise ValueError("individual grant")
        peers = src.get("flaggedPeers", [])
        checked = extra if extra and "peer" in extra["flags"] else EVIDENCE.get(key, {})
        if peers and set(peers) != set(checked.get("peers", [])):
            raise ValueError("peer review")
        ids = {("hash", h), ("raw", a["rawHash"]), ("page", a["pageid"]),
               ("source", source_key(a["source"])), ("sha1", a["sha1"])}
        if seen & ids:
            raise ValueError("duplicate")
        seen.update(ids)
        batch["before"][q] = sorted(before[q])
        batch["items"][key] = dict(proof=rec, votes=[digest(vote), digest(confirm)])
    for q in batch["before"]:
        if len(before[q])+sum(k.startswith(q+"/") for k in batch["items"]) > LIMIT:
            raise ValueError("limit")
    return batch


def active_batch(path):
    """A reviewed release is pinned independently of the mutable selection file."""
    pin = path.with_suffix(".sha256")
    data = path.read_bytes()
    if not pin.exists():
        raise ValueError("unsealed selection")
    if pin.read_text(encoding="ascii").strip() != hashlib.sha256(data).hexdigest():
        raise ValueError("selection drift")
    batch = json.loads(data)
    check_replacements(batch)
    return batch


def check_replacements(batch):
    expected = {REPLACEMENTS[k]["batch"] for k in batch["items"] if k in REPLACEMENTS}
    expected.update(GROUP_BY_KEY[k]["batch"] for k in batch["items"] if k in GROUP_BY_KEY)
    if expected and expected != {digest(batch)}:
        raise ValueError("superseded selection")


def confirmed_edit(folder, key, proof, batch):
    """An original review of an earlier caption cannot authorize revised text."""
    if key not in RECHECKS:
        return
    if folder is None:
        raise ValueError("missing caption confirmation")
    path = folder/"rechecks"/(key+".json")
    buf = path.read_bytes()
    if path.with_suffix(".sha256").read_text().strip() != hashlib.sha256(buf).hexdigest():
        raise ValueError("caption confirmation drift")
    rec = json.loads(buf)
    prior = RECHECKS[key]
    if (rec["id"] != key or rec["batchSha256"] != digest(batch)
            or digest(rec["originalFirst"]) != prior["first"]
            or digest(rec["originalSecond"]) != prior["second"]
            or digest(rec["originalFirst"]["caption"]) != prior["original"]):
        raise ValueError("caption history drift")
    one, two = rec["decisions"]
    if (digest(rec["decisions"]) != prior["decisions"]
            or one["reviewer"] != prior["reviewer"] or not two["reviewer"].strip()
            or one["reviewer"] == two["reviewer"] or any(
                v["id"] != key or v["decision"] != "approve" or not v["reviewedAt"]
                or not v["evidence"].strip() or v["caption"] != proof["caption"]
                for v in (one,two))):
        raise ValueError("caption review drift")
    authority = rec["publication"]
    if (authority["action"] != "publish" or not re.fullmatch("msg_[0-9a-f]+",authority["authority"])
            or authority["batchSha256"] != rec["batchSha256"]
            or authority["items"][key] != digest(rec["decisions"])):
        raise ValueError("caption release missing")


def remaining(batch, inventory, ranking_sha, release, *, folder=None, published=()):
    from .visibility import DISPLAY
    check_replacements(batch)
    if batch["release"] != release or batch["rankingSha256"] != ranking_sha:
        raise ValueError("ranking drift")
    approved = defaultdict(set)
    special = {special_batch(k) for k in batch["items"] if special_batch(k)}
    grants = {}
    if special:
        from .visibility import authorized_grants
        if folder is None or special != {digest(batch)}:
            raise ValueError("individual batch")
        grants = authorized_grants(folder, release)
    for key, item in batch["items"].items():
        q, h = key.split("/")
        if (not re.fullmatch(r"Q[1-9]\d*/[0-9a-f]{64}", key)
                or len(set(item["votes"])) != 2 or len(item["votes"]) != 2
                or not all(re.fullmatch("[0-9a-f]{64}", v) for v in item["votes"])):
            raise ValueError("invalid batch")
        approved[q].add(h)
        extra = item["proof"].get("supplement")
        if extra is not None and (extra["id"] != key or extra["votes"] != item["votes"]):
            raise ValueError("review drift")
    if set(approved) != set(batch["before"]):
        raise ValueError("scope drift")
    result = {}
    for q, hashes in approved.items():
        before = set(batch["before"][q])
        current = inventory.get(q, set())
        if (before & hashes or len(before | hashes) > LIMIT or
                not before <= current <= (before | hashes)):
            raise ValueError("album drift")
        for h in hashes-current:
            key = q+"/"+h
            if key in DISPLAY:
                if h not in published:
                    raise ValueError("missing archived display record")
                # A completed manual selection cannot re-add withdrawn work.
                continue
            if h in published and key in GROUP_BY_KEY:
                # An individually revoked row stays archived. Its neighbours
                # must remain independently eligible for refresh.
                continue
            confirmed_edit(folder, key, batch["items"][key]["proof"], batch)
            if special_batch(key) and not individually_reviewed(key, batch["items"][key]["proof"], grants):
                raise ValueError("missing activation")
            result[key] = batch["items"][key]["proof"]
    return result
