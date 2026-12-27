"""What can be asked for on the pages of the web browser for bookmarks, history and downloads. What comes out of it is worked out here.

web.json in the folder of a person holds what an open-weight model has made up: sites with their pages, folders for bookmarks, and what may
be added. `remembered` makes of it what the browser knows at the start of one task:
{"bookmarks": [[root, [[name, address or [the same again]]]]], "visits": [[minutes ago, title, address]], "downloads": [[minutes ago, name, address]]}.

A place is {"kind", "path", "says"}, with the path of a bookmark or a folder, the address of a page or the name of a file, and with `paths` if
several are meant. The goal says for every name that `desk.Started.look` returns what is there afterwards.
"""

import json
import random
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from typing import Any

from task_maker.model import Model, Unfinished, listed, record, text

from .contents import LANGUAGES, PROMPTS, TRIES

Row = dict[str, Any]
BAR, OTHER = "Bookmarks bar", "Other bookmarks"
PAGES = {"bookmarks": "chrome://bookmarks/", "history": "chrome://history/", "downloads": "chrome://downloads/"}
SETTINGS = ("chrome://settings/appearance", "chrome://settings/privacy", "chrome://settings/downloads")
HOUR, DAY = 60, 24 * 60
MOST = 5
RANGES = {"last hour": HOUR, "last 24 hours": DAY, "last 7 days": 7 * DAY, "last 4 weeks": 28 * DAY, "all time": 90 * DAY}
# How many minutes ago something was. Nothing lies so close to the end of one of these ranges that it passes it while somebody works.
BANDS = ((2, 25), (100, 20 * HOUR), (28 * HOUR, 6 * DAY), (8 * DAY, 25 * DAY), (32 * DAY, 60 * DAY))
ADDRESS = re.compile(r"[a-z]{4,26}\.(com|org|net|info|cn)")
PINYIN = re.compile(r"((zh|ch|sh|[bpmfdtnlgkhjqxzcsryw])?(iang|iong|uang|ang|eng|ian|iao|ing|ong|uai|uan|ai|an|ao|ei|en|er|ia|ie|in|iu|ou|ua|ue|ui|un|uo|a|e|i|o|u|v))+\.[a-z]+")
REAL = re.compile(r"google|youtube|facebook|amazon|ebay|reddit|github|stackoverflow|wikipedia|linkedin|twitter|instagram|pinterest|netflix|spotify|figma|dribbble|behance|canva|notion|trello|slack|dropbox|adobe|microsoft|apple\.|etsy|yelp|tripadvisor|booking\.|airbnb|taobao|tmall|jd\.|jingdong|baidu|weibo|zhihu|bilibili|douyin|douban|xiaohongshu|ximalaya|meituan|dianping|alibaba|aliyun|tencent|qq\.|sina\.|sohu|netease|ctrip|pinduoduo|csdn|juejin|zhipin|lagou|smzdm|coursera|udemy|edx\.|khanacademy|duolingo|minted|shutterstock|unsplash|goodreads|strava|airtable|asana|mailchimp|shopify|wordpress|squarespace|paypal|stripe|zillow|craigslist|allrecipes|imdb")
# How many entries of each page can be seen without scrolling.
ROWS_SHOWN = {"bookmarks": 18, "history": 14, "downloads": 7}


@dataclass(frozen=True)
class Action:
    """`after` turns what the browser knows, a place and a value into what it knows afterwards, for every way that is as right as the others. `new` is the name of what comes into a folder."""

    id: str
    page: str
    what: str
    does: str
    after: Callable[[Row, Row, Any], list[Row]]
    value: Callable[[random.Random, Row, Row, Row], Any] | None = None
    given: str = ""
    clicks: int = 2
    weight: float = 1.0
    new: Callable[[Row, Any], str] | None = None


def inside(web: Row, path: str) -> list[Any]:
    """What is in a folder of bookmarks."""
    root, *more = path.split("/")
    some = dict(web["bookmarks"])[root]
    for name in more:
        some = dict(some)[name]
    return some


def parent(path: str) -> str:
    return path.rpartition("/")[0]


def last(path: str) -> str:
    return path.rpartition("/")[2]


def meant(place: Row) -> list[str]:
    return place.get("paths", [place["path"]])


def with_new(web: Row, folder: str, *some: list[Any]) -> list[Row]:
    out = []
    for one in some:
        now = deepcopy(web)
        inside(now, folder).append(one)
        out.append(now)
    return out


def without(web: Row, place: Row, value: Any = None) -> list[Row]:
    now = deepcopy(web)
    for path in meant(place):
        some = inside(now, parent(path))
        some[:] = [one for one in some if one[0] != last(path)]
    return [now]


def renamed(web: Row, place: Row, name: str) -> list[Row]:
    now = deepcopy(web)
    next(one for one in inside(now, parent(place["path"])) if one[0] == last(place["path"]))[0] = name
    return [now]


def copied(web: Row, place: Row, to: str) -> list[Row]:
    return with_new(web, to, next(one for one in inside(web, parent(place["path"])) if one[0] == last(place["path"])))


def unvisited(web: Row, place: Row, value: Any = None) -> list[Row]:
    return [web | {"visits": [v for v in web["visits"] if v[2] not in meant(place)]}]


def unlisted(web: Row, place: Row, value: Any = None) -> list[Row]:
    return [web | {"downloads": [d for d in web["downloads"] if place["kind"] != "downloads" and d[1] not in meant(place)]}]


def cleared(web: Row, place: Row, value: str) -> list[Row]:
    """Whoever deletes the history of the last hour finds the downloads ticked as well, and either is right."""
    older = lambda some: [one for one in some if one[0] > RANGES[value]]
    return [web | {"visits": older(web["visits"])}, web | {"visits": older(web["visits"]), "downloads": older(web["downloads"])}]


def new_folder(rng: random.Random, known: Row, web: Row, place: Row) -> str | None:
    taken = {name.casefold() for path in folders(web) for name in (last(path), *(one[0] for one in inside(web, path)))}
    free = [n for n in known["short"]["folders"] if n.casefold() not in taken and "/" not in n]
    return rng.choice(free) if free else None


def new_bookmark(rng: random.Random, known: Row, web: Row, place: Row) -> Row | None:
    return rng.choice(known["web"]["new"] or [None])


def short_name(rng: random.Random, known: Row, web: Row, place: Row) -> str | None:
    """What the person would call a page that they keep under its full title."""
    name = next((p["short"] for site in known["web"]["sites"] for p in site["pages"] if p["title"] == last(place["path"])), None)
    return name if name and name not in dict(inside(web, parent(place["path"]))) else None


def other_folder(rng: random.Random, known: Row, web: Row, place: Row) -> str | None:
    free = [f for f in folders(web) if f != parent(place["path"]) and last(place["path"]) not in dict(inside(web, f))]
    return rng.choice(free) if free else None


def some_time(rng: random.Random, known: Row, web: Row, place: Row) -> str | None:
    """How far back, so that some pages are gone and others stay, or all of them."""
    times = [t for t, *_ in web["visits"]]
    free = [name for name, most in RANGES.items() if min(times) <= most and (max(times) > most or name == "all time")]
    return rng.choice(free) if free else None


ACTIONS = [
    Action("Bookmarks: Add new bookmark", "bookmarks", "folder", "there is a new bookmark in it, called “{value[name]}”, for the address {value[address]}", lambda web, place, v: with_new(web, place["path"], *([v["name"], f"{how}://{v['address']}/"] for how in ("http", "https"))), new_bookmark, "what: its name, and after a | its address; where: the folder", 6, 1.5, lambda place, v: v["name"]),
    Action("Bookmarks: Add new folder", "bookmarks", "folder", "there is a new empty folder in it, called “{value}”", lambda web, place, v: with_new(web, place["path"], [v, []]), new_folder, "what: the name of the new folder; where: the folder that it is in", 4, 1.5, lambda place, v: v),
    Action("Bookmarks: Edit", "bookmarks", "bookmark", "it is called “{value}”", renamed, short_name, "what: the bookmark; where: its folder; value: the new name", 5, 2),
    Action("Bookmarks: Delete", "bookmarks", "bookmark", "it is gone from the bookmarks", without, None, "what: the bookmark; where: its folder", 2, 2),
    Action("Bookmarks: Delete several", "bookmarks", "several bookmarks", "they are gone from the bookmarks", without, clicks=2, weight=2),
    Action("Bookmarks: Delete folder", "bookmarks", "own folder", "it is gone from the bookmarks with everything in it", without, None, "what: the folder", 2),
    Action("Bookmarks: Copy", "bookmarks", "bookmark", "there is a copy of it in {value} as well", copied, other_folder, "what: the bookmark; where: the folder that gets the copy", 5, 1.5, lambda place, v: last(place["path"])),
    Action("History: Delete from history", "history", "page", "it is gone from the history", unvisited, None, "what: the page", 2, 2),
    Action("History: Delete selected items", "history", "site", "they are gone from the history", unvisited, None, "what: the site", 4, 1.5),
    Action("History: Delete browsing data", "history", "history", "everything from the {value} is gone from it", cleared, some_time, f"value: how far back, one of: {', '.join(RANGES)}", 4, 2),
    Action("Downloads: Delete from history", "downloads", "download", "it is not in the list any more, and the file itself stays", unlisted, None, "what: the file", 1, 2),
    Action("Downloads: Delete several", "downloads", "several downloads", "they are not in the list any more, and the files themselves stay", unlisted, clicks=0, weight=1.5),
    Action("Downloads: Clear all", "downloads", "downloads", "nothing is in it any more, and the files themselves stay", unlisted, clicks=1),
]
BY_ID = {a.id: a for a in ACTIONS}
SORTS = {"folder": "a folder of bookmarks", "bookmark": "a bookmark", "own folder": "a folder of bookmarks", "page": "one page in the history", "site": "all pages of one site in the history", "history": "the history as a whole", "download": "one entry in the list of downloads", "downloads": "the list of downloads as a whole"}


def folders(web: Row) -> list[str]:
    def walk(above: str, some: list[Any]) -> list[str]:
        return [above, *(path for name, there in some if isinstance(there, list) for path in walk(f"{above}/{name}", there))]

    return [path for root, some in web["bookmarks"] for path in walk(root, some)]


def facts(web: Row) -> Row:
    """The same as `look` finds in the files of the browser."""
    out: Row = {}
    for path in folders(web):
        out[f"web bookmarks: in {path}"] = [name for name, _ in inside(web, path)]
        out |= {f"web bookmarks: {path}/{name}": "folder" if isinstance(there, list) else there for name, there in inside(web, path)}
    for _, _, address in web["visits"]:
        out[f"web history: visits {address}"] = out.get(f"web history: visits {address}", 0) + 1
    return out | {f"web history: download {name}": "listed" for _, name, _ in web["downloads"]}


def goals(web: Row, changes: list[Row]) -> list[Row]:
    """What is different after these changes, one after the other, for every way that is right."""
    now = [web]
    for c in changes:
        now = [then for one in now for then in BY_ID[c["function"]].after(one, c["place"], c["value"])]
    before, out = facts(web), []
    came = {action.new(c["place"], c["value"]) for c in changes if (action := BY_ID[c["function"]]).new}
    for then in map(facts, now):
        goal = {k: then.get(k) for k in {**before, **then} if before.get(k) != then.get(k)}
        for k, some in goal.items():
            # Something new may stand between any two of the others.
            if isinstance(some, list) and k in before and (new := [n for n in some if n in came and n not in before[k]]):
                goal[k] = {"others": [n for n in some if n not in new], "anywhere": new}
        if goal not in out:
            out.append(goal)
    return out


def path_of(change: Row) -> str:
    """Where a new folder is."""
    return f"{change['place']['path']}/{change['value']}"


def just_made(change: Row) -> Row:
    """The place that a new folder is for what comes next."""
    return {"kind": "folder", "path": path_of(change), "says": f"the new folder “{change['value']}”"}


def clash(web: Row, changes: list[Row]) -> bool:
    """Whether two of the changes are about the same thing, or one of them about what the other takes away."""
    seen: set[str] = set()
    for n, c in enumerate(changes):
        built_on = n and changes[n - 1]["function"] == "Bookmarks: Add new folder" and path_of(changes[n - 1]) in (c["place"]["path"], c["value"])
        paths = [*meant(c["place"]), *([c["value"]] if c["function"] == "Bookmarks: Copy" else [])]
        now = {f"web bookmarks: {p}" for p in paths if "/" in p and "://" not in p} | {k for way in ([] if built_on else goals(web, [c])) for k in way if not k.startswith("web bookmarks: in ")}
        if now & seen and not built_on:
            return True
        seen |= now
    return False


def typed(change: Row, lang: str) -> list[str]:
    """The words that the person has to say as they are."""
    value = change["value"]
    if change["function"] == "Bookmarks: Add new bookmark":
        return [value["name"], said(value["address"], lang)]
    return [value] if change["function"] in ("Bookmarks: Add new folder", "Bookmarks: Edit") else []


def said(address: str, lang: str) -> str:
    """How people read out an address."""
    return address.replace(".", " dot " if lang == "en" else "点")


def named(paths: list[str]) -> str:
    return " and ".join([", ".join(f"“{last(p)}”" for p in paths[:-1]), f"“{last(paths[-1])}”"])


def some_of(rng: random.Random, all_of_them: list[str], where: str, sort: str, alone: bool = True) -> list[tuple[str, list[str]]]:
    """Two or three things that are named, or all but one, if nothing else is there of which nobody knows whether it belongs to all of them."""
    out = [(f"the {sort} {named(picked)} {where}", picked) for many in (2, 3) if len(all_of_them) > many + 1 for picked in [sorted(rng.sample(all_of_them, many), key=all_of_them.index)]]
    if alone and 3 <= len(all_of_them) <= MOST + 1:
        but = rng.choice(all_of_them)
        out += [(f"all {sort} {where} except “{last(but)}”", [p for p in all_of_them if p != but])] * 2
    return out


def called(folder: str) -> str:
    return f"the folder “{last(folder)}” of the bookmarks" if "/" in folder else "the bookmarks bar" if folder == BAR else f"the folder “{OTHER}”"


def told(change: Row) -> str:
    """What is different afterwards, in words."""
    return BY_ID[change["function"]].does.format(value=called(change["value"]) if change["function"] == "Bookmarks: Copy" else change["value"])


def places(web: Row, lang: str) -> list[Row]:
    out: list[Row] = []
    where = lambda path: f"in the folder “{last(path)}” of the bookmarks" if "/" in path else "in the bookmarks bar" if path == BAR else "among the other bookmarks"
    for path in folders(web):
        out.append({"kind": "folder", "path": path, "says": called(path)})
        if "/" in path:
            out.append({"kind": "own folder", "path": path, "says": called(path)})
        some = [f"{path}/{name}" for name, there in inside(web, path) if not isinstance(there, list)]
        out += [{"kind": "bookmark", "path": p, "says": f"the bookmark “{last(p)}” {where(path)}"} for p in some]
        out += [{"kind": "several bookmarks", "path": path, "paths": picked, "says": says} for says, picked in some_of(random.Random(path), some, where(path), "bookmarks", len(some) == len(inside(web, path)))]
    pages = {address: (title, sum(v[2] == address for v in web["visits"])) for _, title, address in web["visits"]}
    out += [{"kind": "page", "path": address, "says": f"the page “{title}” in the history"} for address, (title, times) in pages.items() if times == 1]
    for name in dict.fromkeys(map(site, pages)):
        some = [address for address in pages if site(address) == name]
        # Nobody can tell from hearing it how an address in Pinyin is written.
        if 1 < len(some) < len(pages) and not (lang == "zh" and PINYIN.fullmatch(name)):
            out.append({"kind": "site", "path": name, "paths": some, "says": f"all pages of the site {said(name, lang)} in the history"})
    out.append({"kind": "history", "path": "", "says": "the history of the web browser"})
    files = [name for _, name, _ in web["downloads"]]
    out += [{"kind": "download", "path": name, "says": f"“{name}” in the list of downloads"} for name in files]
    out += [{"kind": "several downloads", "path": "", "paths": picked, "says": says} for says, picked in some_of(random.Random(files[0]), files, "in the list of downloads", "entries")]
    return out + ([{"kind": "downloads", "path": "", "says": "the list of downloads"}] if len(web["downloads"]) > 1 else [])


def site(address: str) -> str:
    return address.split("/")[2]


def in_sight(web: Row, change: Row) -> bool:
    """Whether the first thing can be seen on its page without scrolling and without opening a folder."""
    place, page = change["place"], BY_ID[change["function"]].page
    if page == "bookmarks":
        return parent(meant(place)[0]) in ("", BAR) and (place["kind"] == "folder" or [name for name, _ in inside(web, BAR)].index(last(meant(place)[0])) < ROWS_SHOWN[page])
    some = [name if page == "downloads" else address for _, name, address in sorted(web[{"history": "visits"}.get(page, page)])]
    return place["kind"] in ("history", "downloads") or some.index(meant(place)[0]) < ROWS_SHOWN[page]


def number(web: Row, path: str) -> int:
    """The number that the browser gives to a folder: it counts the bookmarks one after the other, and goes into every folder at once."""
    count, found = 0, {}

    def walk(above: str, there: Any) -> None:
        nonlocal count
        count += 1
        found[above] = count
        for name, more in there if isinstance(there, list) else ():
            walk(f"{above}/{name}", more)

    for root, some in web["bookmarks"]:
        walk(root, some)
    return found[path]


def further(changes: list[Row]) -> int:
    """How many steps it takes from the start of the first change to the end of the last one, on the page of the first one."""
    out = 0
    for n, c in enumerate(changes):
        action, place = BY_ID[c["function"]], c["place"]
        folder = place["path"] if place["kind"] in ("folder", "several bookmarks") else parent(place["path"])
        out += action.clicks + (len(meant(place)) if "paths" in place else 0) + (action.page == "bookmarks" and folder != BAR) + (n > 0 and action.page != BY_ID[changes[n - 1]["function"]].page) * 2
    return out


def begin(rng: random.Random, web: Row, changes: list[Row], other: Callable[[], str]) -> dict[str, tuple[Row, int, bool]]:
    """All ways to begin, how many steps lead from there to the page, and whether the first thing is in sight. `other` names a file to work on in the meantime."""
    page, place = BY_ID[changes[0]["function"]].page, changes[0]["place"]
    others = [PAGES[p] for p in PAGES if p != page]
    out = {"shown": ({"browser": PAGES[page]}, 0, in_sight(web, changes[0])), "elsewhere": ({"browser": rng.choice([*others, *SETTINGS])}, 2, False), "far": ({"browser": "about:blank"}, 2, False), "nothing": ({}, 3, False), "behind": ({"open": [{"file": other(), "at": {}}]}, 3, False)}
    folder = "" if page != "bookmarks" else place["path"] if place["kind"] in ("folder", "several bookmarks") else parent(place["path"])
    if folder not in ("", BAR):
        out["deeper"] = {"browser": f"{PAGES[page]}?id={number(web, folder)}"}, -1, True
    return out


def shown(page: str, web: Row) -> str:
    """What the browser shows at this address, in words."""
    if page.startswith(PAGES["bookmarks"]):
        folder = next((f for f in folders(web) if page.endswith(f"?id={number(web, f)}")), BAR)
        return f"its bookmarks, with the folder “{last(folder)}” open"
    return {PAGES["history"]: "its history", PAGES["downloads"]: "its list of downloads", "about:blank": "an empty page"}.get(page, "its settings")


def listing(web: Row) -> str:
    """Everything that the browser remembers, for the model that reads a request."""
    ago = lambda minutes: f"{minutes} minutes ago" if minutes < 90 else f"{round(minutes / 60)} hours ago" if minutes < 2 * DAY else f"{round(minutes / DAY)} days ago"

    def walk(above: str, some: list[Any], deep: int) -> list[str]:
        out = []
        for name, there in some:
            out.append(f"{'  ' * deep}- {name}" + (" (folder)" if isinstance(there, list) else ""))
            out += walk(name, there, deep + 1) if isinstance(there, list) else []
        return out

    marks = [line for root, some in web["bookmarks"] for line in (f"{root} (folder)", *walk(root, some, 1))]
    visits = [f"- {title} | {site(address)} | {ago(minutes)}" for minutes, title, address in sorted(web["visits"])]
    files = [f"- {name} | {ago(minutes)}" for minutes, name, _ in sorted(web["downloads"])]
    return "\n".join(["The bookmarks of the web browser:", *marks, "", "Its history:", *visits, "", "Its list of downloads:", *files])


def understood(change: Row, answer: Row) -> str:
    """What is not clear about a change to somebody who has only heard the request, or nothing."""
    norm = lambda words: re.sub(r"[\W_]+", "", re.sub(r"\s+dot\s+|点(?=com|org|net|info|cn)", "", words.casefold()))
    parts = lambda words: [norm(p) for p in re.split(r"[|/>]", words)]
    place, value = change["place"], change["value"]
    folder, what = parts(answer["where"])[-1], {*parts(answer["what"]), *parts(answer["value"])}
    path, kind = place["path"], place["kind"]
    if kind == "folder":
        right = folder == norm(last(path)) and all(norm(w) in what for w in (value.values() if isinstance(value, dict) else [value]))
    elif kind == "history":
        right = norm(answer["value"]) == norm(value)
    elif kind == "downloads":
        right = True
    else:
        name = re.search("“(.*?)”", place["says"])[1] if kind == "page" else last(path)
        right = bool({norm(name), norm(name.rpartition(".")[0]) if kind == "download" else norm(name)} & {*parts(answer["what"])})
        if change["function"] == "Bookmarks: Copy":
            right = right and norm(last(value)) in (folder, *parts(answer["value"]))
        elif kind == "bookmark":
            right = right and folder in ("", norm(last(parent(path)))) and (value is None or norm(value) == norm(answer["value"]))
    return "" if right else f"it is not clear that this is meant: {place['says']}: {told(change)}"


def slip(changes: list[Row], request: str) -> str:
    """What the reading model lets pass although nobody says it like this or it could mean something else, or nothing."""
    if re.search(r"[a-z]\.(com|org|net|info|cn)(?![a-z])", request, re.IGNORECASE):
        return "an address is said the way people read it out, with the word for the dot"
    if any(c["function"] == "History: Delete browsing data" for c in changes) and re.search(r"留[下着]?[^，。；]{0,4}(最近|过去|近)|更早|[以之]前的|\b(keep|leave|except)\b[^.,;]{0,20}\b(last|past)\b|\bolder than\b", request, re.IGNORECASE):
        return "it sounds as if only what is older were to be deleted"
    if any(BY_ID[c["function"]].page == "downloads" for c in changes):
        if not re.search(r"download\w* (list|history|record|log|page)|(list|history|record|log) of (my |the |all )?(recent )?download|下载.{0,3}(列表|记录|历史|清单|页)", request, re.IGNORECASE):
            return "it does not say that this is about the list of downloads, and not about the files"
        if re.search(r"(delete|erase|trash) (the|that|this|those|these) files?\b", request, re.IGNORECASE) or re.search(r"文件(?!夹)[^，。；]{0,2}(删|清|移除)", request) and not re.search(r"文件[^，。；]{0,4}(保留|留着|别|不)|(保留|留着|[别不]\w?删)[^，。；]{0,4}文件", request):
            return "it sounds as if the file itself were to be deleted, and not only its entry in the list"
    return ""


def apart(change: Row) -> list[Row]:
    """A change of several bookmarks or downloads as one change for each of them, which is how the reading model lists them."""
    function, kind = {"several bookmarks": ("Bookmarks: Delete", "bookmark"), "several downloads": ("Downloads: Delete from history", "download")}.get(change["place"]["kind"], ("", ""))
    return [change | {"function": function, "place": {"kind": kind, "path": p, "says": f"“{last(p)}”, one of these: {change['place']['says']}"}} for p in meant(change["place"])] if function else [change]


def remembered(rng: random.Random, known: Row) -> Row:
    """What the browser of this person knows at the start of one task, from what the model has made up."""
    plan = known["web"]
    pages = [(p["title"], f"https://{s['address']}/{slug(p['title'], n)}") for s in plan["sites"] for n, p in enumerate(s["pages"], 1)]
    by_title = dict(pages)
    own = [[f["name"], [[t, by_title[t]] for t in f["titles"]]] for f in plan["folders"]]
    rng.shuffle(own)
    loose = [[t, a] for t, a in pages if not any(t in f["titles"] for f in plan["folders"])]
    rng.shuffle(loose)
    half = (len(loose) + 1) // 2
    bar, other = [*own[:2], *loose[:half]], [*own[2:], *loose[half : half + 5]]
    visits = []
    for title, address in pages:
        for _ in range(rng.choice((1, 1, 1, 2, 3))):
            visits.append([rng.randint(*rng.choices(BANDS, (0.24, 0.3, 0.28, 0.12, 0.06))[0]), title, address])
    here = sorted(Path(p).name for p in known["files"] if str(Path(p).parent) == "Downloads")
    files = rng.sample(here, min(len(here), rng.randint(3, 5))) + [f"{name}{end}" for name, end in zip(rng.sample(plan["gone"], rng.randint(1, 3)), (".pdf", ".zip", ".png"))]
    downloads = [[rng.randint(*rng.choice(BANDS[1:])), name, rng.choice(pages)[1]] for name in dict.fromkeys(files)]
    return {"bookmarks": [[BAR, bar], [OTHER, other]], "visits": sorted(visits), "downloads": sorted(downloads)}


def slug(title: str, n: int) -> str:
    return "-".join(re.findall(r"[a-z]+", title.casefold())[:5]) or f"page/{n}"


def sound(plan: Row, lang: str) -> Row:
    """What the model has made up, without real sites and without anything that is there twice, cannot be said or does not belong together."""
    fine = lambda name: bool(re.search("[\u4e00-\u9fff]" if lang == "zh" else "[a-z]", name)) and not re.search(r"[/|“”\"<>{}\[\]_\d]", name)
    sites, seen = [], set()
    for s in plan["sites"]:
        address = s["address"].casefold().removeprefix("www.").strip("/ ")
        pages = [p for p in s["pages"] if fine(p["title"]) and fine(p["short"]) and p["title"].casefold() not in seen]
        pages = [p for n, p in enumerate(pages) if p["title"].casefold() not in {q["title"].casefold() for q in pages[:n]} and p["short"].casefold() != p["title"].casefold()]
        if ADDRESS.fullmatch(address) and not REAL.search(address) and address not in {x["address"] for x in sites} and pages:
            sites.append({"address": address, "pages": pages})
            seen |= {p["title"].casefold() for p in pages}
    titles, folders, used = [p["title"] for s in sites for p in s["pages"]], [], set()
    for f in plan["folders"]:
        some = [t for t in dict.fromkeys(f["titles"]) if t in titles and t not in used]
        if fine(f["name"]) and len(some) > 1 and f["name"].casefold() not in {x["name"].casefold() for x in folders}:
            folders.append({"name": f["name"], "titles": some})
            used |= {*some}
    new = [n for n in plan["new"] if fine(n["name"]) and ADDRESS.fullmatch(n["address"]) and not REAL.search(n["address"]) and not PINYIN.fullmatch(n["address"]) and n["address"] not in {s["address"] for s in sites}]
    gone = [g for g in dict.fromkeys(plan["gone"]) if fine(g) and "." not in g]
    if len(sites) < 6 or len(titles) < 14 or len(folders) < 3 or len(gone) < 3:
        raise ValueError(f"too little is left: {len(sites)} sites, {len(titles)} pages, {len(folders)} folders, {len(gone)} files")
    return {"sites": sites, "folders": folders, "new": new, "gone": gone}


def plan(known: Row, writer: Model, rng: random.Random) -> Row:
    """What an open-weight model makes up for the browser of this person."""
    line, name = text(70, 5), text(28, 2)
    form = record(sites=listed(record(address=text(30, 7), pages=listed(record(title=line, short=name), 2, 4)), 9, 11), folders=listed(record(name=text(20, 2), titles=listed(line, 2, 5)), 4), new=listed(record(name=name, address=text(30, 7)), 4), gone=listed(text(40, 4), 4))
    files = "\n".join(f"- {Path(p).stem}" for p in known["files"])
    prompt = PROMPTS["web"].format(name=known["me"]["name"], job=known["me"]["job"] or "an office worker", files=files, language=LANGUAGES[known["lang"]])
    problems = []
    for _ in range(TRIES):
        try:
            return sound(writer.ask(PROMPTS["writer"].format(language=LANGUAGES[known["lang"]]), prompt, form, temperature=0.8, seed=rng.randrange(1 << 30), tokens=4000), known["lang"])
        except (Unfinished, ValueError) as problem:
            problems.append(str(problem))
    raise ValueError(f"nothing useful after {TRIES} tries: {'; '.join(problems)}")


def write(homes: Path, writer: Model, at_once: int) -> None:
    """web.json for everybody who has a home folder and none yet."""
    def one(folder: Path) -> str:
        known = json.loads((folder / "files.json").read_text(encoding="utf-8"))
        try:
            made = plan(known, writer, random.Random(f"{folder.name} web"))
        except ValueError as problem:
            return f"{folder.name}: {problem}"
        (folder / "web.json").write_text(json.dumps(made, ensure_ascii=False, indent=1), encoding="utf-8")
        return f"{folder.name}: {len(made['sites'])} sites, {sum(len(s['pages']) for s in made['sites'])} pages"

    with ThreadPoolExecutor(at_once) as pool:
        for line in pool.map(one, [p.parent for p in sorted(homes.glob("*/files.json")) if not (p.parent / "web.json").exists()]):
            print(line, flush=True)
