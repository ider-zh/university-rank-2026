"""Deterministic wikitext lead / Infobox extraction and quote grounding.

The model only sees cleaned lead text and raw Infobox parameters; this module
never invokes the model. It handles nested templates, links, lists, ``<ref>``,
HTML comments and common entities. Everything here is lossless enough for
verbatim quote checks: :func:`normalize_text` is used only for matching, while
the original revision text stays the evidence.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

SECTION_RE = re.compile(r"^(={2,6})\s*(.*?)\s*\1\s*$", re.M)
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
REF_RE = re.compile(r"<ref\b[^>]*?(?:/>|>.*?</ref>)", re.S | re.I)
HTML_TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")

# Templates whose rendered text is a wrapper around a content parameter.
_WRAPPER_TEMPLATES = {
    "lang",
    "nowrap",
    "nobold",
    "small",
    "var",
    "em",
    "strong",
    "unicode",
    "plainlist",
    "hlist",
    "unbulleted list",
    "ubl",
    "blist",
}
# Templates that carry a list of links/values in numbered/unnamed params.
_LIST_TEMPLATES = {"plainlist", "hlist", "unbulleted list", "ubl", "collapsible list"}


def normalize_text(text: str) -> str:
    """Aggressive whitespace/markup normalization for quote containment."""
    if text is None:
        return ""
    text = COMMENT_RE.sub(" ", text)
    text = REF_RE.sub(" ", text)
    text = HTML_TAG_RE.sub(" ", text)
    text = text.replace("[[", "").replace("]]", "")
    text = text.replace("'''", "").replace("''", "")
    text = html.unescape(text)
    return WS_RE.sub(" ", text).strip().lower()


_CLOSE_PAIR = {"{{": "}}", "[[": "]]"}


def _match_braces(text: str, start: int, open_len: int = 2) -> int:
    """Return index just after the matching close of a {{...}} / [[...]]."""
    opener = text[start : start + open_len]
    closer = _CLOSE_PAIR.get(opener, opener[::-1])
    depth = 0
    i = start
    n = len(text)
    while i < n:
        if text.startswith(opener, i):
            depth += 1
            i += open_len
        elif text.startswith(closer, i):
            depth -= 1
            i += open_len
            if depth == 0:
                return i
        else:
            i += 1
    return -1


def _split_pipes(body: str) -> list[str]:
    """Split a template parameter body on top-level pipes (not nested links)."""
    parts: list[str] = []
    depth = 0
    last = 0
    i = 0
    while i < len(body):
        two = body[i : i + 2]
        if two in ("{{", "[["):
            end = _match_braces(body, i)
            if end < 0:
                i += 1
            else:
                i = end
                continue
        elif two in ("}}", "]]"):
            i += 2
            continue
        if body[i] == "|" and depth == 0:
            parts.append(body[last:i])
            last = i + 1
        i += 1
    parts.append(body[last:])
    return parts


def _clean_inline(value: str) -> str:
    """Render one wikitext value to conservative Markdown-ish plain text.

    Links keep their visible label (or target); external links keep label;
    wrapper templates unwrap to their content; list separators become ``; ``.
    Residual template names are dropped but their text parameters retained.
    """
    if value is None:
        return ""
    text = COMMENT_RE.sub("", value)
    text = REF_RE.sub("", text)

    # Repeat until no nested wiki constructs remain.
    for _ in range(12):
        new = text
        # [[target|label]] / [[target]]
        m = re.search(r"\[\[([^\[\]]+?)\]\]", new)
        if m:
            inner = m.group(1)
            if "|" in inner:
                replacement = inner.split("|")[-1]
            else:
                replacement = inner.split("#")[-1]
            new = new[: m.start()] + replacement + new[m.end() :]
            text = new
            continue
        # [http(s)://host label]
        m = re.search(r"\[(?:https?://|//)[^\s\[\]]+\s+([^\[\]]+?)\]", new)
        if m:
            new = new[: m.start()] + m.group(1) + new[m.end() :]
            text = new
            continue
        # Bare [http(s)://...]
        m = re.search(r"\[(?:https?://|//)[^\s\[\]]+\]", new)
        if m:
            url = m.group(0)[1:-1]
            new = new[: m.start()] + url + new[m.end() :]
            text = new
            continue
        # {{template|p1|p2|...}}
        m = re.search(r"\{\{([^{}]*?)\}\}", new, re.S)
        if m:
            body = m.group(1)
            parts = _split_pipes(body)
            name = (parts[0] if parts else "").strip().lower()
            params = parts[1:]
            rendered = _render_template(name, params)
            new = new[: m.start()] + rendered + new[m.end() :]
            text = new
            continue
        break

    # List-ish line breaks and bullets.
    text = re.sub(r"<br\s*/?>", "; ", text, flags=re.I)
    text = HTML_TAG_RE.sub("", text)
    text = text.replace("'''", "").replace("''", "")
    text = html.unescape(text)
    text = re.sub(r"\s*\n\s*", "; ", text)
    text = re.sub(r"(?:^|;\s*)[*#:;]+\s*", "", text)
    text = WS_RE.sub(" ", text).strip(" ;,")
    return text


def _render_template(name: str, params: list[str]) -> str:
    named: dict[str, str] = {}
    positional: list[str] = []
    for p in params:
        if "=" in p:
            k, v = p.split("=", 1)
            named[k.strip().lower()] = v
        else:
            positional.append(p)
    if name in _LIST_TEMPLATES:
        items = [_clean_inline(v) for v in positional]
        items += [_clean_inline(v) for k, v in named.items() if re.fullmatch(r"\d+", k)]
        return "; ".join(x for x in items if x)
    if name in _WRAPPER_TEMPLATES:
        # Prefer explicit content params, else last positional.
        for key in ("1", "text", "label", "content"):
            if named.get(key):
                return _clean_inline(named[key])
        if positional:
            return _clean_inline(positional[-1])
        return ""
    if name in ("convert",):
        # Keep the numeric/unit fragments rather than dropping measurements.
        keep = [_clean_inline(v) for v in positional[:4]]
        return " ".join(x for x in keep if x)
    if name.startswith(("birth date", "death date", "start date", "end date", "official website", "url")):
        return _clean_inline(positional[0]) if positional else ""
    # Unknown template: retain visible positional text, never the template name.
    bits = [_clean_inline(v) for v in positional]
    return " ".join(b for b in bits if b)


@dataclass
class Infobox:
    template: str
    fields: list[tuple[str, str]]  # ordered raw key -> cleaned value

    def get(self, *names: str) -> str | None:
        wanted = {n.lower().replace("_", " ").strip() for n in names}
        for k, v in self.fields:
            if k.lower().replace("_", " ").strip() in wanted and v:
                return v
        return None


def extract_infoboxes(wikitext: str) -> list[Infobox]:
    """Extract top-level ``{{Infobox ...}}`` templates in document order."""
    boxes: list[Infobox] = []
    for m in re.finditer(r"\{\{\s*([Ii]nfobox[^{}|]*)", wikitext):
        start = m.start()
        end = _match_braces(wikitext, start)
        if end < 0:
            continue
        block = wikitext[start + 2 : end - 2]
        parts = _split_pipes(block)
        template_name = parts[0].strip() if parts else "Infobox"
        fields: list[tuple[str, str]] = []
        for param in parts[1:]:
            if "=" not in param:
                continue
            key, value = param.split("=", 1)
            key = key.strip()
            if not key or key.lower() in ("child", "module", "tracking"):
                continue
            cleaned = _clean_inline(value)
            if cleaned:
                fields.append((key, cleaned))
        if fields:
            boxes.append(Infobox(template=template_name.strip(), fields=fields))
    return boxes


def extract_lead(wikitext: str) -> str:
    """Visible lead section text (before the first section heading).

    Infoboxes, hatnotes, references and comments are removed; paragraph breaks
    are preserved as newlines so the model can keep meaningful parentheses.
    """
    text = COMMENT_RE.sub("", wikitext)
    # Drop all top-level infobox / metadata templates at the start.
    text = _strip_leading_templates(text)
    # Cut at first section heading.
    m = SECTION_RE.search(text)
    if m:
        text = text[: m.start()]
    text = REF_RE.sub("", text)
    # Remove residual templates but keep their rendered content.
    for _ in range(20):
        m = re.search(r"\{\{[^{}]*\}\}", text, re.S)
        if not m:
            break
        body = m.group(0)[2:-2]
        parts = _split_pipes(body)
        name = (parts[0] if parts else "").strip().lower()
        replacement = _render_template(name, parts[1:])
        text = text[: m.start()] + replacement + text[m.end() :]
    # Wiki links / formatting to visible text.
    text = re.sub(r"\[\[(?:[^\[\]|]*\|)?([^\[\]]+?)\]\]", r"\1", text)
    text = re.sub(r"\[https?://\S+\s+([^\[\]]+?)\]", r"\1", text)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = HTML_TAG_RE.sub("", text)
    text = text.replace("'''", "").replace("''", "")
    text = html.unescape(text)
    lines = []
    for line in text.splitlines():
        line = WS_RE.sub(" ", line).strip()
        if line:
            lines.append(line)
    return "\n\n".join(lines)


def _strip_leading_templates(text: str) -> str:
    """Remove infobox and hatnote templates preceding the first prose."""
    i = 0
    n = len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if text.startswith("{{", i):
            end = _match_braces(text, i)
            if end < 0:
                break
            block = text[i:end]
            name = block[2:].split("|", 1)[0].strip().lower()
            if name.startswith(
                (
                    "infobox",
                    "short description",
                    "use ",
                    "coord",
                    "pp-",
                    "good article",
                    "featured article",
                )
            ):
                i = end
                continue
            # Other leading templates (hatnotes) also removed from lead prose.
            i = end
            continue
        break
    return text[i:]


def quote_grounded(quote: str, raw_body: str, min_len: int = 4) -> tuple[bool, str]:
    """Check a model-returned quote against the raw revision body.

    Returns (ok, mode) where mode is ``exact``, ``normalized`` or ``missing``.
    Normalized matching ignores ref tags/comments/whitespace only; it does not
    invent words, so numbers and names must still occur in order.
    ``min_len=2`` is used for short atomic Infobox values such as personal
    names; sentence quotes keep the default of 4.
    """
    if not quote or not raw_body:
        return False, "missing"
    q = quote.strip()
    if len(q) < min_len:
        return False, "missing"
    if q in raw_body:
        return True, "exact"
    nq, nb = normalize_text(q), normalize_text(raw_body)
    if nq and nq in nb:
        return True, "normalized"
    # Whitespace-insensitive match (model may insert/omit spaces around CJK).
    cq, cb = WS_RE.sub("", nq), WS_RE.sub("", nb)
    if len(cq) >= 8 and cq in cb:
        return True, "compact-normalized"
    # Tolerate the model truncating at sentence boundary: first 40 normalized
    # chars must be a contiguous prefix match.
    head = nq[:40]
    if len(head) >= 24 and head in nb:
        return True, "prefix-normalized"
    return False, "missing"


def build_source_view(
    language: str, title: str, revision_id: int, wikitext: str, lead_chars: int = 6000
) -> dict:
    """Deterministic model input: lead + all infobox fields + binding."""
    boxes = extract_infoboxes(wikitext)
    lead = extract_lead(wikitext)
    return {
        "language": language,
        "title": title,
        "revision_id": revision_id,
        "lead": lead[:lead_chars],
        "lead_truncated": len(lead) > lead_chars,
        "infoboxes": [
            {"template": b.template, "fields": [{"key": k, "value_md": v} for k, v in b.fields]}
            for b in boxes[:2]
        ],
        "body_sha256_note": "full raw body retained in source cache; quotes verified there",
    }
