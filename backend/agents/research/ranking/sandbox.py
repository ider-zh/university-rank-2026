"""Linux-only, fail-closed Poppler/Tesseract runner. No shell or fallback parser."""

import subprocess
import tempfile
from pathlib import Path

from backend.ranking.rosters.roster_client import require
from ..store import digest


def parse(program, args, *, document=None, pixels=None, tools=None, timeout=30, limit=5_000_000):
    require(program in {"pdfinfo", "pdftotext", "pdftoppm", "tesseract"}, "document program")
    require(0 < timeout <= 90 and 0 < limit <= 7_000_000, "reader limits")
    # The sandbox receives one byte stream, no host file paths, environment, network or writable mount.
    cmd = [
        "/usr/bin/prlimit",
        "--as=805306368",
        "--cpu=" + str(timeout),
        "--fsize=" + str(limit),
        "--nofile=64",
        "--core=0",
        "--",
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--dev",
        "/dev",
        "--dir",
        "/usr/bin",
        "--ro-bind",
        "/usr/lib",
        "/usr/lib",
        "--ro-bind",
        "/lib",
        "/lib",
    ]
    for name in ("/lib64", "/usr/share/poppler", "/usr/share/fonts", "/etc/fonts", "/etc/ld.so.cache"):
        if Path(name).exists():
            cmd += ["--ro-bind", name, name]
    if program == "tesseract":
        from .ocr import verified_engine

        verified_engine(tools)
        require(document is None and pixels.startswith(b"P5") and len(pixels) <= 7_000_000, "image data")
        data = pixels
        cmd += [
            "--ro-bind",
            str(tools),
            "/reader",
            "--setenv",
            "TESSDATA_PREFIX",
            "/reader",
            "--setenv",
            "LD_LIBRARY_PATH",
            "/reader",
            "--setenv",
            "OMP_THREAD_LIMIT",
            "1",
            "--setenv",
            "OMP_NUM_THREADS",
            "1",
        ]
        exe = "/reader/tesseract"
    else:
        require(
            pixels is None and tools is None and document.resolve() == document.absolute(), "document path"
        )
        data = document.read_bytes()
        require(data.startswith(b"%PDF-") and digest(data) == document.name, "source digest")
        exe = "/usr/bin/" + program
        cmd += ["--ro-bind", exe, exe]
    # The host UID can already exceed 128 tasks before bwrap creates its user namespace.
    # Apply the same hard and soft process limit inside it, before executing any reader.
    cmd += [
        "--ro-bind", "/usr/bin/prlimit", "/usr/bin/prlimit",
        "--remount-ro", "/", "--", "/usr/bin/prlimit", "--nproc=128", "--", exe, *args,
    ]
    with tempfile.TemporaryFile() as out:
        subprocess.run(
            cmd,
            input=data,
            stdout=out,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
            check=True,
            env={"PATH": "/usr/bin", "LANG": "C.UTF-8"},
            shell=False,
        )
        out.seek(0)
        result = out.read(limit + 1)
        require(len(result) < limit, "reader output limit")
        return result


def raster(doc, page, size, region=()):
    require(type(page) is int and 1 <= page <= 60 and 1 <= size <= 5000, "raster bounds")
    args = ["-singlefile", "-f", str(page), "-l", str(page), "-scale-to", str(size), "-gray"]
    if region:
        for flag, value in zip(("-x", "-y", "-W", "-H"), region, strict=True):
            require(type(value) is int and 0 <= value <= 6000, "crop bounds")
            args.extend([flag, str(value)])
    return parse("pdftoppm", [*args, "-"], document=doc, limit=200000 if region else 7000000)
