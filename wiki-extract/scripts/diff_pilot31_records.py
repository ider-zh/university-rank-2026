"""Field-level diff between the sealed pilot records and a review replay.

Independent of the integration branch's compare(): it reports every differing record and
every differing top-level or sentence field, so a change that is not a verdict change
cannot hide behind a summary.

    python -B scripts/diff_pilot31_records.py <before.jsonl> <after.jsonl>
"""
import json
import sys
from collections import Counter
from pathlib import Path


def load(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    before, after = load(sys.argv[1]), load(sys.argv[2])
    if len(before) != len(after):
        raise SystemExit(f"record count differs: {len(before)} vs {len(after)}")
    print("records", len(before))
    for name, rows in (("before", before), ("after", after)):
        print(f"{name}_decisions", dict(sorted(Counter(r["decision"] for r in rows).items())))
        print(f"{name}_evidence", dict(sorted(Counter(r["evidence_state"] for r in rows).items())))
    print("fixture_true", sum(1 for r in after if r["fixture"]))
    print("period_verified_true", sum(1 for r in after if r["period"]["verified"]))

    changed = []
    payload_drift = []
    for old, new in zip(before, after):
        for wo, wn in zip(old["wikipedia_evidence"], new["wikipedia_evidence"]):
            for eo, en in zip(wo["evidence"], wn["evidence"]):
                for key in eo:
                    if key != "status" and eo[key] != en.get(key):
                        payload_drift.append((old["record_id"], key))
        if old == new:
            continue
        top = sorted(k for k in set(old) | set(new) if old.get(k) != new.get(k))
        sentences = []
        for wo, wn in zip(old["wikipedia_evidence"], new["wikipedia_evidence"]):
            for eo, en in zip(wo["evidence"], wn["evidence"]):
                if eo != en:
                    sentences.append({k: [eo.get(k), en.get(k)] for k in eo if eo.get(k) != en.get(k)})
        changed.append((old["record_id"], top, sentences))

    print("changed_records", len(changed))
    for record_id, top, sentences in changed:
        print(" ", record_id, top, "sentence_changes", len(sentences))
        for sentence in sentences:
            print("    ", sentence)
    print("non_status_payload_changes", len(payload_drift))
    for item in payload_drift[:10]:
        print("  !", item)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
