"""Offline, clocked replay. Decisions see one Step, never the scenario or its annotation."""

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "src")]

import numpy as np
from PIL import ImageFont

from native_probe import CLIPS, RECTS, SAMPLES, digest, mention, recording, screen
from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.native.backend import NativeBackend
from sd_server.native.base import REVISION
from sd_server.native.layout import Block, Step, WAIT, check_target
from sd_server.native.minicpm_encoder import LayoutConfig

PERIOD = 0.2


@dataclass
class Observation:
    image: Block | None
    audio: Block
    results: tuple[str, ...]
    answer: Block | None = None


def length(blocks):
    return sum(len(block.ids) for block in blocks)


class Journal:
    """Only observations and accepted outputs are durable. The readout suffix is speculative."""

    def __init__(self, enc, mode):
        if mode not in ("segments", "flat"):
            raise ValueError(mode)
        self.enc = enc
        self.flat = mode == "flat"
        self.rows = []
        self.used = 0
        self.start = tuple(enc.tokenizer.encode(enc.tokenizer.audio_start, add_special_tokens=False))
        self.end = tuple(enc.tokenizer.encode(enc.tokenizer.audio_end, add_special_tokens=False))
        empty, _ = enc.audio(np.empty(0, np.float32))
        self.reply = empty[len(self.start + self.end):]
        self.readout = (self.end if self.flat else ()) + self.reply
        self.pending = False

    def _render(self, i):
        row = self.rows[i]
        first = i == 0
        continuing = not first and self.rows[i - 1].answer is None
        blocks = []
        if first:
            blocks.append(Block("header", self.enc.header))
        boundary = not continuing or bool(row.results) or row.image is not None
        if continuing and boundary and self.flat:
            blocks.append(Block("audio", self.end))
        if not continuing or row.results:
            close = self.enc.end if continuing else ()
            blocks.append(Block("results", close + self.enc.results(row.results)))
        if row.image is not None:
            blocks.append(row.image)
        left = self.start if boundary or not self.flat else ()
        right = () if self.flat else self.end
        spans = tuple((offset + len(left), vectors) for offset, vectors in row.audio.payload)
        blocks.append(Block("audio", left + row.audio.ids + right, spans))
        if row.answer is not None:
            blocks.append(row.answer)
        return tuple(blocks)

    def blocks(self):
        return tuple(b for i in range(len(self.rows)) for b in self._render(i))

    def observe(self, step):
        if self.pending:
            raise RuntimeError("unfinished decision")
        image = None if step.frame is None else Block("image", *self.enc.image(step.frame))
        ids, spans = self.enc.audio(step.audio)
        tail = self.end + self.reply
        if ids[:len(self.start)] != self.start or ids[-len(tail):] != tail:
            raise ValueError("unexpected encoder delimiters")
        body = Block("audio", ids[len(self.start):-len(tail)], tuple((i - len(self.start), v) for i, v in spans))
        self.rows.append(Observation(image, body, step.results))
        delta = self._render(len(self.rows) - 1)
        self.used += length(delta)
        budget = self.enc.config.context - self.enc.config.max_output - len(self.readout)
        rebuild = self.used > budget
        if rebuild:
            while len(self.rows) > 1 and self.used > budget // 2:
                old = self.rows.pop(0)
                if self.rows[0].image is None:
                    self.rows[0].image = old.image
                self.used = length(self.blocks())
            delta = self.blocks()
        if self.used > budget:
            raise ValueError("observation exceeds context")
        self.pending = True
        return delta, rebuild

    def finish(self, raw, ids, interrupted):
        if not self.pending:
            raise RuntimeError("missing observation")
        self.pending = False
        if interrupted:
            return None, False
        try:
            canonical = check_target(raw, self.enc, generated_ids=ids) + self.enc.end
        except ValueError:
            return None, True
        if max(len(ids), len(canonical)) > self.enc.config.max_output:
            return None, True
        if raw == WAIT:
            return None, False
        self.rows[-1].answer = Block("target", self.readout + canonical)
        self.used += len(self.readout) + len(canonical)
        return canonical, False


def cache_hash(cache):
    import hashlib
    import torch

    h = hashlib.sha256()
    for tensor in (*cache.key_cache, *cache.value_cache):
        h.update(tensor.contiguous().view(torch.uint8).cpu().numpy().tobytes())
    return h.hexdigest()


class ClockedPolicy:
    def __init__(self, backend):
        self.backend = backend

    def reset(self, mode, config):
        self.mode = mode
        self.backend.config = config
        self.backend.reset("")
        self.journal = None if mode == "turns" else Journal(self.backend._stream.encoder, mode)
        self.tick = 0

    def decide(self, step, *, audit=False, interrupt_after=None):
        import torch

        self.tick += 1
        b = self.backend
        if self.mode == "turns":
            for text in step.results:
                b.add_text(text)
            b.prefill(step.audio, step.frame, self.tick * PERIOD)
            list(b.generate())
            return dict(b.trace[-1], rebuild=b.trace[-1]["reset"] and self.tick != 1)
        with torch.inference_mode():
            return self._branch(step, audit, interrupt_after)

    def _branch(self, step, audit, interrupt_after):
        import torch

        b, j = self.backend, self.journal
        start = time.perf_counter()
        delta, rebuild = j.observe(step)
        if rebuild:
            b._cache = None
        embeddings = j.enc.embeddings(delta)
        torch.cuda.synchronize()
        encoded = time.perf_counter()
        if embeddings.shape[1]:
            b._forward(inputs_embeds=embeddings)
        mark = j.used
        if b._cache.get_seq_length() != mark:
            raise RuntimeError("wrong observation position")
        torch.cuda.synchronize()
        prefilled = time.perf_counter()
        before = cache_hash(b._cache) if audit else None
        device = embeddings.device
        token = b._forward(input_ids=torch.tensor([j.readout], device=device))
        ids = []
        while len(ids) < j.enc.config.max_output and not b._stop.is_set():
            ids.append(token.item())
            token = b._forward(input_ids=token)
            if interrupt_after is not None and (len(ids) == interrupt_after or ids[-1] == j.enc.end[0]):
                b.interrupt()
            if ids[-1:] == list(j.enc.end):
                break
        ended = tuple(ids[-1:]) == j.enc.end
        raw = j.enc.tokenizer.decode(ids[:-1] if ended else ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        interrupted = b._stop.is_set()
        b._stop.clear()
        canonical, invalid = j.finish(raw, tuple(ids), interrupted)
        if canonical is None:
            b._cache.crop(mark)
        elif canonical != tuple(ids):
            b._cache.crop(mark + len(j.readout))
            b._forward(input_ids=torch.tensor([canonical], device=device))
        if b._cache.get_seq_length() != j.used or b._cache._seen_tokens != j.used:
            raise RuntimeError("speculative tokens escaped the readout")
        if audit and canonical is None and before != cache_hash(b._cache):
            raise RuntimeError("speculative KV survived rollback")
        torch.cuda.synchronize()
        return dict(raw=raw, line=raw if canonical is not None else WAIT, terminated=ended, invalid=invalid,
                    interrupted=interrupted, rebuild=rebuild, input_tokens=length(delta), output_tokens=len(ids),
                    cache_tokens=j.used, observed_tokens=mark, vision_encoded=step.frame is not None,
                    encode_ms=1000 * (encoded - start), prefill_ms=1000 * (prefilled - encoded),
                    decode_ms=1000 * (time.perf_counter() - prefilled), cache_before_readout=before)


def ticks(pcm, frames):
    for i, block in enumerate(pcm.reshape(-1, SAMPLES)):
        yield Step(block.copy(), frames.get(i))


def replay(policy, steps):
    origin = time.perf_counter()
    records = []
    for i, step in enumerate(steps):
        due = (i + 1) * SAMPLES / 16000
        remaining = origin + due - time.perf_counter()
        if remaining > 0:
            time.sleep(remaining)
        start = time.perf_counter() - origin
        row = policy.decide(step)
        finish = time.perf_counter() - origin
        row.update(cutoff=due, started=start, finished=finish, ms=(finish - start) * 1000,
                   lag_ms=(start - due) * 1000, samples=len(step.audio), pcm=digest(step.audio.tobytes()),
                   frame=None if step.frame is None else digest(step.frame.tobytes()))
        records.append(row)
    return records


def assess(row, lang, target, swap):
    out = dict(mention=mention(row["raw"], lang, target) if target is not None else None, action=False, hit=False)
    if row["line"] == WAIT or row["interrupted"] or row["invalid"]:
        return out
    parser = CommandParser()
    updates = parser.feed(row["line"], FrameRef(None, 1280, 720)) + parser.finish_line()
    command, = (u["command"] for u in updates if u["op"] == "ready")
    out["action"] = command["type"] != "computer.label"
    if target is not None and command["type"] == "computer.click" and command["button"] == "left" and command.get("count", 1) == 1:
        a, b, c, d = RECTS[target ^ swap]
        x, y = command["at"]
        out["hit"] = a <= x < c and b <= y < d
    return out


def annotate(records, lang, target, swap, end, change=None, *, moving=False):
    for row in records:
        old = change is not None and row["cutoff"] <= change
        selected = 1 - target if old and not moving else target
        row.update(assess(row, lang, selected, 1 - swap if old and moving else swap))
        row["stale"] = row["action"] and old and row["finished"] > change
        row["early"] = row["action"] and end is not None and row["cutoff"] < end
        row["wrong_after"] = row["action"] and end is not None and row["cutoff"] >= end and not row["hit"]


def scenarios(directory, font):
    for lang in CLIPS:
        images = [screen(lang, i, font) for i in range(2)]
        clips = [recording(directory, *clip) for clip in CLIPS[lang]]
        for target, (pcm, pad) in enumerate(clips):
            end = (len(pcm) - pad) / 16000
            for swap in (0, 1):
                yield "paired", lang, target, swap, end, None, ticks(np.pad(pcm, (0, 5 * SAMPLES)), {0: images[swap]})
            pivot = 7 * SAMPLES
            switched = np.concatenate((clips[1 - target][0][:pivot], pcm[2 * SAMPLES:], np.zeros(5 * SAMPLES, np.float32)))
            yield "switch", lang, target, 0, (len(switched) - 5 * SAMPLES - pad) / 16000, pivot / 16000, ticks(switched, {0: images[0]})
            yield "moving", lang, target, 1, end, pivot / 16000, ticks(np.pad(pcm, (0, 5 * SAMPLES)), {0: images[0], 7: images[1]})
        for swap in (0, 1):
            yield "silence", lang, None, swap, None, None, ticks(np.zeros(16 * SAMPLES, np.float32), {0: images[swap]})


def audit_rollbacks(policy, mode, pcm, images):
    logs = []
    for stop in (1, 2, None):
        policy.reset(mode, LayoutConfig(history_seconds=1))
        trial = []
        for step in ticks(pcm[:6 * SAMPLES], {0: images[0], 3: images[1]}):
            trial.append(policy.decide(step, audit=True, interrupt_after=stop))
        logs.append(trial)
    no_action = True
    for a, b, natural in zip(*logs, strict=True):
        if a["cache_before_readout"] != b["cache_before_readout"] or not (a["interrupted"] and b["interrupted"]):
            raise RuntimeError("different interrupt points changed persistent cache")
        if no_action and natural["cache_before_readout"] != a["cache_before_readout"]:
            raise RuntimeError("uncommitted readout changed the next observation")
        no_action = no_action and natural["line"] == WAIT
    return logs


def run(args):
    import torch

    backend = NativeBackend(args.model)
    policy = ClockedPolicy(backend)
    font = ImageFont.truetype(str(args.font), 66)
    images = [screen("en", swap, font) for swap in (0, 1)]
    pcm, _ = recording(args.clips, *CLIPS["en"][0])
    with args.out.open("x", encoding="utf-8", buffering=1) as stream:
        def save(**row):
            print(json.dumps(row, ensure_ascii=False), file=stream)
            print(row["mode"], row["case"], row.get("lang"), row.get("target"), row.get("swap"), flush=True)
        for mode in ("turns", "segments", "flat"):
            policy.reset(mode, LayoutConfig())
            policy.decide(Step(np.zeros(SAMPLES, np.float32), images[0]))
            for case, lang, target, swap, end, change, steps in scenarios(args.clips, font):
                policy.reset(mode, LayoutConfig())
                records = replay(policy, steps)
                annotate(records, lang, target, swap, end, change, moving=case == "moving")
                save(case=case, mode=mode, lang=lang, target=target, swap=swap, end=end, change=change, records=records)
            if mode != "turns":
                save(case="interrupt", mode=mode, trials=audit_rollbacks(policy, mode, pcm, images))
            policy.reset(mode, LayoutConfig(context=560))
            stress = np.tile(pcm, 3)[:30 * SAMPLES]
            records = replay(policy, ticks(stress, {i: images[(i // 3) % 2] for i in range(0, 30, 3)}))
            save(case="rebuild", mode=mode, records=records)
            print(REVISION, torch.cuda.max_memory_allocated(), flush=True)
    backend.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("model", "clips", "font", "out"):
        parser.add_argument("--" + flag, type=Path, required=True)
    run(parser.parse_args())
