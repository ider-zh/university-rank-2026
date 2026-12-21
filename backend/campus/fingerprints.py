"""Exact and perceptual checks over normalized, orientation-corrected images."""

import re
import unicodedata
from io import BytesIO
from urllib.parse import unquote

from PIL import Image, ImageOps

from .fetch import sha


def source_id(url):
    title = unquote(url.split("?")[0].split("#")[0]).replace("_", " ")
    title = re.split("(?:/wiki/)?File:|Special:FilePath/", title, flags=re.IGNORECASE)[-1]
    title = re.sub(r"\s+", " ", title).strip().casefold()
    return unicodedata.normalize("NFC", title)


def difference(im):
    px = im.convert("L").resize((9, 8), Image.Resampling.LANCZOS).load()
    return sum((px[x, y] > px[x + 1, y]) << (x + 8 * y) for y in range(8) for x in range(8))


def signature(data):
    with Image.open(BytesIO(data)) as source:
        im = ImageOps.exif_transpose(source)
        return {"hash": sha(data), "dhash": difference(im)}


class Index:
    def __init__(self, rows):
        self.hashes = {}
        self.ids = set()
        for row in rows:
            self.add(row)

    def add(self, row):
        if row.get("hash") and (row.get("dhash") is not None or row["hash"] not in self.hashes):
            self.hashes[row["hash"]] = row.get("dhash")
        for field in ("source", "pageid", "sha1", "rawHash"):
            if row.get(field):
                self.ids.add((field, source_id(row[field]) if field == "source" else str(row[field])))

    def known(self, candidate):
        return any(
            (field, str(value)) in self.ids
            for field, value in [
                ("source", source_id(candidate.source_url)),
                ("pageid", candidate.metadata.get("pageid")),
                ("sha1", candidate.metadata.get("sha1")),
            ]
        )

    def nearest(self, item):
        if item["hash"] in self.hashes or ("rawHash", item["hash"]) in self.ids:
            return 0, item["hash"]
        return min(
            (((v ^ item["dhash"]).bit_count(), k) for k, v in self.hashes.items() if v is not None),
            default=(65, ""),
        )
