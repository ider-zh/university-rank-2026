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
import base64, io, json, os, re, shlex, sqlite3, sys, time
from pathlib import Path
from urllib.parse import quote

PARAMS = json.loads(sys.argv[1])
__PURE_SOURCE__

import httpx
import cv2
import numpy as np
from PIL import Image

OUT = Path(PARAMS["out_dir"])
for sub in ("prepared", "crops", "previews", "image-cache"):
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

# Agent gateway config (read at runtime from opencode.jsonc; never hardcode or log keys)
def load_gateway():
    raw = Path(os.path.expanduser("~/.config/opencode/opencode.jsonc")).read_text(encoding="utf-8")
    try:
        d = json.loads(raw, strict=False)
        opts = d["provider"]["newapi"]["options"]
        return opts["baseURL"].rstrip("/"), opts["apiKey"], "qwen4-35b-a3b"
    except Exception:
        m_url = re.search(r'"baseURL"\s*:\s*"([^"]+)"', raw)
        m_key = re.search(r'"apiKey"\s*:\s*"([^"]+)"', raw)
        if not (m_url and m_key):
            raise SystemExit("missing newapi gateway config for agent review")
        return m_url.group(1).rstrip("/"), m_key.group(1), "qwen4-35b-a3b"

GW_URL, GW_KEY, GW_MODEL = load_gateway()
REVIEW_POLICY = str(PARAMS.get("review_policy") or "agent-portrait-zhpolitics-v1")
PERSON_POLICY = "person-v2-negative-and-china-politics"
VISION_POLICY = "vision-v2-observe-first-portrait"
LOCATE_POLICY = "locate-v1-face-bbox"
PHOTO_BATCH_SIZE = int(PARAMS.get("photo_batch_size") or 50)
DB_PATH = OUT / "review-cache.sqlite3"

SCHEMA_SQL = (
    "CREATE TABLE IF NOT EXISTS person_review (person_qid TEXT NOT NULL, policy TEXT NOT NULL, "
    "decision TEXT NOT NULL, reason TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(person_qid, policy));"
    "CREATE TABLE IF NOT EXISTS vision_review (crop_sha TEXT NOT NULL, policy TEXT NOT NULL, "
    "passed INTEGER NOT NULL, payload TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(crop_sha, policy));"
    "CREATE TABLE IF NOT EXISTS locate_cache (original_sha TEXT NOT NULL, policy TEXT NOT NULL, "
    "box TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(original_sha, policy));"
)

def db_conn():
    last = None
    for attempt in range(6):
        try:
            conn = sqlite3.connect(str(DB_PATH), timeout=60)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA busy_timeout=60000")
            return conn
        except sqlite3.OperationalError as exc:
            last = exc
            time.sleep(0.5 * (attempt + 1))
    raise last

with db_conn() as conn:
    conn.executescript(SCHEMA_SQL)

def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

def parse_json_obj(text):
    s = (text or "").strip()
    dec = json.JSONDecoder()
    for i, ch in enumerate(s):
        if ch in "{[":
            try:
                obj, _ = dec.raw_decode(s[i:])
                return obj
            except Exception:
                continue
    raise ValueError("no JSON object in model response")

def chat_llm(messages, max_tokens=1500):
    body = {"model": GW_MODEL, "temperature": 0, "max_tokens": max_tokens,
            "reasoning_effort": "none", "messages": messages}
    last = None
    for attempt in range(3):
        try:
            r = httpx.post(GW_URL + "/chat/completions", json=body, timeout=httpx.Timeout(90, connect=10),
                           headers={"Authorization": "Bearer " + GW_KEY})
            if r.status_code == 200:
                content = (r.json().get("choices") or [{}])[0].get("message", {}).get("content")
                if isinstance(content, str) and content.strip():
                    return content
                last = ValueError("empty model content")
            else:
                last = RuntimeError(f"http {r.status_code}")
        except Exception as exc:
            last = exc
        time.sleep(2 * (attempt + 1))
    raise RuntimeError("agent model request failed: " + type(last).__name__)

def vision_call(prompt, image_uris, max_tokens=400):
    content = [{"type": "text", "text": prompt}]
    for u in image_uris:
        content.append({"type": "image_url", "image_url": {"url": u}})
    return parse_json_obj(chat_llm([{"role": "user", "content": content}], max_tokens=max_tokens))

SCREEN_PROMPT = (
    "Screen university alumni candidates for a general academic showcase. "
    "For each candidate with index i, name, English description and Chinese description, output a decision. "
    "Reject (decision='reject') if: "
    "(a) reason='negative': credible evidence of serious misconduct, crime, or major unresolved public controversy (ignore rumors); "
    "OR (b) reason='china_politics': the person is a Chinese politician, political party official, or political officeholder "
    "(including PRC Communist Party/government/state legislative/political consultative positions, Chinese foreign ministry/diplomats, "
    "provincial party or government heads, or Taiwan political officeholders such as Legislative Yuan members/presidents), "
    "OR their public career involves Chinese politics (political activists, dissidents or figures focused on Chinese political affairs, "
    "Chinese political movements, or cross-strait politics). "
    "Pass (decision='pass', reason='ok'): scientists, scholars, engineers, athletes, artists, writers, business people, and non-Chinese foreign "
    "politicians not involved in Chinese politics. Judge only from provided descriptions; do not infer politics from Chinese-sounding names or ethnicity. "
    'Output ONLY a JSON object {"results": [...]} containing one entry per input candidate in input order, '
    'each entry exactly {"i": <index>, "decision": "pass or reject", "reason": "ok or negative or china_politics"}.'
)

def screen_people_approved(batch):
    pids = [s["id"] for s in batch]
    result = {}
    uncached = []
    with db_conn() as conn:
        for i in range(0, len(pids), 200):
            chunk = pids[i:i + 200]
            qmarks = ",".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT person_qid, decision, reason FROM person_review WHERE policy=? AND person_qid IN ({qmarks})",
                [PERSON_POLICY] + chunk).fetchall()
            for pq, dec, rs in rows:
                result[pq] = (dec == "pass" and rs == "ok", rs)
    for idx, s in enumerate(batch):
        if s["id"] not in result:
            uncached.append((idx, s))

    for start in range(0, len(uncached), 20):
        group = uncached[start:start + 20]
        items = []
        for i, (_, s) in enumerate(group):
            nm = s["names"].get("en") or next(iter(s["names"].values()), s["id"])
            items.append({"i": i, "name": nm,
                          "descEn": (s["descriptions"].get("en") or "")[:180],
                          "descZh": (s["descriptions"].get("zh") or "")[:180]})
        verdicts = None
        for attempt in range(2):
            try:
                raw = chat_llm([{"role": "user", "content": SCREEN_PROMPT + "\nCandidates: " + json.dumps(items, ensure_ascii=False)}],
                               max_tokens=2048)
                obj = parse_json_obj(raw)
                rlist = obj.get("results") if isinstance(obj, dict) else obj
                if not isinstance(rlist, list):
                    raise ValueError("results not list")
                by_i = {}
                for r in rlist:
                    if isinstance(r, dict) and type(r.get("i")) is int and r["i"] not in by_i:
                        by_i[r["i"]] = r
                if set(by_i.keys()) != set(range(len(group))):
                    raise ValueError("incomplete indices")
                verdicts = [by_i[i] for i in range(len(group))]
                break
            except Exception:
                time.sleep(2 * (attempt + 1))
        if verdicts is None:
            raise RuntimeError("person screening agent failed after retries")

        to_cache = []
        for (orig_idx, s), v in zip(group, verdicts):
            dec = v.get("decision")
            rs = str(v.get("reason") or "")
            if dec == "pass" and rs == "ok":
                result[s["id"]] = (True, "ok")
                to_cache.append((s["id"], PERSON_POLICY, "pass", "ok", iso_now()))
            elif dec == "reject" and rs in ("negative", "china_politics"):
                result[s["id"]] = (False, rs)
                to_cache.append((s["id"], PERSON_POLICY, "reject", rs, iso_now()))
            else:
                # Uncertain / ambiguous response: do not admit, do not persist as permanent verdict
                result[s["id"]] = (False, "uncertain")
        if to_cache:
            with db_conn() as conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO person_review (person_qid, policy, decision, reason, updated_at) VALUES (?,?,?,?,?)",
                    to_cache)
    return [result[s["id"]] for s in batch]

LOCATE_PROMPT = (
    "Look at this photo and locate the single best visible human face of the main subject (largest, clearest real human face). "
    "Give its bounding box in normalized coordinates (x1, y1, x2, y2 between 0 and 1, x1<x2, y1<y2). "
    "The box must tightly enclose ONE real human face (skin, eyes, nose, mouth), not a torch, lamp, hand, painting or background object. "
    "If no real human face is clearly visible, return null for box. "
    'Output ONLY JSON: {"box": [x1, y1, x2, y2] or null, "isRealFace": true or false}'
)

VERIFY_PROMPT = (
    "You are an alumni portrait photo reviewer. Image 1 is the original photo; Image 2 is the proposed 120x150 crop tile for the alumni wall. "
    "First describe objectively what you see in Image 2 (the crop), count human faces clearly visible in Image 2, and describe the framing in Image 2. "
    "Accept only if Image 2 itself is a clear head-and-shoulders or bust portrait of a real single person's face "
    "(not just an eye/hand/shoulder, not a tiny distant face in a wide scene, not a face partially cut off). "
    "Historical black-and-white photographs are fine. Reject if Image 2 shows no face, non-face objects (cup, lamp, crowd, building, torch), "
    "artwork/drawing/painting/statue, group photo, severe blur/occlusion, or full-body/action/ceremony scene. "
    "Output ONLY one JSON object with keys in this exact order: "
    '{"cropWhatYouSee": "<short English phrase>", "facesInCrop": <integer>, '
    '"framing": "head_and_shoulders|bust|half_body|full_body|object_or_scene|artwork", '
    '"singlePerson": <true|false>, "faceUnobstructed": <true|false>, "pass": <true|false>}'
)

def image_data_uri_jpeg(rgb, maxw=720, quality=82):
    im = rgb.copy()
    if im.width > maxw:
        im = im.resize((maxw, max(1, int(im.height * maxw / im.width))), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()

def locate_face_box(full_uri, original_sha):
    with db_conn() as conn:
        row = conn.execute("SELECT box FROM locate_cache WHERE original_sha=? AND policy=?",
                           (original_sha, LOCATE_POLICY)).fetchone()
    if row is not None:
        val = json.loads(row[0])
        return tuple(val) if val else None
    box_val = None
    try:
        obj = vision_call(LOCATE_PROMPT, [full_uri], max_tokens=200)
        b = obj.get("box")
        if obj.get("isRealFace") is True and isinstance(b, list) and len(b) == 4 and \
                all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0.0 <= float(v) <= 1.0 for v in b) and \
                b[0] < b[2] and b[1] < b[3]:
            box_val = [float(v) for v in b]
    except Exception:
        return None  # transient model error: do not persist null into locate_cache
    with db_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO locate_cache (original_sha, policy, box, updated_at) VALUES (?,?,?,?)",
                     (original_sha, LOCATE_POLICY, json.dumps(box_val), iso_now()))
    return tuple(box_val) if box_val else None

def vision_verify_crop(crop_png, crop_sha, full_uri):
    with db_conn() as conn:
        row = conn.execute("SELECT passed FROM vision_review WHERE crop_sha=? AND policy=?",
                           (crop_sha, VISION_POLICY)).fetchone()
    if row is not None:
        return bool(row[0])
    uri_crop = "data:image/png;base64," + base64.b64encode(crop_png).decode()
    obj = vision_call(VERIFY_PROMPT, [full_uri, uri_crop], max_tokens=400)
    passed = (obj.get("pass") is True and type(obj.get("facesInCrop")) is int and obj.get("facesInCrop") == 1
              and obj.get("singlePerson") is True and obj.get("faceUnobstructed") is True
              and obj.get("framing") in ("head_and_shoulders", "bust"))
    with db_conn() as conn:
        conn.execute("INSERT OR REPLACE INTO vision_review (crop_sha, policy, passed, payload, updated_at) VALUES (?,?,?,?,?)",
                     (crop_sha, VISION_POLICY, 1 if passed else 0,
                      json.dumps({k: obj.get(k) for k in ("cropWhatYouSee", "facesInCrop", "framing", "singlePerson", "faceUnobstructed")},
                                 ensure_ascii=False)[:800], iso_now()))
    return passed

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
# Alumni sorted by Wikipedia (English) in-degree descending; tie-break bilingual score then source rank
candidates.sort(key=lambda r: (r.get("enDegree") is None, -(r.get("enDegree") or 0), -(r.get("score") or 0), r["rank"]))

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
    seeds.append({"id": pid, "rank": rank, "sourceRank": rank,
                  "enDegree": c.get("enDegree"), "score": c.get("score"),
                  "names": names, "descriptions": desc, "p18": p18,
                  "attendanceEvidenceCount": len(sources.get(pid, {}).get("attendance") or ())})

UA = "UniRankAlumniBot/1.0 (https://www.unirank.net/)"
IMAGE_CACHE = OUT / "image-cache"
LEGACY_MEDIA = Path("/home/ider/workspace/unirank-alumni/253/media")
# Disable keep-alive: stale proxy half-closed sockets caused multi-minute stalls
client = httpx.Client(proxy=proxy, timeout=httpx.Timeout(25, connect=8), follow_redirects=True,
                      limits=httpx.Limits(max_keepalive_connections=0, max_connections=8),
                      headers={"User-Agent": UA, "Accept-Encoding": "identity"})

def file_title(name):
    return "File:" + name.replace(" ", "_")

def fetch_imageinfo(people):
    info_map = {}
    titles = []
    for s in people:
        for fn in s["p18"][:2]:
            t = file_title(fn)
            if t not in titles:
                titles.append(t)
    for i in range(0, len(titles), 20):
        chunk = titles[i:i + 20]
        payload = None
        for attempt in range(3):
            try:
                r = client.get("https://commons.wikimedia.org/w/api.php", params={
                    "action": "query", "titles": "|".join(chunk), "prop": "imageinfo",
                    "iiprop": "url|size|extmetadata|sha1", "iiurlwidth": "960", "format": "json",
                    "redirects": "1",
                })
                r.raise_for_status()
                payload = r.json()
                break
            except Exception:
                time.sleep(2 * (attempt + 1))
        if payload is None:
            continue
        norm_map = {n.get("from"): n.get("to") for n in payload.get("query", {}).get("normalized", [])}
        red_map = {n.get("from"): n.get("to") for n in payload.get("query", {}).get("redirects", [])}
        local_pages = {}
        for page in payload.get("query", {}).get("pages", {}).values():
            info = (page.get("imageinfo") or [None])[0]
            if info and "title" in page:
                local_pages[page["title"]] = info
        info_map.update(local_pages)
        for t in chunk:
            t2 = red_map.get(norm_map.get(t, t), norm_map.get(t, t))
            if t not in info_map and t2 in info_map:
                info_map[t] = info_map[t2]
    return info_map

frontal = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
profile_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_profileface.xml")

def detect_face_boxes(rgb):
    gray = cv2.cvtColor(np.asarray(rgb), cv2.COLOR_RGB2GRAY)
    W, H = gray.shape[1], gray.shape[0]
    faces = list(frontal.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=4, minSize=(28, 28)))
    if not faces:
        faces = list(profile_cascade.detectMultiScale(gray, scaleFactor=1.08, minNeighbors=4, minSize=(28, 28)))
    if not faces:
        return []
    max_area = max(w * h for _, _, w, h in faces)
    plausible = [f for f in faces if f[2] * f[3] >= 0.2 * max_area]
    # Prefer upper-face positions near horizontal center, then larger boxes; cap at 3 candidates
    plausible.sort(key=lambda f: (f[1] / float(H) + 0.3 * abs((f[0] + f[2] / 2.0) - W * 0.5) / W, -(f[2] * f[3])))
    out, picked_centers = [], []
    for f in plausible:
        fx, fy, fw, fh = (int(v) for v in f)
        cx, cy = fx + fw / 2.0, fy + fh / 2.0
        if any(abs(cx - ox) < max(fw, ow) * 0.5 and abs(cy - oy) < max(fh, oh) * 0.5 for ox, oy, ow, oh in picked_centers):
            continue
        picked_centers.append((fx, fy, fw, fh))
        out.append((fx, fy, fw, fh))
        if len(out) >= 3:
            break
    return out

def make_crop(rgb, face_box):
    W, H = rgb.size
    l, t, cw, ch = face_crop_box(W, H, face_box)
    tile = rgb.crop((l, t, l + cw, t + ch)).resize(TILE, Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    tile.save(buf, format="PNG")
    crop_png = buf.getvalue()
    return crop_png, hash_bytes(crop_png)

limit = int(PARAMS.get("limit", 16))
chosen, chosen_crops, audit_skips = [], [], []
seen_originals = set()
seen_crops = set()
batch_stats = []
raw_cache = {}
cache_stats = {"legacyCropReviewed": 0, "legacyCropPicked": 0, "rawImageCacheHits": 0,
               "originalStoreHits": 0, "networkDownloads": 0}

# Reuse already-downloaded crops from prior prepared runs for THIS school (zero network for image bytes)
_legacy_school_crops = None
def local_legacy_crops(pid):
    global _legacy_school_crops
    if _legacy_school_crops is None:
        _legacy_school_crops = {}
        for f in sorted((OUT / "prepared").glob(school + "@*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                credits_by_id = {c["creditId"]: c for c in d.get("media", {}).get("credits", []) if isinstance(c, dict)}
                for mp in d.get("media", {}).get("people", []):
                    pid_m, cs, os_sha = mp.get("id"), mp.get("cropSha256"), mp.get("originalSha256")
                    credit = credits_by_id.get(mp.get("creditId"))
                    if not (pid_m and cs and os_sha and isinstance(credit, dict)):
                        continue
                    calc = hash_bytes(canonical_bytes(["alumni-entry-image-v1", school, pid_m, os_sha, credit.get("sourceUrl", ""), cs]))
                    if calc != mp.get("creditId"):
                        continue
                    cp = OUT / "crops" / (cs + ".png")
                    if not cp.is_file():
                        continue
                    lst = _legacy_school_crops.setdefault(pid_m, [])
                    if not any(x[1] == cs for x in lst):
                        lst.append((os_sha, cs, dict(credit), cp))
            except Exception:
                continue
    return _legacy_school_crops.get(pid, [])

_sha1_orig_map = None
def original_by_commons_sha1(sha1_hex):
    global _sha1_orig_map
    if not sha1_hex:
        return None
    if _sha1_orig_map is None:
        _sha1_orig_map = {}
        sdir = LEGACY_MEDIA / "sha1"
        odir = LEGACY_MEDIA / "originals"
        if sdir.is_dir() and odir.is_dir():
            try:
                for f in sdir.iterdir():
                    if not f.is_file():
                        continue
                    val = f.read_text().strip()
                    op = odir / val
                    if len(val) == 64 and op.is_file():
                        _sha1_orig_map[f.name] = (val, op)
            except Exception:
                pass
    hit = _sha1_orig_map.get(sha1_hex)
    if not hit:
        return None
    exp_sha, op = hit
    try:
        raw = op.read_bytes()
        if 1000 <= len(raw) <= 20 * 1024 * 1024 and hash_bytes(raw) == exp_sha:
            im = Image.open(io.BytesIO(raw))
            im.load()
            if im.format in ("JPEG", "PNG", "WEBP"):
                return raw
    except Exception:
        return None
    return None

def download_original_cached(url, sha1_hex=None):
    if url in raw_cache:
        return raw_cache[url]
    raw = original_by_commons_sha1(sha1_hex)
    if raw is not None:
        cache_stats["originalStoreHits"] += 1
        raw_cache[url] = raw
        return raw
    cache_path = IMAGE_CACHE / (hash_bytes(url.encode("utf-8")) + ".img")
    if cache_path.is_file():
        try:
            raw = cache_path.read_bytes()
            if 1000 <= len(raw) <= 20 * 1024 * 1024:
                im = Image.open(io.BytesIO(raw))
                im.load()
                if im.format in ("JPEG", "PNG", "WEBP"):
                    cache_stats["rawImageCacheHits"] += 1
                    raw_cache[url] = raw
                    return raw
        except Exception:
            pass
    for attempt in range(3):
        try:
            ir = client.get(url)
            if ir.status_code == 200 and 1000 <= len(ir.content) <= 20 * 1024 * 1024:
                raw = ir.content
                try:
                    tmp = cache_path.with_name(cache_path.name + f".tmp-{os.getpid()}")
                    tmp.write_bytes(raw)
                    os.replace(tmp, cache_path)
                except Exception:
                    pass
                cache_stats["networkDownloads"] += 1
                raw_cache[url] = raw
                return raw
        except Exception:
            pass
        time.sleep(1.5 * (attempt + 1))
    return None

for b_off in range(0, len(seeds), PHOTO_BATCH_SIZE):
    if len(chosen) >= limit:
        break
    b_idx = b_off // PHOTO_BATCH_SIZE
    batch = seeds[b_off:b_off + PHOTO_BATCH_SIZE]
    screened = screen_people_approved(batch)
    surviving = []
    policy_rejects = 0
    for s, (ok, why) in zip(batch, screened):
        if ok:
            surviving.append(s)
        else:
            policy_rejects += 1
            if len(audit_skips) < 120:
                audit_skips.append({"id": s["id"], "sourceRank": s["sourceRank"], "reason": "person_" + why})

    # Every chosen person is both person-agent approved (surviving) AND vision-agent verified below.
    picks = {}
    picks_crops, picks_origs = set(), set()

    # Phase A: reuse local already-downloaded crop PNGs (agent vision review cached by crop_sha)
    for s in surviving:
        if len(picks) >= limit:
            break
        for orig_sha, crop_sha, credit, cp in local_legacy_crops(s["id"])[:3]:
            if crop_sha in seen_crops or crop_sha in picks_crops or orig_sha in seen_originals or orig_sha in picks_origs:
                continue
            try:
                png = cp.read_bytes()
            except Exception:
                continue
            if hash_bytes(png) != crop_sha:
                continue
            cache_stats["legacyCropReviewed"] += 1
            try:
                tile_rgb = Image.open(io.BytesIO(png)).convert("RGB")
                ok_v = vision_verify_crop(png, crop_sha, image_data_uri_jpeg(tile_rgb))
            except Exception:
                ok_v = False
            if ok_v:
                picks[s["id"]] = (orig_sha, crop_sha, png, credit)
                picks_crops.add(crop_sha)
                picks_origs.add(orig_sha)
                cache_stats["legacyCropPicked"] += 1
                break

    # Phase B: for remaining slots, download via local image-cache (or Commons if never cached) + portrait review
    need_people = [s for s in surviving if s["id"] not in picks][: max((limit - len(picks)) * 4, 8)] if len(picks) < limit else []
    try:
        imageinfo = fetch_imageinfo(need_people) if need_people else {}
    except Exception:
        imageinfo = {}
    for s in need_people:
        if len(picks) >= limit:
            break
        person_picked = None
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
                continue
            width = info.get("width") or 0
            url = info.get("thumburl") if (info.get("thumburl") and width > 960) else info["url"]
            if not url.startswith("https://upload.wikimedia.org/") and not url.startswith("https://thumb.wikimedia.org/"):
                continue
            raw = download_original_cached(url, info.get("sha1"))
            if raw is None:
                if len(audit_skips) < 120:
                    audit_skips.append({"id": s["id"], "sourceRank": s["sourceRank"], "reason": "download_failed"})
                continue
            original_sha = hash_bytes(raw)
            if original_sha in seen_originals or original_sha in picks_origs:
                continue
            try:
                im = Image.open(io.BytesIO(raw))
                im.load()
                if im.format not in ("JPEG", "PNG", "WEBP"):
                    continue
                rgb = im.convert("RGB")
            except Exception:
                continue
            W, H = rgb.size
            if W < 120 or H < 150:
                continue
            full_uri = image_data_uri_jpeg(rgb)
            candidate_boxes = [("haar", b) for b in detect_face_boxes(rgb)]
            tried_crops = set()
            for _, face_box in candidate_boxes:
                crop_png, crop_sha = make_crop(rgb, face_box)
                if crop_sha in tried_crops:
                    continue
                tried_crops.add(crop_sha)
                try:
                    ok_c = vision_verify_crop(crop_png, crop_sha, full_uri)
                except Exception:
                    ok_c = False
                if ok_c:
                    person_picked = (original_sha, crop_sha, crop_png, meta, source_url, lic, fn)
                    break
            if person_picked is None:
                lbox = locate_face_box(full_uri, original_sha)
                if lbox is not None:
                    fx, fy = int(round(lbox[0] * W)), int(round(lbox[1] * H))
                    fw, fh = max(1, int(round((lbox[2] - lbox[0]) * W))), max(1, int(round((lbox[3] - lbox[1]) * H)))
                    crop_png, crop_sha = make_crop(rgb, (fx, fy, fw, fh))
                    if crop_sha not in tried_crops:
                        try:
                            ok_c = vision_verify_crop(crop_png, crop_sha, full_uri)
                        except Exception:
                            ok_c = False
                        if ok_c:
                            person_picked = (original_sha, crop_sha, crop_png, meta, source_url, lic, fn)
            if person_picked is not None:
                break
        if person_picked is not None:
            original_sha, crop_sha, crop_png, meta, source_url, lic, fn = person_picked
            credit_id = hash_bytes(canonical_bytes(["alumni-entry-image-v1", school, s["id"], original_sha, source_url, crop_sha]))
            credit = {
                "creditId": credit_id,
                "title": clean_credit_text("File:" + fn, "Wikimedia Commons image"),
                "sourceUrl": source_url,
                "author": clean_credit_text((meta.get("Artist") or {}).get("value", ""), "Wikimedia Commons contributor", limit=300),
                "license": lic[0],
                "licenseUrl": lic[1],
                "modifications": MODIFICATIONS,
            }
            picks[s["id"]] = (original_sha, crop_sha, crop_png, credit)
            picks_crops.add(crop_sha)
            picks_origs.add(original_sha)

    for s in surviving:
        if len(chosen) >= limit:
            break
        if s["id"] not in picks:
            if len(audit_skips) < 120:
                audit_skips.append({"id": s["id"], "sourceRank": s["sourceRank"], "reason": "no_agent_approved_portrait"})
            continue
        original_sha, crop_sha, crop_png, credit = picks[s["id"]]
        seen_originals.add(original_sha)
        seen_crops.add(crop_sha)
        cp_final = OUT / "crops" / (crop_sha + ".png")
        tmp_cp = cp_final.with_name(cp_final.name + f".tmp-{os.getpid()}")
        tmp_cp.write_bytes(crop_png)
        os.replace(tmp_cp, cp_final)
        item = dict(s)
        item.update(rank=len(chosen) + 1, originalSha256=original_sha, cropSha256=crop_sha, creditId=credit["creditId"])
        chosen.append(item)
        chosen_crops.append((crop_png, credit))

    batch_stats.append({"batch": b_idx, "offset": b_off, "batchSize": PHOTO_BATCH_SIZE,
                        "candidates": len(batch), "afterPersonScreen": len(surviving),
                        "policyRejected": policy_rejects, "accumulatedChosen": len(chosen)})

    batch_stats.append({"batch": b_idx, "offset": b_off, "batchSize": PHOTO_BATCH_SIZE,
                        "candidates": len(batch), "afterPersonScreen": len(surviving),
                        "policyRejected": policy_rejects, "accumulatedChosen": len(chosen)})

client.close()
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
if webp[:4] != b"RIFF" or webp[8:16] != b"WEBPVP8 " or len(webp) > 2 * 1024 * 1024:
    raise SystemExit("webp encoding is not single-chunk lossy VP8")

credits = [c for _, c in chosen_crops]
media = build_media(school, chosen, sprite, credits)

stem = f"{school}@{data_version}"
webp_path = OUT / "prepared" / (stem + ".webp")
json_path = OUT / "prepared" / (stem + ".json")
webp_tmp = OUT / "prepared" / (stem + f".webp.tmp-{os.getpid()}")
webp_tmp.write_bytes(webp)
os.replace(webp_tmp, webp_path)

agent_people = [{"id": x["id"], "rank": x["rank"], "names": x["names"],
                 "descriptions": x["descriptions"], "relationshipVerified": True,
                 "creditId": x["creditId"], "originalSha256": x["originalSha256"],
                 "cropSha256": x["cropSha256"]} for x in chosen]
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
    "reviewPolicy": REVIEW_POLICY, "visionModel": GW_MODEL, "imageCacheStats": cache_stats,
    "orderBy": "wikipedia_en_in_degree_desc", "photoBatchSize": PHOTO_BATCH_SIZE,
    "batchStats": batch_stats,
    "agentPeople": agent_people, "media": media, "webPBase64Sha256": sha,
    "attendanceEvidenceCounts": {x["id"]: x["attendanceEvidenceCount"] for x in chosen},
    "selectionInDegree": {x["id"]: x.get("enDegree") for x in chosen},
    "sourceRanks": {x["id"]: x["sourceRank"] for x in chosen},
    "skips": audit_skips[:60],
}
json_tmp = OUT / "prepared" / (stem + f".json.tmp-{os.getpid()}")
json_tmp.write_text(json.dumps(prepared, ensure_ascii=False, indent=2), encoding="utf-8")
os.replace(json_tmp, json_path)
sheet.save(OUT / "previews" / (stem + ".png"), format="PNG")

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
                          limit=16, pool_size=50, out_dir=DEFAULT_OUT_DIR, host="229", venv_python=DEFAULT_PHOTO_VENV_PYTHON,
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
              "limit": limit, "pool_size": pool_size, "photo_batch_size": pool_size, "review_policy": "agent-portrait-zhpolitics-v1", "out_dir": out_dir, "opencc_dir": opencc_dir,
              "manifest_path": manifest_path, "manifest_sha256": manifest_sha256,
              "require_sources_attendance": require_sources_attendance, "node_bin": node_bin}
    cmd_script = build_prepare_script(params)
    raw = run_remote_python(host, venv_python, cmd_script, timeout=600)
    return json.loads(raw.strip().splitlines()[-1])
