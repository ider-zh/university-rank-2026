import io
import json
from pathlib import Path, PurePosixPath
import os
import sys
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(os.environ["UNIRANK_DATA_ROOT"])


def main():
    result = subprocess.run([sys.executable, str(Path(__file__).with_name("sample.py"))],
                            cwd=Path(os.environ["UNIRANK_DIST"]).parent,
                            stdout=subprocess.PIPE, check=True, timeout=600)
    with tempfile.TemporaryDirectory(prefix=".export-staging-", dir=ROOT) as tmp:
        staging = Path(tmp)
        with zipfile.ZipFile(io.BytesIO(result.stdout)) as archive:
            for name in archive.namelist():
                p = PurePosixPath(name)
                if p.is_absolute() or ".." in p.parts or p.parts[0] not in {"public", "reports", "src"}:
                    raise ValueError(f"Unexpected archive path: {name}")
            archive.extractall(staging)
        subprocess.run(["node", str(Path(__file__).with_name("optimize-assets.mjs")), str(staging)], check=True)
        subprocess.run(["node", str(Path(__file__).with_name("simplify-zh.mjs")), str(staging)], check=True)
        subprocess.run(["node", str(Path(__file__).with_name("validate-data.mjs")), str(staging)], check=True)
        pointer = json.loads((staging / "src/data/release.json").read_text())
        release = pointer["release"]
        targets = [f"public/data/{release}", f"public/media/{release}", f"reports/{release}"]
        for path in targets:
            if (ROOT / path).exists():
                raise FileExistsError(f"Release already exists: {path}")
        for path in targets:
            (ROOT / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(staging / path), ROOT / path)
        (ROOT / "src/data").mkdir(parents=True, exist_ok=True)
        # The generated pointer changes only after the complete release is validated and copied.
        (staging / "src/data/release.json").replace(ROOT / "src/data/release.json")
        print(f"Export complete: {release}")


if __name__ == "__main__":
    main()
