"""Runs inside the container: opens an application, tries everything in it, and takes pictures of its screens."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from browser import Broken, Browser  # noqa: E402

PICTURES, MAP = 5, 9000
LONGEST = "(function longest(at) { return at && typeof at === 'object' ? Math.max(Array.isArray(at) && at[0] && typeof at[0] === 'object' ? at.length : 0, ...Object.values(at).map(longest)) : 0; })(RT.initial.data)"


def place(browser: Browser) -> str:
    """Where the code stops making sense."""
    lines = browser.js("document.getElementById('code').textContent").split("\n")
    browser.call("Runtime.enable")
    wrong = browser.call("Runtime.compileScript", expression="(() => {\n" + "\n".join(lines) + "\n})", sourceURL="", persistScript=False).get("exceptionDetails")
    if not wrong:
        return ""
    at, column = min(wrong["lineNumber"] - 1, len(lines) - 1), wrong["columnNumber"]
    before = "\n".join([*lines[max(0, at - 3) : at], lines[at][:column]])[-400:]
    return f". It was found at the place marked with <HERE>, and the mistake is there or shortly before:\n{before}<HERE>{lines[at][column : column + 120]}"


def look(folder: Path, out: Path) -> dict:
    row = json.loads((folder / "design.json").read_text(encoding="utf-8"))
    width, height, scale = row["screen"]
    size = round(width / scale), round(height / scale)
    with Browser(size, scale) as browser:
        browser.open(f"file://{folder}/app.html")
        errors = browser.js("RT.errors")
        if errors:
            return {"problems": [["start", text + place(browser) if "SyntaxError" in text else text] for text in errors], "screens": []}
        browser.js((HERE / "probe.js").read_text(encoding="utf-8").replace("const Probe =", "window.Probe =", 1) + "; 1")
        found = browser.js("Probe.explore(24, 20)")
        chosen = sorted((screen for screen in found["screens"] if not any(step.startswith("type ") for step in screen["way"])), key=lambda screen: len(screen["way"]))
        chosen = [chosen[round(i * (len(chosen) - 1) / max(1, min(PICTURES, len(chosen)) - 1))] for i in range(min(PICTURES, len(chosen)))]
        found["pictures"] = []
        # The layout is judged from a screen on which nothing is open.
        clear = next((screen for screen in sorted(found["screens"], key=lambda screen: len(screen["way"])) if not screen["open"]), found["screens"][0] if found["screens"] else None)
        if clear:
            browser.js(f"RT.set({json.dumps(clear['state'])}); 1")
            browser.settle()
            (out / "judge.png").write_bytes(browser.picture())
        for number, screen in enumerate(chosen):
            browser.js(f"RT.set({json.dumps(screen['state'])}); 1")
            browser.settle()
            (out / f"look-{number}.png").write_bytes(browser.picture())
            found["pictures"].append(screen["way"])
        found["longest"] = browser.js(LONGEST)
        found["map"] = "\n".join(f"- {'after ' + ', then '.join(screen['way']) if screen['way'] else 'the first screen'}: {screen['has']}" for screen in found["screens"])[:MAP]
        found["screens"] = [{"way": screen["way"], "id": screen["id"]} for screen in found["screens"]]
        return found


if __name__ == "__main__":
    folder, out = map(Path, sys.argv[1:3])
    try:
        found = look(folder, out)
    except (Broken, OSError) as error:
        found = {"problems": [["start", str(error)]], "screens": []}
    (out / "look.json").write_text(json.dumps(found, ensure_ascii=False, indent=1), encoding="utf-8")
