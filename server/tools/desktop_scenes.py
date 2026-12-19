"""Rendered desktop-like screens with a known box for every target: a code editor, a browser page and a desktop with a dialog.

Each `render_*` returns the image and a list of (target description, box) in pixels. The seed varies names, order and positions.
"""

import random

from PIL import Image, ImageDraw, ImageFont

Box = tuple[int, int, int, int]


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


class Scene:
    def __init__(self, width: int, height: int, background: str):
        self.image = Image.new("RGB", (width, height), background)
        self.draw = ImageDraw.Draw(self.image)
        self.targets: list[tuple[str, Box]] = []

    def text(self, x: int, y: int, value: str, size: int, fill: str, name: str | None = None, pad: int = 0) -> Box:
        face = font(size)
        box = self.draw.textbbox((x, y), value, font=face)
        self.draw.text((x, y), value, fill=fill, font=face)
        box = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
        if name:
            self.targets.append((name, box))
        return box

    def mark(self, name: str, box: Box) -> None:
        self.targets.append((name, box))


def gear(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str) -> Box:
    for k in range(8):
        draw.pieslice((cx - r, cy - r, cx + r, cy + r), k * 45 - 9, k * 45 + 9, fill=fill)
    draw.ellipse((cx - r * 0.75, cy - r * 0.75, cx + r * 0.75, cy + r * 0.75), fill=fill)
    draw.ellipse((cx - r * 0.3, cy - r * 0.3, cx + r * 0.3, cy + r * 0.3), fill="#1e1e1e" if fill != "#1e1e1e" else "white")
    return (cx - r, cy - r, cx + r, cy + r)


def magnifier(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, fill: str) -> Box:
    draw.ellipse((cx - r, cy - r, cx + r * 0.4, cy + r * 0.4), outline=fill, width=max(2, r // 5))
    draw.line((cx + r * 0.3, cy + r * 0.3, cx + r, cy + r), fill=fill, width=max(2, r // 4))
    return (cx - r, cy - r, cx + r, cy + r)


def folder(draw: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int, fill: str) -> Box:
    draw.rectangle((x, y, x + w * 0.4, y + h * 0.2), fill=fill)
    draw.rounded_rectangle((x, y + h * 0.12, x + w, y + h), radius=4, fill=fill)
    return (x, y, x + w, y + h)


def arrow(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, direction: int, fill: str) -> Box:
    tip = cx + direction * r
    draw.line((cx - direction * r, cy, tip, cy), fill=fill, width=3)
    draw.line((tip, cy, tip - direction * r * 0.7, cy - r * 0.7), fill=fill, width=3)
    draw.line((tip, cy, tip - direction * r * 0.7, cy + r * 0.7), fill=fill, width=3)
    return (cx - r, cy - r, cx + r, cy + r)


def render_editor(seed: int, width: int = 1280, height: int = 720) -> tuple[Image.Image, list[tuple[str, Box]]]:
    rng = random.Random(seed)
    s = Scene(width, height, "#1e1e1e")
    d = s.draw
    d.rectangle((0, 0, width, 30), fill="#323233")
    x = 12
    menus = ["File", "Edit", "Selection", "View", "Go", "Run", "Terminal", "Help"]
    chosen = rng.sample(menus, 3)
    for item in menus:
        box = s.text(x, 7, item, 15, "#cccccc", f"the {item} menu in the menu bar" if item in chosen else None, 4)
        x = box[2] + 18
    d.rectangle((0, 30, 48, height - 24), fill="#333333")
    icons = ["Explorer", "Search", "Source Control", "Run and Debug", "Extensions"]
    for k, name in enumerate(icons):
        cy = 62 + k * 54
        cx = 24
        if name == "Explorer":
            d.rectangle((cx - 9, cy - 11, cx + 3, cy + 9), outline="#c5c5c5", width=2)
            d.rectangle((cx - 3, cy - 5, cx + 9, cy + 13), outline="#c5c5c5", width=2)
            box = (cx - 11, cy - 13, cx + 11, cy + 15)
        elif name == "Search":
            box = magnifier(d, cx, cy, 11, "#c5c5c5")
        elif name == "Source Control":
            d.ellipse((cx - 9, cy - 11, cx - 3, cy - 5), outline="#c5c5c5", width=2)
            d.ellipse((cx - 9, cy + 5, cx - 3, cy + 11), outline="#c5c5c5", width=2)
            d.ellipse((cx + 4, cy - 3, cx + 10, cy + 3), outline="#c5c5c5", width=2)
            d.line((cx - 6, cy - 5, cx - 6, cy + 5), fill="#c5c5c5", width=2)
            d.line((cx - 6, cy, cx + 4, cy), fill="#c5c5c5", width=2)
            box = (cx - 11, cy - 13, cx + 12, cy + 13)
        elif name == "Run and Debug":
            d.polygon([(cx - 6, cy - 11), (cx + 11, cy), (cx - 6, cy + 11)], outline="#c5c5c5", width=2)
            box = (cx - 8, cy - 13, cx + 13, cy + 13)
        else:
            for qx, qy in ((-10, -10), (2, -10), (-10, 2), (-2, 14)):
                d.rectangle((cx + qx, cy + qy, cx + qx + 9, cy + qy + 9), outline="#c5c5c5", width=2)
            box = (cx - 12, cy - 12, cx + 12, cy + 18)
        if name in ("Search", "Run and Debug", "Extensions", "Explorer"):
            s.mark(f"the {name} icon in the left activity bar", box)
    s.mark("the settings gear icon at the bottom of the left activity bar", gear(d, 24, height - 62, 11, "#c5c5c5"))
    d.rectangle((48, 30, 260, height - 24), fill="#252526")
    s.text(62, 40, "EXPLORER", 12, "#bbbbbb")
    names = ["main.py", "utils.py", "config.yaml", "README.md", "server.ts", "index.html", "styles.css", "notes.txt", "build.sh"]
    rng.shuffle(names)
    files = names[:6]
    for k, name in enumerate(files):
        y = 68 + k * 26
        s.text(84, y, name, 15, "#d4d4d4", f"the file {name} in the file explorer sidebar", 3)
    d.rectangle((260, 30, width, 66), fill="#2d2d2d")
    tabs = rng.sample(files, 3)
    x = 260
    for k, name in enumerate(tabs):
        w = 150
        d.rectangle((x, 30, x + w, 66), fill="#1e1e1e" if k == 0 else "#2d2d2d", outline="#252526")
        s.text(x + 12, 40, name, 14, "#ffffff" if k == 0 else "#969696", f"the editor tab named {name}", 2)
        cx, cy = x + w - 16, 48
        d.line((cx - 4, cy - 4, cx + 4, cy + 4), fill="#c5c5c5", width=2)
        d.line((cx - 4, cy + 4, cx + 4, cy - 4), fill="#c5c5c5", width=2)
        if k != 0:
            s.mark(f"the close (x) button on the {name} tab", (cx - 8, cy - 8, cx + 8, cy + 8))
        x += w
    code = ["import os", "import sys", "", "def main(args):", "    path = args[1]", "    if not os.path.exists(path):", "        print('missing')", "        return 1", "    return 0", "", "if __name__ == '__main__':", "    sys.exit(main(sys.argv))"]
    for k, line in enumerate(code):
        y = 84 + k * 24
        s.text(280, y, f"{k + 1}", 14, "#858585")
        s.text(330, y, line, 15, "#9cdcfe" if "def" in line or "import" in line else "#d4d4d4")
    d.rectangle((0, height - 24, width, height), fill="#007acc")
    x = 14
    items = ["main", "0 errors", "Ln 12, Col 4", "Spaces: 4", "UTF-8", "Python"]
    chosen = rng.sample(items[2:], 2)
    for item in items:
        box = s.text(x, height - 20, item, 13, "white", f"the {item} indicator in the blue status bar at the bottom" if item in chosen else None, 3)
        x = box[2] + 26
    return s.image, s.targets


def render_browser(seed: int, width: int = 1280, height: int = 720) -> tuple[Image.Image, list[tuple[str, Box]]]:
    rng = random.Random(seed)
    s = Scene(width, height, "#ffffff")
    d = s.draw
    d.rectangle((0, 0, width, 38), fill="#dee1e6")
    x = 10
    for k, name in enumerate(rng.sample(["Inbox", "Docs", "News", "Maps", "Shop", "Video"], 3)):
        d.rounded_rectangle((x, 6, x + 200, 38), radius=8, fill="#ffffff" if k == 0 else "#dee1e6")
        s.text(x + 14, 14, name, 14, "#202124")
        x += 210
    d.rectangle((0, 38, width, 80), fill="#ffffff", outline="#dadce0")
    s.mark("the back arrow button in the browser toolbar", arrow(d, 28, 59, 9, -1, "#5f6368"))
    s.mark("the forward arrow button in the browser toolbar", arrow(d, 68, 59, 9, 1, "#5f6368"))
    d.arc((97, 48, 119, 70), 40, 340, fill="#5f6368", width=3)
    d.polygon([(114, 46), (122, 52), (112, 55)], fill="#5f6368")
    s.mark("the reload button in the browser toolbar", (94, 45, 124, 73))
    d.rounded_rectangle((140, 46, width - 120, 74), radius=14, fill="#f1f3f4")
    s.mark("the address bar at the top of the browser", (140, 46, width - 120, 74))
    s.text(160, 52, "https://shop.example.com/home", 15, "#5f6368")
    cx, cy = width - 150, 60
    d.polygon([(cx, cy - 10), (cx + 3, cy - 3), (cx + 10, cy - 3), (cx + 4, cy + 2), (cx + 6, cy + 10), (cx, cy + 5), (cx - 6, cy + 10), (cx - 4, cy + 2), (cx - 10, cy - 3), (cx - 3, cy - 3)], outline="#5f6368", width=2)
    s.mark("the bookmark star icon in the address bar", (cx - 12, cy - 12, cx + 12, cy + 12))
    for dy in (-7, 0, 7):
        d.ellipse((width - 36, 59 + dy - 2, width - 32, 59 + dy + 2), fill="#5f6368")
    s.mark("the three-dot browser menu button at the top right", (width - 44, 44, width - 24, 74))
    d.rectangle((0, 80, width, 140), fill="#f8f9fa")
    s.text(40, 98, "ShopEase", 28, "#1a73e8", None)
    x = 260
    links = ["Products", "Pricing", "Docs", "Blog", "Support"]
    chosen = rng.sample(links, 2)
    for link in links:
        box = s.text(x, 104, link, 18, "#3c4043", f"the {link} link in the website's top navigation bar" if link in chosen else None, 4)
        x = box[2] + 36
    d.rounded_rectangle((width - 190, 94, width - 60, 130), radius=6, fill="#1a73e8")
    d.text((width - 125, 112), "Sign in", fill="white", font=font(17), anchor="mm")
    s.mark("the blue Sign in button at the top right of the page", (width - 190, 94, width - 60, 130))
    d.rounded_rectangle((60, 170, 800, 214), radius=6, fill="white", outline="#9aa0a6")
    s.text(76, 181, "Search products", 17, "#80868b")
    s.mark("the product search input field", (60, 170, 800, 214))
    d.rounded_rectangle((812, 170, 920, 214), radius=6, fill="#34a853")
    s.text(840, 182, "Search", 17, "white")
    s.mark("the green Search button next to the search field", (812, 170, 920, 214))
    products = rng.sample(["Wireless Mouse", "USB-C Hub", "Desk Lamp", "Notebook", "Headphones", "Webcam"], 3)
    for k, name in enumerate(products):
        left = 60 + k * 400
        d.rounded_rectangle((left, 250, left + 360, 560), radius=10, fill="#f8f9fa", outline="#dadce0")
        d.rectangle((left + 20, 268, left + 340, 400), fill="#e8eaed")
        s.text(left + 20, 416, name, 20, "#202124")
        s.text(left + 20, 448, f"${rng.randint(9, 99)}.99", 18, "#5f6368")
        d.rounded_rectangle((left + 20, 490, left + 180, 534), radius=6, fill="#ff9900")
        s.text(left + 38, 503, "Add to cart", 17, "#111111")
        s.mark(f"the orange Add to cart button on the {name} product card", (left + 20, 490, left + 180, 534))
    x = 60
    for link in ["Privacy", "Terms", "Contact", "Careers"]:
        box = s.text(x, 640, link, 15, "#5f6368", f"the {link} link in the page footer", 4)
        x = box[2] + 40
    return s.image, s.targets


def render_desktop(seed: int, width: int = 1280, height: int = 720) -> tuple[Image.Image, list[tuple[str, Box]]]:
    rng = random.Random(seed)
    s = Scene(width, height, rng.choice(["#3b6ea5", "#5b4b8a", "#2f6f5e"]))
    d = s.draw
    d.rectangle((0, 0, width, 26), fill="#e9e9ee")
    d.ellipse((14, 6, 28, 20), fill="#333333")
    x = 44
    menus = ["Finder", "File", "Edit", "View", "Go", "Window", "Help"]
    chosen = rng.sample(menus[1:], 2)
    for item in menus:
        box = s.text(x, 5, item, 15, "#111111", f"the {item} menu in the top menu bar" if item in chosen else None, 4)
        x = box[2] + 18
    bx = width - 40
    d.rounded_rectangle((bx - 26, 8, bx, 18), radius=2, outline="#333333", width=2)
    d.rectangle((bx - 24, 10, bx - 8, 16), fill="#333333")
    s.mark("the battery icon in the top menu bar", (bx - 30, 4, bx + 4, 22))
    wx = bx - 70
    for r in (4, 8, 12):
        d.arc((wx - r, 16 - r, wx + r, 16 + r), 225, 315, fill="#333333", width=2)
    s.mark("the Wi-Fi icon in the top menu bar", (wx - 16, 3, wx + 16, 22))
    s.text(width - 190, 5, "Tue 9:41", 15, "#111111")
    labels = ["Documents", "Downloads", "Projects", "Photos", "Trash"]
    for k, name in enumerate(labels):
        ix, iy = width - 110, 60 + k * 110
        folder(d, ix, iy, 64, 50, "#6cb2eb" if name != "Trash" else "#9aa0a6")
        box = s.text(ix - 6 + (64 - len(name) * 8) // 2, iy + 58, name, 14, "white", None)
        s.mark(f"the {name} {'bin' if name == 'Trash' else 'folder'} icon on the desktop", (ix - 4, iy - 4, ix + 68, box[3] + 4))
    dx, dy, dw, dh = 300, 200, 560, 280
    d.rounded_rectangle((dx, dy, dx + dw, dy + dh), radius=12, fill="#f2f2f7", outline="#8e8e93", width=2)
    for k, color in enumerate(["#ff5f57", "#febc2e", "#28c840"]):
        d.ellipse((dx + 16 + k * 24, dy + 14, dx + 30 + k * 24, dy + 28), fill=color)
    s.mark("the red close button at the top left of the dialog window", (dx + 14, dy + 12, dx + 32, dy + 30))
    s.text(dx + 40, dy + 56, "Do you want to save the changes?", 22, "#111111")
    s.text(dx + 40, dy + 92, "Your changes will be lost if you do not save them.", 15, "#555555")
    d.rectangle((dx + 40, dy + 138, dx + 62, dy + 160), fill="white", outline="#8e8e93", width=2)
    s.text(dx + 74, dy + 139, "Do not ask again", 16, "#111111")
    s.mark("the 'Do not ask again' checkbox in the dialog", (dx + 36, dy + 134, dx + 66, dy + 164))
    buttons = [("Don't Save", 150, "#ffffff", "#111111"), ("Cancel", 110, "#ffffff", "#111111"), ("Save", 110, "#0a84ff", "#ffffff")]
    right = dx + dw - 30
    for name, w, fill, ink in reversed(buttons):
        d.rounded_rectangle((right - w, dy + dh - 66, right, dy + dh - 24), radius=8, fill=fill, outline="#8e8e93")
        d.text((right - w // 2, dy + dh - 45), name, fill=ink, font=font(17), anchor="mm")
        s.mark(f"the {name} button in the dialog", (right - w, dy + dh - 66, right, dy + dh - 24))
        right -= w + 14
    d.rounded_rectangle((width // 2 - 190, height - 70, width // 2 + 190, height - 10), radius=16, fill="#d8d8e0")
    for k, (name, color) in enumerate([("Mail", "#1e90ff"), ("Calendar", "#ff453a"), ("Notes", "#ffd60a"), ("Photos", "#ff375f"), ("Terminal", "#222222")]):
        x0 = width // 2 - 170 + k * 72
        d.rounded_rectangle((x0, height - 62, x0 + 48, height - 14), radius=11, fill=color)
        d.text((x0 + 24, height - 38), name[0], fill="white" if name != "Notes" else "#222222", font=font(26), anchor="mm")
        s.mark(f"the {name} app icon in the dock at the bottom", (x0, height - 62, x0 + 48, height - 14))
    return s.image, s.targets


RENDERERS = {"editor": render_editor, "browser": render_browser, "desktop": render_desktop}
