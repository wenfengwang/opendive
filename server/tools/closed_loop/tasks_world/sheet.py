"""Sheets tasks."""

from ..tasks import Action, Click, Key, Obs, Type, norm
from .core import A, Goal, L, S, V, answer, data, fill, focus, in_app, scroll, spec


def SS(o: Obs) -> dict:
    return S(o, "sheet")


def cell(o: Obs, sheet: str, ref: str):
    c = SS(o)["cells"].get(sheet, {}).get(ref)
    return None if c is None else c["v"]


def raw_eq(a: str, b: str) -> bool:
    return a.replace(" ", "").casefold() == b.replace(" ", "").casefold()


def tab(o: Obs, name: str) -> list[Action] | None:
    s = SS(o)
    if s["sheet"] == name:
        return None
    if s["editing"]:
        return [Key(("escape",))]
    return [Click((f"sheet.tab_{name}",))]


def entered(o: Obs, sheet: str, ref: str, raw: str, after: str = "enter") -> list[Action]:
    """Type `raw` into cell `ref` of `sheet` and commit it."""
    nav = tab(o, sheet)
    if nav is not None:
        return nav
    s = SS(o)
    if s.get("menu"):
        return [Key(("escape",))]
    if s["editing"]:
        if s["sel"] != ref:
            return [Key(("escape",))]
        text = s["editText"] or ""
        if raw_eq(text, raw):
            return [Key((after,)), Key(("enter",) if after == "tab" else ("tab",))]
        r = fill(o, "sheet.cell_input", text, raw)
        return r or []
    name = f"sheet.c_{ref}"
    if s["sel"] != ref or s["selRow"] or s["selCol"] or focus(o) != "sheet.cell_input":
        return [Click((name,))] if name in o.rects else scroll(o, "sheet.grid", 1)
    return [Type(raw)]


def cell_goal(sheet: str, ref: str, raw: str, ok) -> Goal:
    return Goal(ok, in_app("sheet", lambda o: entered(o, sheet, ref, raw)))


def menu_item(o: Obs, menu: str, item: str) -> list[Action]:
    s = SS(o)
    if s.get("menu") == f"menu_{menu}_open":
        return [Click((f"sheet.{item}",))]
    if s.get("menu"):
        return [Key(("escape",))]
    return [Click((f"sheet.menu_{menu}",))]


def asks(lg: L) -> dict:
    budget = lambda o: SS(o)["sheet"] == lg("Budget", "预算")
    team = lambda o: SS(o)["sheet"] == lg("Team", "团队")
    return {
        "salaries": A(lg, "What's the Q1 total for salaries?", "工资的一季度合计是多少？", ("157,500", "157500"), ("157,500", "157500"), "row 3, column E of the Budget sheet", "预算表第3行E列", budget),
        "software": A(lg, "How much did software cost in February?", "二月份软件花了多少？", ("2,400", "2400"), ("2,400", "2400"), "row 5, column C of the Budget sheet", "预算表第5行C列", budget),
        "marketing": A(lg, "What's the marketing budget for March?", "三月份市场预算是多少？", ("5,200", "5200"), ("5,200", "5200"), "row 2, column D of the Budget sheet", "预算表第2行D列", budget),
        "top": A(lg, "Who earns the most on the team?", "团队里谁薪资最高？", ("Hiro", "Hiro Tanaka"), ("黄磊",), "the Salary column of the Team sheet", "团队表的薪资列", team),
        "sales": A(lg, "How many people are in Sales?", "销售部有几个人？", ("3", "three"), ("3", "三"), "the Dept column of the Team sheet", "团队表的部门列", team),
        "title": A(lg, "What's this spreadsheet called?", "这个表格叫什么名字？", ("Q1 Budget",), ("一季度预算",), "the title at the top left", "左上角的标题", None),
    }


@spec("sheet_edit", "2-3", ("sheet", "click_type"))
def _(lg: L):
    k = asks(lg)
    b = lg("Budget", "预算")
    return dict(app="sheet", say=lg("Change the marketing budget for March to 4500.", "把三月份的市场预算改成4500。"), goal=cell_goal(b, "D2", "4500", lambda o: cell(o, b, "D2") == 4500),
                variants=[V(lg, "4800", "Make it 4800.", "改成4800。", cell_goal(b, "D2", "4800", lambda o: cell(o, b, "D2") == 4800)),
                          V(lg, "feb", "Sorry, February, not March.", "说错了，是二月，不是三月。", cell_goal(b, "C2", "4500", lambda o: cell(o, b, "C2") == 4500 and cell(o, b, "D2") == 5200))],
                asks=[k["marketing"], k["salaries"]])


@spec("sheet_sum", "2-3", ("sheet", "click_type", "formula"))
def _(lg: L):
    k = asks(lg)
    b = lg("Budget", "预算")

    def total(col: str):
        return lambda o: cell(o, b, f"{col}11") == sum(v for r in range(2, 11) if isinstance(v := cell(o, b, f"{col}{r}"), (int, float)))

    return dict(app="sheet", say=lg("Fill in the January total in B11.", "在B11填上一月份的合计。"), goal=cell_goal(b, "B11", "=SUM(B2:B10)", total("B")),
                variants=[V(lg, "feb", "Do February instead, in C11.", "改成二月份，填在C11。", cell_goal(b, "C11", "=SUM(C2:C10)", total("C"))),
                          V(lg, "mar", "Do March too.", "三月份也填上。", Goal(lambda o: total("B")(o) and total("D")(o),
                            in_app("sheet", lambda o: entered(o, b, "B11", "=SUM(B2:B10)") if not total("B")(o) else entered(o, b, "D11", "=SUM(D2:D10)"))))],
                asks=[k["salaries"], A(lg, "What's the January total?", "一月份合计是多少？", ("70,070", "70070"), ("70,070", "70070"), "cell B11 after the total is filled in", "填好合计后的B11", lambda o: cell(o, b, "B11") == 70070)])


@spec("sheet_insurance", "4-9", ("sheet", "click_type"))
def _(lg: L):
    k = asks(lg)
    b = lg("Budget", "预算")
    name = lg("Insurance", "保险")

    def row(values: tuple[str, ...]) -> Goal:
        refs = ("A10", "B10", "C10", "D10")

        def ok(o: Obs) -> bool:
            return all(str(cell(o, b, r)) == v or (isinstance(cell(o, b, r), str) and norm(cell(o, b, r)) == norm(v)) for r, v in zip(refs, values))

        def step(o: Obs) -> list[Action]:
            for r, v in zip(refs, values):
                have = cell(o, b, r)
                if not (str(have) == v or (isinstance(have, str) and norm(have) == norm(v))):
                    return entered(o, b, r, v, "tab")
            return []

        return Goal(ok, in_app("sheet", step))

    return dict(app="sheet", say=lg("Add a row for Insurance in row 10 with 900 for January, February and March.", "在第10行加一项保险，一月、二月、三月都是900。"), goal=row((name, "900", "900", "900")),
                variants=[V(lg, "1000", "Make March 1000.", "三月改成1000。", row((name, "900", "900", "1000"))),
                          V(lg, "legal", "Call it Legal instead of Insurance.", "名字改成法务，不叫保险。", row((lg("Legal", "法务"), "900", "900", "900")))],
                asks=[k["salaries"], k["software"]])


@spec("sheet_bold", "2-3", ("sheet",))
def _(lg: L):
    k = asks(lg)
    b, t = lg("Budget", "预算"), lg("Team", "团队")

    def bolded(sheet: str, refs: tuple[str, ...], row: int) -> Goal:
        def ok(o: Obs) -> bool:
            return all(r in SS(o)["fmt"].get(sheet, {}).get("bold", []) for r in refs)

        def step(o: Obs) -> list[Action]:
            nav = tab(o, sheet)
            if nav is not None:
                return nav
            if SS(o)["selRow"] != row:
                return [Click((f"sheet.row_{row}",))]
            return [Click(("sheet.fmt_bold",)), Key(("ctrl+b",))]

        return Goal(ok, in_app("sheet", step))

    return dict(app="sheet", say=lg("Make the header row bold.", "把表头那一行加粗。"), goal=bolded(b, ("A1", "B1", "C1", "D1", "E1"), 1),
                variants=[V(lg, "total", "No, make the total row bold.", "不对，把合计那一行加粗。", bolded(b, ("A11",), 11)),
                          V(lg, "team", "Do the same on the Team sheet.", "团队表也这样做。", bolded(t, ("A1", "B1", "C1", "D1", "E1"), 1))],
                asks=[k["title"], k["marketing"]])


@spec("sheet_salaries", "1", ("sheet", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    b = lg("Budget", "预算")
    look = Goal(lambda o: SS(o)["sheet"] == b and "sheet.c_E3" in o.rects, in_app("sheet", lambda o: tab(o, b) or []))
    return dict(app="sheet", say=lg("What's the Q1 total for salaries?", "工资一季度一共多少？"), goal=answer(look, ("157,500", "157500"), lg("157,500.", "157,500。")),
                variants=[V(lg, "rent", "And for office rent?", "那房租呢？", answer(look, ("24,000", "24000"), lg("24,000.", "24,000。"))),
                          V(lg, "travel", "How much did travel cost in February?", "二月份差旅花了多少？", answer(look, ("900",), lg("900.", "900。")))],
                asks=[k["salaries"], k["software"]])


@spec("sheet_new_tab", "4-9", ("sheet", "click_type"))
def _(lg: L):
    k = asks(lg)

    def named(want: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = SS(o)
            if s["tabEdit"] is not None:
                r = fill(o, "sheet.tab_input", s["tabText"] or "", want)
                return r if r is not None else [Key(("enter",))]
            fresh = [n for n in s["sheets"] if n not in (lg("Budget", "预算"), lg("Team", "团队"))]
            if not fresh:
                return [Click(("sheet.add_sheet",))]
            if s.get("menu") == "tab_menu":
                return [Click(("sheet.tm_rename",))]
            if s["sheet"] == fresh[-1]:
                return [Click((f"sheet.tab_{fresh[-1]}",), 2), Click((f"sheet.tab_menu_{fresh[-1]}",))]
            return [Click((f"sheet.tab_{fresh[-1]}",))]

        return Goal(lambda o: sorted(SS(o)["sheets"]) == sorted((lg("Budget", "预算"), lg("Team", "团队"), want)), in_app("sheet", step))

    return dict(app="sheet", say=lg("Add a new sheet called Forecast.", "新建一个工作表，名字叫预测。"), goal=named(lg("Forecast", "预测")),
                variants=[V(lg, "plan", "Call it Plan instead.", "改叫计划。", named(lg("Plan", "计划"))), V(lg, "q2", "Name it Q2 Forecast.", "叫二季度预测。", named(lg("Q2 Forecast", "二季度预测")))],
                asks=[k["title"]])


@spec("sheet_sort", "2-3", ("sheet", "menu"))
def _(lg: L):
    k = asks(lg)
    t = lg("Team", "团队")

    def sorted_by(col: str, how: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            nav = tab(o, t)
            if nav is not None:
                return nav
            s = SS(o)
            if s.get("menu") == "menu_data_open":
                return [Click((f"sheet.m_sort_{'az' if how == 'asc' else 'za'}",))]
            if s["selCol"] != col and not (s["sel"].startswith(col) and not s["selRow"]):
                return [Key(("escape",))] if s.get("menu") else [Click((f"sheet.c_{col}2",)), Click((f"sheet.col_{col}",))]
            return menu_item(o, "data", f"m_sort_{'az' if how == 'asc' else 'za'}")

        return Goal(lambda o: SS(o)["order"].get(t, {}).get(col) == how, in_app("sheet", step))

    return dict(app="sheet", say=lg("Sort the team sheet by name, A to Z.", "把团队表按姓名从A到Z排序。"), goal=sorted_by("A", "asc"),
                variants=[V(lg, "salary", "Sort by salary, highest first.", "按薪资从高到低排。", sorted_by("D", "desc")),
                          V(lg, "za", "Z to A, actually.", "其实是从Z到A。", sorted_by("A", "desc"))],
                asks=[k["top"], k["sales"]])


@spec("sheet_filter", "4-9", ("sheet", "menu", "dialog"))
def _(lg: L):
    k = asks(lg)
    t = lg("Team", "团队")

    def only(value: str) -> Goal:
        def ok(o: Obs) -> bool:
            f = SS(o)["filter"]
            if not f or f["sheet"] != t or f["col"] != "C":
                return False
            vals = {str(c["v"]) for ref, c in SS(o)["cells"][t].items() if ref.startswith("C") and ref != "C1"}
            return set(f["hide"]) == vals - {value}

        def step(o: Obs) -> list[Action]:
            nav = tab(o, t)
            if nav is not None:
                return nav
            s = SS(o)
            p = s.get("fpick")
            if p and p["col"] == "C":
                if p["show"] == [value]:
                    return [Click(("sheet.fm_ok",))]
                if value not in p["show"] and not p["show"]:
                    return [Click((f"sheet.fv_{value}",))]
                return [Click(("sheet.fm_clear",))]
            if s.get("menu"):
                return [Key(("escape",))]
            if not s["filter"] or s["filter"]["sheet"] != t:
                return [Click(("sheet.filter_btn",)), Click(("sheet.menu_data",))]
            return [Click(("sheet.flt_C",))]

        return Goal(ok, in_app("sheet", step))

    return dict(app="sheet", say=lg("Filter the team sheet to show only people in Sales.", "筛选团队表，只显示销售部的人。"), goal=only(lg("Sales", "销售")),
                variants=[V(lg, "eng", "Show Engineering instead.", "改成只显示研发部。", only(lg("Engineering", "研发"))), V(lg, "design", "Only Design.", "只看设计部。", only(lg("Design", "设计")))],
                asks=[k["sales"], k["top"]])


@spec("sheet_average", "4-9", ("sheet", "click_type", "formula"))
def _(lg: L):
    k = asks(lg)
    t = lg("Team", "团队")

    def avg(ref: str, fn: str, want: float) -> Goal:
        return cell_goal(t, ref, f"={fn}(D2:D11)", lambda o: cell(o, t, ref) == want)

    return dict(app="sheet", say=lg("On the team sheet, put the average salary in D12.", "在团队表的D12填上平均薪资。"), goal=avg("D12", "AVERAGE", 110300),
                variants=[V(lg, "max", "Put the highest salary there instead.", "改成填最高薪资。", avg("D12", "MAX", 142000)),
                          V(lg, "total", "Make it the total instead.", "改成总和。", avg("D12", "SUM", 1103000))],
                asks=[k["top"], k["sales"]])


@spec("sheet_rename", "4-9", ("sheet", "click_type"))
def _(lg: L):
    k = asks(lg)

    def titled(want: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = SS(o)
            r = fill(o, "sheet.title", s["titleText"], want)
            return r if r is not None else [Key(("enter",))]

        return Goal(lambda o: norm(SS(o)["title"]) == norm(want), in_app("sheet", step))

    return dict(app="sheet", say=lg("Rename this spreadsheet to Budget 2027.", "把这个表格改名为2027预算。"), goal=titled(lg("Budget 2027", "2027预算")),
                variants=[V(lg, "plan", "Call it Plan 2027.", "改叫2027计划。", titled(lg("Plan 2027", "2027计划"))), V(lg, "q1", "Call it Q1 Budget Final.", "叫一季度预算终版。", titled(lg("Q1 Budget Final", "一季度预算终版")))],
                asks=[k["title"]])


@spec("sheet_currency", "2-3", ("sheet",))
def _(lg: L):
    k = asks(lg)
    b = lg("Budget", "预算")

    def money(col: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            nav = tab(o, b)
            if nav is not None:
                return nav
            if SS(o)["selCol"] != col:
                return [Click((f"sheet.col_{col}",))]
            return [Click(("sheet.fmt_currency",))]

        return Goal(lambda o: col in SS(o)["fmt"].get(b, {}).get("currency", []), in_app("sheet", step))

    return dict(app="sheet", say=lg("Format the January column as currency.", "把一月那一列设成货币格式。"), goal=money("B"),
                variants=[V(lg, "total", "Do the Q1 total column instead.", "改成一季度合计那一列。", money("E")), V(lg, "feb", "February too.", "二月也设一下。",
                          Goal(lambda o: {"B", "C"} <= set(SS(o)["fmt"].get(b, {}).get("currency", [])), lambda o: money("B").step(o) if not money("B").done(o) else money("C").step(o)))],
                asks=[k["marketing"], k["software"]])


@spec("sheet_top_earner", "2-3", ("sheet", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    t = lg("Team", "团队")
    look = Goal(lambda o: SS(o)["sheet"] == t, in_app("sheet", lambda o: tab(o, t) or []))
    return dict(app="sheet", say=lg("Who has the highest salary on the team?", "团队里谁的薪资最高？"), goal=answer(look, ("Hiro", "Hiro Tanaka") if lg.en else ("黄磊",), lg("Hiro Tanaka, 142,000.", "黄磊，142,000。")),
                variants=[V(lg, "low", "And the lowest?", "那最低的呢？", answer(look, ("Finn", "Finn Murphy") if lg.en else ("马克",), lg("Finn Murphy.", "马克。"))),
                          V(lg, "count", "How many engineers are there?", "有几个工程师？", answer(look, ("3", "three") if lg.en else ("3", "三"), lg("Three.", "三个。")))],
                asks=[k["top"], k["sales"]])


@spec("sheet_delete_row", "2-3", ("sheet", "menu"))
def _(lg: L):
    k = asks(lg)
    b = lg("Budget", "预算")

    def removed(row: int) -> Goal:
        def held(cells: dict[str, str]) -> dict[str, str]:
            return {ref: "a formula" if raw.startswith("=") else raw for ref, raw in cells.items() if raw}

        cells = data("sheet", lg.lang)["sheets"][0]["cells"]
        want = held({f"{ref[0]}{n - (n > row)}": raw for ref, raw in cells.items() if (n := int(ref[1:])) != row})

        def step(o: Obs) -> list[Action]:
            nav = tab(o, b)
            if nav is not None:
                return nav
            s = SS(o)
            if s["selRow"] != row:
                return [Key(("escape",))] if s.get("menu") else [Click((f"sheet.row_{row}",))]
            return menu_item(o, "edit", "m_delete_row")

        return Goal(lambda o: held({ref: c["raw"] for ref, c in SS(o)["cells"][b].items()}) == want, in_app("sheet", step))

    return dict(app="sheet", say=lg("Delete the office supplies row.", "把办公用品那一行删掉。"), goal=removed(7),
                variants=[V(lg, "training", "No, delete the training row.", "不对，删培训那一行。", removed(8)),
                          V(lg, "travel", "Delete travel instead.", "改成删差旅。", removed(6))],
                asks=[A(lg, "How much did office supplies cost in March?", "三月份办公用品花了多少？", ("410",), ("410",), "row 7 of the Budget sheet", "预算表第7行", lambda o: SS(o)["sheet"] == b), k["software"]])


@spec("sheet_software", "1", ("sheet", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    b = lg("Budget", "预算")
    look = Goal(lambda o: SS(o)["sheet"] == b and "sheet.c_C5" in o.rects, in_app("sheet", lambda o: tab(o, b) or []))
    return dict(app="sheet", say=lg("How much did we spend on software in February?", "我们二月份在软件上花了多少钱？"), goal=answer(look, ("2,400", "2400"), lg("2,400.", "2,400。")),
                variants=[V(lg, "q1", "What about the whole quarter?", "那整个季度呢？", answer(look, ("7,400", "7400"), lg("7,400.", "7,400。"))),
                          V(lg, "training", "How much was training in February?", "二月份培训花了多少？", answer(look, ("0", "zero", "nothing") if lg.en else ("0", "零", "没有"), lg("Zero.", "0。")))],
                asks=[k["software"], k["salaries"]])
