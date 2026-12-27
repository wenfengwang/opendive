"""Runs inside the container: does played tasks once more in an application that lacks the entry they are about, and finds out that it is not there.

    python3 -I absent.py WORK OUT SEED

WORK/twins.jsonl has the played tasks. The way goes to the place where the task has found its entry, and to both ends of the list there. Nothing is changed.
"""

import json
import random
import re
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from browser import Broken  # noqa: E402
from play_app import Player  # noqa: E402

ALIKE, FEWEST, MOST_INPUTS = 0.75, 4, 14
# The entries of lists that a task changes or deletes. What is changed elsewhere, and what is new, comes without an entry.
TOUCHED = """(start, wanted) => {
    const out = [], same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    const walk = (a, b, path) => {
        if (Array.isArray(a) && a.length && a.every(e => e && typeof e === 'object' && 'id' in e)) {
            const now = new Map((Array.isArray(b) ? b : []).map(e => [e.id, e]));
            for (const e of a) if (!same(e, now.get(e.id))) out.push({ path, entry: e });
            for (const id of now.keys()) if (!a.some(e => e.id === id)) out.push({ path, entry: null });
        } else if (a && b && typeof a === 'object' && typeof b === 'object') for (const key of new Set([...Object.keys(a), ...Object.keys(b)])) walk(a[key], b[key], [...path, key]);
        else if (!same(a, b)) out.push({ path, entry: null });
    };
    walk(start, wanted, []);
    return out;
}"""
# Which of these steps are on the page now, and which of them can be seen.
PLACES = """steps => steps.map(step => { const c = Probe.controls(RT.root).find(c => c.op === step.op && c.call === step.call); return [!!c, !!c && Hand.visible(step)]; })"""

# Whether the screen offers other pages of a list, even if they don't exist. Somebody would look there first.
PAGES = """() => [...RT.root.querySelectorAll('*')].some(e => /pagina|pager/i.test(e.getAttribute('class') ?? '') || !e.children.length && /^[<>‹›«»←→\\s]*(next|prev|previous|next page|previous page|下一页|上一页)[<>‹›«»←→\\s]*$/i.test(e.textContent))"""

# Whether these steps only lead somewhere else.
LEADS = """(state, steps) => { let now = state; for (const step of steps) { now = Plan.take(app, now, step); if (JSON.stringify(now.data) !== JSON.stringify(state.data)) return false; } return true; }"""


def about(call: str, entry: str) -> str:
    return re.sub(rf"(?<![\w-]){re.escape(entry)}(?![\w-])", "\0", call)


def names(task: dict, entry: dict) -> list[str]:
    """The words by which the request can mean this entry. The first name in it has to be one of them."""
    values = {str(value).casefold() for value in entry.values() if isinstance(value, str | int)}
    said = re.findall(r'"([^"]+)"', " ".join(task["asked"]))
    called = [name for name in said if len(name) > 2 and name.casefold() in values]
    return called if called[:1] == said[:1] else []


def mistaken(entry: dict, others: list[dict], called: list[str]) -> bool:
    """Whether another entry has nearly the same name, so that it could be the one that is meant."""
    keys = [key for key, value in entry.items() if str(value) in called]
    return any(SequenceMatcher(None, str(entry[key]).casefold(), str(other.get(key, "")).casefold()).ratio() >= ALIKE for key in keys for other in others)


class Seeker(Player):
    def seek(self, task: dict, goals: list[dict]) -> dict:
        self.set(task["start"])
        made = self.call("(goals, picks) => Plan.combine(app, goals, picks)", goals, task["goals"])
        touched = self.call(TOUCHED, task["start"]["data"], task["wanted"]["data"])
        if not made or len(touched) != 1 or not touched[0]["entry"]:
            return {"problem": "it is not about one entry"}
        (path, entry), called = touched[0].values(), names(task, touched[0]["entry"])
        data = json.loads(json.dumps(task["start"]["data"]))
        *above, last = path or [None]
        held = data
        for key in above:
            held = held[key]
        if last is None:
            return {"problem": "it is not about one entry"}
        held[last] = others = [each for each in held[last] if each["id"] != entry["id"]]
        left = json.dumps([data, task["start"]["ui"]], ensure_ascii=False).casefold()
        if not called or any(json.dumps(name, ensure_ascii=False)[1:-1].casefold() in left for name in called):
            return {"problem": "its name is somewhere else as well"}
        if "\0" in about(left, str(entry["id"]).casefold()):
            return {"problem": "something else belongs to it"}
        if len(others) < FEWEST or mistaken(entry, others, called):
            return {"problem": "another one could be meant"}
        plan = self.way(made["wanted"], made["steps"])
        hit = next((n for n, step in enumerate(plan or ()) if "\0" in about(step.get("call", ""), str(entry["id"]))), None)
        if hit is None:
            return {"problem": "no step is about it"}
        if not self.call(LEADS, task["start"], plan[:hit]):
            return {"problem": "something is changed before it"}
        self.set({"data": data, "ui": task["start"]["ui"]})
        self.shots, self.log, self.pointed = [self.picture()], [], False
        for step in plan[:hit]:
            for _ in range(8):
                what = self.call("step => Hand.next(step, pieces)", step)
                if not what or len(self.log) >= MOST_INPUTS:
                    return {"problem": "the way there is another one"}
                if self.move(what) and what.get("last"):
                    break
        step = plan[hit]
        same = [step | {"call": about(step["call"], str(entry["id"])).replace("\0", str(other["id"]))} for other in others]
        seen: set[int] = set()
        while True:
            places = self.call(PLACES, same)
            there = [n for n, (found, _) in enumerate(places) if found]
            seen |= {n for n, (_, visible) in enumerate(places) if visible}
            missing = [n for n in there if n not in seen]
            if not there:
                return {"problem": "the others are not there"}
            if not missing:
                break
            what = self.call("step => Hand.next(step, pieces)", same[missing[-1] if max(seen, default=0) < missing[-1] else missing[0]])
            if not what or what["kind"] != "scroll" or len(self.log) >= MOST_INPUTS:
                return {"problem": "the list does not come to an end"}
            self.move(what)
        if len(seen) < len(others) or self.call(PAGES):
            return {"problem": "there may be more on another page"}
        final = self.js("RT.get()")
        if not self.log or final["data"] != data or self.js("RT.errors.length"):
            return {"problem": "it is clear at once" if not self.log else "something has changed"}
        _, _, after = self.wander(final, self.rng.choice((0, 0, 1)))
        kept = {key: task[key] for key in ("id", "goals", "asked", "look", "first", "version") if key in task}
        return kept | {
            "absent": called, "before": [], "after": after[1:], "start": {"data": data, "ui": task["start"]["ui"]}, "wanted": {"data": data, "seen": {}}, "end": final["ui"],
            "inputs": len(self.log), "log": self.log, "shots": self.shots, "others": len(others),
        }

    def move(self, what: dict) -> bool:
        """One input, with a picture after it. Before the first turn of the wheel the pointer goes to what is to be scrolled. Returns whether the input itself has been made."""
        first = what["kind"] == "scroll" and not (self.pointed and what["over"])
        if first:
            what = {"kind": "move", "grid": what["grid"], "at": what["at"], "box": what["box"]}
        self.pointed = self.pointed or what["kind"] in ("click", "drag", "move")
        self.act(what)
        self.shots.append(self.picture())
        self.log.append({key: value for key, value in what.items() if key not in ("at", "start", "last", "over")})
        return not first


def main() -> None:
    folder, out, seed = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
    (out / "frames").mkdir(exist_ok=True)
    player, goals = Seeker(folder, out, seed), json.loads((folder / "goals.json").read_text(encoding="utf-8"))
    counts: Counter[str] = Counter()
    with open(out / "absent.jsonl", "w", encoding="utf-8") as sink:
        for task in map(json.loads, (folder / "twins.jsonl").read_text(encoding="utf-8").splitlines()):
            found = player.seek(task, goals)
            counts[found.get("problem", "found")] += 1
            if "problem" not in found:
                sink.write(json.dumps(found, ensure_ascii=False) + "\n")
                sink.flush()
    (out / "sought.json").write_text(json.dumps(counts), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (Broken, OSError) as error:
        (Path(sys.argv[2]) / "sought.json").write_text(json.dumps({f"the program ended: {error}": 1}), encoding="utf-8")
