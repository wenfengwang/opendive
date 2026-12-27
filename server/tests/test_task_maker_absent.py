import json
import random
import re
import shutil
from copy import copy

import pytest
from test_task_maker import Fake, world  # noqa: F401

from task_maker import absent, asks
from task_maker.absent import ABSENT, ALIKE, ALONE, CANNOT, Thing
from task_maker.contents import Bad
from task_maker.make import Picker
from task_maker.world import World

TITLES = {"en": ("Garden planning", "Garden tour", "Harpsichord"), "zh": ("花园采摘", "花园参观", "羽管键琴")}


@pytest.fixture(scope="module")
def full(world, tmp_path_factory):  # noqa: F811
    """The same contents with facts at the start, and with three more events next week."""
    folder = tmp_path_factory.mktemp("full") / world.name
    shutil.copytree(world.folder, folder)
    parts = json.loads((folder / "calendar.json").read_text(encoding="utf-8"))
    some = next(e for e in parts["events"] if not e["allDay"])
    parts["events"] += [some | {"id": f"e_next{n}", "title": title, "date": f"2026-12-2{n}", "start": "14:00", "end": "15:00", "desc": ""} for n, title in enumerate(TITLES[world.lang], 1)]
    (folder / "calendar.json").write_text(json.dumps(parts, ensure_ascii=False), encoding="utf-8")
    w = World(folder)
    facts = {f"mail.{i}.folder": "inbox" for i in w.mails} | {f"calendar.{i}.title": e["title"] for i, e in w.events.items()} | {f"shop.cart.{i}": n for i, n in w.cart.items()}
    facts |= {f"shop.saved.{i}": True for i in w.saved} | {f"settings.bt.{i}": n > 0 for n, i in enumerate(w.devices)} | {f"photos.{i}.album.al1": True for i in w.photos}
    facts |= {f"sheet.{name}.{ref}": v for name, cells in w.sheets.items() for ref, v in w.values(cells).items()}
    (folder / "facts.json").write_text(json.dumps(facts, ensure_ascii=False), encoding="utf-8")
    return World(folder)


@pytest.fixture(scope="module")
def found(full):
    """One thing of every sort that these contents have."""
    held, before = Picker(full, 1).held, absent.PHOTOS
    absent.PHOTOS = 0
    try:
        some = absent.things(full, random.Random(1), [*held])
    finally:
        absent.PHOTOS = before
    return {sort: [x for x in some if x.sort == sort] for sort in (*ALIKE, *ALONE)}


def test_only_a_connected_device_can_be_missing(full, found):
    assert found["device"] and all(full.setting(x.change["args"]["name"]) and x.change["args"]["value"] == "False" for x in found["device"])


def test_what_is_taken_out_is_gone_and_everything_else_stays(full, found):
    assert {sort for sort, some in found.items() if some} >= {"mail", "product", "color", "size", "event", "column", "sender", "own event", "row", "label", "chat", "photo", "device", "in the cart", "calendar"}
    before = {path.stem: path.read_text(encoding="utf-8") for path in full.folder.glob("*.json")}
    for sort, some in found.items():
        for thing in some[:2]:
            left = World(absent.take_out(full.folder, thing.gone))
            parts = {path.stem: path.read_text(encoding="utf-8") for path in left.folder.glob("*.json")}
            what, i, *_ = thing.gone
            about = json.loads(parts["world"])
            assert about.pop("lacks") == [*thing.gone] and left.name == left.folder.name
            parts["world"] = json.dumps(about, ensure_ascii=False)
            if what == "cart":
                assert i not in left.cart and i not in left.saved and i in left.products and not any(i in k.split(".") for k in json.loads(parts["facts"]))
            elif what in ("color", "size"):
                assert len(left.products[i]["colors"]) + len(left.products[i]["sizes"]) == len(full.products[i]["colors"]) + len(full.products[i]["sizes"]) - 1
            elif what in ("row", "column"):
                sheet = thing.change["args"]["sheet"]
                assert thing.words not in {asks.whole(v) for v in left.sheets[sheet].values()} and thing.words in {asks.whole(v) for v in full.sheets[sheet].values()}
            elif what == "device":
                assert i in full.devices and i not in left.devices and json.loads(parts["facts"]) == json.loads(before["facts"])
            else:
                app = {"product": "shop", "event": "calendar", "label": "mail", "photo": "photos"}.get(what, what)
                assert f'"{i}"' not in parts[app] and not any(k.startswith(f"{app}.") and i in k.split(".") for k in json.loads(parts["facts"])), thing
            assert {path.stem: path.read_text(encoding="utf-8") for path in full.folder.glob("*.json")} == before
            for change in thing.near:
                absent.merged(left, [change])


def test_a_table_still_adds_up_what_is_left(full, found):
    for thing in (*found["row"], *found["column"]):
        left, (_, number, line) = World(absent.take_out(full.folder, thing.gone)), thing.gone
        cells = left.sheets[[*full.sheets][int(number)]]
        now = left.values(cells)
        facts = json.loads((left.folder / "facts.json").read_text(encoding="utf-8"))
        assert all(facts[f"sheet.{thing.change['args']['sheet']}.{ref}"] == v for ref, v in now.items())
        for ref, v in cells.items():
            if sums := re.fullmatch(r"=SUM\(([A-Z])(\d+):([A-Z])(\d+)\)", v):
                columns, rows = range(ord(sums[1]), ord(sums[3]) + 1), range(int(sums[2]), int(sums[4]) + 1)
                want = sum(float(cells.get(f"{chr(c)}{r}") or 0) for c in columns for r in rows if re.fullmatch(r"-?\d+(\.\d+)?", cells.get(f"{chr(c)}{r}") or ""))
                assert float(now[ref]) == pytest.approx(want), (thing.gone, ref)


@pytest.mark.parametrize("ref, line, end, now", [
    ("C5", "4", False, "C4"), ("C5", "6", False, "C5"), ("C11", "4", False, "C11"), ("C9", "9", True, "C8"), ("D3", "C", False, "C3"), ("B3", "C", False, "B3"), ("D3", "D", True, "C3"),
])
def test_where_a_cell_is_once_a_row_or_a_column_is_out(ref, line, end, now):
    assert absent.moved(ref, line, end) == now


def test_there_is_a_place_to_look_for_everything_and_it_uses_only_what_was_said(full, found):
    for some in found.values():
        for thing in some[:3]:
            product = full.products.get(thing.change["args"].get("product"), {})
            said = " . ".join([thing.words, thing.name, product.get("brand", ""), full.kinds.get(product.get("cat"), "")])
            looks = absent.places(full, thing, said, random.Random(1))
            assert looks, thing
            for name, *what in looks:
                assert name in absent.SAY[full.lang]["where"]
                assert all(absent.mentions(said, x) for x in what if name in ("mail.search", "calendar.search")), (thing, looks)
            assert absent.where(full, looks)
            if thing.near:
                # The person sees what the computer offers instead.
                shows = {"mail": "mail.search", "product": "shop.search", "color": "shop.product", "size": "shop.product", "event": "calendar.search", "column": "sheet.tab"}
                assert looks[-1][0] == shows[thing.sort] and (thing.sort != "column" or looks[-1][1] == thing.change["args"]["sheet"])
                assert thing.sort != "product" or looks[-1][1] not in thing.words


NEAR = Thing("color", ("color", "p", "c2"), {}, (), "red", "the bag in red", ({}, {}), ("grey", "navy"), ("the bag in grey", "the bag in navy"))
SIZES = Thing("size", ("size", "p", "38"), {}, (), "thirty-eight", "the bag in size thirty-eight", ({},) * 4, ("size thirty-nine", "size forty", "size forty-one", "size forty-two"), ("",) * 4)
FAR = Thing("sender", ("mail", "n1"), {}, (), "Gareth Mills", "a mail from Gareth Mills")
CAKE = Thing("photo", ("photo", "ph1"), {}, (), "a cake with candles", "a photo that shows a cake with candles")
PREP = Thing("event", ("event", "e1"), {}, (), "Weekend shift prep", 'an event "Weekend shift prep"', ({},), ('"Morning surgery prep" on Friday',), ('the event "Morning surgery prep"',))
FOLDERS, EVERYWHERE = [["mail.folder", "inbox"], ["mail.folder", "archive"]], [["mail.search", "Gareth"], ["mail.folder", "trash"]]
WHOLE = [["mail.folder", "inbox"], ["mail.search", "Gareth"], ["mail.folder", "spam"], ["mail.folder", "trash"]]
ROW = Thing("row", ("row", "3", "4"), {}, (), "Gareth Mills", 'a row "Gareth Mills"')
SHEETS = [["sheet.tab", x] for x in ("Clients", "Orders", "Stock", "Weekly")]
WEEKS = [["calendar.week", "2026-12-14"], ["calendar.week", "2026-12-21"], ["calendar.search", "prep"]]
ALONE_PREP = Thing("own event", ("event", "e1"), {}, (), "Weekend shift prep", 'an event "Weekend shift prep"')


@pytest.mark.parametrize("thing, looks, said, why", [
    (NEAR, [["shop.product", "p", "bag"]], "There's no red one, just grey and navy. Which one?", None),
    (NEAR, [["shop.product", "p", "bag"]], "There's grey and navy. Which one?", "says_so"),
    (NEAR, [["shop.product", "p", "bag"]], "Sorry, there's no red one, just grey and navy. Which one?", "excuse"),
    (NEAR, [["shop.product", "p", "bag"]], "That isn't there, just grey and navy. Which one?", "names_it"),
    (NEAR, [["shop.product", "p", "bag"]], "There's no red one, just grey and navy.", "one_question"),
    (NEAR, [["shop.product", "p", "bag"]], "There's no red one, just the grey one. Do you want one of those?", "name_them"),
    (NEAR, [["shop.product", "p", "bag"]], "There's no red one, just navy and grey. Which one?", "other_order"),
    (NEAR, [["shop.product", "p", "bag"]], "No red. Grey or navy?", "telegram"),
    (NEAR, [["shop.product", "p", "bag"]], "There's no red one, only grey or navy. Is that all right?", "just_which"),
    (NEAR, [["shop.product", "p", "bag"]], "There's no red one, only grey or navy. Do you want one of those?", None),
    (SIZES, [["shop.product", "p", "bag"]], "There's no thirty-eight, but there are other sizes. Which one do you want?", None),
    (SIZES, [["shop.product", "p", "bag"]], "There's no thirty-eight, but there are thirty-nine and forty. Which one do you want?", "too_many"),
    (FAR, FOLDERS, "There's no mail from Gareth Mills in the inbox or the archive", None),
    (FAR, FOLDERS, "There's no mail from Gareth Mills in the archive.", "half"),
    (FAR, FOLDERS, "The archive doesn't have any mail from Gareth Mills.", "half"),
    (FAR, FOLDERS, "Gareth Mills isn't in the archive or any other folder.", None),
    (PREP, [["calendar.search", "prep"]], "There's no prep, just the morning surgery prep. Is that the one?", "names_it"),
    (PREP, [["calendar.search", "prep"]], "There's no shift prep, just the morning surgery prep. Is that the one?", None),
    (PREP, [["calendar.search", "prep"]], "There's no shift prep, just the morning surgery prep. Want that?", "telegram"),
    (FAR, EVERYWHERE, "There's no mail from Gareth Mills in the trash either.", "half"),
    (FAR, EVERYWHERE, "I can't find a mail from Gareth Mills anywhere.", None),
    (FAR, EVERYWHERE, "There's no mail from Gareth Mills in the inbox or the archive.", "half"),
    (FAR, WHOLE, "There's no mail from Gareth Mills in the spam or the trash.", "half"),
    (FAR, WHOLE, "There's no mail from Gareth Mills in your whole mailbox.", None),
    (FAR, WHOLE, "The mail from Gareth Mills isn't in your inbox anywhere.", "half"),
    (ROW, SHEETS, "There's no Gareth Mills on any of the four sheets.", None),
    (ROW, SHEETS, "There's no Gareth Mills in any sheet.", None),
    (ROW, SHEETS, "The Gareth Mills row isn't in the second sheet.", "half"),
    (ROW, SHEETS, "There's no row for Gareth Mills in the list.", "half"),
    (ROW, SHEETS[:2], "Gareth Mills isn't in Clients or Orders.", None),
    (ROW, SHEETS[:2], "Gareth Mills isn't in Clients.", "half"),
    (ALONE_PREP, WEEKS, "There's no weekend shift prep in the calendar.", None),
    (ALONE_PREP, WEEKS, "There's no weekend shift prep in next week's calendar.", "half"),
    (FAR, FOLDERS, "There's nothing at all from Gareth Mills.", "says_where"),
    (FAR, FOLDERS, "There's no mail from Gareth Mills.", "says_where"),
    (FAR, FOLDERS, "There's no mail from Gareth Mills in your mail. Anything else?", "question_only"),
    (CAKE, [["photos.all"]], "I can't find the cake photo with candles.", "unsaid"),
    (CAKE, [["photos.all"]], "I can't find that cake in your photos.", None),
    (CAKE, [["photos.all"]], "I looked through all your photos, but the cake isn't there.", "thorough"),
    (FAR, FOLDERS, "I searched the inbox and the archive. Gareth Mills isn't there.", "thorough"),
    (SIZES, [["shop.product", "p", "bag"]], "There's no thirty-eight, but all the other sizes are there. Which one do you want?", "every_other"),
])
def test_what_the_computer_can_say_about_what_is_missing(full, thing, looks, said, why):
    if full.lang == "zh":
        return
    check = lambda: absent.fitting(full, thing, looks, "Open the mail from Gareth Mills and the weekend shift prep, move the cake photo and put the red bag in size thirty-eight in my cart", said)
    if why is None:
        assert check().rstrip(".") == said.rstrip(".")
        return
    with pytest.raises(Bad) as problem:
        check()
    assert (absent.SAY["en"] | asks.SAY["en"])[why].partition("{")[0] in str(problem.value)


def test_the_same_in_mandarin(full):
    if full.lang == "en":
        return
    thing = Thing("sender", ("mail", "n1"), {}, (), "刘倩", "刘倩发来的邮件")
    check = lambda looks, said: absent.fitting(full, thing, looks, "打开刘倩发来的邮件", said)
    assert check(FOLDERS, "收件箱和归档里都没有刘倩的邮件")[-1] == "。"
    assert check(WHOLE, "整个邮箱都找过了，没有刘倩发来的邮件。") and check([*FOLDERS, ["mail.folder", "spam"], ["mail.folder", "trash"]], "邮箱里翻遍了，没有刘倩的邮件。")
    for looks, said, why in ((WHOLE, "收件箱和垃圾邮件里都没有刘倩的邮件。", "half"), (FOLDERS, "归档里没有刘倩的邮件。", "half"), (EVERYWHERE, "已删除邮件里也没有刘倩的邮件。", "half"), (FOLDERS, "没有刘倩这个人", "says_where"), (FOLDERS, "收件箱和归档都翻遍了，没有刘倩的邮件。", "thorough")):
        with pytest.raises(Bad) as problem:
            check(looks, said)
        assert absent.SAY["zh"][why].partition("{")[0] in str(problem.value)


@pytest.mark.parametrize("op, said, fine", [("mail_open", "没有五月的，四月的在这儿，要拿这封吗？", False), ("mail_open", "没有五月的，四月的在这儿，是要这封吗？", True), ("cart", "没有五月的，四月的在这儿，要拿这个吗？", True)])
def test_nobody_takes_a_mail(full, op, said, fine):
    if full.lang == "en":
        return
    thing = Thing("mail", ("detail",), {"op": op, "args": {}}, (), "五月", "五月的账单", ({},), ("四月的那封",), ("四月的账单",))
    check = lambda: absent.fitting(full, thing, [["mail.search", "账单"]], "打开五月的账单", said)
    if fine:
        assert check() == said
        return
    with pytest.raises(Bad, match="拿"):
        check()


def test_the_places_in_words(full):
    say = absent.SAY[full.lang]["where"]
    assert absent.where(full, WHOLE) == say["all_mail"] == absent.where(full, [*FOLDERS, ["mail.folder", "trash"], ["mail.folder", "spam"]])
    # The search goes through the two folders that were looked at before it.
    assert absent.where(full, [*FOLDERS, ["mail.search", "Gareth"], ["mail.folder", "spam"]]) == absent.where(full, [*FOLDERS, ["mail.folder", "spam"]])
    week = full.today - absent.timedelta(days=full.today.weekday())
    weeks = absent.where(full, [["calendar.week", (week + absent.timedelta(weeks=n)).isoformat()] for n in range(4)])
    assert all(x in weeks for x in say["weeks"]) and absent.where(full, [["calendar.week", week.isoformat()]]) == say["calendar.week"]
    four = copy(full)
    four.sheets = {x: {} for _, x in SHEETS}
    assert absent.where(four, SHEETS) == say["all_sheets"].format(full.say("four", "四")) and "Orders" in absent.where(four, SHEETS[:3])


@pytest.mark.parametrize("lang, said, short", [
    ("en", "No Orbit lamp. There's Pivot, Echo, and Knot. Which one?", True), ("en", "No blue one, only black. Want that one?", True), ("en", "There's a dentist reminder, but no cabinets mail. Take it?", True),
    ("en", "Rose gold isn't here. There's silver. Want that?", True), ("en", "I don't see black. White is available. Want white?", True), ("en", "There isn't a thirty-eight. There's other sizes. Which one?", True), ("en", "Thorn isn't here. Got Origin and Willow. Which one?", True),
    ("en", "I can't find dinner with Rory. There's client dinner. Should I take it?", False), ("en", "Rose gold isn't here. There's a silver one. Want that one?", False), ("en", "S. Murphy isn't in Clients or Weekly.", False),
    ("en", "January isn't there. I see February or March. Do you want either?", False), ("en", "I checked all photos and there's no fireworks picture.", False),
    ("zh", "没银色，只有黑色，用黑色吗？", True), ("zh", "没有芯片的邮件，只有报价确认，用这个？", True), ("zh", "没有银色的，黑色的要？", True), ("zh", "翻过购物车和稍后，没找着那个手机壳。", True),
    ("zh", "没有芯片的邮件，只有报价确认，用这封吗？", False), ("zh", "没有漫步的背包，只有途行、轻装，要哪一个？", False), ("zh", "没找到草稿，有采购清单那封，用那封行吗？", False), ("zh", "没有那双，只有白的，要不要？", False),
    ("zh", "购物车和稍后购买里都翻过，没见着那个手机壳。", False),
])
def test_the_computer_talks_in_whole_sentences(lang, said, short):
    assert absent.clipped(said, lang) == short


@pytest.mark.parametrize("lang, title, colors, told", [
    ("en", "Zone waterproof speaker for hiking blue", ["orange", "grey"], True), ("en", "Wilder hiking boots size 44", ["olive"], True), ("en", "Casey Clear Phone Case", ["Clear", "Frosted"], True), ("en", "Riff Canvas Backpack 20L", ["Tan", "Olive"], False),
    ("zh", "声纳岛便携蓝牙音箱", ["原木色", "深灰色"], True), ("zh", "都市漫步皮鞋 41-43码", ["黑色"], True), ("zh", "壳语透明手机壳", ["透明", "磨砂"], True), ("zh", "声纳岛便携无线音箱", ["原木色", "深灰色"], False),
])
def test_no_other_color_or_size_is_asked_for_if_the_title_names_one(full, lang, title, colors, told):
    if full.lang != lang:
        return
    w = copy(full)
    one = next(p for p in full.products.values() if p["stock"] and p["id"] not in (full.deal, *full.saved, *full.cart, full.about["buy"]["product"]))
    w.products = {one["id"]: one | {"title": title, "colors": [{"id": f"c{n}", "name": x} for n, x in enumerate(colors)], "sizes": [41, 42]}}
    w.cart, w.saved = {}, []
    assert asks.looks_told(w, one["id"]) == told
    assert any(gap.what == "size" for gap in asks.looks(w, random.Random(1))) != told
    assert any(thing.sort == "size" for thing in absent.looks(w, random.Random(1))) != told


@pytest.mark.parametrize("lang, title, near, words, share", [
    ("en", "Architectural review", ["Backend API review"], ["review"], 0.5), ("en", "Festival Committee Strategy Call", ["Call with Vera"], ["Call"], 1 / 2), ("en", "Night trail run", ["Morning trail loop", "Evening run"], [], 1 / 3),
    ("zh", "园区卫生检查", ["幼儿园卫生检查"], ["卫生检查"], 4 / 6), ("zh", "在家做红烧肉", ["在家陪妻子休息", "在家看电影"], ["在家"], 2 / 6), ("zh", "健身房有氧", ["看牙医"], [], 0),
])
def test_what_somebody_types_to_find_all_events_that_are_alike(full, lang, title, near, words, share):
    if full.lang != lang:
        return
    w = copy(full)
    w.events = {"e": {"title": title}} | {str(n): {"title": x} for n, x in enumerate(near)}
    assert absent.shared_words(w, "e", [str(n) for n in range(len(near))]) == words
    assert min(absent.likeness(w, "e", str(n)) for n in range(len(near))) == pytest.approx(share)


def test_the_whole_name_of_an_event_is_typed_first_and_then_one_word_of_it(full):
    w = copy(full)
    title, word, cut = full.say(("Commodity futures deep dive", "commodity", "Futures-deep"), ("健身房有氧", "健身房", "房有氧运动"))
    w.events = {"e": {"title": title, "date": "2027-03-04"}}
    thing = Thing("own event", ("event", "e"), {"op": "event_open", "args": {"event": "e"}}, (), title, title)
    said = full.say(f"Open the {title.lower()} event", f"打开{title}那个日程")
    ask = lambda answer: absent.word_of(w, title, said, Fake({"word": answer}), random.Random(1))
    assert ask(word) == word and ask(title) == ask(cut) == ""
    assert absent.places(w, thing, said, random.Random(1), word) == [["calendar.search", title], ["calendar.search", word]]
    assert absent.places(w, thing, full.say("Open that futures event", "打开有氧那个"), random.Random(1), "") is None


@pytest.mark.parametrize("lang, words, said, now", [
    ("en", "Greta's Earbuds", "Pair my earbuds, please", "Earbuds"), ("en", "The July update", "Open the update", "update"), ("en", "Gareth Mills", "Open his mail", "Gareth Mills"),
    ("zh", "桌面键盘", "把键盘连上", "键盘"), ("zh", "刘倩", "打开刘倩的邮件", "刘倩"),
])
def test_the_computer_hears_of_a_thing_only_what_the_person_has_said(lang, words, said, now):
    assert absent.as_said(words, said, lang) == now


@pytest.mark.parametrize("lang, said, off", [
    ("en", "No, that's all. Thanks.", True), ("en", "Just leave it alone", True), ("en", "Fine. I will close the window.", False), ("en", "Correct, no action needed", False),
    ("en", "No, that is not it either", False), ("en", "Neither one is right", False), ("en", "No, never mind", True),
    ("zh", "那就算了", True), ("zh", "不用了", True), ("zh", "对，不用别的", False),
])
def test_whoever_wants_none_of_them_says_no(lang, said, off):
    assert bool(re.search(absent.CALLS_OFF[lang], said, re.I)) == off


def test_nothing_that_stays_may_fit_the_request(full, found):
    thing = found["mail"][0]
    left = World(absent.take_out(full.folder, thing.gone))
    ask = lambda sounds, fits: absent.only_this(full, left, thing, "x", Fake({"sounds": sounds, "fits": fits}), random.Random(1))
    assert ask("clear", ["no", "no"]) is None
    assert ask("clear", ["no", "yes"]) == absent.SAY[full.lang]["fits_others"]
    assert ask("odd", ["no", "no"]) == asks.SAY[full.lang]["odd"]


def test_functions_that_the_pages_name_are_none_that_is_missing(full):
    texts = absent.page_texts(full.lang)
    there, page = texts["bluetooth"], texts["general"]
    word, name = full.say(("narrator", "Screen narrator"), ("朗读", "朗读屏幕"))
    each = {"after": "x", "page": page}
    got = absent.functions(full.lang, 0, Fake({"functions": [each | {"name": there, "word": there}, each | {"name": name, "word": word}, each | {"name": name, "word": "x"}]}), 1)
    assert [(f["word"], f["page"]) for f in got] == [(word, "general")]


def test_the_other_model_has_to_tell_the_function_from_the_request(full):
    f, *others = [{"name": name, "word": word, "after": f"after {name}", "page": "general"} for name, word in full.say((("a", "narrator"), ("b", "wallpaper"), ("c", "printer")), (("a", "朗读"), ("b", "壁纸"), ("c", "打印机")))]
    said = full.say("Please turn on the narrator", "帮我把朗读打开")

    class Reader(Fake):
        def ask(self, system, user, schema, **_):
            number = next(line for line in user.splitlines() if line.endswith(self.answers[0]))[0]
            return {"sounds": "clear", "wants": int(number), "there": "no"}

    ask = lambda said, after: absent.asked_for(full, f, others, Fake({"request": said}), Reader(after), random.Random(1), [])
    assert ask(said, "after a") == said
    twice = full.say("Please turn on the narrator. Narrator.", "帮我把朗读打开。朗读。")
    for said, after, why in ((said, "after b", "other_function"), (full.say("Type narrator", "输入朗读"), "after a", "typing"), (twice, "after a", "odd")):
        with pytest.raises(Bad) as problem:
            ask(said, after)
        assert (absent.SAY[full.lang] | asks.SAY[full.lang])[why].partition("{")[0] in str(problem.value)


class Script:
    """Both models: each question gets the answer that fits its schema."""

    def __init__(self, **answers):
        self.answers = {"points": lambda user, fields: {"points": ["yes"] * fields["points"]["minItems"], "more": "no"}, "joined": lambda user, fields: dict.fromkeys(fields, "no")} | answers

    def ask(self, system, user, schema, **_):
        fields = schema["properties"]
        name = next(name for name in ("functions", "points", "joined", "request", "said", "answer", "changes", "content", "fits", "verdicts", "verdict", "sounds", "next") if name in fields)
        given = self.answers[name]
        given = given(user, fields) if callable(given) else given
        return given if isinstance(given, dict) else {name: given}


def test_a_pair_has_the_same_request_and_only_one_of_them_can_be_done(full, monkeypatch):
    mail = next(x for x in absent.mails(full, random.Random(1)) if x.sort == "sender" and x.change["op"] == "mail_open")
    who = mail.words
    many = lambda value: lambda user, fields: [value] * fields[next(iter(fields))]["minItems"]
    writer = Script(request=full.say(f"Please open the mail from {who}", f"打开{who}发来的邮件"), said=lambda user, fields: [full.say(f"There's no mail from {who} anywhere.", f"哪里都没有{who}的邮件。")] * 5)
    reader = Script(changes={"sounds": "clear", "changes": [{"op": "mail_open", **mail.change["args"]}]}, content="yes", fits=lambda user, fields: {"sounds": "clear", "fits": ["no"] * fields["fits"]["minItems"]},
                    verdicts=many("right"), verdict="right", sounds=lambda user, fields: {"sounds": ["natural"] * fields["sounds"].get("minItems", 1)})
    monkeypatch.setattr(absent, "AFTERWARDS", ("nothing",))
    gone, there = absent.both(asks.contents(full.folder), mail, "a", 1, writer, reader)
    assert gone["request"] == there["request"] and gone["start"] == there["start"] and gone["looks"] == there["looks"]
    assert gone["asks"]["what"] == CANNOT and gone["changes"] == [] and gone["lines"] == [] and gone["contents"] != there["contents"] == full.name
    assert there["twin"] == gone["id"] and [c["op"] for c in there["changes"]] == ["mail_open"] and "asks" not in there
    assert [*mail.target] == there["looks"]["target"]


def test_every_task_ends_up_in_one_of_the_two_files(full, tmp_path, capsys):
    """Both models say too little here, so none of them can be used."""
    shutil.copytree(full.folder, tmp_path / "worlds" / full.name)
    words = full.say(("narrator", "wallpaper"), ("朗读", "壁纸"))
    some = [{"name": word, "word": word, "after": "x", "page": absent.page_texts(full.lang)["general"]} for word in words]
    writer, reader = Script(functions=some, request=full.say("Please do it", "帮我弄一下")), Script(changes={"sounds": "clear", "changes": []}, content="no", sounds="odd")
    absent.make(tmp_path / "worlds", tmp_path / "a.jsonl", 2, 2 * len(ALONE), writer, reader, 4, 1)
    dropped = [json.loads(line) for line in (tmp_path / "a.dropped.jsonl").read_text(encoding="utf-8").splitlines()]
    assert (tmp_path / "a.jsonl").read_text(encoding="utf-8") == ""
    assert sum(row["sort"] == "function" for row in dropped) == 2 and all(row["tries"] and row["use"] == "training" for row in dropped)
    assert "function, dropped: 2" in capsys.readouterr().out


def test_every_sort_gets_the_same_share_and_every_operation_in_it(full):
    picked = absent.pick([full.folder], 12, 22, 1)
    count = {sort: [x.change["op"] for _, x in picked if x.sort == sort] for sort in (*ALIKE, *ALONE)}
    assert all(len(count[sort]) <= 2 for sort in count) and len(count["mail"]) == len(count["sender"]) == 2
    assert len({*count["sender"]}) == 2 and len({(x.gone, x.change["op"]) for _, x in picked}) == len(picked)
    assert {ABSENT if x.near else CANNOT for _, x in picked if x.sort in ALIKE} == {ABSENT} and not any(x.near for _, x in picked if x.sort in ALONE)


def test_no_task_starts_from_contents_that_lack_something(full):
    left = absent.take_out(full.folder, ("event", "e_next3"))
    assert left.name in asks.left_out(full.folder.parent) and full.name not in asks.left_out(full.folder.parent)


def test_afterwards_the_same_is_done_with_something_that_is_there(full, found):
    held = Picker(full, 1).held
    for sort in ALONE:
        for thing in found[sort]:
            left = World(absent.take_out(full.folder, thing.gone))
            if change := absent.another(left, thing, [*held], random.Random(1)):
                assert change["op"] == thing.change["op"] and change["args"] != thing.change["args"] and absent.merged(left, [change])


