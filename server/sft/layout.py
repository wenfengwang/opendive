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
