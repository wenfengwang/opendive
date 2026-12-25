"""Lets an open vision model write one short thought before every action of an AgentNet task.

For each step the model sees the request, what was done so far with its own earlier thoughts, the next action, and the screen
before that action with a ring around the recorded point. Nothing that a closed model wrote is used.
"""

import json
import re
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image, ImageDraw

from sd_server.native.format import Codec, Reply

from public_data import rules
from public_data.actions import press
from public_data.sessions import THOUGHT, complete, listed, written

TRIES = 5
COMPUTER = {"Windows": "a Windows computer", "Darwin": "a Mac", "Ubuntu": "an Ubuntu computer"}
CLICKS = {("left", 1): "click", ("left", 2): "double-click", ("left", 3): "triple-click", ("right", 1): "right-click", ("middle", 1): "click with the middle button"}
GIVES_AWAY = re.compile(r"\bred (ring|circle|arrow)\b|\bthe ring\b|\btip of the arrow\b|\bmarked (place|spot|area|point|position|item|location)\b|\bpictures? \d|\bclose-up\b|\bcoordinates?\b", re.I)

ASK = """Someone works on {computer}. They were asked: {request}

{earlier}

The next action: {action}.

Picture 1 is the screen right before this action.{pictures}

Write what this person thinks right before the action: one short sentence that says what to do now and with which thing on the screen, for example "Open the Extensions menu." or "Type the new title."
- Start with a verb, and call the thing by the name written on it. If it has no name, say plainly what it is.
- If there are several things like it, say which one in words, for example "in the left sidebar" or "in the second row". Never give a position in numbers: no coordinates, no pixels, no percentages.
- Only if the reason would not be clear, begin with half a sentence about the screen, for example "The file is saved, so close the window."
- Say only what can be known before the action. Don't say what the later steps will be.
- Never mention the ring, the arrow or the pictures.
- At most {words} words.

Answer in JSON. "label": the text written on the thing the action is aimed at, copied exactly, or "" if there is none. "aim": what that thing is, in at most 10 words. "thought": the sentence."""

DONE = """Someone works on {computer}. They were asked: {request}

{earlier}

The task is done now. Picture 1 is the screen at this moment.{pictures}

Write what this person thinks now: one short sentence that says what on the screen shows that the task is done, for example "The file is saved, so the task is done."
- Name the thing on the screen that shows it. If the screen shows nothing about it, say what was done instead, for example "The settings are changed, so the task is done."
- Never mention the pictures.
- At most {words} words.

Answer in JSON. "label": the text on the screen that shows it, copied exactly, or "" if there is none. "aim": what shows that the task is done, in at most 10 words. "thought": the sentence."""

SHAPE = {
    "type": "object", "required": ["label", "aim", "thought"], "additionalProperties": False,
    "properties": {"label": {"type": "string", "maxLength": 80}, "aim": {"type": "string", "maxLength": 100}, "thought": {"type": "string", "maxLength": 160}},
}


def described(action: dict, system: str) -> str:
    match action["kind"]:
        case "click":
            return CLICKS.get((action["button"], action["count"]), "click") + " in the middle of the ring"
        case "drag":
            return "drag from the ring to the tip of the arrow"
        case "move":
            return "move the mouse pointer into the ring, without clicking"
        case "scroll":
            return "scroll " + (("right" if action["dx"] > 0 else "left") if action["dx"] else ("down" if action["dy"] > 0 else "up"))
        case "keys":
            return f"press {press(action['keys'], system)}"
        case "type":
            return f"type {json.dumps(action['text'][:300], ensure_ascii=False)}"
    raise ValueError(f"not an action: {action['kind']}")


def short(action: dict, system: str) -> str:
    return re.sub(r" (in the middle of|from|into) the ring.*", "", described(action, system))


def room(action: dict, system: str, codec: Codec) -> int:
    """How many tokens the thought before this action may have, without its two marks."""
    used = max(sum(len(span.ids) for span in codec.encode_reply(Reply(action=part))) for part in written(action, system, codec))
    return min(THOUGHT, codec.settings.max_output - used) - 2


def marked(image: Image.Image, places: list[tuple[float, float]], width: int, radius: int) -> Image.Image:
    """The picture at this width with a ring at the first place and an arrow to the second, if there is one."""
    image = image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)
    draw = ImageDraw.Draw(image)
    spots = [(x * image.width, y * image.height) for x, y in places]
    for colour, thickness, grow in (("white", 5, 1), ("red", 3, 0)):
        x, y = spots[0]
        draw.ellipse((x - radius - grow, y - radius - grow, x + radius + grow, y + radius + grow), outline=colour, width=thickness)
        if len(spots) > 1:
            (x, y), (to_x, to_y) = spots
            length = max(((to_x - x) ** 2 + (to_y - y) ** 2) ** 0.5, 1)
            along, up = (to_x - x) / length, (to_y - y) / length
            draw.line((x + along * min(radius, length / 2), y + up * min(radius, length / 2), to_x, to_y), fill=colour, width=thickness)
            for side in (1, -1):
                draw.line((to_x, to_y, to_x - 12 * along + 7 * side * up, to_y - 12 * up - 7 * side * along), fill=colour, width=thickness)
    return image


def near(image: Image.Image, places: list[tuple[float, float]]) -> tuple[Image.Image, list[tuple[float, float]]]:
    """The part of the picture around the places, and the places in it."""
    xs, ys = [x * image.width for x, _ in places], [y * image.height for _, y in places]
    width = min(image.width, max(0.24 * image.width, 1.5 * (max(xs) - min(xs)), 1.5 * (max(ys) - min(ys)) * 16 / 9))
    height = min(image.height, width * 9 / 16)
    left = min(max(0, (min(xs) + max(xs) - width) / 2), image.width - width)
    top = min(max(0, (min(ys) + max(ys) - height) / 2), image.height - height)
    return image.crop((round(left), round(top), round(left + width), round(top + height))), [((x - left) / width, (y - top) / height) for x, y in zip(xs, ys)]


def pictures(folder: Path, step: dict, other: str | None) -> list[Image.Image]:
    """The screen at this step, for an action with the mouse also a close-up, and `other` as the last one."""
    def opened(name: str, width: int) -> Image.Image:
        with Image.open(folder / "screens" / f"{Path(name).stem}.webp") as image:
            image = image.convert("RGB")
        width = min(width, image.width)
        return image.resize((width, round(image.height * width / image.width)), Image.LANCZOS)

    action = step["actions"][0]
    places = [action[key] for key in ("at", "from", "to") if action.get(key)]
    if places:
        whole = opened(step["image"], sys.maxsize)
        part, inside = near(whole, places)
        found = [marked(whole, places, min(1280, whole.width), 16), marked(part, inside, 672, 24)]
    else:
        found = [opened(step["image"], 1600)]
    return found + ([opened(other, 1024)] if other else [])


def beside(task: dict, index: int, after: bool) -> str | None:
    """The other screen to show: the one before the last action if the task is done, else the one after the action if `after` is set."""
    steps = task["steps"]
    if steps[index]["actions"][0]["kind"] == "finish":
        return steps[index - 1]["image"] if index else None
    return steps[index + 1]["image"] if after and index + 1 < len(steps) else None


def question(task: dict, index: int, thoughts: list[str], words: int, after: bool) -> str:
    action, other = task["steps"][index]["actions"][0], beside(task, index, after)
    done = [f"{number}. {thought} ({short(step['actions'][0], task['system'])})" for number, (thought, step) in enumerate(zip(thoughts, task["steps"]), 1)]
    parts = {
        "computer": COMPUTER[task["system"]], "request": json.dumps(" ".join(task["goal"].split()), ensure_ascii=False), "words": words,
        "earlier": "\n".join(["Done so far:", *done[-40:]]) if done else "Nothing has been done yet.",
    }
    if action["kind"] == "finish":
        return DONE.format(**parts, pictures=" Picture 2 is the screen before the last action, so you can see what has changed." if other else "")
    shown = " The red ring was drawn on it to show where. Picture 2 is a close-up of that place." if action.get("at") or action.get("from") else ""
    if other:
        shown += " The last picture is the screen right after the action. Use it only to understand what the action was aimed at."
    return ASK.format(**parts, action=described(action, task["system"]), pictures=shown)


def tidy(text: str) -> str:
    text = " ".join(text.split()).strip("\"“” ")
    return text[:1].upper() + text[1:] + ("" if text.endswith((".", "!", "?")) else ".") if text else ""


def fault(thought: str, limit: int, seen: str, codec: Codec) -> str | None:
    """What is wrong with a thought. `seen` is the text it may take numbers from."""
    if not any(map(str.isalpha, thought)):
        return "empty"
    if GIVES_AWAY.search(thought):
        return "speaks of the marks"
    if set(re.findall(r"\d+", thought)) - set(re.findall(r"\d+", seen)):
        return "a number from nowhere"
    try:
        return "too long" if len(codec.encode_reply(Reply(thought))[0].ids) - 2 > limit else None
    except ValueError as error:
        return str(error)


class Writer:
    def __init__(self, model: Path, memory: float):
        from vllm import LLM

        self.llm = LLM(str(model), gpu_memory_utilization=memory, max_model_len=8192, limit_mm_per_prompt={"image": 3}, max_num_seqs=256, seed=56,
                       attention_backend="FLASHINFER", mm_encoder_attn_backend="TORCH_SDPA")

    def __call__(self, asked: list[tuple[list[Image.Image], str]], temperature: float) -> list[dict | None]:
        from vllm import SamplingParams
        from vllm.sampling_params import StructuredOutputsParams

        chats = [[{"role": "user", "content": [*({"type": "image_pil", "image_pil": image} for image in images), {"type": "text", "text": text}]}] for images, text in asked]
        params = SamplingParams(temperature=temperature, top_p=0.9, max_tokens=120, structured_outputs=StructuredOutputsParams(json=SHAPE))
        answers = []
        for result in self.llm.chat(chats, params, use_tqdm=False, chat_template_kwargs={"enable_thinking": False}):
            try:
                answers.append(json.loads(result.outputs[0].text))
            except ValueError:
                answers.append(None)
        return answers


def write(root: Path, folder: Path, chosen: Iterable[Path], out: Path, writer: Writer, codec: Codec, after: bool, jobs: int):
    """Adds the thoughts of all chosen tasks to `out`, one step of every task at a time. Goes on where it stopped."""
    names = {row["id"] for path in chosen for row in listed(path)}
    tasks = [task for task, reasons in rules.kept("agentnet", root) if task["id"] in names and complete(task, reasons)]
    known: dict[str, list[str]] = {task["id"]: [] for task in tasks}
    for row in listed(out) if out.exists() else []:
        if row["id"] in known:
            known[row["id"]].append(row["thought"])
    with ThreadPoolExecutor(jobs) as pool, open(out, "a", encoding="utf-8") as sink:
        while waiting := [task for task in tasks if len(known[task["id"]]) < len(task["steps"])]:
            steps = [len(known[task["id"]]) for task in waiting]
            shown = [pool.submit(pictures, folder, task["steps"][index], beside(task, index, after)) for task, index in zip(waiting, steps)]
            actions = [task["steps"][index]["actions"][0] for task, index in zip(waiting, steps)]
            limits = [room(action, task["system"], codec) for action, task in zip(actions, waiting)]
            rows: list[dict | None] = [None] * len(waiting)
            for attempt in range(TRIES):
                left = [at for at, row in enumerate(rows) if row is None]
                asked = [
                    (shown[at].result(), question(waiting[at], steps[at], known[waiting[at]["id"]], max(4, round(limits[at] * 0.65) - attempt), after))
                    for at in left
                ]
                for at, answer in zip(left, writer(asked, 0.0 if not attempt else 0.7)):
                    answer = answer or {"label": "", "aim": "", "thought": ""}
                    thought = tidy(answer["thought"])
                    wrong = fault(thought, limits[at], " ".join([waiting[at]["goal"], actions[at].get("text", ""), answer["label"]]), codec)
                    if not wrong or attempt + 1 == TRIES:
                        rows[at] = {"id": waiting[at]["id"], "step": steps[at], **answer, "thought": thought, "tries": attempt + 1, "fault": wrong}
                if None not in rows:
                    break
            for row in rows:
                known[row["id"]].append(row["thought"])
                sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            sink.flush()
            print(f"{len(rows)} steps, asked again {sum(row['tries'] > 1 for row in rows)}, faults left {sum(bool(row['fault']) for row in rows)}", flush=True)
