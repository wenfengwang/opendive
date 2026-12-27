"""The colors that can be asked for, which ones of LibreOffice's palette count as which of them, and how people say them."""

import colorsys
import re
from typing import Any

# LibreOffice's standard palette: twelve grays, and twelve colors with four lighter and four darker ones of each.
GRAYS = ("Black", "Dark Gray 4", "Dark Gray 3", "Dark Gray 2", "Dark Gray 1", "Gray", "Light Gray 1", "Light Gray 2", "Light Gray 3", "Light Gray 4", "Light Gray 5", "White")
STANDARD = ("Yellow", "Gold", "Orange", "Brick", "Red", "Magenta", "Purple", "Indigo", "Blue", "Teal", "Green", "Lime")
ROWS = {
    "{}": "ffff00 ffbf00 ff8000 ff4000 ff0000 bf0041 800080 55308d 2a6099 158466 00a933 81d41a",
    "Light {} 4": "ffffd7 fff5ce ffdbb6 ffd8ce ffd7d7 f7d1d5 e0c2cd dedce6 dee6ef dee7e5 dde8cb f6f9d4",
    "Light {} 3": "ffffa6 ffe994 ffb66c ffaa95 ffa6a6 ec9ba4 bf819e b7b3ca b4c7dc b3cac7 afd095 e8f2a1",
    "Light {} 2": "ffff6d ffde59 ff972f ff7b59 ff6d6d e16173 a1467e 8e86ae 729fcf 81aca6 77bc65 d4ea6b",
    "Light {} 1": "ffff38 ffd428 ff860d ff5429 ff3838 d62e4e 8d1d75 6b5e9b 5983b0 50938a 3faf46 bbe33d",
    "Dark {} 1": "e6e905 e8a202 ea7500 ed4c05 f10d0c a7074b 780373 5b277d 3465a4 168253 069a2e 5eb91e",
    "Dark {} 2": "acb20c b47804 b85c00 be480a c9211e 861141 650953 55215b 355269 1e6a39 127622 468a1a",
    "Dark {} 3": "706e0c 784b04 7b3d00 813709 8d281e 611729 4e102d 481d32 383d3c 28471f 224b12 395511",
    "Dark {} 4": "443205 472702 492300 4b2204 50200c 41190d 3b160e 3a1a0f 362413 302709 2e2706 342a06",
}
PALETTE = {name: int(x, 16) for name, x in zip(GRAYS, "000000 111111 1c1c1c 333333 666666 808080 999999 b2b2b2 cccccc dddddd eeeeee ffffff".split())}
PALETTE |= {row.format(name): int(x, 16) for row, some in ROWS.items() for name, x in zip(STANDARD, some.split())}
# What looks like the shade that is asked for, whatever LibreOffice calls it. The first one is what a task means. It has to be seen on white.
SHADES = {
    "light yellow": ("Light Yellow 2", "Light Yellow 3", "Light Yellow 4", "Light Gold 3", "Light Gold 4", "Light Lime 4"),
    "light orange": ("Light Orange 3", "Light Orange 2", "Light Orange 4"),
    "pink": ("Light Red 3", "Light Red 2", "Light Red 4", "Light Magenta 2", "Light Magenta 3", "Light Magenta 4", "Light Brick 3", "Light Brick 4", "Light Purple 4"),
    "light purple": ("Light Indigo 3", "Light Indigo 1", "Light Indigo 2", "Light Indigo 4", "Light Purple 2", "Light Purple 3", "Light Purple 4"),
    "light blue": ("Light Blue 3", "Light Blue 1", "Light Blue 2", "Light Blue 4"),
    "light green": ("Light Green 3", "Light Green 2", "Light Green 4"),
    "light gray": ("Light Gray 3", "Light Gray 2", "Light Gray 4", "Light Gray 5"),
    "dark red": ("Dark Red 3", "Dark Red 2", "Dark Magenta 3"),
    "dark green": ("Dark Green 2", "Dark Green 3", "Dark Teal 1", "Dark Teal 2", "Dark Teal 3", "Dark Lime 2", "Dark Lime 3"),
    "dark blue": ("Dark Blue 2",),
    "dark purple": ("Dark Purple 2", "Dark Purple 3", "Dark Indigo 1", "Dark Indigo 2", "Dark Indigo 3"),
    "brown": ("Dark Orange 3", "Dark Orange 2", "Dark Gold 3", "Dark Brick 3", *(f"Dark {name} 4" for name in STANDARD)),
    "dark gray": ("Dark Gray 1", "Dark Gray 2", "Dark Blue 3"),
}
COLORS = {name.lower(): PALETTE[name] for name in STANDARD} | {shade: PALETTE[some[0]] for shade, some in SHADES.items()}
# The ones in which letters can be read on white.
INKS = tuple(name for name in COLORS if name != "pink" and not name.startswith("light "))
# Nobody hears which red is meant. These are the hues of strong colors, in degrees, that go by one name.
HUES = {"brick": (12, 21), "magenta": (321, 350), "indigo": (256, 285), "red": (345, 372), "orange": (20, 39), "gold": (40, 53), "yellow": (54, 66), "lime": (67, 110), "green": (111, 155), "teal": (156, 190), "blue": (191, 250), "purple": (251, 320)}
# How dark a strong color may be. Dark orange and dark gold are brown.
DARKEST = {"orange": 0.6, "gold": 0.6}
SHADES_OF = {color: tuple(shade for shade, some in SHADES.items() if name in some) for name, color in PALETTE.items()}
# How people say them, the longer ones first. What has no name here is none of them.
SAID = {
    r"砖红|砖色|\bbrick( red)?\b": "brick", r"[洋品玫梅]红|玫瑰红|紫红|\bmagenta\b": "magenta", r"靛[蓝青紫]?|\bindigo( blue)?\b": "indigo",
    r"粉|[浅淡]红|\bpink\b|\b(light|pale)(er)? red\b": "pink", r"[深暗酒枣]红|\b(dark|deep)(er)? red\b|\b(maroon|burgundy)\b": "dark red",
    r"[浅淡米鹅嫩]黄|\b(light|pale|soft)(er)? yellow\b": "light yellow", r"[浅淡][橙橘]|\b(light|pale|soft)(er)? orange\b|\bpeach\b": "light orange",
    r"[浅淡]紫|\b(light|pale|soft)(er)? purple\b|\b(lavender|lilac)\b": "light purple", r"[深暗]紫|\b(dark|deep)(er)? purple\b": "dark purple",
    r"[浅淡天]蓝|\b(light|pale|soft|sky|baby)(er)? blue\b": "light blue", r"[深暗藏]蓝|藏青|\b(dark|deep|navy)(er)? blue\b|\bnavy\b": "dark blue",
    r"青柠绿?|酸橙绿?|(柠檬|石灰|[黄草嫩])绿|\blime( green)?\b": "lime", r"[浅淡]绿|\b(light|pale|soft)(er)? green\b": "light green", r"[深暗墨]绿|\b(dark|deep|forest)(er)? green\b": "dark green",
    r"[浅淡银]灰|\b(light|pale|soft)(er)? gr[ae]y\b": "light gray", r"[深暗炭]灰|\b(dark|deep|charcoal)(er)? gr[ae]y\b": "dark gray",
    r"棕|褐|咖啡|\bbrown\b": "brown", r"[青蓝]绿|水鸭|青|\bteal( green| blue)?\b": "teal", r"[橙橘]红|[土深暗]黄|[深暗][橙橘]|\b(dark|deep)(er)? (yellow|orange|gold)\b": "", r"[橙橘]黄?|\borange\b": "orange", r"金[黄色]|\bgold(en)?\b": "gold",
    r"黄|\byellow\b": "yellow", r"红|\bred\b": "red", r"紫|\bpurple\b": "purple", r"蓝|\bblue\b": "blue", r"绿|\bgreen\b": "green",
}


def names(color: int) -> tuple[str, ...]:
    """What a color can be called: the shades that it is, and the name of its hue if it is strong."""
    hue, strong, bright = colorsys.rgb_to_hsv(*(c / 255 for c in color.to_bytes(4, "big")[1:]))
    hues = (name for name, (a, b) in HUES.items() if a <= round(hue * 360) <= b or a <= round(hue * 360) + 360 <= b)
    return *SHADES_OF.get(color, ()), *(name for name in hues if strong >= 0.6 and bright >= DARKEST.get(name, 0.45))


def tone(color: Any) -> Any:
    """The name of a color, all of them if it has several, and any other one as it is."""
    if not isinstance(color, int) or color < 0:
        return color
    called = names(color)
    return color if not called else called[0] if len(called) == 1 else called


def counts(value: Any, wanted: Any) -> bool:
    """Whether one color is right where another one was asked for."""
    return isinstance(value, str) and value in COLORS and wanted in names(COLORS[value])


def said(words: str) -> set[str]:
    """The colors that somebody names. What is part of a longer name is not one of its own."""
    found = set()
    for pattern, name in SAID.items():
        words, count = re.subn(pattern, " ", words, flags=re.IGNORECASE)
        found |= {name} if count and name else set()
    return found
