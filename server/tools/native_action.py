"""Experimental short-session layouts. No changes to the tokenizer or serving backend."""

import re
import time
from dataclasses import dataclass

from sd_server.native.layout import Block, WAIT, check_target
from sd_server.native.minicpm_encoder import LayoutConfig, MiniCPMEncoder

CONFIG = LayoutConfig(layout="segments")
KIND = ("wait", "click", "text")
GRID = 1001
SIZES = (len(KIND), GRID, GRID)
OFFSETS = (0, len(KIND), len(KIND) + GRID)


def labels(line):
    if line == WAIT:
        return (0,)
    point = re.fullmatch(r"click ([0-9]{1,4}),([0-9]{1,4})", line)
    if point:
        x, y = map(int, point.groups())
        if max(x, y) < GRID:
            return (1, x, y)
    if line.startswith(("type ", "say ")) and line.strip() == line and len(line.splitlines()) == 1:
        return (2,)
    raise ValueError(line)


def action_ids(values):
    if not values or len(values) != (3 if values[0] == 1 else 1):
        raise ValueError("incomplete action")
    if any(not 0 <= v < SIZES[i] for i, v in enumerate(values)):
        raise ValueError("out of grid")
    return tuple(OFFSETS[i] + v for i, v in enumerate(values))


@dataclass(frozen=True)
class Write:
    bank: str
    ids: tuple[int, ...]


class Layout:
    """The decision only sees the observation. Feedback is appended after validation, before the next step."""

    def __init__(self, encoder, route, feedback):
        if route not in ("R0", "R1", "R2", "probe") or feedback not in ("none", "one", "three"):
            raise ValueError((route, feedback))
        self.encoder = encoder
        self.route = route
        self.feedback = feedback
        self.first = True
        self.reopen = False
        self.pending = False

    def observe(self, step):
        if self.pending:
            raise RuntimeError("unfinished step")
        enc = self.encoder
        blocks = []
        if self.first:
            blocks.append(Block("header", enc.header))
        if self.first or self.reopen or step.results:
            ids = enc.results(step.results)
            if not self.first and not self.reopen:
                ids = enc.end + ids if self.route == "R0" else ids[len(enc.results(())):]
            blocks.append(Block("results", ids))
        if step.frame is not None:
            blocks.append(Block("image", *enc.image(step.frame)))
        blocks.append(Block("audio", *enc.audio(step.audio)))
        self.first = self.reopen = False
        self.pending = True
        return tuple(blocks)

    def commit(self, line, invalid=False):
        if not self.pending:
            raise RuntimeError("missing observation")
        self.pending = False
        enc = self.encoder
        if self.route == "probe" or line == WAIT or invalid:
            if self.feedback == "one":
                return Write("action", (0,))
            if self.feedback == "three":
                return Write("text", enc.target(WAIT))
            return Write("text", ())
        if self.route == "R0":
            self.reopen = True
            return Write("text", enc.readout + enc.target(line) + enc.end)
        codes = labels(line)
        if codes == (2,):
            return Write("text", enc.target(line) + enc.end)
        return Write("action", action_ids(codes))


def make_head(enc):
    import torch
    from torch import nn

    class Readout(nn.Module):
        def __init__(self):
            super().__init__()
            lookup = enc.model.llm.get_input_embeddings().weight.detach()
            size = lookup.shape[1]
            self.rows = nn.ModuleList(nn.Linear(size, n) for n in SIZES)
            self.register_buffer("center", torch.zeros(3, size))
            table = torch.randn(sum(SIZES), size, device=lookup.device) * lookup[:1024].float().std()
            for i, spelling in enumerate((WAIT, "click", "type say")):
                table[i] = lookup[list(enc.target(spelling))].float().mean(0)
            self.register_buffer("table", table.to(lookup))

        def forward(self, slot, h):
            return self.rows[slot](nn.functional.normalize(h.float() - self.center[slot], dim=-1))

    return Readout().to(enc.model.llm.get_input_embeddings().weight.device)


class Policy:
    def __init__(self, model, processor, head, route, feedback="none"):
        self.enc = MiniCPMEncoder(model, processor, CONFIG)
        self.layout = Layout(self.enc, route, feedback)
        self.llm = model.llm
        self.head = head
        self.cache = None
        self.route = route
        self.forced = None
        self.collect = None

    def _forward(self, embeds):
        out = self.llm.model(inputs_embeds=embeds, past_key_values=self.cache, use_cache=True, return_dict=True)
        self.cache = out.past_key_values
        return out.last_hidden_state[0, -1]

    def _append(self, write):
        import torch

        ids = torch.tensor([write.ids], device=self.head.table.device)
        embeds = self.head.table[ids] if write.bank == "action" else self.llm.get_input_embeddings()(ids)
        return self._forward(embeds)

    def _text(self, forced):
        enc = self.enc
        h = self._append(Write("text", enc.readout))
        fixed = None if forced is None else check_target(forced, enc) + enc.end
        ids = []
        while len(ids) < enc.config.max_output:
            token = self.llm.lm_head(h).argmax().item()
            if fixed is not None:
                token = fixed[len(ids)]
            ids.append(token)
            if token == enc.end[0]:
                break
            h = self._append(Write("text", (token,)))
        ended = ids[-1] == enc.end[0]
        raw = enc.tokenizer.decode(ids[:-1] if ended else ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
        try:
            body = check_target(raw, enc, generated_ids=tuple(ids))
            if len(body + enc.end) > enc.config.max_output:
                raise ValueError("canonical overflow")
            if self.route in ("R1", "R2") and labels(raw) != (2,):
                raise ValueError("expected type or say")
        except ValueError:
            return raw, True, tuple(ids), ended
        return raw, False, tuple(ids), ended

    def _parallel(self, h):
        import torch

        return torch.stack([self.head(i, h).argmax() for i in range(3)]).tolist()

    def _compact(self, h, forced):
        if self.route == "R2":
            guesses = self._parallel(h)
        gold = labels(forced) if forced is not None else None
        values = []
        for i in range(3):
            if self.collect is not None:
                self.collect[i].append((h.detach().clone(), gold[i]))
            guess = guesses[i] if self.route == "R2" else self.head(i, h).argmax().item()
            value = guess if gold is None else gold[i]
            values.append(value)
            if i == 0 and value == 0:
                return WAIT, False, (0,), True
            if i == 0 and value == 2:
                return self._text(forced)
            if self.route == "R1" and i < 2:
                h = self._append(Write("action", (OFFSETS[i] + value,)))
        raw = f"click {values[1]},{values[2]}"
        check_target(raw, self.enc)
        return raw, False, action_ids(values), True

    def decide(self, step):
        import torch

        def now():
            if embeds.is_cuda:
                torch.cuda.synchronize()
            return time.perf_counter()

        start = time.perf_counter()
        before = 0 if self.cache is None else self.cache.get_seq_length()
        embeds = self.enc.embeddings(self.layout.observe(step))
        if before + embeds.shape[1] + len(self.enc.readout) + self.enc.config.max_output > self.enc.config.context:
            raise ValueError("experiment exceeds its short-session context")
        encoded = now()
        h = self._forward(embeds)
        mark = self.cache.get_seq_length()
        if mark != before + embeds.shape[1]:
            raise RuntimeError("observation length mismatch")
        prefilled = now()
        if self.route in ("R0", "probe"):
            raw, invalid, ids, ended = self._text(self.forced)
        else:
            raw, invalid, ids, ended = self._compact(h, self.forced)
        line = WAIT if invalid else raw
        if self.forced is not None and (invalid or line != self.forced):
            raise RuntimeError("forced action did not round-trip")
        ready = now()
        write = self.layout.commit(line, invalid)
        if self.route == "R0" and write.ids == self.enc.readout + ids:
            self._append(Write("text", self.enc.end))
        elif self.route == "R1" and write.bank == "action" and len(write.ids) == 3:
            self._append(Write("action", write.ids[-1:]))
        else:
            self.cache.crop(mark)
            if write.ids:
                self._append(write)
        if self.cache.get_seq_length() != mark + len(write.ids):
            raise RuntimeError("uncommitted positions crossed the step boundary")
        done = now()
        return dict(raw=raw, line=line, invalid=invalid, terminated=ended, interrupted=False, ids=ids,
                    ready_clock=ready, committed_clock=done,
                    committed=write.ids, bank=write.bank, observed=mark, cached=self.cache.get_seq_length(),
                    encode_ms=1000 * (encoded - start), prefill_ms=1000 * (prefilled - encoded),
                    read_ms=1000 * (ready - prefilled), ready_ms=1000 * (ready - start),
                    commit_ms=1000 * (done - ready), total_ms=1000 * (done - start))
