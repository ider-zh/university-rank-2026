"""Reproduce an approved, article-only handoff without platform or model transport."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from .quota import PT, utc
from .workflow import atomic, rows, run


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def assemble(accounts, digest, articles, selection, output, *, observed, usage=None):
    summary = json.loads((accounts / "summary.json").read_bytes())
    for name in ("accounts.jsonl", "public.jsonl", "ranked.jsonl"):
        if checksum(accounts / name) != summary["files"][name]:
            raise ValueError("changed roster")
    if digest != summary["files"]["accounts.jsonl"]:
        raise ValueError("wrong batch")
    public = {(r["qid"], r["platform"], r["account_id"]) for r in rows(accounts / "public.jsonl")}
    verified = {key[0] for key in public}
    if len(public) != summary["public"] or len(verified) != summary["schools_verified"]:
        raise ValueError("approval mismatch")
    at = datetime.fromisoformat(observed)
    if not at.tzinfo or at > utc():
        raise ValueError("invalid cutoff")
    if output.exists():
        raise FileExistsError("choose an unused release directory")
    output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp).resolve()
        status = run(root, accounts / "accounts.jsonl", schools=accounts / "ranked.jsonl",
                     total=summary["schools_total"], articles=articles, selection=selection, clock=lambda: at)
        path = root / "video"
        for name in ("videos.jsonl", "series.jsonl"):
            for school in rows(path / name):
                for item in school.get("items", [school]):
                    if ((school["qid"], item["platform"], item["account_id"]) not in public
                            or datetime.fromisoformat(item["expires_at"]) <= utc()):
                        raise ValueError("inactive publication")
        sources = json.loads((root / "sources.json").read_bytes())
        sources.update(accounts_sha256=digest, video_accounts_pending=status["accounts_pending"],
                       video_conflicts=status["conflicts"], video_schools_verified=status["schools_verified"])
        status.update({k: summary[k] for k in ("schools_verified", "accounts_pending", "conflicts")})
        if usage:
            report = json.loads(usage.read_bytes())
            if report["day_pt"] != at.astimezone(PT).date().isoformat():
                raise ValueError("quota window mismatch")
            yt = report["youtube"]
            if len(yt["channels.list"]) != yt["local_read_debit"]:
                raise ValueError("ledger mismatch")
            status.update(read_used=yt["local_read_debit"], read_limit=yt["read_limit"],
                          search_used=yt["search.list"], search_limit=yt["search_limit"],
                          proxy_fallbacks=yt["fallbacks"], agent_calls=len(report["agent"]))
            sources.update(youtube_data_api=yt["state"], youtube_atom=yt["atom"],
                           bilibili=report["bilibili"]["state"])
        for name, obj in (("status", status), ("sources", sources)):
            atomic(path / (name + ".json"), json.dumps(obj, sort_keys=True) + "\n")
        shutil.copyfile(articles, path / "article-evidence.jsonl")
        shutil.copyfile(selection, path / "mapping.json")
        manifest = dict(accounts_sha256=digest, updated_at=status["updated_at"],
                        usage_sha256=checksum(usage) if usage else None,
                        files={p.name: checksum(p) for p in sorted(path.iterdir())})
        atomic(path / "summary.json", json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        path.rename(output)
        return manifest


def main():
    parser = argparse.ArgumentParser()
    for key in ("accounts", "articles", "selection", "output", "usage"):
        parser.add_argument("--" + key, required=key != "usage", type=Path)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--observed", required=True)
    print(json.dumps(assemble(**vars(parser.parse_args())), sort_keys=True))


if __name__ == "__main__":
    main()
