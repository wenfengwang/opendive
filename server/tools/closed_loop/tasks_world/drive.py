"""Drive tasks."""

from ..tasks import Action, Click, Key, Obs, norm
from .core import A, Goal, L, S, V, answer, fill, in_app, present, reveal, share_step, spec


def DR(o: Obs) -> dict:
    return S(o, "drive")


def chain(o: Obs, folder: str) -> list[str]:
    files = DR(o)["files"]
    out = [folder]
    while out[0] != "root":
        out.insert(0, files[out[0]]["parent"])
    return out


def row_click(o: Obs, fid: str, rect: str = "row", count: int = 1) -> list[Action]:
    name = f"drive.{rect}_{fid}"
    if present(o, name):
        return [Click((name,), count)]
    return reveal(o, "drive.list", DR(o)["list"], fid, lambda x: f"drive.row_{x}")


def in_folder(o: Obs, folder: str) -> list[Action] | None:
    s = DR(o)
    if s["loading"]:
        return []
    if s.get("dialog") or s.get("menu") or s["preview"]:
        return [Key(("escape",))] + ([Click(("drive.pv_close",))] if s["preview"] else [])
    if s["section"] == "my" and s["folder"] == folder:
        return None
    if s["section"] != "my":
        return [Click(("drive.nav_my",))]
    path = chain(o, folder)
    if s["folder"] in path:
        nxt = path[path.index(s["folder"]) + 1]
        return row_click(o, nxt, count=2)
    return [Click(("drive.crumb_root", "drive.nav_my"))]


def opened(folder: str) -> Goal:
    return Goal(lambda o: DR(o)["section"] == "my" and DR(o)["folder"] == folder and not DR(o)["loading"], in_app("drive", lambda o: in_folder(o, folder) or []))


def located(o: Obs, fid: str) -> list[Action] | None:
    """None when the folder holding `fid` is open."""
    return in_folder(o, DR(o)["files"][fid]["parent"])


def item_menu(o: Obs, fid: str, item: str) -> list[Action]:
    s = DR(o)
    if s.get("menu") == "item_menu" and s["menuFor"] == fid:
        return [Click((f"drive.{item}",))]
    if s.get("menu"):
        return [Key(("escape",))]
    nav = located(o, fid)
    return nav if nav is not None else row_click(o, fid, "h_more")


def renamed(fid: str, want: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = DR(o)
        r = s.get("rename")
        if r and r["id"] == fid:
            out = fill(o, "drive.rn_input", r["text"], want)
            return out if out is not None else [Click(("drive.rn_ok",)), Key(("enter",))]
        if s.get("dialog"):
            return [Key(("escape",))]
        nav = located(o, fid)
        if nav is not None:
            return nav
        return row_click(o, fid, "h_rename") + item_menu(o, fid, "cm_rename")

    return Goal(lambda o: norm(DR(o)["files"][fid]["name"]) == norm(want), in_app("drive", step))


def made_folder(name: str) -> Goal:
    def ok(o: Obs) -> bool:
        return any(f["kind"] == "folder" and f["parent"] == "root" and norm(f["name"]) == norm(name) and not f["trashed"] for f in DR(o)["files"].values())

    def step(o: Obs) -> list[Action]:
        s = DR(o)
        if s.get("nf"):
            out = fill(o, "drive.nf_input", s["nf"]["text"], name)
            return out if out is not None else [Click(("drive.nf_create",)), Key(("enter",))]
        if s.get("menu") == "new_menu":
            return [Click(("drive.new_folder",))]
        nav = in_folder(o, "root")
        return nav if nav is not None else [Click(("drive.new_btn",))]

    return Goal(ok, in_app("drive", step))


def moved(fid: str, folder: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = DR(o)
        m = s.get("move")
        if m and m["id"] == fid:
            path = chain(o, folder)
            if m["at"] == folder:
                return [Click(("drive.mv_here",))]
            if m["at"] in path:
                return [Click((f"drive.mv_{path[path.index(m['at']) + 1]}",))]
            return [Click(("drive.mv_back",))]
        if s.get("dialog"):
            return [Key(("escape",))]
        return item_menu(o, fid, "cm_move")

    return Goal(lambda o: DR(o)["files"][fid]["parent"] == folder, in_app("drive", step))


def shared(lg: L, fid: str, pid: str | None, role: str | None, access: str | None = None) -> Goal:
    def ok(o: Obs) -> bool:
        f = DR(o)["files"][fid]
        return (pid is None or any(p["id"] == pid and p["role"] == role for p in f["shared"])) and (access is None or f["access"] == access) and DR(o).get("share") is None

    def opener(o: Obs):
        def go() -> list[Action]:
            nav = located(o, fid)
            return nav if nav is not None else row_click(o, fid, "h_share")
        return go

    return Goal(ok, in_app("drive", lambda o: share_step(o, "drive", opener(o), pid, role, lg.first(pid) if pid else "", access)))


def starred(fid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        nav = located(o, fid)
        return nav if nav is not None else row_click(o, fid, "h_star")

    return Goal(lambda o: DR(o)["files"][fid]["starred"], in_app("drive", step))


def trashed(fid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = DR(o)
        if s.get("menu") or s.get("dialog"):
            return item_menu(o, fid, "cm_trash")
        nav = located(o, fid)
        if nav is not None:
            return nav
        if s["sel"] == [fid]:
            return [Click(("drive.tb_trash",)), Key(("delete",))]
        return row_click(o, fid, "h_more") + row_click(o, fid)

    return Goal(lambda o: DR(o)["files"][fid]["trashed"], in_app("drive", step))


def restored(fid: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = DR(o)
        if s["section"] != "trash":
            return [Click(("drive.nav_trash",))]
        return [] if s["loading"] else row_click(o, fid, "restore")

    return Goal(lambda o: fid in DR(o)["files"] and not DR(o)["files"][fid]["trashed"], in_app("drive", step))


def previewed(fid: str, query: str | None = None) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = DR(o)
        if s["loading"]:
            return []
        if fid not in s["files"]:
            return []
        if query is not None:
            if s["section"] == "search" and norm(s["query"]) == norm(query):
                return row_click(o, fid, count=2)
            out = fill(o, "drive.search", s["qtext"], query)
            return out if out is not None else [Key(("enter",))]
        nav = located(o, fid)
        return nav if nav is not None else row_click(o, fid, count=2)

    return Goal(lambda o: DR(o)["preview"] == fid, in_app("drive", step))


def asks(lg: L) -> dict:
    root = lambda o: DR(o)["section"] == "my" and DR(o)["folder"] == "root"
    return {
        "quota": A(lg, "How much storage am I using?", "我用了多少存储空间？", ("11.2",), ("11.2",), "the storage meter on the left", "左侧的存储空间", None),
        "backup": A(lg, "How big is the backup zip?", "备份压缩包有多大？", ("1.9",), ("1.9",), "the File size column in My Drive", "我的云盘里文件大小那一列", root),
        "deck": A(lg, "When was the pitch deck last changed?", "融资路演最后修改是哪天？", ("December 14", "Dec 14"), ("12月14日",), "the Last modified column in My Drive", "我的云盘里上次修改时间那一列", root),
        "demo": A(lg, "How big is the product demo video?", "产品演示视频有多大？", ("248",), ("248",), "the Projects folder", "项目文件夹", lambda o: DR(o)["folder"] == "fld_projects"),
        "q4": A(lg, "How big is the Q4 report?", "第四季度报告有多大？", ("1.2",), ("1.2",), "the Finance folder", "财务文件夹", lambda o: DR(o)["folder"] == "fld_finance"),
    }


@spec("drive_open", "1", ("drive",))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Open the Projects folder.", "打开项目文件夹。"), goal=opened("fld_projects"),
                variants=[V(lg, "finance", "No, Finance.", "不对，是财务。", opened("fld_finance")), V(lg, "photos", "Open Photos instead.", "改成打开照片。", opened("fld_photos"))],
                asks=[k["quota"], k["backup"]])


@spec("drive_nested", "2-3", ("drive",))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Go to Projects, then 2026, then Designs.", "依次打开项目、2026、设计这几个文件夹。"), goal=opened("fld_designs"),
                variants=[V(lg, "2025", "Stop, I need the 2025 folder.", "停，我要的是2025那个文件夹。", opened("fld_2025")),
                          V(lg, "only", "Just the 2026 folder is fine.", "到2026文件夹就行。", opened("fld_2026"))],
                asks=[k["demo"], A(lg, "Who made the onboarding mockups?", "新手引导设计稿是谁做的？", ("Lisa",), ("李娜",), "the Owner column in Designs", "设计文件夹里的所有者列", lambda o: DR(o)["folder"] == "fld_designs")])


@spec("drive_rename", "2-3", ("drive", "dialog", "click_type", "hover"))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Rename Untitled document to Meeting notes.", "把“无标题文档”改名为“会议记录”。"), goal=renamed("f_untitled", lg("Meeting notes", "会议记录")),
                variants=[V(lg, "agenda", "Call it Agenda instead.", "改叫议程。", renamed("f_untitled", lg("Agenda", "议程"))),
                          V(lg, "deck", "Actually, rename the pitch deck to Pitch Deck v2.pdf.", "其实是把融资路演改名为“融资路演v2.pdf”。", renamed("f_deck", lg("Pitch Deck v2.pdf", "融资路演v2.pdf")))],
                asks=[k["backup"], k["deck"]])


@spec("drive_new_folder", "4-9", ("drive", "dialog", "menu", "click_type"))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Create a folder called Invoices.", "新建一个叫“发票”的文件夹。"), goal=made_folder(lg("Invoices", "发票")),
                variants=[V(lg, "receipts", "Call it Receipts.", "改叫收据。", made_folder(lg("Receipts", "收据"))), V(lg, "2027", "Name it 2027.", "叫2027。", made_folder("2027"))],
                asks=[k["quota"]])


@spec("drive_move", "4-9", ("drive", "dialog", "menu", "hover"))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Move logo.png into the Designs folder.", "把 logo.png 移到设计文件夹里。"), goal=moved("f_logo", "fld_designs"),
                variants=[V(lg, "photos", "Put it in Photos instead.", "改放到照片文件夹。", moved("f_logo", "fld_photos")),
                          V(lg, "deck", "Move the pitch deck there too.", "把融资路演也移过去。", Goal(lambda o: DR(o)["files"]["f_logo"]["parent"] == "fld_designs" and DR(o)["files"]["f_deck"]["parent"] == "fld_designs",
                            lambda o: moved("f_logo", "fld_designs").step(o) if DR(o)["files"]["f_logo"]["parent"] != "fld_designs" else moved("f_deck", "fld_designs").step(o)))],
                asks=[A(lg, "How big is logo.png?", "logo.png 有多大？", ("220",), ("220",), "the File size column in My Drive", "我的云盘里文件大小那一列", lambda o: "drive.row_f_logo" in o.rects), k["quota"]])


@spec("drive_share", "4-9", ("drive", "dialog", "autocomplete", "click_type", "menu"))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Share the Budget 2026 spreadsheet with Sarah, view only.", "把“2026预算”表格共享给陈静，只能查看。"), goal=shared(lg, "f_budget", "sarah", "viewer"),
                variants=[V(lg, "editor", "Let her edit it.", "让她可以编辑。", shared(lg, "f_budget", "sarah", "editor")),
                          V(lg, "omar", "Share it with Omar instead.", "改成共享给周杰。", shared(lg, "f_budget", "omar", "viewer"))],
                asks=[k["q4"]])


@spec("drive_link", "4-9", ("drive", "dialog", "menu", "hover"))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Make the pitch deck viewable by anyone with the link.", "把融资路演设成知道链接的人都能看。"), goal=shared(lg, "f_deck", None, None, "link"),
                variants=[V(lg, "launch", "Do it for the launch plan instead.", "改成上线计划。", shared(lg, "f_launch", None, None, "link")),
                          V(lg, "tom", "Just share it with Tom.", "只共享给王强。", shared(lg, "f_deck", "tom", "editor"))],
                asks=[k["deck"]])


@spec("drive_star", "2-3", ("drive",))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Star the Q4 report.", "给第四季度报告加星标。"), goal=starred("f_q4"),
                variants=[V(lg, "budget", "Star the budget sheet instead.", "改成给2026预算加星标。", starred("f_budget")), V(lg, "deck", "Star the pitch deck.", "给融资路演加星标。", starred("f_deck"))],
                asks=[k["q4"]])


@spec("drive_restore", "2-3", ("drive",))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Restore the contract draft I deleted.", "把我删掉的合同草稿恢复回来。"), goal=restored("f_contract"),
                variants=[V(lg, "notes", "No, restore Old notes.", "不对，恢复旧笔记。", restored("f_oldnotes")),
                          V(lg, "both", "Restore both.", "两个都恢复。", Goal(lambda o: not DR(o)["files"]["f_contract"]["trashed"] and not DR(o)["files"]["f_oldnotes"]["trashed"],
                            lambda o: restored("f_contract").step(o) if DR(o)["files"]["f_contract"]["trashed"] else restored("f_oldnotes").step(o)))],
                asks=[A(lg, "What's in the trash?", "回收站里有什么？", ("Contract draft", "contract"), ("合同草稿",), "the Trash view", "回收站", lambda o: DR(o)["section"] == "trash")])


@spec("drive_delete", "2-3", ("drive", "menu", "hover"))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("Delete the old backup zip.", "把那个旧的备份压缩包删掉。"), goal=trashed("f_backup"),
                variants=[V(lg, "untitled", "No, delete Untitled document.", "不对，删无标题文档。", trashed("f_untitled")),
                          V(lg, "logo", "Delete logo.png instead.", "改成删 logo.png。", trashed("f_logo"))],
                asks=[k["backup"], k["quota"]])


@spec("drive_size", "2-3", ("drive", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", say=lg("How big is the product demo video in Projects?", "项目文件夹里的产品演示视频有多大？"), goal=answer(opened("fld_projects"), ("248",), lg("248 MB.", "248 MB。")),
                variants=[V(lg, "when", "When was it last modified?", "最后修改是哪天？", answer(opened("fld_projects"), ("December 10", "Dec 10") if lg.en else ("12月10日",), lg("December 10.", "12月10日。"))),
                          V(lg, "q4", "And how big is the Q4 report?", "那第四季度报告多大？", answer(opened("fld_finance"), ("1.2",), lg("1.2 MB.", "1.2 MB。")))],
                asks=[k["demo"]])


@spec("drive_search", "4-9", ("drive", "search", "click_type"))
def _(lg: L):
    k = asks(lg)
    q = lg("invoice", "账单")
    return dict(app="drive", say=lg("Search Drive for invoice and open the newest one.", "在云盘里搜“账单”，打开最新的那个。"), goal=previewed("f_inv1", q),
                variants=[V(lg, "older", "Open the older one.", "打开旧的那个。", previewed("f_inv2", q)),
                          V(lg, "deck", "Search for pitch deck instead and open it.", "改成搜融资路演并打开。", previewed("f_deck", lg("pitch", "融资")))],
                asks=[A(lg, "When was the newest invoice saved?", "最新的账单是哪天保存的？", ("November 30", "Nov 30"), ("11月30日",), "the search results", "搜索结果", lambda o: DR(o)["section"] == "search")])


@spec("drive_sort", "1", ("drive",))
def _(lg: L):
    k = asks(lg)

    def sorted_by(key: str) -> Goal:
        return Goal(lambda o: DR(o)["sort"]["key"] == key, in_app("drive", lambda o: [Click((f"drive.sort_{key}",))]))

    return dict(app="drive", say=lg("Sort the files by size.", "按文件大小排序。"), goal=sorted_by("size"),
                variants=[V(lg, "modified", "By last modified instead.", "改成按修改时间。", sorted_by("modified")), V(lg, "name", "Go back to sorting by name.", "还是按名称排吧。",
                          Goal(lambda o: DR(o)["sort"]["key"] == "name" and DR(o)["sort"]["dir"] == 1, in_app("drive", lambda o: [Click(("drive.sort_name",))])))],
                asks=[k["backup"]])


@spec("drive_empty_trash", "2-3", ("drive", "dialog"))
def _(lg: L):
    k = asks(lg)

    def step(o: Obs) -> list[Action]:
        s = DR(o)
        if s.get("dialog") == "empty_trash":
            return [Click(("drive.et_ok",))]
        if s["section"] != "trash":
            return [Click(("drive.nav_trash",))]
        return [] if s["loading"] else [Click(("drive.empty_trash",))]

    return dict(app="drive", say=lg("Empty the trash.", "清空回收站。"), goal=Goal(lambda o: {"f_contract", "f_oldnotes"} <= set(DR(o)["gone"]), in_app("drive", step)),
                variants=[V(lg, "one", "Only delete Old notes for good.", "只把旧笔记永久删除。", Goal(lambda o: "f_oldnotes" in DR(o)["gone"] and "f_contract" not in DR(o)["gone"],
                            in_app("drive", lambda o: [Click(("drive.nav_trash",))] if DR(o)["section"] != "trash" else row_click(o, "f_oldnotes", "forever")))),
                          V(lg, "restore", "Wait, restore the contract draft first.", "等等，先把合同草稿恢复。", restored("f_contract"))],
                asks=[A(lg, "What's in the trash?", "回收站里有什么？", ("Contract draft", "Old notes"), ("合同草稿", "旧笔记"), "the Trash view", "回收站", lambda o: DR(o)["section"] == "trash")])


@spec("drive_upload", "timed", ("drive", "timed", "live"))
def _(lg: L):
    k = asks(lg)
    return dict(app="drive", params=dict(upload="6"), window_ms=20000, say=lg("Wait for the upload to finish, then open the first scan.", "等上传完成，然后打开第一份扫描件。"),
                goal=previewed("scan_001_pdf"),
                variants=[V(lg, "second", "Open the second scan instead.", "改成打开第二份。", previewed("scan_002_pdf")),
                          V(lg, "star", "Just star the first scan when it's there.", "传完给第一份加个星标就行。", starred("scan_001_pdf"))],
                asks=[A(lg, "How many files are uploading?", "正在上传几个文件？", ("2", "two"), ("2", "两"), "the upload panel at the bottom right", "右下角的上传面板", lambda o: DR(o)["upload"] is not None), k["quota"]])


@spec("drive_undo", "timed", ("drive", "timed", "toast"))
def _(lg: L):
    k = asks(lg)

    def back(fid: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            snack = DR(o).get("snack")
            if snack and snack.get("action"):
                return [Click(("drive.snack_action",))]
            return restored(fid).step(o)

        return Goal(lambda o: not DR(o)["files"][fid]["trashed"], in_app("drive", step))

    return dict(app="drive", params=dict(drivesetup="trash:f_deck"), window_ms=3500, say=lg("Undo that, I didn't mean to delete it.", "撤销，我不是要删它。"), goal=back("f_deck"),
                variants=[V(lg, "star", "Bring it back and star it.", "恢复后再加个星标。", Goal(lambda o: not DR(o)["files"]["f_deck"]["trashed"] and DR(o)["files"]["f_deck"]["starred"],
                            lambda o: back("f_deck").step(o) if DR(o)["files"]["f_deck"]["trashed"] else starred("f_deck").step(o))),
                          V(lg, "keep", "Actually, leave it deleted and also delete the backup.", "算了，就删了吧，把备份也删了。", trashed("f_backup"))],
                asks=[A(lg, "What did I just delete?", "我刚才删了什么？", ("pitch deck", "Pitch Deck"), ("融资路演",), "the 'Moved to trash' snackbar and the file list", "“已移到回收站”提示条和文件列表", None), k["quota"]])
