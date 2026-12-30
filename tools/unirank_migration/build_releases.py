"""Build one immutable domain release per invocation."""
import argparse
import ast
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

from .common import direct, mode, require

BASE = "74c1c3e7220f241c1c0d6884b36e2f72f3aacca8"
SCOPES = ("backend/ranking/rosters", "backend/pipelines/wiki/global_rank")
SERVICE = "infra/harness/service.py"


def patch(raw):
    text = raw.decode()
    lines = text.splitlines(keepends=True)
    tree = ast.parse(text)
    funcs = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == "configure"]
    require(len(funcs) == 1 and "UNIRANK_SEED_BUNDLE" not in text, "unknown or patched configure")
    body = funcs[0].body
    loops = [s for s in body if isinstance(s, ast.For) and ast.unparse(s.iter) == "list(os.environ)"]
    require(len(loops) == 1 and "del os.environ[key]" in ast.unparse(loops[0]), "environment cleanup")
    loop = loops[0]
    updates = [s for s in body if isinstance(s, ast.Expr) and ast.unparse(s).startswith("os.environ.update(")]
    require(len(updates) == 1 and updates[0].lineno > loop.end_lineno
            and "UNIRANK_ROSTER_ROOT=str(ROSTER)" in ast.unparse(updates[0])
            and "Path(sys.executable) == PYTHON" in text and "config.resolve() == config" in text,
            "harness guard drift")
    eol = "\r\n" if b"\r\n" in raw else "\n"
    lines.insert(loop.end_lineno, '    os.environ["UNIRANK_SEED_BUNDLE"] = seed_bundle' + eol)
    lines.insert(loop.lineno - 1, '    seed_bundle = os.environ.get("UNIRANK_SEED_BUNDLE") or '
                 '"/data/unirank/releases/university-seeds"' + eol)
    result = "".join(lines)
    compile(result, SERVICE, "exec")
    return result.encode()


def fingerprint(path):
    if path.is_symlink():
        return "link:" + os.readlink(path)
    if path.is_dir():
        return "dir"
    if path.is_file():
        with path.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    raise ValueError(f"unexpected file type: {path}")


def contents(root):
    return {p.relative_to(root).as_posix(): fingerprint(p) for p in sorted(root.rglob("*"))}


def differences(a, b):
    result = {}
    for scope in SCOPES:
        x, y = (contents(direct(r / scope)) for r in (a, b))
        require(x and y, f"missing scope: {scope}")
        for name in sorted(x.keys() | y.keys()):
            if x.get(name) != y.get(name):
                result[scope + "/" + name] = [x.get(name), y.get(name)]
    return result


def overlay(args, tmp):
    names = args.overlay
    commit = args.pool_commit
    if args.pool_src:
        require(names and commit and re.fullmatch("[a-f0-9]{40}", commit),
                "directory overlay needs --overlay and --pool-commit")
        source = direct(args.pool_src)
    else:
        def git(*cmd, **kw):
            return subprocess.run(["git", "--git-dir", args.pool_git_dir, *cmd], check=True,
                                  stderr=subprocess.PIPE, **kw)

        def read(*cmd):
            return git(*cmd, stdout=subprocess.PIPE).stdout.decode().strip()

        commit = read("rev-parse", "--verify", "--end-of-options", args.pool_ref + "^{commit}")
        base = read("rev-parse", "--verify", "--end-of-options", args.pool_base + "^{commit}")
        git("merge-base", "--is-ancestor", base, commit)
        if not names:
            names = read("diff", "--no-renames", "--name-only", "-z", base, commit,
                         "--", "backend", "tests").rstrip("\0").split("\0")
        source = tmp / "pool"
    require(names and len(set(names)) == len(names), "empty or duplicate overlay")
    for name in names:
        require(re.fullmatch(r"(backend|tests)/[\w./-]+", name) and ".." not in Path(name).parts
                and Path(name).as_posix() == name, f"invalid overlay: {name}")
    if not args.pool_src:
        with tempfile.TemporaryFile(dir=tmp) as stream:
            git("archive", commit, "--", *names, stdout=stream)
            stream.seek(0)
            with tarfile.open(fileobj=stream) as archive:
                require({m.name for m in archive if not m.isdir()} == set(names)
                        and all(m.isdir() or m.isfile() for m in archive), "archive scope")
                archive.extractall(source, filter="data")
    return source, commit, sorted(names)


def build(args):
    src, parent = direct(args.source), direct(args.output)
    require(re.fullmatch(r"[A-Za-z0-9][\w.-]*", args.release_id), "release id")
    dst = direct(parent / args.release_id)
    require(src.is_dir() and not parent.is_relative_to(src) and not dst.exists(), "unsafe destination")
    patched = patch(direct(src / SERVICE).read_bytes())
    with tempfile.TemporaryDirectory() as folder:
        pool, commit, names = overlay(args, Path(folder))
        for name in names:
            require(direct(pool / name).is_file() and not direct(src / name).is_dir(), name)
        meta = dict(source=src.name, release=args.release_id, poolRef=args.pool_ref, poolCommit=commit,
                    overlay=names, patch="configure: restore UNIRANK_SEED_BUNDLE after cleanup",
                    serviceSha256=hashlib.sha256(patched).hexdigest(), apply=args.apply)
        if not args.apply:
            return meta
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as stage:
            copy = Path(stage) / args.release_id
            shutil.copytree(src, copy, symlinks=True)
            for name in names:
                target = direct(copy / name)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(pool / name, target)
            direct(copy / SERVICE).write_bytes(patched)
            meta["contentSha256"] = hashlib.sha256(json.dumps(contents(copy), sort_keys=True).encode()).hexdigest()
            with (copy / "migration-release.json").open("x") as file:
                json.dump(meta, file, indent=2)
            copy.rename(dst)
        return meta


def main(argv=None):
    parser = argparse.ArgumentParser()
    mode(parser)
    parser.add_argument("--diff-check", nargs=2, type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--release-id")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--pool-src", type=Path)
    group.add_argument("--pool-git-dir", type=Path)
    parser.add_argument("--pool-base", default=BASE)
    parser.add_argument("--pool-ref")
    parser.add_argument("--pool-commit")
    parser.add_argument("--overlay", action="append")
    args = parser.parse_args(argv)
    if args.diff_check:
        result = differences(*args.diff_check)
        if args.apply:
            require(args.report, "missing --report")
            with direct(args.report).open("x") as f:
                json.dump(result, f, indent=2)
    else:
        require(args.source and args.output and args.release_id and
                (args.pool_src or (args.pool_git_dir and args.pool_ref)), "missing build arguments")
        result = build(args)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
