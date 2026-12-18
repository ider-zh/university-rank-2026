"""Verify isolation and optionally byte-compare a production Pages build."""
from pathlib import Path
import re
import sys


def verify(path,original=None):
    files={p.relative_to(path).as_posix():p for p in path.rglob("*") if p.is_file()}
    additions={"_headers","system/status.html","system/panel.js","system/panel.css"}
    assert additions <= files.keys()
    if original:
        old={p.relative_to(original).as_posix():p for p in original.rglob("*") if p.is_file()}
        assert files.keys()-old.keys()==additions
        assert all(files[k].read_bytes()==f.read_bytes() for k,f in old.items())
        print(len(old),"original files identical")
    assert b'noindex, nofollow' in files["system/status.html"].read_bytes()
    assert b'X-Robots-Tag: noindex, nofollow' in files["_headers"].read_bytes()
    for name,f in files.items():
        if name=="_headers":
            continue
        data=f.read_bytes().lower().replace(b"\\/",b"/").replace(b"%2f",b"/")
        assert b"/system/status" not in data, name
        if name in additions:
            assert not re.search(rb"(?:192\.168\.|127\.0\.0\.|localhost|https?://(?!api\.unirank\.net))",data)
    print(len(files),"files checked, no incoming status references")


if __name__=="__main__":
    verify(*map(Path,sys.argv[1:]))
