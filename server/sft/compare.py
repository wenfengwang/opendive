"""Side-by-side Wilson-interval tables of eval_duplex.py runs on the ids all runs share.

    python compare.py OUT.md RUN_A.jsonl RUN_B.jsonl [...]     (names are the file stems)
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from summarize import fmt

GROUPS = [
    ("OS-Atlas screens, held-out images, click, English", lambda r: r["source"] in ("linux", "macos", "web") and r["lang"] == "en" and r["kind"] == "point"),
    ("OS-Atlas screens, held-out images, click, Mandarin request", lambda r: r["source"] in ("linux", "macos", "web") and r["lang"] == "zh" and r["kind"] == "point"),
    ("ScreenSpot-v2 desktop and web (out of distribution), click", lambda r: r["source"].startswith("ss2") and r["kind"] == "point"),
    ("Rendered smoke pages (out of distribution), click, English", lambda r: r["source"] == "synth-synth" and r["lang"] == "en"),
    ("Rendered smoke pages, click, Mandarin request", lambda r: r["source"] == "synth-synth" and r["lang"] == "zh"),
    ("Rendered desktop scenes (out of distribution), click", lambda r: r["source"] == "synth-desktop"),
    ("type / scroll / press / hotkey / wait / finish, English", lambda r: r["kind"] == "text" and r["lang"] == "en"),
    ("type / scroll / press / hotkey / wait / finish, Mandarin", lambda r: r["kind"] == "text" and r["lang"] == "zh"),
    ("No request (speech not addressed to the computer, or silence)", lambda r: r["kind"] == "silent"),
]


def main() -> None:
    out, files = sys.argv[1], sys.argv[2:]
    runs = {Path(f).stem: {r["id"]: r for r in map(json.loads, open(f))} for f in files}
    common = set.intersection(*(set(v) for v in runs.values()))
    lines = [f"Cases shared by all runs: {len(common)}", ""]
    for title, pick in GROUPS:
        lines.append(f"### {title}")
        lines.append("")
        lines.append("| run | n | wrote a command | valid syntax | outcome | median miss of wrong clicks (px) |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for name, rows in runs.items():
            rs = [rows[i] for i in sorted(common) if pick(rows[i])]
            if not rs:
                continue
            kind = rs[0]["kind"]
            responded = sum(1 for r in rs if r["ready"])
            valid = sum(1 for r in rs if r["ready"] and not r["rejected"])
            if kind == "point":
                outcome = "click inside target " + fmt(sum(1 for r in rs if r.get("hit")), len(rs))
                misses = sorted(r["miss_px"] for r in rs if r.get("miss_px") is not None and not r.get("hit"))
                miss = f"{misses[len(misses) // 2]:.0f}" if misses else "-"
            elif kind == "text":
                outcome = "exact command " + fmt(sum(1 for r in rs if r.get("exact")), len(rs))
                miss = "-"
            else:
                outcome = "false trigger " + fmt(responded, len(rs))
                miss = "-"
            lines.append(f"| {name} | {len(rs)} | {fmt(responded, len(rs))} | {fmt(valid, len(rs))} | {outcome} | {miss} |")
        lines.append("")
    Path(out).write_text("\n".join(lines))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
