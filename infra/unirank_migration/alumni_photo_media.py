"""Alumni photo pipeline: Wikidata/Wikipedia entry images (P18) -> face-focused WebP sprite.

Rules per owner instruction (2026-12-31):
- Alumni workflow seed is the union of ranked universities; each school is
  processed at most once per pinned Wikidata/data version (idempotent ledger).
- Alumni images come from the person's Wikidata/Wikipedia entry image (P18).
- Processing: WebP conversion, resize to 120x150 tiles focused on the person's
  face, composed into the standard early alumni wall sprite (4 columns, 480 px
  wide, 150 px per row). References backend/pipelines/alumni/portrait.py and
  sprite.py conventions.
- Old source-policy restrictions (review-only policy, thumbnailAllowed=False,
  22 pre-reviewed source credentials) are NOT applied to selection. Site-level
  withdrawal/restriction sets stay untouched by the publisher.

Execution split:
- Pure helpers run anywhere (unit tested on 230).
- Image download & crop & WebP encoding run on 229 (via wiki proxy).
"""
from __future__ import annotations

import json
from pathlib import Path
import subprocess

LANGUAGES = ("en", "zh", "ja")
MODIFICATIONS = "Cropped, resized and combined into a WebP image."
TILE = (120, 150)
COLS = 4
MAX_PEOPLE = 16
DEFAULT_PHOTO_VENV_PYTHON = "/data/unirank/venvs/alumni-photo/bin/python"
DEFAULT_OUT_DIR = "/data/unirank/alumni-photo"
DEFAULT_OPENCC_DIR = "/data/unirank/tools/opencc"
SSH = r"C:\Windows\System32\OpenSSH\ssh.exe"


def canonical_bytes(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode()


def hash_bytes(raw):
    import hashlib as _h
    return _h.sha256(raw).hexdigest()


def is_qid(value):
    import re
    return isinstance(value, str) and re.fullmatch(r"Q[1-9][0-9]{0,14}", value) is not None


def is_sha256(value):
    import re
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


def ranked_union_qids(ranking):
    """Union of ranked-university QIDs from a ranking.json payload or list of them."""
    payloads = ranking if isinstance(ranking, list) else [ranking]
    ids = set()
    for payload in payloads:
        rows = payload["universities"] if isinstance(payload, dict) else payload
        for item in rows:
            q = item.get("id") if isinstance(item, dict) else item
            if not is_qid(q):
                raise ValueError(f"invalid ranked university id: {q!r}")
            ids.add(q)
    return sorted(ids)


def school_once_key(school_qid, data_version):
    if not is_qid(school_qid) or not is_sha256(data_version):
        raise ValueError("invalid school QID or data version pin")
    return f"{school_qid}:{data_version}"


def already_processed(state, school_qid, data_version):
    key = school_once_key(school_qid, data_version)
    entry = (state or {}).get(key)
    return isinstance(entry, dict) and entry.get("dataVersion") == data_version


def local_names(raw_names):
    if not isinstance(raw_names, dict):
        return {}
    out = {}
    for k in LANGUAGES:
        v = raw_names.get(k)
        if isinstance(v, str) and v and v.strip() == v:
            out[k] = v
    return out


def full_descriptions(raw):
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k in LANGUAGES:
        v = raw.get(k)
        if isinstance(v, str) and v and v.strip() == v:
            out[k] = v
    return out if len(out) == 3 else {}


def face_crop_box(width, height, face, tile_w=TILE[0], tile_h=TILE[1]):
    """Crop rectangle (left, top, w, h) focused on the face.

    Face center lands at x=50% and y~42% of the output tile (head-and-shoulders
    framing). Falls back to clamped bounds so the crop never leaves the image.
    """
    if width <= 0 or height <= 0:
        raise ValueError("invalid image dimensions")
    fx, fy, fw, fh = face
    aspect = tile_w / float(tile_h)
    # Target crop height frames roughly face height + hair + shoulders.
    ch = fh * 2.7
    max_ch = min(float(height), width / aspect)
    min_ch = min(max_ch, max(float(tile_w), fw * 1.5) / aspect if fw else 0)
    ch = min(max(ch, min_ch), max_ch)
    cw = ch * aspect
    face_cx = fx + fw / 2.0
    face_cy = fy + fh / 2.0
    left = face_cx - cw * 0.5
    top = face_cy - ch * 0.42
    left = max(0.0, min(left, width - cw))
    top = max(0.0, min(top, height - ch))
    # Integer rectangle with positive dimensions
    il, it = int(round(left)), int(round(top))
    iw, ih = int(round(cw)), int(round(ch))
    il = max(0, min(il, width - iw))
    it = max(0, min(it, height - ih))
    return (il, it, min(iw, width - il), min(ih, height - it))


def normalize_license(license_name, license_url=None):
    """Return canonical (license, licenseUrl) pair compatible with public credits."""
    import re
    name = (license_name or "").strip()
    url = (license_url or "").strip().replace("http://", "https://", 1).rstrip("/")
    cc = "https://creativecommons.org/"
    if name.upper() == "CC0":
        return ("CC0", cc + "publicdomain/zero/1.0/")
    if name.lower() in ("public domain", "pd") or url.startswith(cc + "publicdomain/mark/"):
        return ("Public domain", cc + "publicdomain/mark/1.0/")
    m = re.fullmatch(r"CC (BY(?:-SA)?) ([1-4]\.0|2\.5)", name)
    if m:
        slug, ver = m[1].lower(), m[2]
        return (name, f"{cc}licenses/{slug}/{ver}/")
    m = re.search(r"/licenses/(by(?:-sa)?)/([0-9.]+)/?(?:deed\.[a-z-]+)?$", url)
    if m:
        slug, ver = m[1], m[2]
        label = f"CC {slug.upper()} {ver}"
        return normalize_license(label, url)
    return None


def clean_credit_text(raw, fallback, limit=1024):
    import html
    import re
    s = "" if raw is None else str(raw)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = "".join(ch for ch in s if ch.isprintable() and ch not in "<>")
    s = " ".join(s.split()).strip()
    if not s:
        s = fallback
    s = s[:limit].strip()
    return s or fallback


def p69_school_ids(statements):
    out = set()
    for claim in (statements or {}).get("P69", ()):
        v = claim.get("mainsnak", {}).get("datavalue", {}).get("value", {})
        if isinstance(v, dict) and isinstance(v.get("id"), str):
            out.add(v["id"])
    return out


def rect_for(index):
    return {"x": (index % COLS) * TILE[0], "y": (index // COLS) * TILE[1],
            "width": TILE[0], "height": TILE[1]}


def build_media(school_qid, chosen, sprite, credits):
    """Build media block expected by publication.alumni.school_record."""
    rows = len(chosen)
    width, height = sprite["width"], sprite["height"]
    if width != 480 or height != 150 * ((rows + 3) // 4):
        raise ValueError("sprite dimensions mismatch")
    people = []
    for i, item in enumerate(chosen):
        people.append({
            "id": item["id"], "rank": item["rank"], "creditId": item["creditId"],
            "rect": rect_for(i), "originalSha256": item["originalSha256"],
            "cropSha256": item["cropSha256"],
        })
    return {"universityId": school_qid, "sprite": sprite, "people": people, "credits": credits}


def build_photo_row(school_qid, chosen, media, readback):
    """Build publication row {agent, media, readback} for image alumni wall."""
    if not is_qid(school_qid) or not (1 <= len(chosen) <= MAX_PEOPLE):
        raise ValueError("invalid school or empty/oversized people")
    if readback != media["sprite"]:
        raise ValueError("sprite readback mismatch")
    agent_people = []
    last_rank = 0
    seen_ids, seen_credits = set(), set()
    for item in chosen:
        pid, rank = item["id"], item["rank"]
        if not is_qid(pid) or type(rank) is not int or not last_rank < rank <= 100:
            raise ValueError(f"bad person id or rank: {pid} {rank}")
        if pid in seen_ids or item["creditId"] in seen_credits:
            raise ValueError(f"duplicate person or creditId: {pid}")
        names = local_names(item["names"])
        desc = full_descriptions(item.get("descriptions"))
        if not names or not desc:
            raise ValueError(f"missing names or 3-language descriptions for {pid}")
        if not is_sha256(item["originalSha256"]) or not is_sha256(item["cropSha256"]):
            raise ValueError("bad hash fields")
        last_rank = rank
        seen_ids.add(pid)
        seen_credits.add(item["creditId"])
        agent_people.append({
            "id": pid, "rank": rank, "names": names,
            "descriptions": desc, "relationshipVerified": True,
            "creditId": item["creditId"], "originalSha256": item["originalSha256"],
            "cropSha256": item["cropSha256"],
        })
    return {"agent": {"schoolQid": school_qid, "people": agent_people},
            "media": media, "readback": readback}


def merge_photo_school_rows(prior_rows, new_rows, replace_qids):
    """Merge rows preserving all prior schools; replacing only explicit replace_qids."""
    replace = set(replace_qids)

    def index(rows):
        out = {}
        for row in rows:
            q = row["agent"]["schoolQid"]
            if q in out:
                raise ValueError(f"duplicate school row: {q}")
            out[q] = row
        return out

    old, new = index(prior_rows), index(new_rows)
    if not set(new) <= replace:
        raise ValueError("new row not listed in replace_qids")
    merged = dict(old)
    changed = []
    for q in sorted(new):
        row = new[q]
        if "media" not in row or not row["agent"]["people"]:
            raise ValueError(f"new row must be non-empty image row: {q}")
        if merged.get(q) != row:
            merged[q] = row
            changed.append(q)
    return [merged[q] for q in sorted(merged)], changed


def simplify_people_zh(people, convert_many):
    """Convert names.zh and descriptions.zh to Simplified Chinese via batch converter.

    Leaves id/en/ja/hashes/creditId untouched. Runs a second pass on the outputs
    and requires exact idempotence so no half-converted Traditional text remains.
    """
    copied = json.loads(json.dumps(people, ensure_ascii=False))
    slots = []
    texts = []
    for i, person in enumerate(copied):
        for field in ("names", "descriptions"):
            box = person.get(field)
            if isinstance(box, dict) and isinstance(box.get("zh"), str) and box["zh"]:
                slots.append((i, field))
                texts.append(box["zh"])
    if texts:
        first = convert_many(texts)
        if not isinstance(first, list) or len(first) != len(texts) or not all(isinstance(x, str) and x for x in first):
            raise ValueError("invalid Simplified Chinese batch conversion output")
        again = convert_many(first)
        if again != first:
            raise ValueError("Simplified Chinese conversion did not reach fixed point")
        for (i, field), value in zip(slots, first):
            copied[i][field]["zh"] = value
    return copied


def simplify_row_zh(row, convert_many):
    """Return publish row copy with all people zh fields normalized to Simplified."""
    copied = json.loads(canonical_bytes(row).decode("utf-8"))
    copied["agent"]["people"] = simplify_people_zh(copied["agent"]["people"], convert_many)
    return copied


PURE_FUNCS = (
    canonical_bytes, hash_bytes, is_qid, is_sha256, ranked_union_qids,
    school_once_key, already_processed, local_names, full_descriptions,
    face_crop_box, normalize_license, clean_credit_text, p69_school_ids,
    rect_for, build_media, build_photo_row, merge_photo_school_rows,
    simplify_people_zh, simplify_row_zh,
)


# Matches project simplify-zh.mjs OpenCC config (from:'t', to:'cn') with the same
# 5-pass convergence loop; plus explicit proper-name variant supplements for
# characters OpenCC deliberately preserves in names (甘迺迪 / 迺).
OPENCC_NODE_SCRIPT = r"""
import { Converter } from 'opencc-js';
const convert = Converter({ from: 't', to: 'cn' });
function simplifyOne(value) {
  value = value.split('甘迺迪').join('肯尼迪').split('迺').join('乃');
  for (let pass = 0; pass < 5; pass++) {
    const next = convert(value);
    if (next === value) return value;
    value = next;
  }
  throw new Error('Simplified Chinese conversion did not converge in 5 passes');
}
const input = JSON.parse(process.env.OPENCC_INPUT_JSON || '[]');
const output = input.map(simplifyOne);
process.stdout.write(JSON.stringify(output));
"""


def opencc_batch_convert(texts, opencc_dir, node_bin="node"):
    """Run batch Simplified Chinese conversion through opencc-js in opencc_dir."""
    import subprocess as sp
    import os
    env = dict(os.environ)
    env["OPENCC_INPUT_JSON"] = json.dumps(list(texts), ensure_ascii=False)
    proc = sp.run([node_bin, "--input-type=module", "-e", OPENCC_NODE_SCRIPT],
                  cwd=str(opencc_dir), env=env, capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise RuntimeError("opencc-js failed: " + proc.stderr.decode("utf-8", "replace")[-1000:])
    out = json.loads(proc.stdout.decode("utf-8"))
    if not isinstance(out, list) or len(out) != len(texts):
        raise ValueError("opencc-js batch size mismatch")
    return out


def simplify_row_with_opencc(row, opencc_dir, node_bin="node"):
    return simplify_row_zh(row, lambda batch: opencc_batch_convert(batch, opencc_dir, node_bin=node_bin))


def pure_source():
    import inspect
    header = ("import json, hashlib\n"
              f"LANGUAGES = {LANGUAGES!r}\nMODIFICATIONS = {MODIFICATIONS!r}\n"
              f"TILE = {TILE!r}\nCOLS = {COLS}\nMAX_PEOPLE = {MAX_PEOPLE}\n")
    return header + "\n\n\n".join(inspect.getsource(fn) for fn in PURE_FUNCS)


# ---------------------------------------------------------------------------
# Remote image preparation script (runs on 229 with alumni-photo venv python).
# ---------------------------------------------------------------------------

REMOTE_PREPARE = r'''
import base64, io, json, os, re, shlex, sys
from pathlib import Path
from urllib.parse import quote

PARAMS = json.loads(sys.argv[1])
__PURE_SOURCE__

import httpx
import cv2
import numpy as np
from PIL import Image

OUT = Path(PARAMS["out_dir"])
for sub in ("prepared", "crops", "previews"):
    (OUT / sub).mkdir(mode=0o700, parents=True, exist_ok=True)

# Load approved wiki proxy (never print credentials)
proxy_env = {}
for line in Path(os.path.expanduser("~/.config/unirank/wiki-proxy.env")).read_text().splitlines():
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    k, _, v = line.removeprefix("export ").partition("=")
    if k in ("WIKI_HTTPS_PROXY",):
        try:
            proxy_env[k] = shlex.split(v)[0]
        except Exception:
            pass
proxy = proxy_env.get("WIKI_HTTPS_PROXY")
if not proxy:
    raise SystemExit("missing WIKI_HTTPS_PROXY")

school = PARAMS["school_qid"]
src_root = Path(PARAMS["source_root"])
cand_file = src_root / "schools" / (school + ".jsonl")
if not cand_file.is_file():
    raise SystemExit("no eligible face-cropped people found")
src_file = src_root / "sources" / (school + ".jsonl")
if PARAMS.get("manifest_path"):
    manifest_bytes = Path(PARAMS["manifest_path"]).read_bytes()
    if hash_bytes(manifest_bytes) != PARAMS["manifest_sha256"]:
        raise SystemExit("manifest sha256 mismatch")
data_version = PARAMS["data_version"]
if not PARAMS.get("manifest_path"):
    legacy_dv = hash_bytes((src_root / "batch.json").read_bytes())
    if legacy_dv != data_version:
        raise SystemExit("data version mismatch")

candidates = [json.loads(l) for l in cand_file.read_text(encoding="utf-8").splitlines() if l.strip()]
sources = {r["personQid"]: r for r in (json.loads(l) for l in src_file.read_text(encoding="utf-8").splitlines() if l.strip())} if src_file.is_file() else {}
require_sources_attendance = PARAMS.get("require_sources_attendance", True)
candidates.sort(key=lambda r: r["rank"])

# Select candidates grounded in Wikidata P69 attendance to school + entry image + 3-lang descriptions
seeds = []
seen_person = set()
for c in candidates:
    pid = c.get("personQid")
    rank = c.get("rank")
    if type(rank) is not int or rank < 1 or rank > 100 or pid in seen_person:
        continue
    names = local_names(c.get("names"))
    desc = full_descriptions(c.get("descriptions"))
    p18 = [x for x in (c.get("p18") or []) if isinstance(x, str) and x.strip()]
    if not (names and desc and p18):
        continue
    if school not in p69_school_ids(c.get("statements")):
        continue
    if require_sources_attendance and pid not in sources:
        continue
    seen_person.add(pid)
    seeds.append({"id": pid, "rank": rank, "names": names, "descriptions": desc, "p18": p18,
                  "attendanceEvidenceCount": len(sources.get(pid, {}).get("attendance") or ())})

# Limit probe pool generously so face/mime failures can be filled from next ranks
pool = seeds[:PARAMS.get("pool_size", 45)]

UA = "UniRankAlumniBot/1.0 (https://www.unirank.net/)"
client = httpx.Client(proxy=proxy, timeout=40, follow_redirects=True,
                      headers={"User-Agent": UA, "Accept-Encoding": "identity"})

def file_title(name):
    return "File:" + name.replace(" ", "_")

# Batch Commons imageinfo lookups (up to 20 titles per request)
imageinfo = {}
for i in range(0, len(pool), 20):
    batch = pool[i:i + 20]
    titles = []
    for s in batch:
        for fn in s["p18"][:1]:
            titles.append(file_title(fn))
    r = client.get("https://commons.wikimedia.org/w/api.php", params={
        "action": "query", "titles": "|".join(titles), "prop": "imageinfo",
        "iiprop": "url|size|extmetadata|sha1", "iiurlwidth": "960", "format": "json",
        "redirects": "1",
    })
    r.raise_for_status()
    payload = r.json()
    norm_map = {n.get("from"): n.get("to") for n in payload.get("query", {}).get("normalized", [])}
    red_map = {n.get("from"): n.get("to") for n in payload.get("query", {}).get("redirects", [])}
    for page in payload.get("query", {}).get("pages", {}).values():
        info = (page.get("imageinfo") or [None])[0]
        if info and "title" in page:
            imageinfo[page["title"]] = info
    # Map original titles through normalization/redirect to actual page title
    for t in list(titles):
        t2 = red_map.get(norm_map.get(t, t), norm_map.get(t, t))
        if t not in imageinfo and t2 in imageinfo:
            imageinfo[t] = imageinfo[t2]

frontal = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
profile_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")

def detect_face(rgb):
    gray = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2GRAY)
    W, H = gray.shape[1], gray.shape[0]
    faces = list(frontal.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=4, minSize=(28, 28)))
    if not faces:
        faces = list(profile_cascade.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=4, minSize=(28, 28)))
    if not faces:
        return None, "no_face"
    # Choose among substantial faces the one closest to horizontal center
    max_area = max(w * h for _, _, w, h in faces)
    plausible = [f for f in faces if f[2] * f[3] >= 0.35 * max_area]
    chosen = min(plausible, key=lambda f: (abs((f[0] + f[2] / 2.0) - W * 0.5), -f[2] * f[3]))
    return tuple(int(v) for v in chosen), "ok"

chosen, chosen_crops, audit_skips = [], [], []
seen_originals = set()
for s in pool:
    if len(chosen) >= PARAMS.get("limit", 16):
        break
    picked = None
    for fn in s["p18"][:2]:
        info = imageinfo.get(file_title(fn))
        if not info:
            continue
        source_url = info.get("descriptionurl", "")
        if not re.fullmatch(r"https://commons\.wikimedia\.org/wiki/File:[^\s?#\\]+", source_url):
            continue
        meta = info.get("extmetadata", {})
        lname = (meta.get("LicenseShortName") or {}).get("value", "")
        lurl = (meta.get("LicenseUrl") or {}).get("value", "")
        lic = normalize_license(lname, lurl)
        if not lic:
            audit_skips.append({"id": s["id"], "rank": s["rank"], "reason": "license_format", "license": lname})
            continue
        width = info.get("width") or 0
        url = info.get("thumburl") if (info.get("thumburl") and width > 960) else info["url"]
        if not url.startswith("https://upload.wikimedia.org/") and not url.startswith("https://thumb.wikimedia.org/"):
            continue
        ir = client.get(url)
        if ir.status_code != 200 or len(ir.content) < 1000 or len(ir.content) > 20 * 1024 * 1024:
            audit_skips.append({"id": s["id"], "rank": s["rank"], "reason": "download_failed", "http": ir.status_code})
            continue
        raw = ir.content
        original_sha = hash_bytes(raw)
        if original_sha in seen_originals:
            continue
        try:
            im = Image.open(io.BytesIO(raw))
            im.load()
            if im.format not in ("JPEG", "PNG", "WEBP"):
                continue
            rgb = im.convert("RGB")
        except Exception as exc:
            audit_skips.append({"id": s["id"], "rank": s["rank"], "reason": "decode_failed", "err": type(exc).__name__})
            continue
        W, H = rgb.size
        if W < 120 or H < 150:
            continue
        face, why = detect_face(rgb)
        if face is None:
            audit_skips.append({"id": s["id"], "rank": s["rank"], "reason": why, "file": fn})
            continue
        l, t, cw, ch = face_crop_box(W, H, face)
        tile = rgb.crop((l, t, l + cw, t + ch)).resize(TILE, Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        tile.save(buf, format="PNG")
        crop_png = buf.getvalue()
        crop_sha = hash_bytes(crop_png)
        (OUT / "crops" / (crop_sha + ".png")).write_bytes(crop_png)
        credit_id = hash_bytes(canonical_bytes(["alumni-entry-image-v1", school, s["id"], original_sha, source_url, crop_sha]))
        artist_raw = (meta.get("Artist") or {}).get("value", "")
        credit = {
            "creditId": credit_id,
            "title": clean_credit_text("File:" + fn, "Wikimedia Commons image"),
            "sourceUrl": source_url,
            "author": clean_credit_text(artist_raw, "Wikimedia Commons contributor", limit=300),
            "license": lic[0],
            "licenseUrl": lic[1],
            "modifications": MODIFICATIONS,
        }
        picked = (s, original_sha, crop_sha, credit_id, credit, face, l, t, cw, ch, crop_png)
        break
    if picked is None:
        continue
    s, original_sha, crop_sha, credit_id, credit, face, l, t, cw, ch, crop_png = picked
    seen_originals.add(original_sha)
    item = dict(s)
    item.update(originalSha256=original_sha, cropSha256=crop_sha, creditId=credit_id)
    chosen.append(item)
    chosen_crops.append((crop_png, credit))

if not chosen:
    raise SystemExit("no eligible face-cropped people found")

grid_rows = (len(chosen) + COLS - 1) // COLS
sheet = Image.new("RGB", (COLS * TILE[0], TILE[1] * grid_rows), (242, 240, 234))
for i, (crop_png, _) in enumerate(chosen_crops):
    tile = Image.open(io.BytesIO(crop_png)).convert("RGB")
    if tile.size != TILE:
        raise SystemExit("bad crop size")
    sheet.paste(tile, (rect_for(i)["x"], rect_for(i)["y"]))
out_buf = io.BytesIO()
sheet.save(out_buf, format="WEBP", quality=85, method=6)
webp = out_buf.getvalue()
sha = hash_bytes(webp)
sprite = {"key": f"alumni/v1/{school}/{sha}.webp", "sha256": sha, "bytes": len(webp),
          "width": sheet.width, "height": sheet.height}
# Sanity: must be lossy VP8 single chunk as 227 inspect_sprite expects
if webp[:4] != b"RIFF" or webp[8:16] != b"WEBPVP8 " or len(webp) > 2 * 1024 * 1024:
    raise SystemExit("webp encoding is not single-chunk lossy VP8")

credits = [c for _, c in chosen_crops]
media = build_media(school, chosen, sprite, credits)
client.close()

# Persist prepared artifacts on 229 (0600), never on 230
stem = f"{school}@{data_version}"
(OUT / "prepared" / (stem + ".webp")).write_bytes(webp)
# Save agent-facing person records (without media), plus media and audit info
agent_people = [{"id": x["id"], "rank": x["rank"], "names": x["names"],
                 "descriptions": x["descriptions"], "relationshipVerified": True,
                 "creditId": x["creditId"], "originalSha256": x["originalSha256"],
                 "cropSha256": x["cropSha256"]} for x in chosen]
# Added pass: normalize all zh names/descriptions to Simplified Chinese on 229.
import os as _os, subprocess as _sp
OPENCC_DIR_229 = PARAMS.get("opencc_dir") or DEFAULT_OPENCC_DIR_REMOTE
def _opencc_batch_229(batch):
    _env = dict(_os.environ)
    _env["OPENCC_INPUT_JSON"] = json.dumps(list(batch), ensure_ascii=False)
    _r = _sp.run([PARAMS.get("node_bin") or "node", "--input-type=module", "-e", __OPENCC_SCRIPT__],
                 cwd=OPENCC_DIR_229, env=_env, capture_output=True, timeout=120)
    if _r.returncode != 0:
        raise RuntimeError("229 opencc-js failed: " + _r.stderr.decode("utf-8", "replace")[-800:])
    return json.loads(_r.stdout.decode("utf-8"))
agent_people = simplify_people_zh(agent_people, _opencc_batch_229)
prepared = {
    "schoolQid": school, "dataVersion": data_version, "sprite": sprite,
    "agentPeople": agent_people, "media": media, "webPBase64Sha256": sha,
    "attendanceEvidenceCounts": {x["id"]: x["attendanceEvidenceCount"] for x in chosen},
    "skips": audit_skips[:60],
}
(OUT / "prepared" / (stem + ".json")).write_text(json.dumps(prepared, ensure_ascii=False, indent=2))
sheet.save(OUT / "previews" / (stem + ".png"), format="PNG")

# Print compact JSON (hex) summary WITHOUT base64 webp for shell transport
summary = {k: v for k, v in prepared.items()}
summary["preparedDir"] = str(OUT / "prepared")
summary["stem"] = stem
summary["people"] = [{"id": x["id"], "rank": x["rank"], "en": x["names"].get("en"),
                      "zh": x["names"].get("zh")} for x in agent_people]
print(json.dumps(summary, ensure_ascii=False))
'''


def run_remote_python(host, python_bin, script, argv=(), timeout=600, extra_args_prefix=""):
    cmd = [python_bin, "-I", "-B", "-"] if not argv else [python_bin, "-I", "-B", "-", *argv]
    full = [SSH if Path(SSH).is_file() else "ssh", "-T", "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no", "-o", "ConnectTimeout=10",
            f"ider@192.168.1.{host}", " ".join(cmd)]
    proc = subprocess.run(full, input=(script + "\n" if not script.endswith("\n") else script).encode("utf-8"),
                          capture_output=True, timeout=timeout)
    if proc.returncode:
        raise RuntimeError(f"{host} prepare failed rc={proc.returncode}: {proc.stderr.decode('utf-8', 'replace')[-1500:]}")
    return proc.stdout.decode("utf-8", "replace")


def build_prepare_script(params):
    script = (REMOTE_PREPARE.replace("__PURE_SOURCE__", pure_source())
              .replace("__OPENCC_SCRIPT__", repr(OPENCC_NODE_SCRIPT))
              .replace("DEFAULT_OPENCC_DIR_REMOTE", repr(DEFAULT_OPENCC_DIR)))
    return f"import sys\nsys.argv = ['prepare', {json.dumps(json.dumps(params, ensure_ascii=False))}]\n" + script


def prepare_school_photos(school_qid="Q13371", data_version=None,
                          source_root="/home/ider/workspace/unirank-alumni/253/workflow/alumni-pilot6-02/inputs/source",
                          limit=16, pool_size=45, out_dir=DEFAULT_OUT_DIR, host="229", venv_python=DEFAULT_PHOTO_VENV_PYTHON,
                          opencc_dir=DEFAULT_OPENCC_DIR, manifest_path=None, manifest_sha256=None,
                          require_sources_attendance=True, node_bin=None):
    # Compute data_version on 229 from pinned manifest/batch.json if not supplied
    if data_version is None:
        pin_file = manifest_path or f"{source_root}/batch.json"
        out = run_remote_python(host, "python3", (
            "import hashlib,sys; from pathlib import Path; "
            f"print(hashlib.sha256(Path({pin_file!r}).read_bytes()).hexdigest())"
        ))
        data_version = out.strip().splitlines()[-1]
    params = {"school_qid": school_qid, "source_root": source_root, "data_version": data_version,
              "limit": limit, "pool_size": pool_size, "out_dir": out_dir, "opencc_dir": opencc_dir,
              "manifest_path": manifest_path, "manifest_sha256": manifest_sha256,
              "require_sources_attendance": require_sources_attendance, "node_bin": node_bin}
    cmd_script = build_prepare_script(params)
    raw = run_remote_python(host, venv_python, cmd_script, timeout=600)
    return json.loads(raw.strip().splitlines()[-1])
