"""Rendered forms and pages with known element boxes, and a small state machine for forms.

A `Form` follows the commands a model sends (click a field to focus it, type into it, tab to the next field, enter or a click
on the button submits once every field has text) and redraws itself, so a trajectory can show the screen after each step.
A `Page` is a static screen of coloured buttons and empty fields.
"""

import random
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

Box = tuple[int, int, int, int]

TITLES = ["Sign up", "Contact us", "Register", "Feedback", "Checkout", "Subscribe", "Request a quote", "New account", "Booking", "Support ticket"]
FIELD_LABELS = ["Name", "Email", "Phone", "City", "Company", "Address", "Message", "Subject", "Country"]
VALUES = {
    "Name": ["Alice", "Bob", "Carol", "David", "Emma", "Frank", "Grace", "Henry", "Iris", "Jack", "Kevin", "Laura"],
    "Email": ["alice", "bobby", "carol", "daniel", "emma", "frank", "grace", "henry"],
    "Phone": ["five five five", "seven seven", "nine nine"],
    "City": ["Paris", "Boston", "Tokyo", "Berlin", "Austin", "Denver", "Seattle", "Lisbon"],
    "Company": ["Acme", "Globex", "Initech", "Hooli", "Umbrella", "Stark"],
    "Address": ["Main Street", "Oak Avenue", "River Road", "Hill Lane"],
    "Message": ["hello", "thanks", "see you soon", "good morning"],
    "Subject": ["Question", "Feedback", "Invoice", "Hello"],
    "Country": ["France", "Japan", "Brazil", "Canada", "Spain"],
}
BUTTONS = ["Submit", "Send", "Save", "Register", "Continue", "Apply", "Confirm"]
DONE = ["Thank you! Form submitted.", "Done. We got it.", "Message sent.", "Saved successfully.", "All set, thank you."]
COLORS = {"blue": "#1f6feb", "gray": "#9aa0a6", "green": "#188038", "red": "#d93025", "orange": "#e8710a", "purple": "#8430ce"}
PAGE_BUTTONS = ["Submit", "Cancel", "OK", "Help", "Save", "Delete", "Next", "Back", "Send", "Apply", "Close", "Open"]
BACKGROUNDS = ["#f4f5f7", "#ffffff", "#eef2f7", "#f8f4ee", "#e8eaed"]


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.load_default(size=size)


def center(box: Box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


@dataclass
class Form:
    width: int
    height: int
    title: str
    background: str
    fields: list[tuple[str, Box]]
    button: tuple[str, Box, str]
    done_text: str
    focus: int | None = None
    values: list[str] = field(default_factory=list)
    submitted: bool = False

    @classmethod
    def random(cls, rng: random.Random, labels: list[str] | None = None) -> "Form":
        width, height = rng.choice([(1280, 720), (1280, 720), (1280, 800)])
        count = rng.choice([2, 2, 3])
        chosen = rng.sample(labels or FIELD_LABELS, count)
        x0 = rng.randint(90, 160)
        right = width - rng.randint(90, 160)
        top = rng.randint(150, 220)
        gap = rng.randint(120, 150) if count == 3 else rng.randint(140, 170)
        box_h = rng.randint(64, 88)
        fields = [(label, (x0, top + i * gap, right, top + i * gap + box_h)) for i, label in enumerate(chosen)]
        bw, bh = rng.randint(260, 400), rng.randint(90, 120)
        bx = rng.choice([x0, right - bw, (x0 + right - bw) // 2])
        by = fields[-1][1][3] + rng.randint(50, 90)
        color = rng.choice(["blue", "blue", "green", "orange", "purple"])
        form = cls(width, height, rng.choice(TITLES), rng.choice(BACKGROUNDS), fields, (rng.choice(BUTTONS), (bx, by, bx + bw, by + bh), color), rng.choice(DONE))
        form.values = [""] * count
        return form

    def clone(self) -> "Form":
        other = Form(self.width, self.height, self.title, self.background, self.fields, self.button, self.done_text, self.focus, list(self.values), self.submitted)
        return other

    def click_field(self, index: int) -> None:
        self.focus = index

    def type(self, text: str) -> None:
        if self.focus is not None:
            self.values[self.focus] += text

    def press(self, key: str) -> None:
        if key == "tab" and self.focus is not None and self.focus + 1 < len(self.fields):
            self.focus += 1
        elif key == "enter":
            self.submitted = all(self.values)

    def click_button(self) -> None:
        self.submitted = all(self.values)

    def render(self) -> Image.Image:
        if self.submitted:
            image = Image.new("RGB", (self.width, self.height), "#e6f4ea")
            ImageDraw.Draw(image).text((self.width / 2, self.height / 2), self.done_text, fill="#137333", font=font(52), anchor="mm")
            return image
        image = Image.new("RGB", (self.width, self.height), self.background)
        d = ImageDraw.Draw(image)
        d.text((self.fields[0][1][0], 60), self.title, fill="#202124", font=font(52))
        for i, (label, box) in enumerate(self.fields):
            focused = self.focus == i
            d.text((box[0], box[1] - 36), label, fill="#5f6368", font=font(26))
            d.rectangle(box, fill="white", outline="#1f6feb" if focused else "#bdc1c6", width=5 if focused else 2)
            d.text((box[0] + 20, (box[1] + box[3]) / 2), self.values[i] + ("|" if focused else ""), fill="#202124", font=font(38), anchor="lm")
        label, box, color = self.button
        d.rounded_rectangle(box, radius=18, fill=COLORS[color])
        d.text(center(box), label, fill="white", font=font(42), anchor="mm")
        return image


@dataclass
class Page:
    width: int
    height: int
    title: str
    background: str
    buttons: list[tuple[str, Box, str]]
    fields: list[tuple[str, Box]]

    @classmethod
    def random(cls, rng: random.Random) -> "Page":
        width, height = rng.choice([(1280, 720), (1280, 720), (1280, 800), (1920, 1080)])
        s = width / 1280
        labels = rng.sample(PAGE_BUTTONS, rng.choice([2, 3, 4]))
        colors = rng.sample(list(COLORS), len(labels))
        cells = [(i % 2, i // 2) for i in range(len(labels))]
        rng.shuffle(cells)
        buttons = []
        for label, color, (cx, cy) in zip(labels, colors, cells):
            w = int(rng.randint(130, 360) * s)
            h = int(rng.randint(50, 110) * s)
            x = int((120 + cx * 560 + rng.randint(-40, 80)) * s)
            y = int((430 + cy * 130 + rng.randint(-20, 30)) * s)
            buttons.append((label, (x, y, x + w, y + h), color))
        fields = []
        for i, label in enumerate(rng.sample(FIELD_LABELS, rng.choice([0, 1, 2]))):
            top = int((170 + i * 120) * s)
            fields.append((label, (int(120 * s), top, int(1160 * s), top + int(rng.randint(56, 80) * s))))
        return cls(width, height, rng.choice(TITLES), rng.choice(BACKGROUNDS), buttons, fields)

    def render(self) -> Image.Image:
        s = self.width / 1280
        image = Image.new("RGB", (self.width, self.height), self.background)
        d = ImageDraw.Draw(image)
        d.text((120 * s, 60 * s), self.title, fill="#202124", font=font(int(48 * s)))
        for label, box in self.fields:
            d.text((box[0], box[1] - 30 * s), label, fill="#5f6368", font=font(int(24 * s)))
            d.rectangle(box, fill="white", outline="#bdc1c6", width=2)
        for label, box, color in self.buttons:
            d.rounded_rectangle(box, radius=int(14 * s), fill=COLORS[color])
            d.text(center(box), label, fill="white", font=font(max(14, (box[3] - box[1]) // 3)), anchor="mm")
        return image
