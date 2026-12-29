"""Research exposes one sealed packet to a fresh model session."""

import sys
from importlib.metadata import version
from pathlib import Path

from backend.harness import gateway
from backend.harness.receipts import digest, encode, now, require, save_json
from .inference import SKILL, read_json

HERE = Path(__file__).resolve().parent
SKILL_PATH = HERE.parents[2] / "skills/unirank-research/SKILL.md"


def skill():
    data = SKILL_PATH.read_text("utf8")
    require(digest(data.encode()) == SKILL, "skill changed")
    return data[data.index("1. "):].strip()


def environment():
    harness = Path(gateway.__file__).parent
    lock = (harness / "requirements.txt").read_text("utf8")
    for line in lock.splitlines():
        package, expected = line.split("==")
        require(version(package) == expected, "runtime dependency drift")
    return {
        "python": sys.version.split()[0],
        "lock": digest(lock.encode()),
        "adapter": digest({
            f.relative_to(HERE.parents[2]).as_posix(): digest(f.read_text("utf8").encode())
            for directory in (HERE.parent, harness) for f in directory.rglob("*.py")
        }),
    }


async def run(folder, packet, prompt, *, claim, mock=None):
    calls = []

    async def read_school_packet(qid: str) -> str:
        """Read the sealed public originals for the assigned QID once."""
        require(qid == packet["qid"] and not calls, "tool scope")
        data = (folder / "packet.json").read_bytes()
        require(data == encode(packet).encode() and len(data) < 90000, "packet drift")
        call = {"tool": "read_school_packet", "state": "ok", "task": digest(data), "at": now()}
        save_json(folder / "tool.json", call)
        calls.append(call)
        return data.decode()

    tool = gateway.ReadTool(read_school_packet, {"qid": packet["qid"]}, calls)
    result = await gateway.generate(
        folder, prompt, skill(), lambda text: read_json(packet["qid"], text),
        tool=tool, claim=claim, mock=mock, config="RESEARCH",
    )
    return dict(result, skill=True, trace={"loaded_before_read": True}, calls=calls)
