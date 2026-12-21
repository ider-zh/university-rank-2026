"""Small JSON metadata batches with bounded one-level category expansion."""

import json
import re

from .fetch import API, WIKI, save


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
            if p.get("imageinfo") and p["title"] not in seen:
                result.append((p, key, label))
                seen.add(p["title"])
        return result

    def search(label, terms):
        return photos(label, generator="search", gsrnamespace=6, gsrlimit=35, gsrsearch=terms)

    def category(name):
        return photos(name, generator="categorymembers", gcmtitle=name, gcmtype="file", gcmlimit=40)

    en = names["en"]
    yield search("campus", f'"{en}" campus')
    yield photos("wiki", generator="images", titles=en, redirects=1, gimlimit=50)
    root = "Category:" + plan["categories"][0].removeprefix("Category:")
    aliases = [s for s in plan["aliases"] if s != en and len(s) >= 4]
    relevant = re.compile(
        r"campus|buildings|architecture|librar|quadrangle|gebäude|bibliothek|gebouwen", re.IGNORECASE
    )
    exclude = re.compile(
        r"protest|occupation|scans|papyri|map |people|history|logos|alumni", re.IGNORECASE
    )
    # The Commons category may use the local name even for an English article.
    roots = [root] + ["Category:" + s for s in aliases[:2] if "Category:" + s != root]
    for idx, name in enumerate(roots):
        children, _ = query(
            "subcategories", list="categorymembers", cmtitle=name, cmtype="subcat", cmlimit=100
        )
        cats = [s["title"] for s in children.get("categorymembers", [])]
        save(capture.root / "categories" / f"{qid}-{idx}.json", {"root": name, "children": cats})
        for child in [s for s in cats if relevant.search(s) and not exclude.search(s)][:4]:
            yield category(child)
        members = category(name)
        yield members
        if members or cats:
            break
    if aliases:
        yield search("alias", f'"{aliases[0]}" {plan["scenes"][0]}')
    yield search("landmarks", " OR ".join(f'"{s}"' for s in plan["landmarks"][:3]))
    yield search("scene", f'"{en}" {plan["scenes"][-1]}')
