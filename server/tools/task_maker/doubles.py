"""Derives a second set of contents from one that is there, with things in it that are easily taken for each other.

    python -m task_maker doubles worlds out --writer writer.sock --reader reader.sock

People share a surname, a meeting stands on two days, another one with nearly the same name comes right after it, two mails of one sender and
two channels are about nearly the same, and rows next to each other in the tables differ in one word. There are also more appointments, numbers
and orders that somebody has written about. The program decides what is doubled, and the open-weight model writes all names and texts.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from closed_loop.tasks_world.calendar import minutes
from closed_loop.tasks_world.core import tok

from .clues import near, words
from .contents import RELATIVE, Bad, Maker, World, different, plain
from .model import Model, listed, record, text

PARTS = ("people", "mail", "chat", "calendar", "shop", "sheet", "settings", "photos", "world", "drive")
SIDES = ["me", *["work"] * 7, *["outside"] * 2, *["private"] * 3]
CALLED = "总|经理|老师|工|姐|哥|医生|主任|律师|师傅|女士|先生|阿姨|叔|教练|太太|老板|同学|护士|教授|院长|队|导"


class Doubler(Maker):
    def __init__(self, model: Model, reader: Model, folder: Path):
        self.made = {p: json.loads((folder / f"{p}.json").read_text(encoding="utf-8")) for p in PARTS}
        about = self.made["world"]
        super().__init__(model, reader, about["lang"], folder.name + "b", about["life"])
        self.now = datetime.fromisoformat(about["now"])

    def namesakes(self) -> None:
        """Three people get the surname of somebody else, wherever their name stands. Nobody does whose surname is also used alone."""
        en, people = self.lang == "en", self.made["people"]["people"]
        last = lambda p: p["name"].removeprefix(self.made["world"]["first_names"][p["id"]]).strip() if en else p["name"][0]
        mine = self.made["people"]["me"]["name"]
        seen = {m["from"].get("id") for m in self.made["mail"]["messages"] if m["folder"] == "inbox"} | {m["from"] for m in self.made["chat"]["messages"]}
        whole = json.dumps(self.made, ensure_ascii=False)

        def alone(p: World) -> bool:
            s = re.escape(last(p))
            return len(re.findall(rf"\b{s}\b", whole)) != whole.count(p["name"]) if en else bool(re.search(rf"[小老]{s}|{s}(?:{CALLED})", whole))

        there = [p for p in people if p["id"] in seen and last(p) and last(p) not in mine]
        self.rng.shuffle(there)
        used: set[str] = set()
        for b in [p for p in there if not alone(p)]:
            a = next((p for p in there if p is not b and p["id"] not in used and last(p) != last(b)), None)
            if a is None or b["id"] in used or len(used) >= 6:
                continue
            name = f"{self.made['world']['first_names'][b['id']]} {last(a)}" if en else last(a) + b["name"][1:]
            box = b["email"].replace(re.sub("[^a-z]", "", last(b).lower()), re.sub("[^a-z]", "", last(a).lower())) if en else b["email"]
            if any(p["name"] == name or p["email"] == box and p is not b for p in people):
                continue
            used |= {a["id"], b["id"]}
            whole = whole.replace(b["name"], name).replace(b["email"], box)
        self.made = json.loads(whole)

    def cast(self) -> World:
        """The people as the prompts for mails and messages want them."""
        first, everybody = self.made["world"]["first_names"], [self.made["people"]["me"], *self.made["people"]["people"]]
        people = [p | {"first": first[p["id"]], "side": side} for p, side in zip(everybody, SIDES)]
        return {"people": people, "company": {"name": self.made["settings"]["account"]}, "labels": [name for _, name, _ in self.made["mail"]["labels"]]}

    def rows(self, sheet: World, keep: set[str]) -> list[int]:
        """Rows of a table of which the next one is called nearly the same afterwards."""
        cells = sheet["cells"]
        free = [r for r in range(2, 10) if cells.get(f"A{r}") and cells.get(f"A{r + 1}") and cells[f"A{r + 1}"] not in keep and not re.search(r"\d", cells[f"A{r}"])]
        out: list[int] = []
        for r in self.rng.sample(free, len(free)):
            if len(out) < 3 and all(abs(r - o) > 1 for o in out):
                out.append(r)
        return sorted(out)

    def gap(self, name: str) -> tuple[str, str, str]:
        """A name without one of its words, which is given as well. A single word stays and a second one is missing."""
        if self.lang == "zh":
            n = 1 if len(name) < 4 else 2
            return ("", name[:n], name[n:]) if len(name) > 3 and self.rng.random() < 0.4 else (name[:-n], name[-n:], "")
        parts = name.split()
        i = self.rng.choice([i for i, w in enumerate(parts) if len(w) > 2 or len(parts) < 3])
        return (f"{name} ", "", "") if len(parts) == 1 else ("".join(f"{w} " for w in parts[:i]), parts[i], "".join(f" {w}" for w in parts[i + 1 :]))

    def called(self, cast: World, events: list[World], tables: list[tuple[World, list[int]]], channel: World) -> World:
        """Names in which one word is different, so that things are easily mixed up. What does not fit is left empty."""
        lang, taken = self.lang, {tok(e["title"]) for e in self.made["calendar"]["events"] + self.made["world"]["new_events"]}
        old = {"events": [e["title"] for e in events], **{part: [sheet["cells"][f"A{r}"] for r in rows] for part, (sheet, rows) in zip(("rows", "entries"), tables)}, "channel": [channel["name"]]}
        gaps = {part: [self.gap(n) if part != "channel" or lang == "zh" else (f"{n}-", "", "") for n in names] for part, names in old.items()}
        line = lambda i, g: f"{i}. {g[0]}____{g[2]}" + (self.say["but"].format(word=g[1]) if g[1] else "")
        schema = record(**{part: listed(text(16, 1), len(names)) for part, names in old.items()}, topic=text(60, 2))

        def accept(n: World) -> World:
            out, bad = {"topic": n["topic"]}, []
            for part, names in old.items():
                out[part] = []
                for word, name, (before, gone, after) in zip(n[part], names, gaps[part]):
                    word = word.strip(" ._").removeprefix(before.strip()).removesuffix(after.strip()).strip(" -")
                    new = before + (word if lang == "zh" or before or not after else word[:1].upper() + word[1:]) + after
                    new = new.lower().replace(" ", "-") if part == "channel" else new
                    good = word and tok(word) != tok(gone) and not re.search(r"\d", word) and not RELATIVE.search(new) and tok(new) not in taken | {tok(x) for x in names} and near(new, name, lang) and len(new) <= (26 if "e" not in part[:1] else 40)
                    out[part].append(plain(new, lang, 40, "name") if good or part == "channel" and lang == "en" else "")
                    bad += [] if good else [f"{word!r} in {before}____{after}"]
            if sum(map(bool, out["events"])) < 2 or not any(out["rows"] + out["entries"]) or not out["channel"][0]:
                raise Bad(f"these do not fit: {'; '.join(bad)}")
            return out | {"channel": {"name": out["channel"][0], "topic": out["topic"]}}

        lines = {part: "\n".join(line(i, g) for i, g in enumerate(some, 1)) for part, some in gaps.items()}
        return self.ask("near", schema, accept, tokens=600, table=tables[0][0]["name"], list=tables[1][0]["name"], old=channel["name"], about_old=channel["topic"], **lines, **self.about(cast))

    def coming(self, cast: World, table: str) -> World:
        """Two appointments that are easily mixed up, things that take a whole day, and the head of a column with shares."""
        lang, there = self.lang, [e["title"] for e in self.made["calendar"]["events"] + self.made["world"]["new_events"]]
        schema = record(one=text(40, 2), other=text(40, 2), place=text(40), days=listed(text(40, 2), 5), share=text(16, 1))

        def accept(n: World) -> World:
            timeless = lambda t: not RELATIVE.search(plain(t, lang, 40, "title")) and not re.search(r"\d", t) and tok(t) not in {tok(x) for x in there}
            n["days"] = [*dict.fromkeys(t.strip() for t in n["days"] if timeless(t))][:4]
            if not near(n["one"], n["other"], lang) or tok(n["one"]) == tok(n["other"]):
                raise Bad(f"{n['one']!r} and {n['other']!r} have to be the same but for one word: write the first one again as the other one, with another word in place of one of its words")
            if not timeless(n["one"]) or not timeless(n["other"]) or len(n["days"]) < 2:
                raise Bad(f"a day, a digit or something that is in the calendar already: {n['one']}, {n['other']}, {n['days']}")
            plain(n["share"], lang, 16, "head")
            return n

        return self.ask("coming", schema, accept, tokens=600, there=("、" if lang == "zh" else ", ").join(there), table=table, **self.about(cast))

    def free(self, date: str, start: int, length: int) -> bool:
        busy = [(minutes(e["start"]), minutes(e["end"])) for e in self.made["calendar"]["events"] + self.made["world"]["new_events"] if e["date"] == date and e["start"]]
        return 7 * 60 <= start and start + length <= 22 * 60 and all(start >= b or start + length <= a for a, b in busy)

    def at(self, event: World, date: str, start: int, length: int, **new: str) -> World:
        hhmm = lambda m: f"{m // 60:02d}:{m % 60:02d}"
        return event | {"date": date, "start": hhmm(start), "end": hhmm(start + length), "desc": ""} | new

    def twins(self, near_titles: list[str], events: list[World], again: list[World]) -> None:
        """Events with nearly the same name right after or before others, and events that take place on another day once more."""
        cal = self.made["calendar"]["events"]
        for title, e in zip(near_titles, events):
            a, b = minutes(e["start"]), minutes(e["end"])
            spots = [(s, n) for n in (60, 30) for s in (b, a - n) if self.free(e["date"], s, n)]
            if title and spots:
                cal.append(self.at(e, e["date"], *spots[0], id=f"e_{len(cal) + 21}", title=title))
        for e in again:
            days = [d for d in self.rng.sample(range(-4, 11), 15) if (date := self.date(d)) != e["date"] and datetime.fromisoformat(date).weekday() < 5]
            a, n = minutes(e["start"]), minutes(e["end"]) - minutes(e["start"])
            if (place := next(((self.date(d), s) for d in days for s in (a, a + 60, a - 60) if self.free(self.date(d), s, n)), None)):
                cal.append(self.at(e, *place, n, id=f"e_{len(cal) + 21}"))

    def double(self) -> dict[str, World]:
        self.namesakes()
        rng, made, lang, say = self.rng, self.made, self.lang, self.say
        about, talk, cast = made["world"], made["chat"], self.cast()
        me, people = cast["people"][0], cast["people"][1:]
        busy = {f["told"].get("conv") for f in (*about["new_events"], about["number"], about["buy"])} - {None}
        arriving = {x["conv"] for x in talk["incoming"]}
        writes = {c["name"] for c in talk["convs"] if c["kind"] == "dm" and c["id"] not in busy | arriving}
        teller = lambda *sides: sorted((p for p in people if p["side"] in sides and f"dm_{p['id']}" not in busy | arriving), key=lambda p: (p["id"] not in writes, rng.random()))

        timed = [e for e in made["calendar"]["events"] if not e["allDay"]]
        some = rng.sample(timed, min(7, len(timed)))
        first, second = made["sheet"]["sheets"]
        tables = [(first, self.rows(first, {about["number"]["label"]})), (second, self.rows(second, set()))]
        channel = rng.choice([c for c in talk["convs"] if c["kind"] == "channel"])
        with ThreadPoolExecutor(2) as pool:
            names, more = (f.result() for f in [pool.submit(self.called, cast, some[:4], tables, channel), pool.submit(self.coming, cast, first["name"])])
        self.twins(names["events"], some[:4], some[4:])
        for part, (sheet, rows) in zip(("rows", "entries"), tables):
            for label, r in zip(names[part], rows):
                if label and label not in sheet["cells"].values():
                    sheet["cells"][f"A{r + 1}"] = label
        first["cells"] |= {"F1": more["share"].strip()} | {f"F{r}": f"{rng.randrange(2, 20) / 20:.2f}".rstrip("0") for r in range(2, 10)}

        # What somebody tells: two numbers for rows next to each other, two events and two orders that are easily mixed up.
        by = teller("work")[0]
        pairs = [r for r, label in zip(tables[0][1], names["rows"]) if label] or [2]
        r, head = pairs[0], rng.choice("BCD")
        numbers = [{"label": first["cells"][f"A{i}"], "period": first["cells"][f"{head}1"], "value": str(round(float(first["cells"][f"{head}{i}"]) * rng.uniform(0.7, 1.4) + rng.randint(1, 9))), "cell": f"{head}{i}", "sheet": first["name"], "by": by["id"]} for i in (r, r + 1)]
        by, mailer, *_ = teller("private", "outside") + [p for p in teller("work") if p["id"] != by["id"]]
        spots: list[World] = []
        for title in (more["one"].strip(), more["other"].strip()):
            date, start = next((d, s) for d, s in ((self.date(rng.randint(1, 9)), 30 * rng.randint(18, 38)) for _ in range(200)) if self.free(d, s, 60) and all(d != x["date"] for x in spots))
            spots.append(self.at({"cal": "personal", "place": more["place"].strip()}, date, start, 60, title=title, by=(by if not spots else mailer)["id"]))
        cart = {p for p, _ in made["shop"]["front"]["cart"]} | {*made["shop"]["front"]["saved"], made["shop"]["front"]["deal"][0], about["buy"]["product"]}
        goods = rng.sample([p for p in made["shop"]["products"] if p["stock"] and p["id"] not in cart and not p["colors"] and not p["sizes"]], 2)
        others = [p for p in teller("private", "outside", "work") if p["id"] not in (by["id"], mailer["id"], numbers[0]["by"])]
        buys = [{"product": p["id"], "brand": p["brand"], "word": about["kinds"][p["cat"]], "n": rng.randint(1, 3), "first": me["first"], "by": who["id"]} for p, who in zip(goods, (by, others[0]))]

        person = {p["id"]: p for p in people}
        self.mails(cast, [(person[spots[1]["by"]], self.fact("event", spots[1])), (person[buys[1]["by"]], self.fact("buy", buys[1]))])
        self.talks(cast, names["channel"], [(person[numbers[0]["by"]], [self.fact("number", n) for n in numbers]), (by, [self.fact("event", spots[0]), self.fact("buy", buys[0])])])
        about["new_events"] += [{k: v for k, v in e.items() if k != "desc"} for e in spots]
        about |= {"name": self.name, "from": self.name[:-1], "numbers": numbers, "buys": buys, "doubled": {k: names[k] for k in ("events", "rows", "entries", "channel")}}

        known = about["words"]
        rest = [e for e in made["calendar"]["events"] if not e["allDay"] and e["id"] not in {**known["titles"], **known["notes"]}]
        noted = self.notes(cast, {"events": rest}, talk)
        have = {tok(p["title"]) for p in known["plans"]} | {tok(e["title"]) for e in made["calendar"]["events"] + about["new_events"]}
        known["plans"] += [p for p in noted["plans"] if tok(p["title"]) not in have]
        known |= {"titles": known["titles"] | noted["titles"], "notes": known["notes"] | noted["notes"], "days": more["days"], "answers": {}}
        about["tries"] = self.tries
        return made

    def mails(self, cast: World, facts: list[tuple[World, World]]) -> None:
        """Three mails that are easily taken for others of the same sender, and those with facts."""
        rng, lang, letters = self.rng, self.lang, self.made["mail"]
        about = self.made["world"]
        told = {f["told"]["id"] for f in (*about["new_events"], about["number"], about["buy"])}
        old = rng.sample([m for m in letters["messages"] if m["folder"] == "inbox" and m["id"] not in told], 3)

        def alike(m: World) -> Any:
            def check(new: World) -> None:
                a, b = words(new["subject"], lang), words(m["subject"], lang)
                if a <= b or b <= a:
                    raise Bad(f"the subject {new['subject']!r} says the same as {m['subject']!r}: put another word in place of one of its words")
                if not near(new["subject"], m["subject"], lang) and 2 * len(a & b) <= min(len(a), len(b)):
                    raise Bad(f"the subject {new['subject']!r} is not nearly the same as {m['subject']!r}: keep all of its words but one")
            return check

        slots = [{"from": m["from"], "what": self.say["twin"].format(subject=m["subject"], body=" ".join(m["body"].split())[:300], first=cast["people"][0]["first"]), "folder": "inbox", "check": alike(m), "labels": m["labels"],
                  "time": min(datetime.fromisoformat(m["time"]) + timedelta(minutes=rng.randint(-900, 900)), self.now - timedelta(minutes=rng.randint(9, 200)))} for m in old]
        slots += [{"from": p, "fact": fact, "folder": "inbox", "labels": [], "time": self.now - timedelta(minutes=rng.randint(15, 2000))} for p, fact in facts]
        for i, (s, m) in enumerate(zip(slots, self.letters(cast, "more mails", slots)), 51):
            label = [f"l{cast['labels'].index(m['label']) + 1}"] if m["label"] else []
            letters["messages"].append({"id": f"n{i}", "from": {k: s["from"][k] for k in ("id", "name", "email", "title") if k in s["from"]}, "to": [cast["people"][0]["email"]], "time": s["time"].strftime("%Y-%m-%dT%H:%M"), "folder": "inbox",
                                        "read": rng.random() < 0.6, "starred": False, "labels": s["labels"] or label, "attachments": [], "subject": m["subject"], "body": m["body"]})
            if "fact" in s:
                s["fact"]["values"]["told"] = {"app": "mail", "id": f"n{i}"}

    def talks(self, cast: World, channel: World, told: list[tuple[World, list[World]]]) -> None:
        """A channel that is easily taken for another one, and private messages with facts."""
        rng, talk, people = self.rng, self.made["chat"], cast["people"][1:]
        work = [p for p in people if p["side"] == "work"]
        new = {"id": "ch_e", "kind": "channel", "name": channel["name"], "members": rng.randint(5, 40), "topic": channel["topic"], "unread": 0}
        talk["convs"].insert(sum(c["kind"] == "channel" for c in talk["convs"]), new)
        start = self.now - timedelta(days=rng.randint(1, 2), hours=rng.randint(1, 5))
        jobs = [(new, [{"from": p, "time": start + timedelta(minutes=30 * i + rng.randint(0, 25))} | ({"question": True} if i == 2 else {}) for i, p in enumerate(rng.sample(work, 4))])]
        jobs[0][1].extend({"under": 3, "from": p} for p in rng.sample([p for p in work if p is not jobs[0][1][2]["from"]], 2))
        for p, facts in told:
            conv = next((c for c in talk["convs"] if c["id"] == f"dm_{p['id']}"), None)
            if conv is None:
                talk["convs"].append(conv := {"id": f"dm_{p['id']}", "kind": "dm", "name": p["id"], "members": 2, "topic": "", "unread": 0})
            conv["unread"] = rng.choice([0, 0, 1, 2])
            jobs.append((conv, [{"from": p, "time": self.now - timedelta(minutes=9 * (len(facts) - i) + rng.randint(1, 8)), "fact": f} for i, f in enumerate(facts)]))
        with ThreadPoolExecutor(len(jobs)) as pool:
            done = [*pool.map(lambda job: self.texts(cast, *job), jobs)]
        number = 50
        for (conv, _), slots in zip(jobs, done):
            for s in slots:
                if "under" in s:
                    next(m for m in reversed(talk["messages"]) if m["conv"] == conv["id"] and m.get("question"))["thread"].append({"from": s["from"]["id"], "text": s["text"]})
                    continue
                number += 1
                talk["messages"].append({"id": f"c{number}", "conv": conv["id"], "from": s["from"]["id"], "time": s["time"].strftime("%Y-%m-%dT%H:%M"), "text": s["text"], "reactions": {}, "image": None, "thread": []} | ({"question": True} if s.get("question") else {}))
                if "fact" in s:
                    s["fact"]["values"]["told"] = {"app": "chat", "id": f"c{number}", "conv": conv["id"]}


def write(model: Model, reader: Model, worlds: Path, out: Path, at_once: int) -> None:
    out.mkdir(parents=True, exist_ok=True)

    def one(folder: Path) -> str:
        name = folder.name + "b"
        if (out / name / "world.json").exists():
            return f"{name}: is there"
        try:
            made = Doubler(model, reader, folder).double()
        except Bad as problem:
            return f"{name}: {str(problem)[-400:]}"
        (out / name).mkdir(exist_ok=True)
        for part, value in made.items():
            (out / name / f"{part}.json").write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")
        return f"{name}: written, {sum(map(len, made['world']['tries'].values()))} parts were written again"

    with ThreadPoolExecutor(at_once) as pool:
        for line in pool.map(one, sorted(p.parent for p in worlds.glob("*/world.json"))):
            print(line, flush=True)
