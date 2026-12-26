"""Asks the untrained model where to click: one screenshot, one complete request, one answer.

    PYTHONPATH=tools:src python -m clicks.reference SESSIONS.jsonl ANSWERS.jsonl --model FOLDER [--form point] [--think] [--spoken]

ANSWERS.jsonl has the form that clicks.score writes, with the whole text of the answer in `said`. Sessions without a target are left out.
"""

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

import numpy as np

from sd_server.native.base import MODEL_ID, load_base
from sd_server.native.encoder import enlarge
from sd_server.native.session_file import Session, read, read_audio

from .layouts import last_unit, typed_text

TILES = 8
ENDS = ("<|im_end|>", "<|endoftext|>")
OPEN_THOUGHT = "<think>\n"
GRID = "whole numbers from 0 to 1000 across the entire image, and the top left corner is 0 0"
FORMS = {
    "click": 'Answer with the place as {"CLICK":[x,y]} and nothing else. x and y are ' + GRID + ".",
    "point": "Answer with the place as <point>x y</point> and nothing else. x and y are " + GRID + ".",
    "box": "Answer with the bounding box of what you click as <box>x1 y1 x2 y2</box> and nothing else. The values are " + GRID + ".",
}
PLACE = re.compile(r"(?:<box>|<point>|\[)[\s(\[]*(\d+(?:[\s,]+\d+)+)")


def question(session: Session, form: str, spoken: bool) -> str:
    said = "in the recording what to do." if spoken else f": {json.dumps(typed_text(session), ensure_ascii=False)}"
    return f"The user of this computer says{' ' if spoken else ''}{said}\nWhere do you click to do that? {FORMS[form]}"


def place(text: str) -> tuple[int, int] | None:
    """The point that an answer names, or the middle of its box. What the model thinks before that doesn't count."""
    _, closed, answer = text.rpartition("</think>")
    found = PLACE.search(answer) if closed or "<think>" not in answer else None
    values = [int(value) for value in re.findall(r"\d+", found[1])] if found else []
    if len(values) not in (2, 4) or max(values) > 1000:
        return None
    return (values[0], values[1]) if len(values) == 2 else ((values[0] + values[2]) // 2, (values[1] + values[3]) // 2)


class Reference:
    def __init__(self, weights: str):
        self.model, self.processor = load_base(weights)
        self.tokenizer = self.processor.tokenizer
        self.model.llm.lm_head.float().register_forward_pre_hook(lambda _, inputs: (inputs[0].float(),))

    def ask(self, sessions: list[Session], folder: Path, form: str, think: bool, spoken: bool, tokens: int) -> list[str]:
        import torch
        from PIL import Image

        slots = "<image>./</image>\n" + "<audio>./</audio>\n" * spoken
        prompts = [self.tokenizer.apply_chat_template(
            [{"role": "user", "content": slots + question(session, form, spoken)}], tokenize=False, add_generation_prompt=True, use_tts_template=spoken, enable_thinking=think,
        ) + OPEN_THOUGHT * think for session in sessions]
        rules = self.processor.image_processor
        screens = [[enlarge(Image.open(folder / session.units[0].screen).convert("RGB"), rules, TILES)] for session in sessions]
        sound = [[np.concatenate([*read_audio(session, folder)][:last_unit(session) + 1])] if spoken else [] for session in sessions]
        inputs = self.processor(prompts, screens, sound, [[0] if spoken else [] for _ in sessions], max_slice_nums=TILES, use_image_id=None,
                                stream_input=False, return_tensors="pt", max_length=8192).to(self.model.device)
        with torch.inference_mode():
            embeds, _ = self.model.get_vllm_embedding(inputs)
            if spoken:
                heard = self.model.get_audio_embedding(inputs, chunk_length=self.model.config.audio_chunk_length)
                for row, parts, places in zip(embeds, heard, inputs["audio_bounds"]):
                    for part, (start, end) in zip(parts, places, strict=True):
                        row[start:end] = part
            written = self.model.llm.generate(
                inputs_embeds=embeds, attention_mask=inputs["attention_mask"], pad_token_id=0, eos_token_id=self.tokenizer.convert_tokens_to_ids([*ENDS]),
                max_new_tokens=tokens, do_sample=False, num_beams=1, repetition_penalty=1.0, temperature=None, top_p=None, top_k=None)
        ends = "|".join(map(re.escape, ENDS))
        return [OPEN_THOUGHT * think + re.split(ends, self.tokenizer.decode(row, skip_special_tokens=False))[0] for row in written]


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m clicks.reference", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sessions", type=Path)
    parser.add_argument("answers", type=Path)
    parser.add_argument("--model", default=MODEL_ID, help="folder of the base model")
    parser.add_argument("--form", choices=FORMS, default="point", help="how the model is asked to write the place")
    parser.add_argument("--think", action="store_true")
    parser.add_argument("--spoken", action="store_true", help="the recording up to the end of the request instead of its text")
    parser.add_argument("--at-once", type=int, default=16)
    parser.add_argument("--tokens", type=int, help="longest answer. 64, or 2048 with a thought")
    args = parser.parse_args()

    asked = [session for session in read(args.sessions) if any("box" in unit.info for unit in session.units)]
    reference, began = Reference(args.model), time.monotonic()
    part = Path(f"{args.answers}.part")
    part.parent.mkdir(parents=True, exist_ok=True)
    with part.open("w", encoding="utf-8") as file:
        for k in range(0, len(asked), args.at_once):
            some = asked[k:k + args.at_once]
            texts = reference.ask(some, args.sessions.parent, args.form, args.think, args.spoken, args.tokens or (2048 if args.think else 64))
            for session, text in zip(some, texts):
                at = place(text)
                row: dict[str, Any] = {"id": session.id, "unit": last_unit(session) if at else None, "action": {"CLICK": [*at]} if at else None, "said": text}
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"{k + len(some)} of {len(asked)} after {time.monotonic() - began:.0f} s", flush=True)
    part.replace(args.answers)


if __name__ == "__main__":
    main()
