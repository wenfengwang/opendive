"""Offline comparison of decoding policies on the same segmented native input. No desktop execution."""

import argparse
import json
import re
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "src")]

import numpy as np
from PIL import ImageFont

from native_clock import Journal, annotate, replay, scenarios
from native_probe import screen
from sd_server.model.commandlang import POINT_VERBS, TEXT_VERBS
from sd_server.native.base import REVISION, load_base
from sd_server.native.layout import WAIT, Step, check_target
from sd_server.native.minicpm_encoder import LayoutConfig, MiniCPMEncoder

VERBS = (*POINT_VERBS, *TEXT_VERBS, "press", "hotkey", "scroll", "wait", "release", "finish")
MODES = ("free", "reject", "masked")


class Grammar:
    def __init__(self, enc):
        self.enc = enc
        self.end, = enc.end
        self.words = {word: enc.target(word) for word in (*VERBS, WAIT)}
        self.wait = self.words[WAIT][0]
        self.starts = tuple(sorted({ids[0] for ids in self.words.values()}))
        self.chars = {}
        for c in "0123456789 ,-":
            token, = enc.target(c)
            self.chars[c] = token
        for word, ids in self.words.items():
            if self.text(ids) != word or not ids or not enc.control_ids.isdisjoint(ids):
                raise ValueError(f"unusable start: {word}")
            if word != WAIT and (ids[0] == self.wait or any(other[:len(ids)] == ids for w, other in self.words.items() if w != word)):
                raise ValueError("ambiguous complete verb or abbreviated wait")

    def text(self, ids):
        return self.enc.tokenizer.decode(list(ids), skip_special_tokens=False, clean_up_tokenization_spaces=False)

    def numeric(self, verb, body):
        if not body:
            return (self.chars[" "],)
        field = body[1:].split(",")[-1]
        point = verb in POINT_VERBS
        chars = "0123456789"
        if not field:
            if verb == "scroll":
                chars += "-"
        elif field != "-":
            if field.lstrip("-") == "0":
                chars = ""
            elif point:
                chars = "".join(c for c in chars if int(field + c) <= 1000)
            if "," not in body and verb != "wait":
                chars += ","
        ids = tuple(self.chars[c] for c in chars)
        if field not in ("", "-") and (not point or "," in body):
            ids += (self.end,)
        return ids

    @staticmethod
    def lexical(verb, body, final):
        if not body.startswith(" ") or not body.isprintable() or "�" in body:
            return False
        value = body[1:]
        if not value:
            return not final
        if verb in TEXT_VERBS:
            return value[0] != '"' and not value[0].isspace() and (not final or not value[-1].isspace())
        if verb == "press":
            return bool(re.fullmatch(r"[A-Za-z0-9]+", value))
        return bool(re.fullmatch(r"[A-Za-z0-9]+(?:\+[A-Za-z0-9]+)*" + ("" if final else r"\+?"), value))

    def continuation(self, generated, scores):
        for word, ids in self.words.items():
            if generated[:len(ids)] != ids:
                continue
            if word in ("release", "finish"):
                return self.end
            body = self.text(generated[len(ids):])
            if word in POINT_VERBS or word in ("scroll", "wait"):
                return scores.best(self.numeric(word, body))
            for token in scores.ranked():
                if token == self.end:
                    if self.lexical(word, body, True):
                        return token
                elif token not in self.enc.control_ids:
                    piece = self.text((token,))
                    if piece and self.lexical(word, body + piece, False):
                        return token
            raise ValueError("no legal lexical continuation")
        allowed = {v[len(generated)] for v in self.words.values() if v[:len(generated)] == generated}
        return scores.best(tuple(sorted(allowed)))


class Scores:
    def __init__(self, logits):
        self.logits = logits

    def best(self, allowed=None):
        if allowed is None:
            return self.logits.argmax().item()
        return allowed[self.logits[list(allowed)].argmax().item()]

    def ranked(self):
        for count in (64, 1024, len(self.logits)):
            yield from self.logits.topk(count).indices.tolist()

    def stats(self, grammar):
        prob = self.logits.float().softmax(0)
        logits = self.logits[list(grammar.starts)].float()
        return dict(top=self.best(), constrained_top=self.best(grammar.starts),
                    legal_mass=prob[list(grammar.starts)].sum().item(), start_logits=logits.tolist(),
                    wait_mass=prob[grammar.wait].item())


def decode(mode, grammar, head, advance, *, probe_wait=False):
    """advance consumes the previous token; the final token is still outside the KV cache on return."""
    if mode not in MODES:
        raise ValueError(mode)
    start = grammar.wait if probe_wait else head.best(grammar.starts if mode == "masked" else None)
    ids = (start,)
    if mode == "reject" and start not in grammar.starts:
        return ids, "illegal_start"
    if mode == "masked" and start == grammar.wait:
        return ids, "inferred_wait"
    expected = grammar.words[WAIT] + (grammar.end,)
    while len(ids) < grammar.enc.config.max_output and ids[-1] != grammar.end:
        scores = advance(ids[-1])
        if mode == "free" or start == grammar.wait:
            token = scores.best()
        else:
            token = grammar.continuation(ids, scores)
        ids += (token,)
        if mode == "reject" and start == grammar.wait and ids != expected[:len(ids)]:
            return ids, "not_literal_wait"
    return ids, "decoded"


def decision(grammar, ids, reason):
    ended = ids[-1] == grammar.end
    raw = grammar.text(ids[:-1] if ended else ids)
    kind = reason
    canonical = None
    if reason == "decoded":
        try:
            body = check_target(raw, grammar.enc, generated_ids=ids)
            if len(body) + 1 > grammar.enc.config.max_output:
                raise ValueError("noncanonical output exceeds budget")
            canonical = body + grammar.enc.end
            kind = "literal_wait" if raw == WAIT else "command"
        except ValueError:
            kind = "invalid" if ended else "truncated"
    return dict(raw=raw, ids=ids, kind=kind, invalid=kind not in ("command", "literal_wait", "inferred_wait"),
                terminated=ended, interrupted=False, output_tokens=len(ids), line=raw if kind == "command" else WAIT), canonical


class Compare:
    def __init__(self, model, processor):
        self.model = model
        self.processor = processor
        self.config = LayoutConfig()
        self.reset("shared")

    def reset(self, mode):
        self.mode = mode
        enc = MiniCPMEncoder(self.model, self.processor, self.config)
        self.grammar = Grammar(enc)
        self.journal = Journal(enc, "segments")
        self.cache = None

    def forward(self, **inputs):
        out = self.model.llm(**inputs, past_key_values=self.cache, logits_to_keep=1, use_cache=True, return_dict=True)
        self.cache = out.past_key_values
        return Scores(out.logits[0, -1])

    def feed(self, ids):
        import torch

        return self.forward(input_ids=torch.tensor([ids], device=self.model.llm.device))

    def read(self, mode, head, probe_wait=False):
        ids, reason = decode(mode, self.grammar, head, lambda token: self.feed((token,)), probe_wait=probe_wait)
        row, canonical = decision(self.grammar, ids, reason)
        row["changed"] = ids[0] != head.best()
        return row, canonical

    def decide(self, step):
        import torch

        journal = self.journal
        start = time.perf_counter()
        blocks, rebuild = journal.observe(step)
        if rebuild:
            self.cache = None
        self.forward(inputs_embeds=journal.enc.embeddings(blocks))
        mark = journal.used
        if self.cache.get_seq_length() != mark:
            raise RuntimeError("observation length mismatch")
        head = self.feed(journal.readout)
        stats = head.stats(self.grammar)
        torch.cuda.synchronize()
        ready = time.perf_counter()
        if self.mode == "shared":
            branch = self.cache.get_seq_length()
            row = {}
            for mode in MODES:
                row[mode], _ = self.read(mode, head)
                self.cache.crop(branch)
            if row["masked"]["kind"] == "inferred_wait":
                row["wait_probe"], _ = self.read("free", head, probe_wait=True)
            journal.finish("", (), True)
            self.cache.crop(mark)
        else:
            row, canonical = self.read(self.mode, head)
            if row["kind"] == "command":
                committed, invalid = journal.finish(row["raw"], row["ids"], False)
                if invalid or committed != canonical:
                    raise RuntimeError("decoder and journal disagree")
                if committed != row["ids"]:
                    self.cache.crop(mark + len(journal.readout))
                    self.feed(committed)
                else:
                    self.feed(committed[-1:])
            else:
                journal.finish("", (), True)
                self.cache.crop(mark)
        if self.cache.get_seq_length() != journal.used or self.cache._seen_tokens != journal.used:
            raise RuntimeError("uncommitted output survived rollback")
        torch.cuda.synchronize()
        return dict(**row, **stats, mark=mark, cache_tokens=journal.used, rebuild=rebuild,
                    prefill_ms=1000 * (ready - start), decode_ms=1000 * (time.perf_counter() - ready))


def run(args):
    import torch

    model, processor = load_base(args.model)
    policy = Compare(model, processor)
    font = ImageFont.truetype(str(args.font), 66)
    warm = Step(np.zeros(3200, np.float32), screen("en", 0, font))
    with torch.inference_mode(), args.out.open("x", encoding="utf-8", buffering=1) as stream:
        print(json.dumps(dict(revision=REVISION, starts=policy.grammar.starts, words=policy.grammar.words,
                              torch=torch.__version__, gpu=torch.cuda.get_device_name())), file=stream)
        for mode in ("shared", *MODES):
            policy.reset(mode)
            policy.decide(warm)
            for case, lang, target, swap, end, change, steps in scenarios(args.clips, font):
                policy.reset(mode)
                if mode == "shared":
                    records = []
                    for i, step in enumerate(steps):
                        row = policy.decide(step)
                        for variant in MODES:
                            row[variant]["cutoff"] = row[variant]["finished"] = (i + 1) / 5
                        records.append(row)
                    for variant in MODES:
                        branch = [r[variant] for r in records]
                        annotate(branch, lang, target, swap, end, change, moving=case == "moving")
                        for r in branch:
                            del r["finished"], r["stale"]
                else:
                    records = replay(policy, steps)
                    annotate(records, lang, target, swap, end, change, moving=case == "moving")
                print(json.dumps(dict(mode=mode, case=case, lang=lang, target=target, swap=swap, end=end,
                                      change=change, records=records), ensure_ascii=False), file=stream)
                print(mode, case, lang, target, swap, len(records), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("model", "clips", "font", "out"):
        parser.add_argument("--" + flag, type=Path, required=True)
    run(parser.parse_args())
