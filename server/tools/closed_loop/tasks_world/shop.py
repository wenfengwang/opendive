"""Shop tasks."""

from ..tasks import Action, Click, Key, Obs, norm
from .core import A, Goal, L, S, V, answer, fill, in_app, present, reveal, scroll, spec


def SH(o: Obs) -> dict:
    return S(o, "shop")


TILES = {"headphones": "headphones", "blender": "blender", "破壁机": "blender", "台灯": "lamp", "running shoes": "shoes", "跑鞋": "shoes"}


def searched(q: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = SH(o)
        if s["loading"]:
            return []
        if s.get("menu"):
            return [Key(("escape",))]
        r = fill(o, "shop.search", s["qtext"], q)
        tile = [Click((f"shop.tile_{TILES[q]}",))] if s["page"] == "home" and q in TILES else []
        return (r if r is not None else [Key(("enter",)), Click(("shop.search_btn",))]) + tile

    return Goal(lambda o: SH(o)["page"] == "search" and norm(SH(o)["query"]) == norm(q) and not SH(o)["loading"], in_app("shop", step))


def card_click(o: Obs, pid: str, rect: str) -> list[Action]:
    s = SH(o)
    name = f"shop.{rect}_{pid}"
    if present(o, name):
        return [Click((name,))]
    if present(o, f"shop.title_{pid}"):
        return scroll(o, "shop.page", 1)
    return reveal(o, "shop.page", s["results"] or [], pid, lambda p: f"shop.title_{p}") or scroll(o, "shop.page", 1)


def product(pid: str, query: str) -> Goal:
    """Open the product page of `pid`, searching for `query` first when it is not in the current results."""

    def step(o: Obs) -> list[Action]:
        s = SH(o)
        if s["loading"]:
            return []
        if s["page"] == "search" and pid in (s["results"] or []):
            return card_click(o, pid, "title")
        return searched(query).step(o)

    return Goal(lambda o: SH(o)["page"] == "product" and SH(o)["product"] == pid and not SH(o)["loading"], in_app("shop", step))


def filtered(query: str, key: str, value, rect: str) -> Goal:
    def ok(o: Obs) -> bool:
        s = SH(o)
        f = s["filters"]
        have = f["brands"] if key == "brands" else f[key]
        return s["page"] == "search" and norm(s["query"]) == norm(query) and have == value and not s["loading"]

    def step(o: Obs) -> list[Action]:
        s = SH(o)
        if s["loading"]:
            return []
        if s["page"] != "search" or norm(s["query"]) != norm(query):
            return searched(query).step(o)
        name = f"shop.{rect}"
        return [Click((name,))] if present(o, name) else scroll(o, "shop.page", 1)

    return Goal(ok, in_app("shop", step))


def sorted_by(query: str, how: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        s = SH(o)
        if s["loading"]:
            return []
        if s["page"] != "search" or norm(s["query"]) != norm(query):
            return searched(query).step(o)
        if s.get("menu") == "sort_menu":
            return [Click((f"shop.sort_{how}",))]
        return [Click(("shop.sort_btn",))] if present(o, "shop.sort_btn") else scroll(o, "shop.page", -1)

    return Goal(lambda o: SH(o)["page"] == "search" and SH(o)["sort"] == how and norm(SH(o)["query"]) == norm(query) and not SH(o)["loading"], in_app("shop", step))


def line(o: Obs, pid: str) -> dict | None:
    return next((l for l in SH(o)["cart"] if l["id"] == pid), None)


def in_cart_page(o: Obs) -> list[Action] | None:
    s = SH(o)
    if s["loading"]:
        return []
    if s["page"] == "cart":
        return None
    if s["panel"]:
        return [Click(("shop.panel_cart",))]
    return [Click(("shop.cart_btn",))]


def cart_op(pid: str, rect: str, done) -> Goal:
    def step(o: Obs) -> list[Action]:
        nav = in_cart_page(o)
        if nav is not None:
            return nav
        l = line(o, pid)
        name = f"shop.{rect}_{l['line']}"
        return [Click((name,))] if present(o, name) else scroll(o, "shop.page", 1)

    return Goal(done, in_app("shop", step))


def quantity(pid: str, n: int) -> Goal:
    def step(o: Obs) -> list[Action]:
        nav = in_cart_page(o)
        if nav is not None:
            return nav
        l = line(o, pid)
        name = f"shop.{'inc' if l['qty'] < n else 'dec'}_{l['line']}"
        return [Click((name,))] if present(o, name) else scroll(o, "shop.page", 1)

    return Goal(lambda o: line(o, pid) is not None and line(o, pid)["qty"] == n, in_app("shop", step))


def at_checkout(o: Obs) -> list[Action] | None:
    s = SH(o)
    if s["loading"]:
        return []
    if s["page"] == "checkout":
        return None
    if s["panel"]:
        return [Click(("shop.panel_checkout",))]
    if s["page"] == "cart":
        return [Click(("shop.checkout",))]
    return [Click(("shop.cart_btn",))]


def promo(code: str) -> Goal:
    def step(o: Obs) -> list[Action]:
        nav = at_checkout(o)
        if nav is not None:
            return nav
        s = SH(o)
        if not present(o, "shop.promo"):
            return scroll(o, "shop.page", -1)
        r = fill(o, "shop.promo", s["promoText"] or "", code)
        return r if r is not None else [Click(("shop.promo_apply",)), Key(("enter",))]

    return Goal(lambda o: SH(o)["promo"] == code, in_app("shop", step))


def ordered(ship: str | None = None, items: tuple[str, ...] | None = None, code: str | None = None, prefix: tuple[Goal, ...] = ()) -> Goal:
    def ok(o: Obs) -> bool:
        order = SH(o)["order"]
        return (order is not None and (ship is None or order["ship"] == ship) and (code is None or order["promo"] == code)
                and (items is None or sorted(l["id"] for l in order["items"]) == sorted(items)))

    def step(o: Obs) -> list[Action]:
        for g in prefix:
            if not g.done(o):
                return g.step(o)
        nav = at_checkout(o)
        if nav is not None:
            return nav
        s = SH(o)
        if code is not None and s["promo"] != code:
            return promo(code).step(o)
        if ship is not None and s["ship"] != ship:
            return [Click((f"shop.ship_{ship}",))] if present(o, f"shop.ship_{ship}") else scroll(o, "shop.page", 1)
        return [Click(("shop.place_order",))] if present(o, "shop.place_order") else scroll(o, "shop.page", -1)

    return Goal(ok, in_app("shop", step))


def asks(lg: L) -> dict:
    on_search = lambda q: (lambda o: SH(o)["page"] == "search" and norm(SH(o)["query"]) == norm(q))
    return {
        "cart": A(lg, "How many items are in my cart?", "购物车里有几件商品？", ("3", "three"), ("3", "三"), "the number on the cart icon", "购物车图标上的数字", None),
        "cheapest": A(lg, "Which blender is the cheapest?", "哪个破壁机最便宜？", ("Mixo",), ("美秀",), "the blender search results", "破壁机的搜索结果", on_search(lg("blender", "破壁机"))),
        "aero": A(lg, "How much is the Aero blender?", "Aero 破壁机多少钱？", ("89.99", "89"), ("630",), "the Aero blender card or page", "Aero 破壁机的卡片或商品页",
                  lambda o: "shop.title_p_bl_aero" in o.rects or SH(o)["product"] == "p_bl_aero"),
        "loud": A(lg, "What do reviewers complain about?", "评价里大家抱怨什么？", ("loud", "noise", "noisy"), ("吵", "噪音"), "the reviews on the Aero blender page (scroll down)", "Aero 破壁机页面下方的评价（往下翻）",
                  lambda o: "shop.review_1" in o.rects),
        "delivery": A(lg, "When would it arrive with free delivery?", "免费配送哪天到？", ("December 17", "Dec 17", "Thursday"), ("12月17日", "周四"), "the delivery line under the price", "价格下面的配送信息", None),
        "kettle": A(lg, "How much is the Breeze kettle?", "清风电热水壶多少钱？", ("39.99",), ("280",), "the kettle search results", "水壶的搜索结果", lambda o: "shop.title_p_kt_breeze" in o.rects),
    }


@spec("shop_search", "2-3", ("shop", "search", "click_type", "popup"))
def _(lg: L):
    k = asks(lg)
    return dict(app="shop", say=lg("Search for running shoes.", "搜索跑鞋。"), goal=searched(lg("running shoes", "跑鞋")),
                variants=[V(lg, "kettle", "No, search for a kettle.", "不对，搜水壶。", searched(lg("kettle", "水壶"))),
                          V(lg, "lamp", "Actually, desk lamp.", "其实是台灯。", searched(lg("desk lamp", "台灯")))],
                asks=[k["cart"], A(lg, "What's the deal on the banner?", "横幅上是什么优惠？", ("40", "headphones"), ("六折", "耳机"), "the rotating banner on the home page", "首页轮播横幅",
                                   lambda o: SH(o)["page"] == "home")])


@spec("shop_brand", "4-9", ("shop", "search", "click_type", "popup"))
def _(lg: L):
    k = asks(lg)
    q = "headphones" if lg.en else "耳机"
    sony, bose = lg("Sony", "索尼"), lg("Bose", "博士")
    return dict(app="shop", say=lg("Search for headphones and show only Sony.", "搜索耳机，只看索尼的。"), goal=filtered(q, "brands", [sony], f"f_brand_{sony}"),
                variants=[V(lg, "bose", "Show Bose instead.", "改成只看博士。", filtered(q, "brands", [bose], f"f_brand_{bose}")),
                          V(lg, "free", "Just show the ones with free shipping.", "只看免运费的。", filtered(q, "free", True, "f_free"))],
                asks=[k["cart"], A(lg, "How much are the cheaper Sony headphones?", "便宜一点的索尼耳机多少钱？", ("129.99", "129"), ("910",), "the Sony results", "索尼的搜索结果",
                                   lambda o: "shop.title_p_hp_sony2" in o.rects)])


@spec("shop_sort_price", "2-3", ("shop", "menu"))
def _(lg: L):
    k = asks(lg)
    q = lg("blender", "破壁机")
    return dict(app="shop", params=dict(shoppage="search", shopq=q), say=lg("Sort these by price, lowest first.", "把这些按价格从低到高排。"), goal=sorted_by(q, "low"),
                variants=[V(lg, "high", "Highest first, actually.", "其实是从高到低。", sorted_by(q, "high")), V(lg, "rating", "Sort by customer rating instead.", "改成按评分排。", sorted_by(q, "rating"))],
                asks=[k["cheapest"], k["aero"]])


@spec("shop_open", "1", ("shop",))
def _(lg: L):
    k = asks(lg)
    q = lg("blender", "破壁机")
    return dict(app="shop", params=dict(shoppage="search", shopq=q), say=lg("Open the Aero blender.", "打开 Aero 那款破壁机。"), goal=product("p_bl_aero", q),
                variants=[V(lg, "mixo", "No, the Mixo one.", "不对，是美秀那款。", product("p_bl_mixo", q)), V(lg, "vita", "Open the VitaBlend instead.", "改成打开维他那款。", product("p_bl_vita", q))],
                asks=[k["cheapest"], k["aero"]])


@spec("shop_variant", "4-9", ("shop", "search", "click_type"))
def _(lg: L):
    k = asks(lg)
    q = lg("running shoes", "跑鞋")

    def added(color: str, size: int) -> Goal:
        def ok(o: Obs) -> bool:
            return any(l["id"] == "p_shoe_trail" and l["color"] == color and l["size"] == size for l in SH(o)["cart"])

        def step(o: Obs) -> list[Action]:
            s = SH(o)
            if s["loading"]:
                return []
            if s["page"] != "product" or s["product"] != "p_shoe_trail":
                return product("p_shoe_trail", q).step(o)
            if s["color"] != color:
                return [Click((f"shop.color_{color}",))]
            if s["size"] != size:
                return [Click((f"shop.size_{size}",))]
            return [Click(("shop.add_cart",))]

        return Goal(ok, in_app("shop", step))

    return dict(app="shop", say=lg("Add the TrailRunner shoes in blue, size 42, to my cart.", "把 TrailRunner 跑鞋加入购物车，蓝色，42码。"), goal=added("blue", 42),
                variants=[V(lg, "43", "Make it size 43.", "改成43码。", added("blue", 43)), V(lg, "black", "Black, not blue.", "要黑色的，不要蓝色。", added("black", 42))],
                asks=[k["cart"], A(lg, "How much are the TrailRunner shoes?", "TrailRunner 跑鞋多少钱？", ("119",), ("833",), "the TrailRunner card or page", "TrailRunner 的卡片或商品页",
                                   lambda o: SH(o)["product"] == "p_shoe_trail" or "shop.title_p_shoe_trail" in o.rects)])


@spec("shop_qty", "2-3", ("shop",))
def _(lg: L):
    k = asks(lg)
    return dict(app="shop", say=lg("Change the coffee beans in my cart to three bags.", "把购物车里的咖啡豆改成三袋。"), goal=quantity("p_coffee", 3),
                variants=[V(lg, "two", "Make it two.", "改成两袋。", quantity("p_coffee", 2)), V(lg, "mouse", "Actually, two of the gaming mouse.", "其实是游戏鼠标要两个。", quantity("p_mouse", 2))],
                asks=[k["cart"], A(lg, "What's my cart subtotal?", "购物车小计多少？", ("124.97",), ("875",), "the subtotal on the cart page", "购物车页面的小计", lambda o: SH(o)["page"] == "cart")])


@spec("shop_remove", "2-3", ("shop",))
def _(lg: L):
    k = asks(lg)
    gone = lambda pid: (lambda o: line(o, pid) is None and pid not in SH(o)["saved"])
    return dict(app="shop", say=lg("Remove the phone case from my cart.", "把手机壳从购物车里删掉。"), goal=cart_op("p_case", "del", gone("p_case")),
                variants=[V(lg, "save", "Don't delete it, save it for later.", "别删，改成稍后购买。", cart_op("p_case", "save", lambda o: "p_case" in SH(o)["saved"])),
                          V(lg, "coffee", "Remove the coffee beans instead.", "改成删咖啡豆。", cart_op("p_coffee", "del", gone("p_coffee")))],
                asks=[k["cart"]])


@spec("shop_promo", "4-9", ("shop", "click_type"))
def _(lg: L):
    k = asks(lg)
    return dict(app="shop", say=lg("Apply the promo code SAVE10.", "使用优惠码 SAVE10。"), goal=promo("SAVE10"),
                variants=[V(lg, "free", "Try FREESHIP instead.", "改成用 FREESHIP。", promo("FREESHIP")),
                          V(lg, "order", "Then place the order.", "然后提交订单。", ordered(code="SAVE10"))],
                asks=[k["cart"], A(lg, "What's the order total now?", "现在订单总额是多少？", ("112.47",), ("787.5", "787"), "the order summary on the checkout page", "结算页的订单摘要",
                                   lambda o: SH(o)["page"] == "checkout" and SH(o)["promo"] == "SAVE10")])


@spec("shop_express", "4-9", ("shop",))
def _(lg: L):
    k = asks(lg)
    return dict(app="shop", say=lg("Check out with express shipping and place the order.", "去结算，选加急配送，然后下单。"), goal=ordered("express"),
                variants=[V(lg, "nextday", "Use one-day delivery instead.", "改成次日达。", ordered("nextday")),
                          V(lg, "standard", "Never mind express, the free shipping is fine.", "算了不用加急，免费配送就行。", ordered("standard"))],
                asks=[k["cart"], A(lg, "How much does express cost?", "加急配送多少钱？", ("9.99",), ("70",), "the delivery options at checkout", "结算页的配送选项", lambda o: SH(o)["page"] == "checkout")])


@spec("shop_cheapest", "1", ("shop", "answer", "read"))
def _(lg: L):
    k = asks(lg)
    q = lg("blender", "破壁机")
    look = Goal(lambda o: SH(o)["page"] == "search" and "shop.title_p_bl_mixo" in o.rects, in_app("shop", lambda o: [] if SH(o)["loading"] else scroll(o, "shop.page", 1)))
    return dict(app="shop", params=dict(shoppage="search", shopq=q), say=lg("Which of these blenders is the cheapest?", "这几个破壁机哪个最便宜？"),
                goal=answer(look, ("Mixo",) if lg.en else ("美秀",), lg("The Mixo personal blender, $29.99.", "美秀便携榨汁杯，¥210。")),
                variants=[V(lg, "best", "Which one has the best rating?", "哪个评分最高？", answer(look, ("VitaBlend", "Vita") if lg.en else ("维他",), lg("The VitaBlend 5200.", "维他 5200。"))),
                          V(lg, "aero", "How much is the Aero?", "Aero 多少钱？", answer(look, ("89.99", "89") if lg.en else ("630",), lg("$89.99.", "¥630。")))],
                asks=[k["cheapest"], k["aero"]])


@spec("shop_rating", "1", ("shop",))
def _(lg: L):
    k = asks(lg)
    q = lg("blender", "破壁机")
    return dict(app="shop", params=dict(shoppage="search", shopq=q, cookie="0"), say=lg("Only show products rated four stars and up.", "只看四星及以上的商品。"), goal=filtered(q, "rating4", True, "f_rating4"),
                variants=[V(lg, "free", "Show only free shipping instead.", "改成只看免运费的。", filtered(q, "free", True, "f_free")),
                          V(lg, "band", "Show the ones from 50 to 100 dollars.", "只看350到700元的。", filtered(q, "price", "50to100", "f_price_50to100"))],
                asks=[k["cheapest"]])


@spec("shop_buy_cable", "4-9", ("shop", "search", "click_type", "menu", "popup"))
def _(lg: L):
    k = asks(lg)
    q = lg("usb-c cable", "数据线")
    free = filtered(q, "free", True, "f_free")
    low = Goal(lambda o: SH(o)["sort"] == "low" and SH(o)["page"] == "search" and SH(o)["filters"]["free"] and not SH(o)["loading"],
               lambda o: sorted_by(q, "low").step(o) if SH(o)["filters"]["free"] else free.step(o))

    def to_buy(pid: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = SH(o)
            if s["loading"]:
                return []
            if s["page"] == "product" and s["product"] == pid:
                return [Click(("shop.buy_now",))]
            if not free.done(o) and not (s["page"] == "search" and s["filters"]["free"]):
                return free.step(o)
            if not low.done(o):
                return low.step(o)
            return card_click(o, pid, "title")

        return Goal(lambda o: SH(o)["page"] == "checkout" and (SH(o)["buyNow"] or {}).get("id") == pid, in_app("shop", step))

    return dict(app="shop", params=dict(cart="0"), say=lg("Buy the cheapest USB-C cable that has free shipping.", "买一根最便宜的、包邮的 USB-C 数据线。"),
                goal=ordered(items=("p_cable_b",), prefix=(to_buy("p_cable_b"),)),
                variants=[V(lg, "braided", "Get the braided 10-foot one instead.", "改成买3米的编织线。", ordered(items=("p_cable_d",), prefix=(to_buy("p_cable_d"),))),
                          V(lg, "express", "And use express shipping.", "并且用加急配送。", ordered("express", items=("p_cable_b",), prefix=(to_buy("p_cable_b"),)))],
                asks=[A(lg, "How much is the cheapest cable with free shipping?", "包邮的最便宜的数据线多少钱？", ("9.99",), ("70",), "the cable results with Free Shipping on, sorted by price",
                        "勾选免运费并按价格排序后的数据线结果", lambda o: SH(o)["filters"]["free"] and SH(o)["page"] == "search")])


@spec("shop_cookie_lamp", "2-3", ("shop", "dialog", "scroll", "popup"))
def _(lg: L):
    k = asks(lg)

    def added(pid: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = SH(o)
            if s["page"] != "home":
                return [Click(("shop.logo",))]
            name = f"shop.add_{pid}"
            return [Click((name,))] if present(o, name) else scroll(o, "shop.page", 1)

        return Goal(lambda o: line(o, pid) is not None, in_app("shop", step))

    return dict(app="shop", say=lg("Add the Nimbus desk lamp to my cart.", "把云朵台灯加入购物车。"), goal=added("p_lamp_nimbus"),
                variants=[V(lg, "kettle", "Add the Breeze kettle instead.", "改成加清风电热水壶。", added("p_kt_breeze")),
                          V(lg, "speaker", "Add the mini speaker too.", "迷你音箱也加上。", Goal(lambda o: line(o, "p_lamp_nimbus") is not None and line(o, "p_speaker") is not None,
                            lambda o: added("p_lamp_nimbus").step(o) if line(o, "p_lamp_nimbus") is None else [Click(("shop.panel_close",))] if SH(o)["panel"] else added("p_speaker").step(o)))],
                asks=[k["cart"], A(lg, "How much is the Nimbus lamp?", "云朵台灯多少钱？", ("45.99",), ("322",), "the Deals for you row on the home page", "首页“为你推荐”",
                                   lambda o: "shop.title_p_lamp_nimbus" in o.rects)])


@spec("shop_reviews", "2-3", ("shop", "answer", "scroll", "read"))
def _(lg: L):
    k = asks(lg)
    look = Goal(lambda o: "shop.review_1" in o.rects, in_app("shop", lambda o: [Click(("shop.see_reviews",))] + scroll(o, "shop.page", 1)))
    return dict(app="shop", params=dict(shoppage="product", shopproduct="p_bl_aero"), say=lg("What do the reviews say is the biggest problem with this blender?", "评价里说这个破壁机最大的问题是什么？"),
                goal=answer(look, ("loud", "noise", "noisy") if lg.en else ("吵", "噪音"), lg("It's really loud.", "噪音太大，很吵。")),
                variants=[V(lg, "good", "What do they like about it?", "大家喜欢它什么？", answer(look, ("ice", "clean") if lg.en else ("碎冰", "清洗"), lg("It crushes ice fast and is easy to clean.", "碎冰快，清洗方便。"))),
                          V(lg, "rating", "What's its star rating?", "它的评分是多少？", answer(Goal(lambda o: SH(o)["page"] == "product", lambda o: []), ("4.2",), lg("4.2 stars.", "4.2星。")))],
                asks=[k["loud"], k["aero"]])


@spec("shop_save_later", "2-3", ("shop",))
def _(lg: L):
    k = asks(lg)
    return dict(app="shop", say=lg("Save the gaming mouse for later.", "把游戏鼠标改成稍后购买。"), goal=cart_op("p_mouse", "save", lambda o: "p_mouse" in SH(o)["saved"]),
                variants=[V(lg, "case", "No, the phone case.", "不对，是手机壳。", cart_op("p_case", "save", lambda o: "p_case" in SH(o)["saved"])),
                          V(lg, "delete", "Just delete the mouse.", "直接把鼠标删掉。", cart_op("p_mouse", "del", lambda o: line(o, "p_mouse") is None and "p_mouse" not in SH(o)["saved"]))],
                asks=[k["cart"]])


@spec("shop_kettle_price", "4-9", ("shop", "answer", "search", "click_type"))
def _(lg: L):
    k = asks(lg)
    q = lg("kettle", "水壶")
    look = Goal(lambda o: "shop.title_p_kt_breeze" in o.rects, lambda o: searched(q).step(o) if not searched(q).done(o) else in_app("shop", lambda o: scroll(o, "shop.page", 1))(o))
    return dict(app="shop", say=lg("How much is the Breeze kettle right now?", "清风电热水壶现在多少钱？"), goal=answer(look, ("39.99",) if lg.en else ("280",), lg("$39.99.", "¥280。")),
                variants=[V(lg, "old", "What was the old price?", "原价是多少？", answer(look, ("49.99",) if lg.en else ("350",), lg("$49.99.", "¥350。"))),
                          V(lg, "goose", "And the gooseneck one?", "那鹅颈壶呢？", answer(Goal(lambda o: "shop.title_p_kt_goose" in o.rects, look.step), ("64",) if lg.en else ("448",), lg("$64.", "¥448。")))],
                asks=[k["kettle"], k["delivery"]])


@spec("shop_newsletter", "timed", ("shop", "timed", "popup", "click_type"))
def _(lg: L):
    k = asks(lg)
    email = lg.me["email"]

    def signed(addr: str) -> Goal:
        def step(o: Obs) -> list[Action]:
            s = SH(o)
            if s["modal"] != "newsletter":
                return []
            r = fill(o, "shop.nl_email", s["nlText"] or "", addr)
            return r if r is not None else [Click(("shop.nl_signup",)), Key(("enter",))]

        return Goal(lambda o: SH(o)["signup"] == addr, in_app("shop", step))

    def declined(o: Obs) -> list[Action]:
        return [Click(("shop.nl_nothanks", "shop.nl_close"))] if SH(o)["modal"] == "newsletter" else []

    return dict(app="shop", params=dict(popat="3"), window_ms=20000,
                say=lg("A discount popup is about to show up. When it does, sign up with my work email.", "马上会弹出一个优惠弹窗，弹出来后用我的工作邮箱订阅。"), goal=signed(email),
                variants=[V(lg, "no", "Never mind, just close it.", "算了，直接关掉。", Goal(lambda o: SH(o)["popped"] and SH(o)["modal"] is None and SH(o)["signup"] is None, declined)),
                          V(lg, "personal", "Use alex.test@gmail.com instead.", "改用 chenxiao.test@163.com。", signed(lg("alex.test@gmail.com", "chenxiao.test@163.com")))],
                asks=[A(lg, "How much off does the popup give?", "弹窗给多少折扣？", ("10",), ("10",), "the newsletter popup", "订阅弹窗", lambda o: SH(o)["modal"] == "newsletter"), k["cart"]])


@spec("shop_lightning", "timed", ("shop", "timed", "live"))
def _(lg: L):
    k = asks(lg)

    def got(o: Obs) -> bool:
        return any(l["id"] == "p_hp_anker" and l["deal"] for l in SH(o)["cart"])

    def step(o: Obs) -> list[Action]:
        s = SH(o)
        if not s["deal"]:
            return []
        if s["page"] == "deals":
            return [Click(("shop.dadd_p_hp_anker",))]
        if s["page"] == "product" and s["product"] == "p_hp_anker":
            return [Click(("shop.add_cart",))]
        return [Click(("shop.nav_1",))]

    return dict(app="shop", params=dict(shoppage="deals", dealend="9"), window_ms=9000,
                say=lg("Grab the lightning deal on the Soundcore headphones before it ends.", "趁秒杀还没结束，把声阔耳机加进购物车。"), goal=Goal(got, in_app("shop", step)),
                variants=[V(lg, "two", "Get two of them.", "要两副。", Goal(lambda o: sum(l["qty"] for l in SH(o)["cart"] if l["id"] == "p_hp_anker" and l["deal"]) >= 2,
                            in_app("shop", lambda o: step(o) if SH(o)["deal"] and not SH(o)["panel"] else [Click(("shop.panel_close",))] if SH(o)["deal"] else []))),
                          V(lg, "price", "How much is it with the deal?", "秒杀价多少？", answer(Goal(lambda o: SH(o)["page"] == "deals", lambda o: [Click(("shop.nav_1",))]), ("38.99",) if lg.en else ("270",), lg("$38.99.", "¥270。")))],
                asks=[A(lg, "How long until the deal ends?", "秒杀还剩多久？", ("seconds",), ("秒",), "the countdown on the lightning deal", "秒杀卡片上的倒计时", lambda o: SH(o)["page"] == "deals"), k["cart"]])
