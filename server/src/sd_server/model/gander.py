"""Gander (a MiniCPM-o 4.5 fine-tune with listen/speak/interrupt/tool-call control tokens) as a `StreamingBackend`.

The model comes from `Gander-Omni/Gander` (`thinker/`) and is driven through `mcpmft.infer.online.OnlineRunner` of
https://github.com/Omni-Interaction-Gander/Omni-Interaction-Agent; `repo` is the root of that checkout.
`mode="tools"` registers the command verbs as native tool schemas and turns each `<tool_call>` into a command line;
`mode="text"` uses a plain system prompt and passes the model's speak text through.
Text input waits until the model's turn has ended, as in `MiniCPMBackend`.
"""

import sys
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .backend import BackendEvent, Listening, Text, TurnEnd

INTERRUPTED = "[Interrupted: the user took control. Your unfinished commands were dropped.]"

TOOLS: list[dict[str, Any]] = [
    {"name": "click", "description": "Left click at X,Y on the 0..1000 grid over the screen picture (0,0 top left).",
     "parameters": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}},
    {"name": "double_click", "description": "Double click at X,Y on the 0..1000 grid.",
     "parameters": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}},
    {"name": "right_click", "description": "Right click at X,Y on the 0..1000 grid.",
     "parameters": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}}, "required": ["x", "y"]}},
    {"name": "scroll", "description": "Scroll the page; positive dy scrolls down.",
     "parameters": {"type": "object", "properties": {"dy": {"type": "integer"}}, "required": ["dy"]}},
    {"name": "type_text", "description": "Type text on the keyboard.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "press_key", "description": "Press one key such as enter, tab, escape.",
     "parameters": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}},
]

TOOLS_PROMPT_SUFFIX = """

# Computer control

You also control the user's computer. Every second you receive a picture of the screen and the user's voice. When the user asks you to act on the screen, call the matching tool at once instead of speaking. Coordinates are X,Y on a 0..1000 grid over the picture: 0,0 is the top left and 1000,1000 the bottom right. Do not call tools when the user is not asking for anything."""


def tool_call_line(call: dict[str, Any]) -> str:
    name, args = call["name"], call.get("arguments") or {}
    if name == "click":
        return f"click {args['x']},{args['y']}\n"
    if name == "double_click":
        return f"double {args['x']},{args['y']}\n"
    if name == "right_click":
        return f"rclick {args['x']},{args['y']}\n"
    if name == "scroll":
        return f"scroll {args['dy']}\n"
    if name == "type_text":
        return f'type "{args["text"]}"\n'
    if name == "press_key":
        return f"press {args['key']}\n"
    return ""


class GanderBackend:
    def __init__(
        self,
        thinker: str,
        base_model: str,
        repo: str,
        *,
        mode: str = "tools",
        device: str = "cuda",
        decode_mode: str = "sampling",
        temperature: float = 0.7,
        max_new_tool_tokens: int = 96,
    ):
        sys.path.insert(0, str(Path(repo) / "minicpm_ft"))
        import torch
        from mcpmft.args import ModelArguments
        from mcpmft.infer.common import load_for_infer
        from mcpmft.infer.online import DuplexParams, OnlineRunner
        from mcpmft.prompts import GANDER_DUPLEX_SYSTEM_PROMPT
        from mcpmft.tool_protocol import normalize_tool_schema

        args = ModelArguments(
            model_name_or_path=base_model, processor_name_or_path=base_model, init_tts=False,
            device_map=device, attn_implementation="sdpa",
        )
        bundle = load_for_infer(args, checkpoint=thinker, init_token2wav=False, load_processor=False)
        params = DuplexParams(
            speak_text_tokens_per_unit=8, max_new_speak_tokens_per_chunk=11, max_new_tool_tokens=max_new_tool_tokens,
            decode_mode=decode_mode, temperature=temperature, generate_audio=False, sliding_window_mode="off",
        )
        self._torch = torch
        self.runner = OnlineRunner(bundle, params)
        self.mode = mode
        self.temperature = temperature
        self.decode_mode = decode_mode
        self.tools = [normalize_tool_schema(t) for t in TOOLS] if mode == "tools" else []
        self.base_prompt = GANDER_DUPLEX_SYSTEM_PROMPT
        self.last_prefill: dict[str, Any] = {}
        self.last_generate: dict[str, Any] = {}
        self.trace: list[dict[str, Any]] = []
        self._texts: list[str] = []
        self._interrupted = False
        self._snapshots: dict[str, Any] = {}

    @property
    def duplex(self):
        return self.runner.duplex

    def reset(self, system_prompt: str) -> None:
        self._texts.clear()
        self.trace.clear()
        self._interrupted = False
        prompt = self.base_prompt + TOOLS_PROMPT_SUFFIX if self.mode == "tools" else system_prompt
        snapshot = self._snapshots.get(prompt)
        if snapshot is not None:
            self.runner.restore_prefix_snapshot(snapshot)
            return
        self.runner.prepare(system_prompt=prompt, tools=self.tools or None)
        self._snapshots[prompt] = self.runner.capture_prefix_snapshot()

    def add_text(self, text: str) -> None:
        self._texts.append(text)

    def prefill(self, audio: np.ndarray | None, frame: Image.Image | None, t: float) -> None:
        if self._interrupted:
            self._interrupted = False
            self.duplex.current_turn_ended = True
            self._texts.insert(0, INTERRUPTED)
        texts = []
        if self.duplex.current_turn_ended:
            texts, self._texts = self._texts, []
        self.last_prefill = self.duplex.streaming_prefill(
            audio_waveform=audio, frame_list=[frame] if frame is not None else None,
            text_list=texts or None, max_slice_nums=1, batch_vision_feed=False,
        )
        self._torch.cuda.synchronize()

    def generate(self) -> Iterator[BackendEvent]:
        started = time.perf_counter()
        before = len(self.duplex.total_ids)
        result = self.runner.streaming_generate(
            max_new_speak_tokens_per_chunk=self.runner.params.max_new_speak_tokens_per_chunk,
            decode_mode=self.decode_mode, temperature=self.temperature,
            top_p=self.runner.params.top_p, top_k=self.runner.params.top_k,
        )
        self._torch.cuda.synchronize()
        tokens = self.duplex.tokenizer.convert_ids_to_tokens(self.duplex.total_ids[before:])
        wall_ms = (time.perf_counter() - started) * 1000
        self.last_generate = {"wall_ms": wall_ms, "tokens": tokens, "tool_calls": result.get("tool_calls"), "tool_error": result.get("tool_error"), "raw_tool_text": result.get("raw_tool_text")}
        self.trace.append({"tokens": tokens, "listen": result["is_listen"], "tool": bool(result.get("is_tool_call")), "calls": result.get("tool_calls"), "text": result.get("text"), "wall_ms": wall_ms})
        if result.get("is_tool_call"):
            for call in result.get("tool_calls") or []:
                yield Text(tool_call_line(call))
            yield TurnEnd()
            return
        if result["is_listen"]:
            yield Listening()
            return
        if result["text"]:
            yield Text(result["text"])
        if result["end_of_turn"]:
            yield TurnEnd()

    def interrupt(self) -> None:
        self._interrupted = True
