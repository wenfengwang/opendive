"""The shell of the Ubuntu desktop without a screen. Runs in the Ubuntu image, for desk.py, and answers every line of JSON with one line of JSON:

    {"home": "home.tar", "ways": [["ls Documents > list.txt"], ...]}    what is different among the files after the commands of each way, each time from the same start

The answer is {"facts": [{"files list.txt": what `inside.content` says of it, or None}, ...]} or {"error": why}.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import inside  # noqa: E402

SECONDS = 20


def begin(tar):
    for path in inside.HOME.iterdir():
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    subprocess.run(["tar", "-xf", tar, "-C", inside.HOME], check=True)


def after(ask):
    out = []
    for commands in ask["ways"]:
        begin(ask["home"])
        before = inside.files()["files"]
        run = subprocess.run(["bash", "-c", "\n".join(["set -e", *commands])], cwd=inside.HOME, env=os.environ | {"HOME": str(inside.HOME), "LANG": "en_US.UTF-8"}, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=SECONDS)
        if run.returncode:
            raise ValueError(f"the shell says: {run.stderr.strip()[-300:]}")
        now = inside.files()["files"]
        out.append({f"files {name}": now.get(name) for name in sorted({*before, *now}) if before.get(name) != now.get(name)})
    return out


if __name__ == "__main__":
    for line in sys.stdin:
        try:
            answer = {"facts": after(json.loads(line))}
        except Exception as problem:
            answer = {"error": f"{type(problem).__name__}: {problem}"[:500]}
        print(json.dumps(answer, ensure_ascii=False), flush=True)
