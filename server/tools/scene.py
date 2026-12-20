"""Synthetic test inputs: a rendered page with buttons, and speech from espeak-ng."""

import subprocess
import tempfile
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw, ImageFont


@dataclass(frozen=True)
class Button:
    label: str
    box: tuple[int, int, int, int]
    fill: str
    text_fill: str = "white"


def default_buttons(width: int, height: int) -> list[Button]:
    return [
        Button("Submit", (int(width * 0.55), int(height * 0.62), int(width * 0.90), int(height * 0.82)), "#1f6feb"),
        Button("Cancel", (int(width * 0.10), int(height * 0.62), int(width * 0.30), int(height * 0.72)), "#9aa0a6"),
    ]


def small_buttons(width: int, height: int) -> list[Button]:
    unit = height / 1080
    def box(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
        return (round(x * unit), round(y * unit), round((x + w) * unit), round((y + h) * unit))
    return [
        Button("OK", box(1500, 860, 110, 44), "#1f6feb"),
        Button("Help", box(500, 860, 110, 44), "#9aa0a6"),
    ]


LAYOUTS = {"default": default_buttons, "small": small_buttons}


def render_page(width: int = 1280, height: int = 720, buttons: list[Button] | None = None, title: str = "Contact form") -> Image.Image:
    image = Image.new("RGB", (width, height), "#f4f5f7")
    draw = ImageDraw.Draw(image)
    draw.text((width * 0.08, height * 0.08), title, fill="#202124", font=ImageFont.load_default(size=height // 14))
    for row, label in enumerate(["Name", "Email"]):
        top = height * (0.28 + 0.15 * row)
        draw.text((width * 0.10, top - height * 0.05), label, fill="#5f6368", font=ImageFont.load_default(size=height // 30))
        draw.rectangle((width * 0.10, top, width * 0.90, top + height * 0.08), fill="white", outline="#bdc1c6", width=2)
    for button in buttons or default_buttons(width, height):
        draw.rounded_rectangle(button.box, radius=height // 40, fill=button.fill)
        font = ImageFont.load_default(size=(button.box[3] - button.box[1]) // 3)
        draw.text(((button.box[0] + button.box[2]) / 2, (button.box[1] + button.box[3]) / 2), button.label, fill=button.text_fill, font=font, anchor="mm")
    return image


def button_center_grid(button: Button, width: int, height: int) -> tuple[float, float]:
    return ((button.box[0] + button.box[2]) / 2 / width * 1000, (button.box[1] + button.box[3]) / 2 / height * 1000)


def load_audio(path: str, sample_rate: int = 16_000) -> np.ndarray:
    """Mono float32 samples of an audio file."""
    import av

    container = av.open(path)
    resampler = av.AudioResampler(format="flt", layout="mono", rate=sample_rate)
    chunks = []
    for frame in container.decode(audio=0):
        for resampled in resampler.resample(frame):
            chunks.append(resampled.to_ndarray().reshape(-1))
    container.close()
    return np.concatenate(chunks).astype(np.float32)


def speak(text: str, sample_rate: int = 16_000, voice: str = "en-us", speed: int = 150) -> np.ndarray:
    """Mono float32 speech. Needs the espeak-ng binary."""
    with tempfile.NamedTemporaryFile(suffix=".wav") as out:
        subprocess.run(["espeak-ng", "-v", voice, "-s", str(speed), "-w", out.name, text], check=True)
        return load_audio(out.name, sample_rate)
