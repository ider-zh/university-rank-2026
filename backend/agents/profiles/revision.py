"""Review only the exact pinned inputs from the private correction manifest."""

import hashlib
import json
import os
import re
from pathlib import Path


def corrections():
    path = os.getenv("UNIRANK_PROFILE_REVIEW")
    if not path:
        return {"edits": {}, "summaries": {}, "inputs": {}}
    payload = Path(path).read_bytes()
    if hashlib.sha256(payload).hexdigest() != os.environ["UNIRANK_PROFILE_REVIEW_SHA256"]:
        raise ValueError("review digest mismatch")
    return json.loads(payload)


def reviewed(qid, locales, changes):
    config = corrections()
    EDITS = config["edits"]
    SUMMARIES = config["summaries"]
    for lang in locales:
        pairs = EDITS.get(qid, {}).get(lang, [])
        b = locales[lang]
        if qid in SUMMARIES:
            changes.append(
                dict(
                    language=lang,
                    field="descriptionMd",
                    before=b["descriptionMd"],
                    after=SUMMARIES[qid][lang],
                )
            )
            b["descriptionMd"] = SUMMARIES[qid][lang]
        for obj, key in [(b, "descriptionMd")] + [(item, "valueMd") for item in b["infobox"]]:
            for old, new in pairs:
                if old != new and old in obj[key]:
                    obj[key] = obj[key].replace(old, new)
                    changes.append(dict(language=lang, field=obj.get("key", key), before=old, after=new))


def quote_fix(lang, page, quote, claim):
    """Recover a field only on exact, unique key/value correspondence in a pinned revision."""
    if len(quote.strip()) >= 4 and not re.search(r'"(?:key|value_md)"|^"[^"]+",\s*"', quote):
        return quote
    fields = []
    for line in page["wikitext"].splitlines():
        line = line.strip().split("<ref", 1)[0].strip()
        hit = re.fullmatch(r"\|\s*([^|=]{1,42}?)\s*=\s*(.{1,250})", line)
        if not hit:
            continue
        from .wikitext import _clean_inline

        key = hit[1].strip()
        value = _clean_inline(hit[2]).strip()
        if not value or len(line) > 300:
            continue
        if quote.strip() == value and len(value) < 4:
            roles = {
                "accreditation": r"accredit|認証",
                "academic_staff": r"academic staff|faculty",
                "postgrad": r"postgraduat|graduate students",
                "undergrad": r"undergraduate",
                "students": r"students|enrol",
                "president": r"president|校长|校長",
                "secretary": r"书记|書記|secretary",
            }
            role = roles.get(key.lower())
            if role and value in claim and re.search(role, claim, re.I):
                fields.append(line)
        else:
            variants = [
                json.dumps({"key": key, "value_md": value}, ensure_ascii=False),
                json.dumps({"key": key, "value_md": value}, ensure_ascii=False)[1:-1],
                json.dumps(key, ensure_ascii=False) + ", " + json.dumps(value, ensure_ascii=False),
            ]
            if quote.strip() in variants and value in claim:
                fields.append(line)
    return fields[0] if len(fields) == 1 else quote


def adjacent_quote(view, quote, claim):
    """Map a serialization fragment to adjacent literal values in one view.

    Require a unique exact JSON slice, complete values, role names, and matching
    claim quantities. The caller still checks the contiguous plaintext span.
    """
    if not isinstance(quote, str) or quote.count('"value_md"') < 2:
        return quote
    roles = {
        "students": r"students|enrol",
        "undergrad": "undergrad",
        "postgrad": "postgrad",
        "doctoral": "doctoral|PhD",
        "president": "president",
        "provost": "provost",
        "rector": "rector",
        "chancellor": "chancellor",
        "vice_chancellor": r"vice[- ]chancellor",
    }
    hits = []

    def digits(s):
        return re.findall(r"\d+", s.replace(",", ""))

    width = quote.count('"value_md"')
    if width > 4:
        return quote
    for box in view.get("infoboxes", []):
        fields = box.get("fields", [])
        for pos in range(len(fields) - width + 1):
            group = fields[pos : pos + width]
            if not all(i["key"] in roles and re.search(roles[i["key"]], claim, re.I) for i in group):
                continue
            found = [re.search(roles[i["key"]], claim, re.I).start() for i in group]
            if found != sorted(set(found)):
                continue
            raw = json.dumps(group, ensure_ascii=False, sort_keys=True)[1:-1]
            if quote.strip() not in raw:
                continue
            values = [i["value_md"] for i in group]
            if not all(len(v) >= 4 and json.dumps(v, ensure_ascii=False) in quote for v in values):
                continue
            if any(not digits(v) and v not in claim for v in values):
                continue
            joined = "\n".join(values)
            if len(joined) > 300 or set(digits(claim)) != set(digits(joined)):
                continue
            # Require each role's value in order, without swapping numbers.
            cursor = 0
            for v in values:
                needle = v.split(" (")[0]
                idx = claim.find(needle, cursor)
                if idx < 0:
                    break
                cursor = idx + len(needle)
            else:
                hits.append(joined)
    return hits[0] if len(hits) == 1 else quote


def clean_primary(answer):
    desc = answer.get("description_md", "")
    pairs = [
        ("According to the National Science Foundation, the university spent", "The university spent"),
        ("According to the National Science Foundation, it received", "It received"),
        (
            "According to the National Science Foundation, UC Santa Barbara spent",
            "UC Santa Barbara spent",
        ),
        (" is described in the source as founded in ", " was founded in "),
        (" is described in the source as ", " is "),
        (" named in the source include ", " include "),
        ("Its published website address and endowment figure are not given in the source text.", ""),
        (
            "; the infobox records 22,544 undergraduates and 8,625 postgraduate students for fall 2025",
            ". In fall 2025 there were 22,544 undergraduates and 8,625 postgraduate students",
        ),
    ]
    changes = []
    for find, replace in pairs:
        if find in desc:
            changes.append(dict(language="en", field="descriptionMd", before=find, after=replace))
            desc = desc.replace(find, replace)
    return desc.strip(), changes
