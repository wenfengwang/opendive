"""Runs inside the container: makes the changes that the model has answered with, except those that break the JavaScript."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from browser import Browser  # noqa: E402
from page import mended  # noqa: E402

if __name__ == "__main__":
    folder, out = map(Path, sys.argv[1:3])
    draft = json.loads((folder / "draft.json").read_text(encoding="utf-8"))
    with Browser((800, 600)) as browser:
        css, js, made, left_out = mended(draft["css"], draft["js"], draft["answer"], lambda code: browser.js(f"(code => {{ try {{ new Function(code); return true; }} catch {{ return false; }} }})({json.dumps(code)})"))
    (out / "mended.json").write_text(json.dumps({"css": css, "js": js, "fitted": [made, left_out]}, ensure_ascii=False), encoding="utf-8")
