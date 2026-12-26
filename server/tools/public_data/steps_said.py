"""Has an open vision model say in words what was clicked at each step of a recorded task."""

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from public_data.second_reader import Ask, text, thing
from public_data.thoughts import COMPUTER, marked, near, short

WIDTH, DRAG_WIDTH, LAST = 512, 768, 1024
SHEETS, PER_SHEET, MOST = 7, 6, 70

ASK = """Someone did something on {computer}. You see every step they took, in order. For steps with the mouse there is a close-up of the screen right before the step, with the number of the step in its corner, a red ring around the place, and for a drag an arrow to where it ends. The last picture is the whole screen at the end.

Say for each of the {count} steps with the mouse what was clicked or dragged, in at most 12 words. Copy the name that is written on the thing exactly, for example: click "End meeting for all", tick "Allow multiple answers", choose "Georgia" as the font, drag the picture to the right of the title. If there is nothing to read, say plainly what is there, for example: click the bold button, click into cell B7, click an empty part of the page. Don't guess and don't say why.

Steps without a close-up, like typing or scrolling, are only listed so that you can follow. Say nothing about them.

Answer in JSON with one entry for each close-up, under the number of its step: {labels}.

{steps}"""

DRAG = """Someone used the mouse on {computer}: button down at the start of the red arrow, moved along it, and let go at its end. The first picture is that part of the screen right before, with the arrow. The second picture is the same part right after, without the arrow. Compare the two pictures.

What did this drag do?
- "selected": it marked text, cells, files or other things: afterwards they are highlighted or have a frame around them, and everything is still in its place
- "moved": something is now in another place
- "resized": something has another size
- "drew": something new was drawn or inserted
- "value": a slider, a scroll bar or another control has changed
- "nothing": there is no difference that comes from it
- "can't tell": the pictures don't show it
First write in "after" what is different in the second picture, in one sentence. Answer in JSON."""
DID = ["selected", "moved", "resized", "drew", "value", "nothing", "can't tell"]
DELETES = (["ctrl", "u"], ["ctrl", "c"], ["ctrl", "a"], ["cmd", "a"])


def said(ask: Ask, folder: Path, task: dict) -> list[str] | None:
    """What was done at each step, without repeating a line. None if the task has more than MOST places to look at or the model gives no answer.

    What was mistyped and deleted at once is left out, and a drag that only selects something says so."""
    steps = [(step["image"], step["actions"][0]) for step in task["steps"] if step["actions"][0]["kind"] != "finish"]
    lines = [short(action, task["system"]) for _, action in steps]
    mouse = [index for index, (_, action) in enumerate(steps) if action["kind"] in ("click", "drag")]
    if len(mouse) > MOST:
        return None
    if mouse:
        labels = [f"Step {index + 1}" for index in mouse]
        tiles = [close_up(opened(folder, steps[index][0]), steps[index][1], label) for index, label in zip(mouse, labels)]
        listed = "\n".join(f"Step {number}: {line}" for number, line in enumerate(lines, 1))
        question = ASK.format(computer=COMPUTER[task["system"]], count=len(mouse), labels=", ".join(labels), steps=listed)
        last = opened(folder, task["steps"][-1]["image"])
        last.thumbnail((LAST, LAST))
        # A plain list makes the model write entries for the other steps, too, and then every later entry belongs to another step.
        found = ask([*sheets(tiles), last], question, thing(**dict.fromkeys(labels, text(140))), tokens=60 * len(mouse) + 100)
        if any(label not in found for label in labels):
            return None
        for index, label in zip(mouse, labels):
            selects = steps[index][1]["kind"] == "drag" and dragged(ask, folder, task, index) == "selected"
            lines[index] = found[label] + " (only selects it, nothing moves)" * selects
    slips = mistyped([action for _, action in steps])
    lines = [line for index, line in enumerate(lines) if index not in slips]
    return [line for index, line in enumerate(lines) if index == 0 or line != lines[index - 1]]


def dragged(ask: Ask, folder: Path, task: dict, index: int) -> str:
    """What a drag did, by the same part of the screen before and after it. A picture from before can't tell moving text from selecting it."""
    action = task["steps"][index]["actions"][0]
    before, after = (near(opened(folder, task["steps"][place]["image"]), [action["from"], action["to"]]) for place in (index, index + 1))
    plain = after[0].resize((DRAG_WIDTH, round(after[0].height * DRAG_WIDTH / after[0].width)), Image.LANCZOS)
    shape = thing(after=text(300), did={"enum": DID})
    return ask([marked(*before, DRAG_WIDTH, 5), plain], DRAG.format(computer=COMPUTER[task["system"]]), shape, tokens=250).get("did", "can't tell")


def typed(task: dict) -> list[str]:
    """What was typed, without what was mistyped and deleted at once."""
    actions = [step["actions"][0] for step in task["steps"]]
    slips = mistyped(actions)
    return [action["text"] for index, action in enumerate(actions) if action["kind"] == "type" and index not in slips]


def mistyped(actions: list[dict]) -> set[int]:
    """Where a text was typed, deleted with one shortcut and typed anew: the places of the first text and of the shortcut."""
    found = zip(range(len(actions)), actions, actions[1:], actions[2:])
    return {place for index, first, then, last in found if first["kind"] == last["kind"] == "type" and then.get("keys") in DELETES for place in (index, index + 1)}


def opened(folder: Path, name: str) -> Image.Image:
    with Image.open(folder / "screens" / f"{Path(name).stem}.webp") as image:
        return image.convert("RGB")


def close_up(image: Image.Image, action: dict, label: str) -> Image.Image:
    part = marked(*near(image, [action[key] for key in ("at", "from", "to") if action.get(key)]), WIDTH, 18)
    draw = ImageDraw.Draw(part)
    draw.rectangle((0, 0, 13 * len(label), 26), fill="black")
    draw.text((6, 2), label, fill="yellow", font=ImageFont.load_default(20))
    return part


def sheets(tiles: list[Image.Image]) -> list[Image.Image]:
    """The close-ups in two columns, on no more pictures than the server takes with the last screen."""
    size = max(PER_SHEET, 2 * -(-len(tiles) // (2 * SHEETS)))
    pages = []
    for part in (tiles[start : start + size] for start in range(0, len(tiles), size)):
        height = max(tile.height for tile in part) + 8
        page = Image.new("RGB", (2 * WIDTH + 8, height * -(-len(part) // 2) - 8), "white")
        for index, tile in enumerate(part):
            page.paste(tile, (index % 2 * (WIDTH + 8), index // 2 * height))
        pages.append(page)
    return pages
