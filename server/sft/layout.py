"""The token layout of one duplex unit and how a sample is cut into units.

Per unit the model reads `<unit>`, one `<image>` block per frame slice, and the unit's audio embedding, then writes either
`<|listen|>` or `<|speak|>` followed by text, `<|turn_eos|>` when the command is complete and `<|chunk_eos|>`, and the
runtime appends `</unit>`. Training replays exactly this order with the vision and audio embeddings the model produced
through its own streaming path.
"""

import math

import numpy as np

UNIT_SECONDS = 1.0
SAMPLE_RATE = 16000
TAIL_UNITS = 2
RESPONSE_MARGIN_S = 0.15


def command_ids(tokenizer, command: str) -> list[int]:
    ids = tokenizer.encode(" " + command, add_special_tokens=False)
    return [tokenizer.convert_tokens_to_ids("<|speak|>"), *ids, tokenizer.convert_tokens_to_ids("<|turn_eos|>"), tokenizer.convert_tokens_to_ids("<|chunk_eos|>")]


def timeline(speech: np.ndarray | None, lead_s: float) -> tuple[np.ndarray, int]:
    """Audio of the whole sample and the index of the unit in which the model answers (the last one if it never does)."""
    if speech is None or len(speech) == 0:
        return np.zeros(int(6 * SAMPLE_RATE), np.float32), -1
    end_s = lead_s + len(speech) / SAMPLE_RATE
    answer = math.ceil(end_s + RESPONSE_MARGIN_S) - 1
    units = answer + 1 + TAIL_UNITS
    audio = np.zeros(units * SAMPLE_RATE, np.float32)
    start = int(lead_s * SAMPLE_RATE)
    audio[start:start + len(speech)] = speech
    return audio, answer


def unit_targets(tokenizer, command: str, n_units: int, answer: int) -> list[list[int]]:
    listen = [tokenizer.convert_tokens_to_ids("<|listen|>")]
    return [command_ids(tokenizer, command) if (u == answer and command) else listen for u in range(n_units)]


CHUNK_TEXT_TOKENS = 18
FINAL_CHUNK_TEXT_TOKENS = 17


def command_chunks(tokenizer, command: str) -> list[list[int]]:
    """Per unit token ids the model writes for one turn: `<|speak|>`, up to 18 text tokens and `<|chunk_eos|>`; the last unit holds
    at most 17 text tokens, `<|turn_eos|>` and `<|chunk_eos|>`."""
    speak = tokenizer.convert_tokens_to_ids("<|speak|>")
    chunk_eos = tokenizer.convert_tokens_to_ids("<|chunk_eos|>")
    turn_eos = tokenizer.convert_tokens_to_ids("<|turn_eos|>")
    ids = tokenizer.encode(" " + command, add_special_tokens=False)
    chunks = []
    while len(ids) > FINAL_CHUNK_TEXT_TOKENS:
        take = CHUNK_TEXT_TOKENS if len(ids) - CHUNK_TEXT_TOKENS >= 1 else len(ids) - 1
        chunks.append([speak, *ids[:take], chunk_eos])
        ids = ids[take:]
    chunks.append([speak, *ids, turn_eos, chunk_eos])
    return chunks


def compile_units(tokenizer, ops: list[dict], durations: dict[str, float], rng_seed: int = 0) -> dict:
    """Turns a trajectory (ops in time order) into per-unit plans.

    ops: silence {s}; say {key}; pause {s}; frame {index}; listen {n}; note {text} (text the next unit carries);
    respond {command, frame?, stop_after?} (the model answers in the unit containing the end of the last speech, one unit per chunk).
    Returns speech placements, the unit count and per unit frame index, text and target ids.
    """
    listen_ids = [tokenizer.convert_tokens_to_ids("<|listen|>")]
    t = 0.0
    units: list[dict] = []
    placements: list[tuple[str, float]] = []
    frame = 0
    pending: list[str] = []

    def emit(target: list[int]) -> None:
        text = "".join(pending) if pending else None
        pending.clear()
        units.append({"frame": frame, "text": text, "target": target})

    for op in ops:
        kind = op["op"]
        if kind == "silence" or kind == "pause":
            t += op["s"]
        elif kind == "say":
            placements.append((op["key"], t))
            t += durations[op["key"]]
        elif kind == "frame":
            frame = op["index"]
        elif kind == "note":
            pending.append(op["text"])
        elif kind == "listen":
            for _ in range(op["n"]):
                emit(listen_ids)
            t = max(t, len(units))
        elif kind == "respond":
            answer = max(math.ceil(t + RESPONSE_MARGIN_S) - 1, len(units))
            while len(units) < answer:
                emit(listen_ids)
            chunks = command_chunks(tokenizer, op["command"])
            if op.get("stop_after") is not None:
                chunks = chunks[: min(op["stop_after"], len(chunks) - 1)]
            for i, chunk in enumerate(chunks):
                if i == 0 and "frame" in op:
                    frame = op["frame"]
                emit(chunk)
            t = max(t, len(units))
    while len(units) < math.ceil(t):
        emit(listen_ids)
    return {"placements": placements, "units": units}


def timeline_audio(compiled: dict, waves: dict[str, np.ndarray]) -> tuple[np.ndarray, int]:
    n_units = len(compiled["units"])
    audio = np.zeros(n_units * SAMPLE_RATE, np.float32)
    for key, start in compiled["placements"]:
        wave = waves[key]
        begin = int(start * SAMPLE_RATE)
        end = min(len(audio), begin + len(wave))
        if end > begin:
            audio[begin:end] = wave[: end - begin]
    return audio, n_units
