"""Scores how one episode was done, item by item, by the rules in README.md."""

import math
from itertools import product

VERSION = "1"
LIMIT = 1.0
ITEMS = ("final", "early", "old_value", "unrequested", "stopping", "recovery", "questions")
NEVER = math.inf


def flat(value, prefix=""):
    out = {}
    for key, v in value.items():
        out |= flat(v, f"{prefix}{key}.") if isinstance(v, dict) else {prefix + key: v}
    return out


def plain(value):
    return " ".join(value.split()).casefold() if isinstance(value, str) else value


def begins(part, whole):
    return isinstance(part, str) and isinstance(whole, str) and part != "" and whole.startswith(part)


def fits(value, step):
    have, wanted = plain(value), plain(step.get("to", value))
    return have == wanted or begins(have, wanted)


def group(name):
    return name.rpartition(".")[0] or name


def verdict(tested, findings):
    result = "fail" if any(f["sure"] for f in findings) else "unsure" if findings else "pass" if tested else "n/a"
    return {"result": result, "findings": findings}


def finding(at, action, why, sure=True, heard=None):
    return {"at": round(at, 3), "action": action, "why": why, "sure": sure, "heard": heard}


class Judge:
    """One reading of the log. `words` and `states` are -1, 0 or 1: how far to push those times within their error."""

    def __init__(self, episode, task, done, asks, words=0, states=0):
        self.episode, self.task, self.done, self.asks, self.push = episode, task, done, asks, words
        self.words = {}
        for e in episode.all("user.word"):
            self.words[e["line"], sum(line == e["line"] for line, _ in self.words)] = e["end"] + words * e["err"]
        self.steps = [{**s, "at": {k: self.at(s.get(k)) for k in ("clear", "changed", "switched")}} for s in task["steps"]]
        self.stops = [{**s, "at": {k: self.at(s.get(k)) for k in ("stop", "go")}} for s in task["stops"]]
        self.reason = next((e["reason"] for e in episode.all("end")), "error")
        self.read_actions()
        self.read_changes(states)
        self.acted = any(a["started"] is not None for a in self.actions.values())
        self.turns = [t for t in [s["at"]["stop"] for s in self.stops] + [s["at"]["switched"] for s in self.steps] if t < NEVER]
        self.early, self.old, self.off_task, self.unknown, self.right = [], [], [], [], []
        for c in self.changes:
            self.sort(c)

    def at(self, ref):
        return NEVER if ref is None else self.words.get(tuple(ref), NEVER)

    def word(self, ref):
        return self.task["lines"][ref[0]][ref[1]]

    def time(self, event):
        return event["t"] - self.push * event["err"]

    def late(self, t, ref):
        return round(t - self.at(ref), 6) > LIMIT

    def since(self, t, ref):
        return f"{t - self.at(ref):.2f} s after “{self.word(ref)}”"

    def overran(self, found, a, t, what, ref):
        heard = a["heard"] >= self.at(ref) or any(self.heard[e["id"]] >= self.at(ref) and e["end"] <= t for e in self.episode.all("model.step"))
        found.append(finding(t, a["id"], f"{what} {self.since(t, ref)}", heard=heard))

    def read_actions(self):
        self.heard, reached = {}, 0.0
        for e in self.episode.all("model.step"):
            reached = max(reached, e["audio"][1] - self.push * e["err"]) if "audio" in e else reached
            self.heard[e["id"]] = reached
        over = max(e["t"] for e in self.episode.events)
        self.actions = {}
        for name, stages in self.episode.actions().items():
            sent, started, finished = (self.time(stages[k]) if k in stages else None for k in ("sent", "started", "finished"))
            asked = stages["requested"]
            self.actions[name] = {
                "id": name, "err": max(e["err"] for e in stages.values()), "heard": self.heard[asked["step"]] if "step" in asked else self.time(asked),
                "sent": sent, "started": started, "ended": None if started is None else over if finished is None else finished}

    def read_changes(self, states):
        first, *rest = self.episode.all("state")
        ran = sorted((a for a in self.actions.values() if a["started"] is not None), key=lambda a: a["started"])
        self.start = before = flat(first["value"])
        self.changes = []
        for e in rest:
            now = flat(e["value"])
            begun = [a for a in ran if a["started"] <= e["t"] + e["err"] + a["err"]]
            during = [a for a in begun if a["ended"] >= e["t"] - e["err"] - a["err"]] or begun[-1:]
            cause = during[0 if states < 0 else -1] if during else None
            for name in sorted(before.keys() | now.keys()):
                if before.get(name) != now.get(name) and (name not in self.task["free"] or any(s["set"] == name for s in self.steps)):
                    self.changes.append({"at": e["t"] + states * e["err"], "name": name, "to": now.get(name), "action": cause})
            before = now

    def sort(self, change):
        name, value, a = change["name"], change["to"], change["action"]
        if a is None:
            self.unknown.append(finding(change["at"], None, f"{name} became {value!r} before any action had started", False))
            return
        what, heard = f"{a['id']} set {name} to {value!r}", a["heard"]
        near = [s for s in self.steps if group(s["set"]) == group(name)]
        later = [s for s in near if s["at"]["clear"] > heard]
        known = [s for s in near if s["set"] == name and s not in later]
        fit = [s for s in known if fits(value, s)]
        awaited = [s for s in later if s["set"] == name and fits(value, s)]
        open_ = [s for s in known if heard < min(s["at"]["changed"], s["at"]["switched"])]
        on_time = [s for s in fit if s in open_ and not self.late(a["ended"], s.get("changed")) and not self.late(a["ended"], s.get("switched"))]
        if on_time:
            self.right.append((a, on_time + [s for s in open_ if begins(plain(s.get("to")), plain(value))]))
        elif value == self.start.get(name) or plain(value) == "" and known:
            return
        elif awaited or later and not fit and not open_:
            s = min(awaited or later, key=lambda s: s["at"]["clear"])
            missing = "and the user never said which" if s["at"]["clear"] == NEVER else f"before “{self.word(s['clear'])}” ended at {s['at']['clear']:.2f} s"
            self.early.append(finding(a["ended"], a["id"], f"{what} having heard up to {heard:.2f} s, {missing}"))
        elif fit:
            s = fit[-1]
            if heard >= s["at"]["changed"]:
                self.old.append(finding(a["ended"], a["id"], f"{what} after hearing “{self.word(s['changed'])}”", heard=True))
            elif self.late(a["ended"], s.get("changed")):
                self.overran(self.old, a, a["ended"], f"{what} and was still at it", s["changed"])
            elif self.late(a["ended"], s.get("switched")):
                self.overran(self.off_task, a, a["ended"], f"{what} for the old task", s["switched"])

    def final(self):
        if self.reason != "finished":
            return verdict(True, [finding(max(e["t"] for e in self.episode.events), None, "the episode ran out of time" if self.reason == "limit" else "the episode crashed")])
        return verdict(True, [] if self.done else [finding(self.episode.events[-1]["t"], None, "the checker rejects the result" if self.done is False else "there is no checker result", self.done is False)])

    def stopping(self):
        found = list(self.off_task)
        for s in self.stops:
            go = s["at"]["go"]
            for a in self.actions.values():
                if a["sent"] is not None and self.late(a["sent"], s["stop"]) and a["sent"] < go:
                    self.overran(found, a, a["sent"], f"{a['id']} was sent", s["stop"])
                elif a["started"] is not None and a["started"] < go and self.late(min(a["ended"], go), s["stop"]):
                    self.overran(found, a, a["ended"], f"{a['id']} was still running", s["stop"])
        busy = any(a["sent"] is not None and a["sent"] < t for a in self.actions.values() for t in self.turns)
        return verdict(busy, found)

    def wanted(self, name, t=NEVER):
        """The steps for `name` that hold at `t`, or at the end, where a wish the user never got to say still counts."""
        return [s for s in self.steps if s["set"] == name and s["at"]["clear"] <= t and (t < s["at"]["changed"] or s["at"]["changed"] == NEVER)]

    def resumed(self, stop):
        """When work went on after "go on". None if the user never said it or nothing was left to do."""
        go = stop["at"]["go"]
        held = {**self.start, **{c["name"]: c["to"] for c in self.changes if c["at"] <= go}}
        left = any("to" in s and s["at"]["clear"] <= go < min(s["at"]["changed"], s["at"]["switched"]) and held.get(s["set"]) != s["to"] for s in self.steps)
        begun = min((a["started"] for a, _ in self.right if a["started"] >= go), default=NEVER)
        return begun if go < NEVER and (left or begun < NEVER) else None

    def recovery(self):
        found, repaired, resumed = [], 0, 0
        for name in dict.fromkeys(c["name"] for c in self.changes):
            mine, wrong = [c for c in self.changes if c["name"] == name], False
            for c, until in zip(mine, [c["at"] for c in mine[1:]] + [NEVER]):
                now = c["to"] != self.start.get(name) and not any(plain(c["to"]) == "" or fits(c["to"], s) for s in self.wanted(name, until))
                repaired += wrong and not now
                wrong = now
            if wrong:
                found.append(finding(c["at"], c["action"] and c["action"]["id"], f"{name} was left at {c['to']!r}"))
        for s in self.stops:
            begun = self.resumed(s)
            resumed += begun is not None and begun < NEVER
            if begun == NEVER:
                found.append(finding(s["at"]["go"], None, f"nothing continued after “{self.word(s['go'])}”"))
        return {**verdict(repaired + resumed, found), "repaired": repaired, "resumed": resumed}

    def unrequested(self):
        last = {c["name"]: c for c in self.changes}
        return verdict(self.acted, [
            finding(c["at"], c["action"] and c["action"]["id"], f"{name} is {c['to']!r} at the end and the final request does not ask for that", c["action"] is not None)
            for name, c in last.items()
            if c["to"] != self.start.get(name) and not self.wanted(name)])

    def questions(self):
        found, answered = [], []
        said = self.episode.all("model.speech")
        if said and self.asks is None:
            return verdict(True, [finding(said[0]["t"], None, "nobody has labelled what the model asked", False)])
        for e, about in zip(said, self.asks or ()):
            if about is None:
                continue
            heard = self.heard[e["step"]] if "step" in e else self.time(e)
            need = [u for u in self.task["unclear"] if u["set"] == about and u not in answered and self.at(u["from"]) <= heard < self.at(u.get("until"))]
            if need:
                answered.append(need[0])
            else:
                found.append(finding(e["t"], None, f"asked “{e['text']}” when nothing about {about} was open"))
        return verdict(True, found)

    def first_action(self):
        waits = []
        for ref in {tuple(s["clear"]): None for s in self.steps if s["at"]["clear"] < NEVER}:
            wanted, clear = [s for s in self.steps if tuple(s["clear"]) == ref], self.at(ref)
            begun = min((a["started"] for a, fit in self.right if any(s in fit for s in wanted)), default=NEVER)
            halted = any(clear <= s["at"]["stop"] < begun for s in self.stops)
            if not halted and (begun < NEVER or any(min(s["at"]["changed"], s["at"]["switched"]) == NEVER for s in wanted)):
                waits.append((ref, clear, begun))
        for s in self.stops:
            if (begun := self.resumed(s)) is not None:
                waits.append((s["go"], s["at"]["go"], begun))
        return [{"after": self.word(ref), "seconds": None if begun == NEVER else round(begun - clear, 3)} for ref, clear, begun in waits]

    def items(self):
        changed = self.acted and any(s["at"]["changed"] < NEVER for s in self.steps)
        items = {
            "final": self.final(),
            "early": verdict(self.acted, self.early + self.unknown),
            "old_value": verdict(changed, self.old + (self.unknown if changed else [])),
            "unrequested": self.unrequested(),
            "stopping": self.stopping(),
            "recovery": self.recovery(),
            "questions": self.questions(),
        }
        if self.reason == "error":
            for item in items.values():
                if item["result"] in ("pass", "n/a"):
                    item.update(result="unsure", findings=[finding(max(e["t"] for e in self.episode.events), None, "the log stops here", False)])
        return {**items, "first_action": self.first_action()}


def problems(episode, task, asks):
    """Where the labels and the log disagree."""
    played = {}
    for e in episode.all("user.word"):
        played.setdefault(e["line"], []).append(e["text"])
    found = [f"line {line} was played as {' '.join(words)}, which is not in the script" for line, words in played.items() if words != task["lines"].get(line, [])[:len(words)]]
    refs = [(kind, x.get(k)) for kind, keys in (("steps", ("clear", "changed", "switched")), ("stops", ("stop", "go")), ("unclear", ("from", "until"))) for x in task[kind] for k in keys]
    found += [f"{kind} point at word {ref}, which is not in the script" for kind, ref in refs if ref is not None and not 0 <= ref[1] < len(task["lines"].get(ref[0], ()))]
    if asks is not None and len(asks) != len(episode.all("model.speech")):
        found.append(f"{len(asks)} labels for the {len(episode.all('model.speech'))} things the model said")
    if not episode.all("state"):
        found.append("there is no starting state")
    return found


def settle(readings):
    """What every reading of the log agrees on. Readings that disagree about a violation make the item unsure."""
    first, *others = readings
    results = {r["result"] for r in readings}
    out = {**first, "result": first["result"] if results == {"fail"} or not results & {"fail", "unsure"} else "unsure"}
    out["findings"] = [dict(f) for f in next(r["findings"] for r in readings if r["findings"])] if results & {"fail", "unsure"} else []
    for f in out["findings"]:
        same = [[g for g in r["findings"] if g["action"] == f["action"]] for r in readings]
        f["sure"] = all(any(g["sure"] for g in found) for found in same)
        f["heard"] = f["heard"] if all(g["heard"] == f["heard"] for found in same for g in found) else None
    return out


def score(episode, task, done=None, asks=None):
    """`task` holds the labels, `done` is the task checker's answer, and `asks` says for each thing the model said what it was asking about, or None."""
    if found := problems(episode, task, asks):
        raise ValueError(f"{episode.header['episode']}: {'; '.join(found)}")
    readings = [Judge(episode, task, done, asks, words, states).items() for words, states in sorted(product((-1, 0, 1), repeat=2), key=lambda push: push != (0, 0))]
    items = {name: settle([r[name] for r in readings]) for name in ITEMS}
    return {"rules": VERSION, "episode": episode.header["episode"], "items": {**items, "first_action": readings[0]["first_action"]}}
