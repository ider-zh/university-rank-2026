"""Small JSON metadata batches with bounded one-level category expansion."""

import json
import re
from collections import Counter

from .fetch import API, WIKI, save


def landmark_anchors(plan, names, categories):
    """Require Commons corroboration. Never trust a generated landmark alone."""
    predicted = {s.removeprefix("Category:").casefold() for s in plan.get("categories", [])}
    school = set(re.findall(r"\w{4,}", names["en"].casefold())) - {
        "university",
        "college",
        "institute",
        "national",
    }
    for name in categories.split("|"):
        words = set(re.findall(r"\w{4,}", name.casefold()))
        for landmark in plan.get("landmarks", []):
            match = words & set(re.findall(r"\w{4,}", landmark.casefold()))
            if len(match) >= 2 and (
                match & school or name.casefold() == landmark.casefold() in predicted
            ):
                yield name


def batches(capture, qid, names, plan, errors):
    def query(label, **params):
        try:
            url = WIKI if label == "wiki" else API
            body, key = capture.get(url, dict(action="query", format="json", maxlag=5, **params))
            result = json.loads(body)
            if "error" in result:
                code = result["error"]["code"]
                if code in ("ratelimited", "maxlag"):
                    capture.pause(url, code)
                raise RuntimeError(code)
            return result.get("query", {}), key
        except (ValueError, OSError, RuntimeError) as exc:
            errors.append(f"{label}: {type(exc).__name__} {exc}")
            return {}, None

    seen = set()
    related = Counter()
    visited = set()

    def photos(label, **params):
        data, key = query(
            label,
            prop="imageinfo",
            iiprop="url|size|mime|sha1|extmetadata|timestamp",
            iiurlwidth=1280,
            **params,
        )
        result = []
        for p in data.get("pages", {}).values():
            if not p.get("imageinfo"):
                continue
            info = p["imageinfo"][0]
            # A missing enwiki thumbnail receipt cannot shadow a captured
            # Commons URL for the same file. Never synthesize request URLs.
            identity = (p["title"], info.get("thumburl"))
            if identity not in seen:
                result.append((p, key, label))
                seen.add(identity)
                cats = info.get("extmetadata", {}).get("Categories", {}).get("value", "")
                related.update(dict.fromkeys(cats.split("|"), 1))
        return result

    def search(label, terms):
        return photos(label, generator="search", gsrnamespace=6, gsrlimit=35, gsrsearch=terms)

    def category(name):
        visited.add(name)
        return photos(name, generator="categorymembers", gcmtitle=name, gcmtype="file", gcmlimit=40)

    en = names["en"]
    yield search("campus", f'"{en}" campus')
    if not capture.commons_only:
        yield photos("wiki", generator="images", titles=en, redirects=1, gimlimit=50)
    root = "Category:" + plan["categories"][0].removeprefix("Category:")
    aliases = [s for s in plan["aliases"] if s != en and len(s) >= 4]
    relevant = re.compile(
        r"campus|buildings|architecture|librar|quadrangle|gebäude|bibliothek|gebouwen|"
        r"in snow$|botanischer garten|botanic gardens|aerial photographs",
        re.IGNORECASE,
    )
    exclude = re.compile(
        r"protest|occupation|scans|papyri|map |people|history|logos|alumni|campus safety", re.IGNORECASE
    )
    # The Commons category may use the local name even for an English article.
    roots = [root] + ["Category:" + s for s in aliases[:2] if "Category:" + s != root]
    for idx, name in enumerate(roots):
        children, _ = query(
            "subcategories", list="categorymembers", cmtitle=name, cmtype="subcat", cmlimit=100
        )
        cats = [s["title"] for s in children.get("categorymembers", [])]
        save(capture.root / "categories" / f"{qid}-{idx}.json", {"root": name, "children": cats})
        for child in [s for s in cats if relevant.search(s) and not exclude.search(s)][:6]:
            yield category(child)
        members = category(name)
        yield members
        if members or cats:
            break
    # One bounded hop through actual page categories, including campus parks
    # and short library/college names that match two planned landmark tokens.
    landmarks = [set(re.findall(r"\w{4,}", s.casefold())) for s in plan["landmarks"]]
    extra = []
    for cat, count in related.most_common():
        name = "Category:" + cat
        if (
            name in visited
            or len(cat) > 100
            or exclude.search(cat)
            or not re.search(r"science park$|college, |library$|bibliothek$|campus$", cat, re.IGNORECASE)
        ):
            continue
        words = set(re.findall(r"\w{4,}", cat.casefold()))
        if any(len(words & tokens) >= 2 for tokens in landmarks) or (
            count >= 2 and re.search(r"science park$|campus$", cat, re.IGNORECASE)
        ):
            extra.append(name)
    for name in extra[:3]:
        yield category(name)
    if aliases:
        yield search("alias", f'"{aliases[0]}" {plan["scenes"][0]}')
    yield search("landmarks", " OR ".join(f'"{s}"' for s in plan["landmarks"][:3]))
    yield search("scene", f'"{en}" {plan["scenes"][-1]}')
