"""Success counts with Wilson 95% intervals from tools/scenario.py reports.

    python scn_summary.py OUT.json REPORT.json [REPORT.json ...]       (file names: CONFIG_VOICE_MODE_SCENARIO[_TASK].json)
"""

import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from summarize import fmt


def main() -> None:
    out, files = sys.argv[1], sys.argv[2:]
    cells: dict[tuple, dict] = defaultdict(lambda: defaultdict(list))
    for f in files:
        parts = Path(f).stem.split("_")
        config, voice, mode, scenario = parts[:4]
        task = parts[4] if len(parts) > 4 else ""
        for run in json.loads(Path(f).read_text())["runs"]:
            cell = cells[(config, voice, mode, scenario, task)]
            if scenario == "multistep":
                cell["success"].append(run["multistep"]["success"])
                cell["steps_written"].append(len([c for c in run["commands"]]))
            elif scenario == "interrupt":
                i = run["interrupt"]
                cell["typing_started"].append(bool(i["typing_started"]))
                if i["typing_started"]:
                    cell["old_updates_after"].append(bool(i["old_updates_after"]))
                    cell["new_command_after"].append(bool(i["new_commands_after"]))
                    cell["new_click_on_submit"].append(any(i["new_click_hits_submit"]))
            cell["skipped_units"].append(run["skipped_units"])
    result = {}
    for key, cell in sorted(cells.items()):
        label = "|".join(k for k in key if k)
        row = {}
        for name, vals in cell.items():
            if name in ("skipped_units", "steps_written"):
                row[name] = f"median {sorted(vals)[len(vals) // 2]}"
            else:
                row[name] = fmt(sum(vals), len(vals))
        result[label] = row
        print(label, row)
    Path(out).write_text(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
