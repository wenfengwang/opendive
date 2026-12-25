"""Draws one review card per sampled step, task or box, for a judge that looks at images."""

import json
import textwrap
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

WIDTH, HEIGHT, SIDE = 800, 500, 480
RED, GREEN = (255, 0, 60), (0, 170, 60)


def words(action: dict) -> str:
    kind, spot = action["kind"], action.get("at")
    where = f" at {spot[0]:.3f}, {spot[1]:.3f}" if spot else ""
    held = f" holding {'+'.join(action['hold'])}" if action.get("hold") else ""
    if kind == "click":
        return f"{action['button']} click x{action['count']}{where}{held}"
    if kind == "drag":
        start, end = action["from"], action["to"]
        return f"{action['button']} drag from {start[0]:.3f}, {start[1]:.3f} to {end[0]:.3f}, {end[1]:.3f}{held}" if start else "drag from an unknown place"
    if kind == "scroll":
        return f"scroll right {action['dx']} down {action['dy']}{where}{held}"
    if kind == "keys":
        return f"press {'+'.join(action['keys'])} x{action['times']}"
    return {"type": f"type {action.get('text')!r}", "finish": f"finish: {action.get('status')}"}.get(kind, kind + where)


def said(step: dict) -> str:
    return "; ".join(words(action) for action in step["actions"]) if step["actions"] else "unreadable"


def spots(step: dict) -> list[tuple[list[float], tuple[int, int, int]]]:
    found = []
    for action in step["actions"] or []:
        found += [(action[key], color) for key, color in (("at", RED), ("from", GREEN), ("to", RED)) if action.get(key)]
    return found


def ring(draw: ImageDraw.ImageDraw, x: float, y: float, color, radius: int = 14):
    for grow, paint in ((2, (255, 255, 255)), (0, color)):
        draw.ellipse([x - radius - grow, y - radius - grow, x + radius + grow, y + radius + grow], outline=paint, width=3)
    draw.point([x, y], fill=color)


def fit(image: Image.Image, width: int = WIDTH, height: int = HEIGHT) -> Image.Image:
    scale = min(width / image.width, height / image.height)
    return image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)


def marked(image: Image.Image, step: dict, width: int = WIDTH, height: int = HEIGHT) -> Image.Image:
    full, marks = fit(image, width, height), spots(step)
    pen = ImageDraw.Draw(full)
    if len(marks) > 1:
        pen.line([(point[0] * full.width, point[1] * full.height) for point, _ in marks[:2]], fill=RED, width=2)
    for point, color in marks:
        ring(pen, point[0] * full.width, point[1] * full.height, color, 9)
    return full


def crop(image: Image.Image, spot: list[float], color, mark: bool) -> Image.Image:
    unit = max(1.0, image.width / 1920)
    half = SIDE * unit / 2
    x, y = spot[0] * image.width, spot[1] * image.height
    left, top = min(max(x - half, 0), max(image.width - 2 * half, 0)), min(max(y - half, 0), max(image.height - 2 * half, 0))
    view = image.crop((round(left), round(top), round(left + 2 * half), round(top + 2 * half))).resize((SIDE, SIDE), Image.LANCZOS)
    if mark:
        ring(ImageDraw.Draw(view), (x - left) / unit, (y - top) / unit, color)
    return view


def step_card(item: dict, images: Path) -> Image.Image:
    before = Image.open(images / item["image"]).convert("RGB")
    after = Image.open(images / item["after"]).convert("RGB") if item["after"] else None
    marks = spots(item)
    focus = marks or [(point, None) for past in reversed(item["earlier"]) for point, _ in reversed(spots(past))][:1]
    panes = [[marked(before, item)]]
    if after:
        panes.append([fit(after)])
    if focus:
        panes[0] += [crop(before, point, color, color is not None) for point, color in focus[:2]]
        if after:
            panes[1] += [crop(after, point, color, False) for point, color in focus[:2]]
    return stack(panes, f"#{item['n']}")


def box_card(items: list[dict], images: Path) -> Image.Image:
    """A few labelled boxes, each on its whole screen and again close up."""
    rows = []
    for item in items:
        image = Image.open(images / item["image"]).convert("RGB")
        left, top, right, bottom = (value * side for value, side in zip(item["box"], image.size * 2))
        edge = max(right - left, bottom - top, 120) * 0.75
        x, y = (left + right) / 2, (top + bottom) / 2
        panes = []
        for area, width in (((0, 0, *image.size), WIDTH), ((x - edge, y - edge, x + edge, y + edge), SIDE)):
            view = fit(image.crop(tuple(map(round, area))), width, SIDE)
            scale = view.width / (area[2] - area[0])
            corners = [(left - area[0]) * scale - 2, (top - area[1]) * scale - 2, (right - area[0]) * scale + 2, (bottom - area[1]) * scale + 2]
            ImageDraw.Draw(view).rectangle(corners, outline=RED, width=2)
            panes.append(view)
        rows.append([titled(panes[0], f"{item['n']} {item['part']} {image.width}x{image.height}"), titled(panes[1], item["text"])])
    return stack(rows, "")


def titled(pane: Image.Image, title: str) -> Image.Image:
    sheet = Image.new("RGB", (pane.width, pane.height + 16), (40, 40, 40))
    ImageDraw.Draw(sheet).text((4, 1), title, fill=(255, 255, 0), font=ImageFont.load_default(12))
    sheet.paste(pane, (0, 16))
    return sheet


def task_sheet(task: dict, images: Path, small: int = 12) -> Image.Image:
    """The last two screens of a task, above earlier screens spread evenly over it."""
    steps = task["steps"]
    if steps[-1]["after"]:
        steps = [*steps, {"image": steps[-1]["after"], "actions": [{"kind": "the end"}]}]
    last = range(max(0, len(steps) - 2), len(steps))
    count = min(small, last.start)
    early = sorted({round(index * (last.start - 1) / max(1, count - 1)) for index in range(count)})

    def pane(index: int, width: int, height: int) -> Image.Image:
        image = Image.open(images / steps[index]["image"]).convert("RGB")
        return titled(marked(image, steps[index], width, height), f"{index + 1} {said(steps[index])}"[: width // 7])

    rows = [[pane(index, WIDTH, HEIGHT) for index in last]]
    rows += [[pane(index, WIDTH // 2 - 3, HEIGHT // 2) for index in early[at : at + 4]] for at in range(0, len(early), 4)]
    return stack(rows, f"task {task['n']}")


def stack(rows: list[list[Image.Image]], title: str) -> Image.Image:
    gap = 6
    sheet = Image.new("RGB", (max(sum(pane.width + gap for pane in row) for row in rows), sum(max(pane.height for pane in row) + gap for row in rows) + 18), (90, 90, 90))
    ImageDraw.Draw(sheet).text((4, 2), title, fill=(255, 255, 255), font=ImageFont.load_default(14))
    y = 18
    for row in rows:
        x = 0
        for pane in row:
            sheet.paste(pane, (x, y))
            x += pane.width + gap
        y += max(pane.height for pane in row) + gap
    return sheet


def step_text(item: dict) -> str:
    earlier = [f"    {step.get('say') or ''} [{said(step)}]"[:260] for step in item["earlier"]]
    lines = [f"#{item['n']} step {item['step'] + 1} of {item['of']} | {', '.join(item['apps'])} | GOAL: {textwrap.shorten(item['goal'], 700)}", "  earlier:", *earlier]
    return "\n".join([*lines, f"  NOW: {item.get('say') or ''} [{said(item)}]"[:900]])


def task_text(task: dict) -> str:
    lines = [f"task {task['n']} | {', '.join(task['apps'])} | GOAL: {task['goal']}"]
    return "\n".join(lines + [f"  {index} {step.get('say') or ''} [{said(step)}]"[:300] for index, step in enumerate(task["steps"], 1)])


def box_text(item: dict) -> str:
    return f"#{item['n']} {item['part']} {item['text']!r} {item['box']} {item['image']}"


def draw(job: tuple):
    paint, item, images, target = job
    paint(item, images).save(target)


def write(images: Path, out: Path, jobs: int):
    def rows(name: str, text) -> list[dict]:
        found = [json.loads(line) for line in open(out / name, encoding="utf-8")]
        (out / "cards" / name).with_suffix(".txt").write_text("\n".join(map(text, found)), encoding="utf-8")
        return found

    (out / "cards").mkdir(exist_ok=True)
    if (out / "whole.jsonl").exists():
        work = [(step_card, item, f"step-{item['n']:03d}") for item in rows("items.jsonl", step_text)]
        work += [(task_sheet, task, f"task-{task['n']:03d}") for task in rows("whole.jsonl", task_text)]
    else:
        boxes = rows("items.jsonl", box_text)
        work = [(box_card, boxes[at : at + 4], f"box-{at + 1:03d}") for at in range(0, len(boxes), 4)]
    with ProcessPoolExecutor(jobs) as pool:
        list(pool.map(draw, [(paint, item, images, out / "cards" / f"{name}.png") for paint, item, name in work]))
