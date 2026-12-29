"""Evidence-bound trilingual school profiles."""

import os

SCHEMA_VERSION = "school-profile-v1"
MODEL = "newapi/qwen4-35b-a3b"
GATE_URL = os.getenv("UNIRANK_220_BASE_URL", "http://127.0.0.1:8899")

FIXED_QIDS = [
    "Q13371",
    "Q49088",
    "Q34433",
    "Q16952",
    "Q16955",
    "Q11942",
    "Q738236",
    "Q336264",
    "Q15570",
    "Q221653",
    "Q152838",
    "Q632558",
]

# ACCEPTANCE.md says "first three: Tsinghua, Columbia, Kyoto". The fixed QID
# list's first three are Harvard/Oxford; the name->QID mapping below is verified
# against ranking.json and the mismatch is reported, not silently rewritten.
PRIORITY_NAMES = {
    "zh": ["清华大学", "哥伦比亚大学", "京都大学"],
    "en": ["Tsinghua University", "Columbia University", "Kyoto University"],
}
PRIORITY_QIDS = ["Q16955", "Q49088", "Q336264"]

LOCALES = ("zh", "en", "ja")
