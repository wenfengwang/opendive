"""The training of a practice. The model stays on the GPUs and learns once in every step, as soon as the loop has written what the tries count.

The new weights go into the folder of the step, for the service, and learned.json beside them is for the log. How far the step has moved the model goes into moved.jsonl, while the next tries are already being made.
"""

import argparse
import json
import os
import time
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
from sd_server.native.base import MODEL_ID, REVISION
from sd_server.native.format import IGNORE, Codec, Settings, Span, Status
from sd_server.native.realtime import is_drawn
from sd_server.native.session_file import Session
from sd_server.native.train import ADAPTER, Model, Updates, Views, batches, export, learn, load, over_cards, sha256, table, write_session

from .shared import folder, follow, newest

AT_ONCE, WORKERS = 4, 12
LOOK_AT = 2
BETAS, CLIP = (0.9, 0.99), 1.0

Drawn = Sequence[tuple[float, bool]]


def decided(codec: Codec, spans: Sequence[Span], digits: int) -> list[bool]:
    """For each token whether the model decided something there that the result of a try can judge.

    Only the first digits of the numbers of a point were drawn. And if the model says nothing when it is finished, the result doesn't tell whether it should have.
    """
    out, silent = [], False
    for span in spans:
        if span.part == "action":
            silent = codec.read_action(span) == Status("finish")
            out += [is_drawn(codec.text(span.ids[:k]), digits) for k in range(len(span.ids))]
        else:
            out += [not (silent and span.part == "end")] * len(span.ids)
            silent = False
    return out


def known(codec: Codec, session: Session) -> tuple[Session, Drawn, int]:
    """The try, for each token to learn the logarithm of its chance in the service and whether it is part of a point, and how many tokens the model drew in the whole try. Units that it wrote in other tokens than a training are left out."""
    units, drawn, length = [], [], 0
    for unit in session.units:
        spans = codec.encode_reply(unit.reply)
        chosen = decided(codec, spans, session.info["digits"])
        length += sum(chosen)
        if unit.learn:
            if unit.info["wrote"] == codec.show(spans) and len(unit.info["odds"]) == len(chosen):
                drawn += [(odd, not outside) for odd, learned, outside in zip(unit.info["odds"], chosen, decided(codec, spans, 0)) if learned]
            else:
                unit = replace(unit, learn=0)
        units.append(unit)
    return replace(session, units=tuple(units)), drawn, length


def alike(sessions: Sequence[Session], lengths: Sequence[int]) -> list[Session]:
    """All tries count the same, however long they are. Otherwise a few long ones would decide nearly everything.

    The length of a try is all that was drawn in it, also where nothing is learned. If a task always went wrong, only the word that ends the try is learned, and that must not count as much as a whole try.
    This word keeps its weight, because it is one decision in every try. Divided, it would count most in short tries. Those are more often right, so the model would learn to say sooner that it is finished, whether it is or not.
    """
    learning = [length for session, length in zip(sessions, lengths) if any(unit.learn for unit in session.units)]
    usual = sum(learning) / max(1, len(learning))

    def share(session: Session, length: int) -> Session:
        *units, end = [replace(unit, learn=unit.learn * usual / length) for unit in session.units]
        return replace(session, units=(*units, session.units[-1] if session.info["end"] == "finish" else end))

    return [*map(share, sessions, lengths)]


def write(session: Session, place: Path, codec: Codec, views: Views) -> Iterator[tuple[Sequence[Span], Sequence[int]]]:
    for spans, labels in write_session(session, place, codec, views):
        yield spans, [label if learned else IGNORE for label, learned in zip(labels, decided(codec, spans, session.info["digits"]), strict=True)]


def differences(parts: Sequence[Mapping[str, Any]], drawn: Sequence[Drawn]) -> np.ndarray:
    """How far the chances p in the training and q in the service are apart: the sum of |p / q - 1| over the drawn tokens and their number, and the same for those in points. Tries that outgrew the context are left out."""
    rows = defaultdict(list)
    for part in parts:
        for row, number in enumerate(part["sessions"]):
            where = part["rows"] == row
            rows[number].append(-part["loss"][where][part["columns"][where].argsort()])
    sums = np.zeros((2, 2))
    for number, (odds, *more) in rows.items():
        if not more and len(odds) == len(drawn[number]):
            service, points = np.array(drawn[number]).T
            off = abs(np.exp(odds - service) - 1)
            sums += [[off.sum(), len(off)], [off @ points, points.sum()]]
    return sums


def moved(model: Model, parts: Sequence[Mapping[str, Any]], before: Mapping[str, Any], units: int) -> dict[str, float]:
    """What a step has done to the model, in these batches of the tries that it learned from: the KL of a learned unit, from the weights before to those of now, and by how much the logarithm of a token's chance has grown where it should have become more likely, and where less.

    The gradient stays on, though nobody needs it, because without it every layer would be compiled once more.
    """
    import torch

    now = {name: weight.detach().clone() for name, weight in model.weights.items()}
    sums = torch.zeros(2, 3, dtype=torch.double, device=next(iter(now.values())).device)

    def odds(weights: Mapping[str, Any], part: Mapping[str, Any]) -> Any:
        with torch.no_grad():
            for name, weight in model.weights.items():
                weight.copy_(weights[name])
        return model.scores(part).detach().log_softmax(-1)

    for part in parts:
        old, new = odds(before, part), odds(now, part)
        grown = (new - old).gather(1, part["targets"][:, None])[:, 0]
        sums.index_add_(0, (part["weights"] > 0).long(), torch.stack([torch.ones_like(grown), (old.exp() * (old - new)).sum(-1), grown], 1).double())
    (less, less_far, fallen), (more, more_far, risen) = over_cards(sums).tolist()
    return {"KL": round((less_far + more_far) / max(1, units), 5), "wanted": round(risen / max(1, more), 5), "unwanted": round(fallen / max(1, less), 5)}


def practice(args: argparse.Namespace) -> None:
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import torch

    card, cards = int(os.environ.get("LOCAL_RANK", 0)), int(os.environ.get("WORLD_SIZE", 1))
    steps = follow(args.root)
    next(steps)
    torch.cuda.set_device(card)
    if cards > 1:
        torch.distributed.init_process_group("nccl")
    done = newest(args.root)
    before = folder(args.root, done) / "final" / "adapter"
    lora = json.loads((before / "adapter_config.json").read_text(encoding="utf-8"))
    model = Model(str(args.weights), Settings.load(before.parent), args.positions, 0, lora["r"], lora["lora_alpha"], 0.0, sorted(lora["target_modules"]), before)
    optimizer = torch.optim.AdamW([*model.weights.values()], betas=BETAS, weight_decay=0.0, fused=True)
    if (state := folder(args.root, done) / "optimizer.pt").exists():
        optimizer.load_state_dict(torch.load(state, map_location="cpu", weights_only=True))
    model.llm.train()

    for _ in steps:
        here = folder(args.root, done + 1)
        if not (here / "learn.jsonl").exists():
            continue
        began = time.monotonic()
        written, about = load(here / "learn.jsonl", ("train",))
        sessions, drawn, lengths = zip(*(known(model.codec, session) for session in written))
        other = sum(bool(unit.learn) for session in written for unit in session.units) - sum(bool(unit.learn) for session in sessions for unit in session.units)
        plan, parts = [np.arange(k, min(k + AT_ONCE * cards, len(sessions))) for k in range(0, len(sessions), AT_ONCE * cards)], []
        updates = Updates(alike(sessions, lengths), here, plan, args.positions, model.codec, model.processor, write, card, cards)
        for some, more in zip(plan, batches(updates, 0, WORKERS)):
            parts += [part | {"sessions": some[part["sessions"]].tolist()} for part in more if len(part["targets"])]
        read, old = time.monotonic(), {name: weight.detach().clone() for name, weight in model.weights.items()}
        counts, (norm,) = learn(model, optimizer, parts, [args.learning_rate], CLIP)
        found = [{"sessions": part["sessions"], **{name: part[name].cpu().numpy() for name in ("rows", "columns", "loss")}} for part in parts]
        counts, ((off, count), (points_off, points)) = table(over_cards(counts)), over_cards(torch.tensor(differences(found, drawn), device="cuda")).tolist()
        if card == 0:
            told = {
                "apart": round(off / max(1, count), 5), "points apart": round(points_off / max(1, points), 5), "compared": round(count), "units in other tokens": other, "gradient": round(norm.item(), 4), "tokens": counts,
                "seconds": {"reading": round(read - began, 1), "learning": round(time.monotonic() - read, 1)}, "memory": round(torch.cuda.max_memory_reserved() / 1e9, 1),
            }
            run = {"model": {"id": MODEL_ID, "revision": REVISION}, "train": about, "adapter": sha256(before / ADAPTER), "practice": {"step": done + 1, "learning_rate": args.learning_rate, "betas": BETAS, "clip": CLIP}}
            for name, value in (("run", run), ("learned", told)):
                (here / f"{name}.json").write_text(json.dumps(value) + "\n", encoding="utf-8")
            torch.save(optimizer.state_dict(), here / "optimizer.pt")
            export(here, model, before)
            print(json.dumps({"step": done + 1, **told}), flush=True)
        done, before, exported = done + 1, here / "final" / "adapter", time.monotonic()
        units = sum(bool(unit.learn) for some in plan[::LOOK_AT] for number in some for unit in sessions[number].units)
        far = moved(model, [part for part in parts if part["sessions"][0] // (AT_ONCE * cards) % LOOK_AT == 0], old, units)
        if card == 0:
            with open(args.root / "moved.jsonl", "a", encoding="utf-8") as file:
                print(json.dumps({"step": done, **far, "units": units, "seconds": round(time.monotonic() - exported, 1)}), file=file)
