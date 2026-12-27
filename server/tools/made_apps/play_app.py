"""Runs inside the container: proves the goals of an application, picks tasks, and carries every one out with real input.

    python3 -I play_app.py WORK OUT COUNT SEED
"""

import hashlib
import json
import random
import sys
import time
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
from browser import Broken, Browser  # noqa: E402

CASES = 40
# The share of the tasks with up to so many inputs, and how often one, two or three things are asked for at once.
LENGTHS = [(1, 0.08), (2, 0.12), (4, 0.25), (8, 0.40), (99, 0.15)]
SIZES = {0: (1, 0, 0), 1: (6, 1, 0), 2: (6, 2, 0), 3: (5, 4, 1), 4: (2, 4, 4)}
NEAR = 0.3
# How often a step goes wrong: it opens or selects something else ("astray"), does nothing ("idle", or "last" if it is the last one), goes into another field just before something is
# typed ("field"), or saves although something is not filled in yet ("early"), which only some tasks allow. The first two mostly come first.
SLIPS = {"astray": 0.20, "idle": 0.07, "last": 0.04, "field": 0.12, "early": 0.35}
AT_FIRST, STRAYS = 0.7, 30
# How often the pointer rests on a button without words before it is clicked, and how often on the one beside it before that.
HINTS, BESIDE = 0.2, 0.5
FAR, LOOKED = 0.25, 60
# How many tasks may begin with something open that only has to be closed.
SHUT = 0.08
# How many tasks are about an entry that is easily mixed up with another one.
MIXED = 0.3
BUSY = 0.12
VIEWS = 3
MOST_INPUTS, OTHERS, LIKEST = 24, 9, 4
# Every task is also done from other screens, on which its first step is one of these, which models are bad at.
VERSIONS, SCREENS, VERSION_SLIPS = 2, 6, 0.4
SELDOM = {"scroll", "dropdown", "slider", "date or page", "tab or sidebar", "table cell", "double click", "icon", "drag"}
GIVE_UP, HOPELESS = 4, 30
SECONDS = 600
ELSEWHERE = """state => {
    const page = Probe.draw(app, state), out = [];
    for (const c of Probe.controls(page)) {
        if (!['click', 'dblclick', 'rightclick', 'select'].includes(c.op) || c.chosen) continue;
        let next;
        try { next = Plan.take(app, state, c); } catch { continue; }
        if (JSON.stringify(next.data) !== JSON.stringify(state.data) || JSON.stringify(next.ui) === JSON.stringify(state.ui)) continue;
        out.push([`${c.op} ${Probe.verb(c.call)}`, Plan.plain(c)]);
    }
    return out;
}"""


HARMLESS = """(others, box, wanted, steps, plan) => {
    const state = RT.get(), end = Plan.walk(app, state, plan), out = [];
    for (const step of end ? others : []) {
        const what = Hand.visible(step) && Hand.next(step, pieces);
        if (what && what.last && !Hand.close(what.grid, box) && Plan.harmless(app, state, step, wanted, steps, end)) out.push(what);
        if (out.length === 3) break;
    }
    return out;
}"""


def group(inputs: int) -> int:
    return next((i for i, (most, _) in enumerate(LENGTHS) if inputs <= most), len(LENGTHS) - 1)


FAR_CASES = "(goals, list) => { const first = RT.initial, made = Plan.compile(goals); return list.map(([id, p]) => { try { return Hand.far(Plan.stepsOf(made.find(g => g.id === id), p, RT.clone(first))); } catch { return false; } }); }"


def pick(rng: random.Random, cases: dict[str, list[dict]], used: Counter, aim: int) -> list[dict]:
    """One to three things to ask for, of kinds that were seldom asked for so far, that take about as many inputs as they should."""
    for _ in range(40):
        size = min(rng.choices((1, 2, 3), SIZES[aim])[0], len(cases))
        picked = [rng.choice(cases[name]) for name in sorted(cases, key=lambda name: used[name] + rng.random() * 3 + VIEWS * cases[name][0]["look"])[:size]]
        if group(sum(case["inputs"] for case in picked)) == aim:
            break
    return picked


class Player:
    def __init__(self, folder: Path, out: Path, seed: int):
        self.row = json.loads((folder / "design.json").read_text(encoding="utf-8"))
        width, height, scale = self.row["screen"]
        self.folder, self.out, self.rng = folder, out, random.Random(f"{seed}/{self.row['id']}")
        self.browser = Browser((round(width / scale), round(height / scale)), scale)
        self.js = self.browser.js
        self.browser.open(f"file://{folder}/app.html")
        for name in ("probe", "plan", "hand"):
            title = name.capitalize()
            self.js((HERE / f"{name}.js").read_text(encoding="utf-8").replace(f"const {title} =", f"window.{title} =", 1) + "; 1")
        pieces = json.loads((folder / "pieces.json").read_text(encoding="utf-8")) if (folder / "pieces.json").exists() else {}
        self.js(f"Hand.screen({width}, {height}, {scale}); window.app = RT.make(); window.pieces = {json.dumps(pieces)}; 1")

    def call(self, code: str, *args: object) -> object:
        return self.js(f"({code})({', '.join(json.dumps(arg) for arg in args)})")

    def picture(self) -> str:
        data = self.browser.picture()
        name = hashlib.sha256(data).hexdigest()[:20]
        path = self.out / "frames" / f"{name}.png"
        if not path.exists():
            path.write_bytes(data)
        return name

    def set(self, state: dict) -> None:
        self.call("state => { RT.errors.length = 0; RT.set(state); return 1; }", state)
        self.browser.settle()

    def wander(self, first: dict, steps: int) -> tuple[dict, list[str], list[str]]:
        """Another screen of the application, reached by steps that change nothing that would be saved, and the pictures on the way."""
        self.set(first)
        state, way, shots = self.js("RT.get()"), [], [self.picture()]
        for _ in range(steps):
            options = self.call(ELSEWHERE, state)
            if not options:
                break
            kind = self.rng.choice(sorted({name for name, _ in options}))
            step = self.rng.choice([step for name, step in options if name == kind])
            if not self.do(step):
                self.set(state)
                break
            state = self.js("RT.get()")
            way.append(f"{step['op']} {step['call']}")
            shots.append(self.picture())
        return state, way, shots

    def do(self, step: dict) -> bool:
        """Carries out a step without keeping pictures."""
        for _ in range(12):
            what = self.call("step => Hand.next(step, pieces)", step)
            if not what:
                return False
            self.act(what)
            if what.get("last"):
                return not self.js("RT.errors.length")
        return False

    def act(self, what: dict) -> None:
        b = self.browser
        if what["kind"] == "move":
            b.move(what["at"])
        elif what["kind"] == "click":
            b.click(what["at"], what.get("button", "left"), what.get("count", 1))
        elif what["kind"] == "scroll":
            b.wheel(what["at"], what["ticks"], what["axis"])
        elif what["kind"] == "drag":
            b.drag(what["start"], what["at"])
        elif what["kind"] == "type":
            b.text(what["text"])
        elif what["kind"] == "press":
            b.press(what["keys"])
        b.settle()

    def busy(self) -> list[str]:
        """What a slow computer shows after an input: three pictures of a sign that turns, or one that stands still."""
        kind = self.rng.choice(("ring", "dots", "bar", "grey"))
        shots = []
        for turn in range(1 if kind == "grey" or self.rng.random() < 0.4 else 3):
            self.call("(kind, turn) => RT.busy(kind, turn)", kind, turn)
            self.browser.settle()
            shots.append(self.picture())
        self.js("RT.busy(null)")
        self.browser.settle()
        return shots

    def way(self, wanted: dict, steps: list) -> list[dict] | None:
        return self.call("(wanted, steps) => Plan.reach(app, RT.get(), wanted, steps)", wanted, steps)

    def vague(self, wanted: dict, plan: list[dict]) -> bool:
        """Whether the way opens one of several things that the request does not name."""
        return bool(self.call("(wanted, plan) => Plan.arbitrary(app, RT.get(), wanted, plan)", wanted, plan))

    def unseen(self, start: dict, made: dict) -> bool:
        return self.call("(start, views) => Plan.unseen(app, start, RT.get(), views)", start, made["views"])

    def stray(self, slip: str, right: dict, plan: list[dict], wanted: dict, steps: list, shown: str) -> tuple[dict, str] | None:
        """Does something that does not help, away from the right place. Things like the right one are tried first in half of the cases. It can always be taken back at once, and nothing of it is left in the end."""
        saved, box = self.js("RT.get()"), right.get("box", [-999] * 4)
        if slip in ("idle", "last"):
            options = self.call("(box, seed) => Hand.idle(box, seed)", box, self.rng.randrange(1000))
        elif slip == "field":
            options = self.call("box => Hand.fields(box)", box)
        else:
            planned, verb = {(step["op"], step.get("call")) for step in plan}, plan[0].get("call", "").split("(")[0]
            others = [step for _, step in self.call(ELSEWHERE, saved) if (step["op"], step["call"]) not in planned]
            self.rng.shuffle(others)
            alike, seen = self.rng.random() < 0.5, Counter()
            for step in others:
                name = step["call"].split("(")[0]
                step["rank"] = (not (alike and name == verb), seen[name])
                seen[name] += 1
            options = self.call(HARMLESS, sorted(others, key=lambda step: step["rank"])[:STRAYS], box, wanted, steps, plan)
        for what in options:
            self.act(what)
            now, picture = self.js("RT.get()"), self.picture()
            if now["data"] == saved["data"] and (slip == "field" and now["ui"] == saved["ui"] or slip != "field" and (picture != shown) == (slip == "astray")) and not self.js("RT.errors.length") and not self.call("wanted => Plan.met(RT.get(), wanted)", wanted):
                return what, picture
            self.set(saved)
        return None

    def play(self, made: dict, plan: list[dict], slip: str | None) -> dict:
        """The way from the screen that is open to what is wanted, with a picture after every input. When something else happens, it is planned anew."""
        wanted, steps, sort, begun = made["wanted"], made["steps"], "", None
        shots, log, plans, pointed = [self.picture()], [], 1, False
        end, foreign = self.call("plan => Plan.walk(app, RT.get(), plan)", plan), self.covered()
        wrong_at = 0 if self.rng.random() < AT_FIRST else self.rng.randrange(1, max(2, len(plan)))
        hasty, hinted, hints = slip == "early" and self.call("plan => Plan.early(app, RT.get(), plan)", plan), None, []
        plan = hasty or plan
        while not self.call("wanted => Plan.met(RT.get(), wanted)", wanted):
            if len(log) >= MOST_INPUTS:
                return {"problem": "too long"}
            if not plan:
                plans += 1
                plan = self.way(wanted, steps) if plans < 6 else None
                if not plan:
                    return {"problem": "no way found", "log": log}
            what = self.call("step => Hand.next(step, pieces)", plan[0])
            if not what:
                return {"problem": f"not on the screen: {plan[0]['op']} {plan[0]['call']}", "log": log}
            if begun is not plan[0]:
                begun, sort = plan[0], self.sort(plan, made)
                words = plan[0]["op"] == "select" and self.js("Probe.words()")
            if what["kind"] == "scroll" and not (pointed and what["over"]):
                what = {"kind": "move", "grid": what["grid"], "at": what["at"], "box": what["box"]}
            if plan[0].get("bare") and what["kind"] == "click" and hinted is not plan[0]:
                hinted, there = plan[0], self.call("step => Hand.hints(step)", plan[0]) if self.rng.random() < HINTS else None
                hints = [*(self.rng.sample(there["beside"], 1) if there["beside"] and self.rng.random() < BESIDE else []), there["here"]] if there else []
            if hints:
                what = hints.pop(0)
            pointed = pointed or what["kind"] in ("click", "drag", "move")
            line = {key: value for key, value in what.items() if key not in ("at", "start", "last", "over")} | {"sort": sort}
            if self.wrong(slip, plan, what, len(log) >= wrong_at):
                kind, slip = slip, None
                if wrong := self.stray(kind, what, plan, wanted, steps, shots[-1]):
                    log.append({key: value for key, value in wrong[0].items() if key not in ("at", "start", "last", "over")} | {"slip": kind})
                    shots.append(wrong[1])
                    pointed, plan, foreign = True, None, self.covered()
                    continue
            if plan[0]["op"] == "select" and what.get("last") and log and log[-1].get("label") == what.get("label"):
                return {"problem": "it is chosen already", "log": log}
            waiting, saved = self.busy() if what["kind"] in ("click", "press") and self.rng.random() < BUSY else [], self.js("RT.get()")
            leaves = not foreign or self.call("what => Hand.leaves(what)", what)
            self.act(what)
            if errors := self.js("RT.errors"):
                return {"problem": f"error: {errors[0]}", "log": log}
            shots.append(self.picture())
            now = self.js("RT.get()")
            if hasty and len(plan) == 1 and what.get("last"):
                line, hasty = line | {"slip": "early"}, None
            log.append(line | ({"busy": waiting} if waiting and shots[-1] != shots[-2] else {}) | ({"saved": True} if now["data"] != saved["data"] else {}))
            if foreign and not self.covered():
                if not leaves and now["data"] == saved["data"] and not self.call("(was, now, wanted) => Plan.nearer(was, now, wanted)", saved, now, wanted):
                    return {"problem": "it uses something open that has nothing to do with the request", "log": log}
                foreign = False
            if what.get("last"):
                if words and self.js("Probe.words()") == words:
                    return {"problem": "nothing shows what has been chosen", "log": log}
                plan = plan[1:]
        left = self.call("end => end && Object.keys(Plan.differences(end.ui, RT.get().ui)).filter(path => !/(^|[.])([xy]|drag\\w*|hover\\w*|toast\\w*)$/i.test(path))", end)
        if left is None or left:
            return {"problem": f"it leaves something behind: {left and left[0]}", "log": log}
        return {"log": log, "shots": shots, "plans": plans}

    def covered(self) -> bool:
        """Whether a question, a dialog or a menu is open."""
        return self.js("!!RT.html(app, RT.get()).match(/\\sdata-(?:popup|modal)\\b/)")

    def met(self, state: dict, made: dict) -> bool:
        """Whether a part of what is asked for is there already."""
        return self.call("(state, views) => views.some(view => Plan.met(state, { data: state.data, seen: view }))", state, made["views"])

    def slip(self, plan: list[dict], share: float = 1) -> str | None:
        """What goes wrong this time, if anything does."""
        can = {"field": any(step["op"] == "type" and "part" not in step for step in plan), "last": len(plan) > 1 and plan[-1]["op"] == "click", "early": len(plan) > 2}
        chance = self.rng.random()
        for name, often in SLIPS.items():
            if can.get(name, True):
                chance -= share * often
                if chance < 0 and (name != "early" or self.call("plan => Plan.early(app, RT.get(), plan)", plan)):
                    return name
        return None

    @staticmethod
    def wrong(slip: str | None, plan: list[dict], what: dict, due: bool) -> bool:
        """Whether it is time for the step that goes wrong."""
        if slip == "field":
            return plan[0]["op"] == "type" and what["kind"] == "click"
        if slip == "last":
            return len(plan) == 1 and what["kind"] == "click"
        return slip in ("astray", "idle") and due

    def sort(self, plan: list[dict], made: dict) -> str:
        return self.call("(step, asked) => Hand.sort(step, asked)", plan[0], " ".join(made["asked"]))

    def versions(self, first: dict, task: dict, made: dict) -> list[dict]:
        """The same task from other screens, each with another kind of first step."""
        done, seen = [], {task["first"]}
        for number in range(SCREENS):
            if number % 2 and "scroll" not in seen:
                self.set(task["start"] if self.rng.random() < 0.5 else first)
                way, before, plan = [], [self.picture()], self.way(made["wanted"], made["steps"])
                states = self.call("step => Hand.away(step)", plan[0]) if plan else []
                if not states:
                    continue
                start = self.rng.choice(states)
                self.set(start)
            else:
                start, way, before = self.wander(first, self.rng.choice((1, 1, 2, 3)))
            plan = None if self.met(start, made) else self.way(made["wanted"], made["steps"])
            kind = self.sort(plan, made) if plan else None
            if kind not in SELDOM - seen or self.vague(made["wanted"], plan):
                continue
            run = self.play(made, plan, self.slip(plan, VERSION_SLIPS))
            if "problem" in run or self.unseen(start, made):
                continue
            final = self.js("RT.get()")
            _, _, after = self.wander(final, self.rng.choice((0, 0, 1, 2)))
            seen.add(kind)
            done.append(task | {
                "version": len(done) + 2, "first": kind, "way_to_start": way, "before": before[:-1] if way else before, "after": after[1:], "start": start, "end": final["ui"], "inputs": sum("slip" not in line for line in run["log"]),
                "log": run["log"], "shots": run["shots"], "plans": run["plans"],
            })
            if len(done) == VERSIONS:
                break
        return done


def refused(player: Player, goals: list[dict], picked: list[dict], cases: dict[str, list[dict]], wanted: dict) -> list[bool]:
    """Whether the check says no to the same thing done to something else, to only a part of what was asked for, and to something more or something else."""
    wrong = []
    names = {case["goal"] for case in picked}
    rest = [each[0] for name, each in cases.items() if name not in names and each[0]["look"] == all(case["look"] for case in picked)][:2]
    for other in rest:
        wrong.append([[c["goal"], c["p"]] for c in ([other] if other["look"] else [*picked, other])])
    for place, case in enumerate(picked):
        for other in [c for c in cases[case["goal"]] if c["p"] != case["p"]][:2]:
            wrong.append([[c["goal"], c["p"]] for c in [*picked[:place], other, *picked[place + 1:]]])
        if len(picked) > 1:
            wrong.append([[c["goal"], c["p"]] for c in [*picked[:place], *picked[place + 1:]]])
    return player.call("""(goals, wrong, wanted) => wrong.map(picks => Plan.reached(app, goals, picks)).filter(state => state && Object.keys(Plan.differences(RT.initial, state)).length).map(state => !Plan.met(state, wanted))""", goals, wrong, wanted)


def main() -> None:
    folder, out, count, seed = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
    (out / "frames").mkdir(exist_ok=True)
    begun = time.monotonic()
    player, goals = Player(folder, out, seed), json.loads((folder / "goals.json").read_text(encoding="utf-8"))
    rng = player.rng
    proof = player.call("(goals, most) => Plan.verify(goals, most)", goals, CASES)
    (out / "proof.json").write_text(json.dumps(proof, ensure_ascii=False), encoding="utf-8")
    if not count:
        return
    first = player.js("RT.initial") | {"sys": {}}
    cases = {g["id"]: [case | {"goal": g["id"]} for case in g["cases"]] for g in proof["goals"] if g["cases"]}
    left, lost, used = [round(count * share) for _, share in LENGTHS], Counter(), Counter()
    player.set(first)
    every = [case for each in cases.values() for case in rng.sample(each, min(len(each), LOOKED))]
    far = [case for case, scrolled in zip(every, player.call(FAR_CASES, goals, [[case["goal"], case["p"]] for case in every])) if scrolled]
    twins = [case for case in every if case["near"]]
    distant, mixed, shut = 0, 0, 0
    done, played, failed, worked = 0, 0, Counter(), set()

    def failure(why: str, picked: list[dict]) -> None:
        lost[why] += 1
        used.update(case["goal"] for case in picked)
        failed.update(case["goal"] for case in picked)
        for name in {case["goal"] for case in picked} - worked:
            if failed[name] >= GIVE_UP:
                cases.pop(name, None)

    with open(out / "tasks.jsonl", "w", encoding="utf-8") as sink, open(out / "versions.jsonl", "w", encoding="utf-8") as more, open(out / "lost.jsonl", "w", encoding="utf-8") as bin:
        for _ in range(count * 12):
            open_groups = [i for i, n in enumerate(left) if n > 0]
            if not open_groups or not cases or time.monotonic() - begun > SECONDS or played >= HOPELESS and done < played / 4:
                break
            aim = rng.choices(open_groups, [left[i] for i in open_groups])[0]
            picked = pick(rng, cases, used, aim)
            for some, there, share in (far, distant, FAR), (twins, mixed, MIXED):
                fitting = [case for case in some if case["goal"] in cases and case["goal"] not in {each["goal"] for each in picked[1:]}]
                if fitting and there < share * (done + 1):
                    picked[0] = min(fitting, key=lambda case: used[case["goal"]] + rng.random() * 3)
            key = json.dumps([[case["goal"], case["p"]] for case in picked], ensure_ascii=False)
            if used[key] >= 2:
                lost["asked twice already"] += 1
                used.update(case["goal"] for case in picked)
                continue
            made = player.call("(goals, picks) => Plan.combine(app, goals, picks)", goals, [[case["goal"], case["p"]] for case in picked])
            if not made:
                lost["the changes do not go together"] += 1
                continue
            start, way, before = player.wander(first, 0 if rng.random() < NEAR else rng.choice((1, 1, 2, 2, 3, 4)))
            if player.met(start, made):
                lost["a part is there already"] += 1
                continue
            plan = player.way(made["wanted"], made["steps"])
            if not plan:
                lost["no way found from the first screen" if not way else "no way found from another screen"] += 1
                bin.write(json.dumps({"goals": [[c["goal"], c["p"]] for c in picked], "way": way, "steps": made["steps"]}, ensure_ascii=False) + "\n")
                used.update({case["goal"]: 0.3 for case in picked})
                continue
            if player.vague(made["wanted"], plan):
                lost["the request does not say which one to open"] += 1
                used.update({case["goal"]: 0.3 for case in picked})
                continue
            kind = player.sort(plan, made)
            if kind == "close" and shut >= SHUT * (done + 1):
                lost["something has to be closed first"] += 1
                continue
            length = player.call("plan => plan.reduce((sum, c) => sum + Plan.inputs(c), 0)", plan)
            if left[group(length)] <= 0:
                lost["enough of this length"] += 1
                continue
            slip, screen = player.slip(plan), player.js("Probe.words()")
            hidden = not player.call("step => Hand.visible(step)", plan[-1])
            run = player.play(made, plan, slip)
            played += 1
            if "problem" in run:
                failure(run["problem"].split(":")[0], picked)
                bin.write(json.dumps({"goals": [[c["goal"], c["p"]] for c in picked], "way": way} | run, ensure_ascii=False) + "\n")
                continue
            if player.unseen(start, made):
                failure("nothing can be seen of it", picked)
                continue
            final = player.js("RT.get()")
            no = refused(player, goals, picked, cases, made["wanted"])
            if not all(no):
                failure("the check takes a wrong result", picked)
                continue
            _, _, after = player.wander(final, rng.choice((0, 0, 1, 2)))
            inputs = sum("slip" not in line for line in run["log"])
            left[group(inputs)] -= 1
            worked.update(case["goal"] for case in picked)
            used.update([key, *(case["goal"] for case in picked)])
            done += 1
            distant += any(line["kind"] == "scroll" for line in run["log"])
            near = any(case["near"] for case in picked)
            mixed += near
            shut += kind == "close"
            same = [c["result"] for case in picked for c in rng.sample(cases[case["goal"]], len(cases[case["goal"]])) if c["p"] != case["p"]]
            same = sorted(same, key=lambda text: -max(SequenceMatcher(None, text, asked).ratio() for asked in made["asked"]))[:LIKEST] + same
            others = [rng.choice(each)["result"] for name, each in cases.items() if name not in {case["goal"] for case in picked}]
            task = {
                "id": f"{player.row['id']}-{done:03d}", "goals": [[case["goal"], case["p"]] for case in picked], "asked": made["asked"], "same": [*dict.fromkeys(same)][:OTHERS], "others": rng.sample(others, min(OTHERS, len(others))), "typed": made["typed"], "screen": screen,
                "wanted": made["wanted"], "first": kind, "way_to_start": way, "hidden": hidden, "before": before[:-1], "after": after[1:], "start": start, "end": final["ui"], "inputs": inputs, "look": all(case["look"] for case in picked), "near": near,
                "log": run["log"], "shots": run["shots"], "plans": run["plans"], "refused": f"{sum(no)}/{len(no)}",
            }
            sink.write(json.dumps(task, ensure_ascii=False) + "\n")
            sink.flush()
            more.write("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in player.versions(first, task, made)))
            more.flush()
    counts = {"goals": len(proof["goals"]), "goals that work": len(cases), "played": played, "tasks": done, "with scrolling": distant, "easily mixed up": mixed, "far": len(far), "lost": lost, "left": left, "seconds": round(time.monotonic() - begun)}
    (out / "played.json").write_text(json.dumps(counts, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (Broken, OSError) as error:
        (Path(sys.argv[2]) / "played.json").write_text(json.dumps({"problem": str(error)}), encoding="utf-8")
