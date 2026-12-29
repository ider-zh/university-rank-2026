"""Pure JSON boundary. No evaluation, prose slicing, repair or re-dispatch."""
import json
import math
import re


class InvalidReply(ValueError):
    """Short non-sensitive reason only; a parse failure says nothing about billing."""


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise InvalidReply("duplicate_key")
        obj[key] = value
    return obj


def finite(token):
    n = float(token)
    if not math.isfinite(n):
        raise InvalidReply("nonfinite_number")
    return n


def strict_object(text):
    """Accept exactly one object, optionally wrapped in a matching Markdown fence."""
    if not isinstance(text, str) or len(text) > 1_048_576:
        raise InvalidReply("reply_size_or_type")
    text = text.strip()
    if not text:
        raise InvalidReply("empty_reply")
    fence = re.fullmatch(r"\x60{3}(?:json)?\s*(\{.*\})\s*\x60{3}", text, flags=re.S)
    if fence:
        text = fence[1]
    try:
        result = json.loads(text, object_pairs_hook=unique_object,
                            parse_float=finite, parse_constant=finite)
    except InvalidReply:
        raise
    except json.JSONDecodeError as exc:
        raise InvalidReply("trailing_content" if exc.msg == "Extra data"
                           else "invalid_json") from None
    except (RecursionError, ValueError):
        raise InvalidReply("json_limits") from None
    if not isinstance(result, dict):
        raise InvalidReply("object_required")
    try:
        json.dumps(result, ensure_ascii=False).encode("utf8")
    except (UnicodeError, RecursionError):
        raise InvalidReply("invalid_encoding") from None
    return result
