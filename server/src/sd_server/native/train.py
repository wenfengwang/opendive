"""Train a LoRA on the language part of the base model with a list of sessions, and its resampler too if asked to. docs/training.md explains the command and its output."""

import argparse
import hashlib
import inspect
import json
import math
import os
import shutil
import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import asdict, dataclass
from functools import cache, partial
from itertools import islice, repeat
from pathlib import Path
from typing import Any

import numpy as np

from .base import MODEL_ID, RESAMPLER, REVISION, load_base, use_resampler
from .encoder import PATCH, cut, encode_pictures, encode_sound, outline, spectrogram
from .format import AUDIO_SLOT, IGNORE, VIEW_SLOT, Click, Codec, Drag, History, Hover, Settings, Span, TypeText
from .session_file import SAMPLE_RATE, Session, read, replay

LAYERS = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")
GROUPS = ("waiting", "thoughts", "action start", "coordinates", "typing", "speech", "other", "wanted", "unwanted")
ADAPTER = "adapter_model.safetensors"
OTHER_MEMORY = 3  # what a batch needs besides the activations it keeps, counted in layers of it
NOT_TRAINING = {"train", "beside", "watch", "adapter", "out", "model", "first", "max_views", "max_output", "workers", "log_every", "watch_every", "checkpoint_minutes"}

Views = Callable[[Path], tuple]
Write = Callable[[Session, Path, Codec, Views], Iterable[tuple[Sequence[Span], Sequence[int]]]]


def write_session(session: Session, folder: Path, codec: Codec, views: Views) -> Iterator[tuple[Sequence[Span], Sequence[int]]]:
    """The spans of a session, and for each token its id if it is learned or else IGNORE. The weight of a learned token is that of its span.

    A session that outgrows the context gives several of these, one for each stretch that serving would answer without reading its history again.
    """
    history = History(codec, codec.prefix())
    for unit, reply, learn in replay(session, folder, codec.settings, views):
        if not history.fits(unit):
            yield history.spans, history.labels
            history.shorten()
        history.observe(unit)
        history.answer(reply, learn)
    yield history.spans, history.labels


def groups(codec: Codec, spans: Sequence[Span]) -> list[int]:
    """The group in which each token is counted in the log. All that has a negative weight is one group."""
    names = []
    for span in spans:
        if span.learned < 0:
            names += ["unwanted"] * len(span.ids)
            continue
        if span.part != "action":
            names += [{"listen": "waiting", "think": "thoughts", "speech": "speech"}.get(span.part, "other")] * len(span.ids)
            continue
        action = codec.read_action(span)
        names.append("action start")
        for token in span.ids[1:]:
            digit = isinstance(action, Click | Hover | Drag) and codec.text((token,)).isdigit()
            names.append("coordinates" if digit else "typing" if isinstance(action, TypeText) else "other")
    return [GROUPS.index(name) for name in names]


def until_learned(spans: Sequence[Span], labels: Sequence[int]) -> tuple[tuple[Span, ...], list[int]]:
    """A sequence without the spans behind its last learned token, because they don't change what is learned. Nothing is left if it has no learned token."""
    spans, labels = list(spans), list(labels)
    while spans and all(label == IGNORE for label in labels[len(labels) - len(spans[-1].ids):]):
        del labels[len(labels) - len(spans.pop().ids):]
    return tuple(spans), labels


@dataclass(frozen=True)
class Example:
    """Session number k of an update, or a stretch of it, as the model takes it. views and mel fill the slots in ids, in order."""

    session: int
    ids: list[int]
    labels: list[int]
    weights: list[float]
    groups: list[int]
    views: list[np.ndarray]
    mel: np.ndarray


def plan(count: int, passes: int, size: int, seed: int, together: int = 1) -> list[np.ndarray]:
    """The sessions of every update. A pass takes each session once, in an order of its own. This many that follow each other in the list stay together."""
    count, size = count // together, size // together
    orders = [np.random.default_rng([seed, k]).permutation(count) for k in range(passes)]
    return [(order[k:k + size, None] * together + np.arange(together)).ravel() for order in orders for k in range(0, count, size)]


def fill(count: int, size: int, steps: int, seed: int) -> list[np.ndarray]:
    """The sessions that each of these updates takes from a second list. None comes again before all have come."""
    orders = plan(count, math.ceil(steps * size / count), count, seed)
    return list(np.concatenate(orders)[:steps * size].reshape(steps, size))


def cost(length: int) -> float:
    """About how long a sequence takes, in positions of a short one. A long one needs more for each position."""
    return length + length**2 / 30_000


def share(costs: Sequence[float], cards: int) -> list[list[int]]:
    """Which sequences of an update each card takes, so that all cards have about the same work."""
    shares: list[list[int]] = [[] for _ in range(cards)]
    work = [0.0] * cards
    for k in sorted(range(len(costs)), key=lambda k: -costs[k]):
        card = work.index(min(work))
        shares[card].append(k)
        work[card] += costs[k]
    return shares


def split(lengths: Sequence[int], positions: int) -> list[list[int]]:
    """Which examples go through the model together, so that they take up at most this many positions with their padding."""
    parts: list[list[int]] = []
    for k in sorted(range(len(lengths)), key=lambda k: -lengths[k]):
        if parts and (len(parts[-1]) + 1) * lengths[parts[-1][0]] <= positions:
            parts[-1].append(k)
        else:
            parts.append([k])
    return parts


def batch(examples: Sequence[Example]) -> dict[str, Any]:
    views = [view for example in examples for view in example.views]
    keys = [(view.shape, view.tobytes()) for view in views]
    pictures = dict(zip(keys, views))
    number = {key: k for k, key in enumerate(pictures)}
    sizes = np.array([view.shape[:2] for view in pictures.values()])
    patches = np.zeros((len(pictures), sizes.prod(1).max(), PATCH, PATCH, 3), np.uint8)
    for row, view, size in zip(patches, pictures.values(), sizes.prod(1)):
        row[:size] = view.reshape(-1, PATCH, PATCH, 3)
    ids = np.zeros((len(examples), max(len(example.ids) for example in examples)), np.int64)
    for row, example in zip(ids, examples):
        row[:len(example.ids)] = example.ids
    learned = [(row, column - 1, label, example.groups[column])
               for row, example in enumerate(examples) for column, label in enumerate(example.labels) if label != IGNORE]
    rows, columns, targets, kinds = np.array(learned, np.int64).reshape(-1, 4).T
    weights = [weight for example in examples for label, weight in zip(example.labels, example.weights, strict=True) if label != IGNORE]
    return {
        "sessions": [example.session for example in examples], "ids": ids,
        "patches": patches, "sizes": sizes, "views": np.array([number[key] for key in keys]),
        "mel": np.concatenate([example.mel for example in examples]), "seconds": [len(example.mel) for example in examples],
        "rows": rows, "columns": columns, "targets": targets, "weights": np.array(weights, np.float32), "groups": kinds,
    }


@dataclass(frozen=True)
class Updates:
    """Item k holds the sequences that this card takes in update k, in one or more batches. The sequences of a long session can be on different cards."""

    sessions: list[Session]
    folder: Path
    plan: list[np.ndarray]
    positions: int
    codec: Codec
    processor: Any
    write: Write
    card: int = 0
    cards: int = 1

    def __len__(self) -> int:
        return len(self.plan)

    def __getitem__(self, step: int) -> list[dict[str, Any]]:
        cutting = {"image_processor": self.processor.image_processor, "max_views": self.codec.settings.max_views}
        where, views = cache(partial(outline, **cutting)), cache(partial(cut, **cutting))
        sequences = [(k, *sequence) for k, number in enumerate(self.plan[step]) for sequence in self._sequences(self.sessions[number], where)]
        mine = share([cost(len(labels)) for _, _, labels in sequences], self.cards)[self.card]
        examples = [self._example(*sequences[k], views) for k in mine]
        return [batch([examples[k] for k in part]) for part in split([len(example.ids) for example in examples], self.positions)]

    def _sequences(self, session: Session, where: Views) -> list[tuple[tuple[Span, ...], list[int]]]:
        try:
            sequences = [until_learned(*sequence) for sequence in self.write(session, self.folder, self.codec, where)]
        except ValueError as error:
            raise ValueError(f"session {session.id}: {error}") from error
        return [sequence for sequence in sequences if sequence[0]]

    def _example(self, number: int, spans: Sequence[Span], labels: list[int], views: Views) -> Example:
        sound = np.concatenate([np.ravel(span.payload) for span in spans if span.part == "audio"])
        return Example(number, [token for span in spans for token in span.ids], labels, [span.learned for span in spans for _ in span.ids], groups(self.codec, spans),
                       [views(picture)[row][place] for span in spans if span.part == "screen" for picture, row, place in span.payload],
                       spectrogram(sound.reshape(-1, SAMPLE_RATE), self.processor))


def sha256(path: Path) -> str:
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def load(path: Path, splits: tuple[str, ...], first: int | None = None) -> tuple[list[Session], dict[str, Any]]:
    sessions = list(islice(read(path), first))
    if not sessions or any(session.split not in splits for session in sessions):
        raise ValueError(f"{path} must have sessions, all of them with split {' or '.join(splits)}")
    return sessions, {"list": path.name, "sha256": sha256(path), "sessions": len(sessions)}


def require_pairs(sessions: Sequence[Session], together: int) -> None:
    """The first session of a pair has a weight of 1 wherever it learns, and the second has -1. Both learn the same answers, or each learns one, in the same place and after the same history."""
    def learned(session: Session) -> tuple[list, list, set]:
        places = [k for k, unit in enumerate(session.units) if unit.learn]
        history = [(unit.screen, unit.result, None if k in places else unit.reply) for k, unit in enumerate(session.units[:max(places, default=0) + 1])]
        return [session.units[k].reply for k in places], [session.audio, *history], {session.units[k].learn for k in places}

    if len(sessions) % together:
        raise ValueError(f"{len(sessions)} sessions can't stay together by {together}")
    for first, second in zip(sessions[::2], sessions[1::2]):
        (right, history, plus), (wrong, other, minus) = learned(first), learned(second)
        if plus != {1} or minus != {-1} or right != wrong and (len(right) > 1 or history != other):
            raise ValueError(f"sessions {first.id} and {second.id} aren't a pair")


def batches(updates: Updates, first: int, workers: int) -> Iterator[list[dict[str, Any]]]:
    """The batches of each update, made ahead of time by other processes and moved to the GPU."""
    import torch
    from torch.utils.data import DataLoader

    steps = range(first, len(updates))
    # Without pin_memory. The driver would give that memory back when training ends, and hold up every program on the machine for a second or two.
    for parts in DataLoader(updates, batch_size=None, sampler=steps, num_workers=min(workers, len(steps))):
        yield [{name: value.cuda() if torch.is_tensor(value) else value for name, value in part.items()} for part in parts]


def over_cards(tensor, how: str = "SUM"):
    """The sum of what all cards have, or with MAX the largest of it."""
    import torch

    if torch.distributed.is_initialized():
        torch.distributed.all_reduce(tensor, getattr(torch.distributed.ReduceOp, how))
    return tensor


def can_compile() -> bool:
    """Whether PyTorch can turn layers into faster code here. That takes a C++ compiler, the headers of Python, and Triton for the GPU."""
    import torch

    try:
        torch.compile(lambda x, y: (x + 1, y + 1))(torch.zeros(2), torch.zeros(2, device="cuda"))
    except Exception as error:
        print(f"GPU {torch.cuda.current_device()} doesn't compile the layers, so it trains more slowly: {str(error).strip().splitlines()[0]}", flush=True)
        return False
    return True


class Model:
    """The base model with a LoRA on its language part. With resampler, the layer that turns each view into 64 vectors learns as well. Nothing else does.

    A batch with more than this many positions keeps the activations of only some layers. The others compute them again for the gradient.
    """

    def __init__(self, folder: str, settings: Settings, positions: int, seed: int, rank: int, alpha: float, dropout: float, layers: Sequence[str],
                 adapter: Path | None = None, resampler: bool = False):
        import torch
        from peft import LoraConfig, get_peft_model
        from peft.tuners.tuners_utils import BaseTunerLayer

        self.base, self.processor = load_base(folder)
        self.base.requires_grad_(False)
        self.llm = self.base.llm
        self.llm.lm_head.float()
        torch.manual_seed(seed)
        self.lora = get_peft_model(self.llm, LoraConfig(task_type="CAUSAL_LM", r=rank, lora_alpha=alpha, lora_dropout=dropout, target_modules=layers))
        self.lora.peft_config["default"].base_model_name_or_path = MODEL_ID
        self.lora.peft_config["default"].revision = REVISION
        if resampler:
            self.base.resampler.float()
        if adapter:
            self._go_on_from(adapter)
        self.resampler = self._take_out_resampler() if resampler else {}
        for module in self.lora.modules():
            if isinstance(module, BaseTunerLayer):
                module.cast_input_dtype_enabled = False  # for good, because the backward pass computes layers again and has to get the same values
        self.llm.gradient_checkpointing_enable({"use_reentrant": False})
        compute_again = self.llm.model._gradient_checkpointing_func

        def through(layer, *inputs):
            self.again -= 1
            return compute_again(layer, *inputs) if self.again >= 0 else layer(*inputs)

        self.llm.model._gradient_checkpointing_func = through
        if can_compile():
            for layer in self.llm.model.layers:
                layer.compile()
        self.positions = positions
        self.weights = {name: weight for name, weight in self.llm.named_parameters() if weight.requires_grad}
        self.learning = self.weights | self.resampler
        self.gradient = torch.zeros(sum(weight.numel() for weight in self.learning.values()), device="cuda")
        for weight, gradient in zip(self.learning.values(), self.gradient.split([weight.numel() for weight in self.learning.values()])):
            weight.grad = gradient.view_as(weight)
        self.codec = Codec(self.processor.tokenizer, settings)
        self.view_slot, self.audio_slot = (self.codec.tokenizer.encode(slot, add_special_tokens=False)[0] for slot in (VIEW_SLOT, AUDIO_SLOT))

    def _go_on_from(self, folder: Path) -> None:
        from peft import LoraConfig, set_peft_model_state_dict
        from safetensors.torch import load_file

        before, now = LoraConfig.from_pretrained(folder), self.lora.peft_config["default"]
        if changed := [name for name in ("r", "lora_alpha", "target_modules") if getattr(before, name) != getattr(now, name)]:
            raise ValueError(f"the LoRA in {folder} is of another kind. Different: {', '.join(changed)}")
        left = set_peft_model_state_dict(self.lora, load_file(folder / ADAPTER))
        if left.unexpected_keys or any("lora_" in name for name in left.missing_keys):
            raise ValueError(f"the LoRA in {folder} doesn't fit the model")
        use_resampler(self.base, folder)

    def _take_out_resampler(self) -> dict[str, Any]:
        """Its weights learn in float32, because a step is often too small to change them in bf16. scores() puts them back, rounded to bf16 as in serving."""
        weights = {name: weight.requires_grad_() for name, weight in self.base.resampler.named_parameters()}
        for name in weights:
            module, _, last = name.rpartition(".")
            delattr(self.base.resampler.get_submodule(module), last)
        return weights

    def scores(self, part: dict[str, Any]):
        """The scores of all tokens where a learned token comes next."""
        import torch

        for name, weight in self.resampler.items():
            module, _, last = name.rpartition(".")
            setattr(self.base.resampler.get_submodule(module), last, weight.bfloat16())
        embeds = self.llm.model.embed_tokens(part["ids"])
        embeds[part["ids"] == self.view_slot] = encode_pictures(self.base, part["patches"], part["sizes"])[part["views"]].flatten(0, 1)
        if len(part["mel"]):
            embeds[part["ids"] == self.audio_slot] = encode_sound(self.base, part["mel"], part["seconds"]).flatten(0, 1)
        layers, positions = len(self.llm.model.layers), part["ids"].numel()
        kept = layers * self.positions // positions - OTHER_MEMORY
        self.again = 0 if positions <= self.positions else layers - max(0, kept)
        with torch.autocast("cuda", torch.bfloat16):
            hidden = self.llm.model(inputs_embeds=embeds, use_cache=False).last_hidden_state
        return self.llm.lm_head(hidden[part["rows"], part["columns"]].float())


def judge(scores, part: dict[str, Any]):
    """The loss of each learned token, whether it was the first choice, and the tokens, loss and right choices of each group."""
    import torch

    loss = torch.nn.functional.cross_entropy(scores, part["targets"], reduction="none")
    right = scores.argmax(-1) == part["targets"]
    counts = torch.zeros(len(GROUPS), 3, dtype=torch.double, device=loss.device)
    return loss, right, counts.index_add_(0, part["groups"], torch.stack([torch.ones_like(loss), loss.detach(), right], 1).double())


def objective(loss, weights, tokens):
    """What an update minimizes. tokens is the number of all its learned tokens on all cards, whatever their weights and sessions."""
    return (loss * weights).sum() / tokens


def no_counts():
    import torch

    return torch.zeros(len(GROUPS), 3, dtype=torch.double, device="cuda")


def table(counts) -> dict[str, Any]:
    rows = zip(("all", *GROUPS), [counts.sum(0).tolist(), *counts.tolist()])
    return {name: {"tokens": round(n), "loss": loss / n, "right": right / n} for name, (n, loss, right) in rows if n}


def log_probabilities(model: Model, parts: list[dict[str, Any]], count: int):
    """The log-probability of all that is learned in each of the count sessions of an update, and the number of its tokens. All cards have to call it together."""
    import torch

    found = torch.zeros(count, 2, dtype=torch.double, device="cuda")
    model.llm.eval()
    with torch.no_grad():
        for part in parts:
            loss, _, _ = judge(model.scores(part), part)
            found.index_add_(0, torch.tensor(part["sessions"], device="cuda")[part["rows"]], torch.stack([-loss, torch.ones_like(loss)], 1).double())
    model.llm.train()
    return over_cards(found).T


def weigh(pairs: list[dict[str, Any]], others: list[dict[str, Any]], now, before, tokens, beta: float, hold: float, count: float, teach: bool) -> None:
    """Set the weights of an update with pairs, so that learn() follows the gradient of its loss. All cards have to call it together.

    pairs are the batches in which sessions 0 and 1 are a pair, 2 and 3 the next one, and so on. others are the batches that are only imitated.
    now and before are the log-probabilities of what each session of the pairs learns, before is from the start of the training, and tokens is how many tokens that is.
    The loss of a pair is that of Grounded Policy Learning (arXiv 2612.04357, equations 1, 3 and 4): -log sigmoid(r - r'), where r is beta times what the log-probability has gained,
    r for the first and r' for the second, and hold times what the first has lost for each token.
    The loss of the update is count times the average over its pairs, and the average over all imitated tokens. With teach, the first session of each pair is imitated, too.
    """
    import torch

    first, second = (now - before).reshape(-1, 2).T
    apart = beta * torch.sigmoid(beta * (second - first))
    kept = hold * (first < 0) / tokens[::2]
    alone = over_cards(torch.tensor(sum(len(part["targets"]) for part in others), device=now.device))
    total = alone + tokens.sum()
    imitated = total / (alone + teach * tokens[::2].sum()).clamp(min=1)
    weights = total * count / len(first) * torch.stack([apart + kept, -apart], 1)
    weights[:, 0] += teach * imitated
    for part in pairs:
        session = torch.tensor(part["sessions"], device=now.device)[part["rows"]]
        part["weights"] = weights.flatten()[session].float()
        part["groups"][session % 2 == 0] = GROUPS.index("wanted")
    for part in others:
        part["weights"] *= imitated


def rate(step: int, steps: int, peak: float, warmup: float, floor: float) -> float:
    """Rises in a straight line, then falls along half a cosine."""
    rising = max(1, math.ceil(steps * warmup))
    if step <= rising:
        return peak * step / rising
    return peak * (floor + (1 - floor) * (1 + math.cos(math.pi * (step - rising) / (steps - rising))) / 2)


def learn(model: Model, optimizer, parts: list[dict[str, Any]], rates: Sequence[float], clip: float):
    """One update with the batches that this card takes in it. All cards have to call it together.

    Returns the counts of judge() on this card, and the length of the gradient of each group of the optimizer before it was cut to clip.
    Each batch then has the loss of its learned tokens, too.
    """
    import torch

    tokens, counts = over_cards(torch.tensor(sum(len(part["targets"]) for part in parts), device="cuda")), no_counts()
    for part in parts:
        loss, _, added = judge(model.scores(part), part)
        objective(loss, part["weights"], tokens).backward()
        part["loss"] = loss.detach()
        counts += added
    over_cards(model.gradient)
    norms = [torch.nn.utils.clip_grad_norm_(group["params"], clip, error_if_nonfinite=True) for group in optimizer.param_groups]
    for group, now in zip(optimizer.param_groups, rates, strict=True):
        group["lr"] = now
    optimizer.step()
    model.gradient.zero_()
    return counts, norms


def code_version(write: Write) -> str:
    """A hash of the code that decides what is learned, because a copy on a GPU machine has no commit."""
    digest = hashlib.sha256()
    for path in sorted({*Path(__file__).parent.glob("*.py"), Path(inspect.getfile(write))}):
        digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def begin(out: Path, run: dict[str, Any]) -> None:
    """Write down how this run is made, or refuse to go on with one that was made in another way."""
    path = out / "run.json"
    run = json.loads(json.dumps(run))
    if path.exists():
        before = json.loads(path.read_text())
        if changed := [name for name in run.keys() | before.keys() if run.get(name) != before.get(name)]:
            raise SystemExit(f"{out} has a run with other settings. Different: {', '.join(sorted(changed))}")
    out.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(run, indent=2) + "\n")


def save(out: Path, state: dict[str, Any]) -> None:
    import torch

    folder = out / "checkpoints"
    folder.mkdir(exist_ok=True)
    path = folder / f"{state['step']:08d}.pt"
    with open(path.with_suffix(".part"), "wb") as file:
        torch.save(state, file)
        file.flush()
        os.fsync(file.fileno())
    path.with_suffix(".part").replace(path)
    for old in sorted(folder.glob("*.pt"))[:-2]:
        old.unlink()


def export(out: Path, model: Model, before: Path | None) -> None:
    from safetensors.torch import save_file

    part = out / "final.part"
    shutil.rmtree(part, ignore_errors=True)
    model.lora.save_pretrained(part / "adapter", safe_serialization=True, save_embedding_layers=False)
    if model.resampler:
        save_file({name: weight.detach() for name, weight in model.resampler.items()}, part / "adapter" / RESAMPLER)
    elif before and (before / RESAMPLER).exists():
        shutil.copy(before / RESAMPLER, part / "adapter")
    model.codec.settings.save(part)
    shutil.copy(out / "run.json", part)
    part.rename(out / "final")
    shutil.rmtree(out / "checkpoints", ignore_errors=True)


def options(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m sd_server.native.train", description=__doc__, allow_abbrev=False,
                                     formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    add = parser.add_argument
    add("train", type=Path, help="list of training sessions")
    add("out", type=Path, help="folder for the log, the checkpoints and the result")
    add("--model", default=MODEL_ID, help="folder of the base model")
    add("--watch", type=Path, help="list of sessions whose loss is logged but not learned")
    add("--adapter", type=Path, help="folder with the LoRA of an earlier run, which goes on learning and brings its own rank, alpha and layers")
    add("--first", type=int, help="use only this many sessions from the start of the list")
    add("--max-views", type=int, default=9, help="1 for the overview alone, 9 for up to eight tiles as well")
    add("--max-output", type=int, default=48, help="most tokens that the model writes in a unit. Thoughts need more than actions and speech")
    add("--passes", type=int, default=2, help="how many times each session is learned")
    add("--seed", type=int, default=0, help="decides the first LoRA weights, the order and the dropout")
    add("--sessions", type=int, default=8, help="sessions in an update")
    add("--pairs", action="store_true", help="the list has pairs of sessions, and the model learns to prefer the first of each to the second")
    add("--beta", type=float, default=0.1, help="with --pairs, how much a gain in log-probability counts")
    add("--hold", type=float, default=1.0, help="with --pairs, how much it counts if the first of a pair gets less likely")
    add("--pairs-weight", type=float, default=1.0, help="with --pairs, how much their average loss counts next to that of all imitated tokens")
    add("--together", type=int, default=2, help="with --pairs, how many sessions that follow each other in the list stay in one update. 4 if two pairs belong together")
    add("--teach", action="store_true", help="with --pairs, also imitate the first session of each")
    add("--beside", type=Path, help="with --pairs, a second list, whose sessions are imitated in the same updates")
    add("--beside-sessions", type=int, default=32, help="sessions of --beside in an update")
    add("--positions", type=int, default=7000,
        help="positions that go through the model at once. A longer session goes alone, and some layers are computed twice so that it fits")
    add("--rank", type=int, default=32)
    add("--alpha", type=float, default=64)
    add("--dropout", type=float, default=0.05)
    add("--layers", nargs="+", default=list(LAYERS), help="layers that get a LoRA")
    add("--learning-rate", type=float, default=1e-4, help="highest learning rate")
    add("--resampler-learning-rate", type=float, help="lets the resampler learn too, which turns each view into 64 vectors. This is its highest learning rate")
    add("--warmup", type=float, default=0.03, help="share of the updates in which the learning rate rises")
    add("--floor", type=float, default=0.1, help="share of the highest learning rate that is left at the end")
    add("--betas", type=float, nargs=2, default=[0.9, 0.99])
    add("--weight-decay", type=float, default=0.0)
    add("--clip", type=float, default=1.0, help="largest norm of the gradient")
    add("--workers", type=int, default=4, help="processes for each GPU that read sessions")
    add("--log-every", type=int, default=10, help="updates between two lines of the log")
    add("--watch-every", type=int, default=200, help="updates between two looks at the watched sessions")
    add("--checkpoint-minutes", type=float, default=30)
    args = parser.parse_args(argv)
    if args.adapter:
        lora = json.loads((args.adapter / "adapter_config.json").read_text())
        parser.set_defaults(rank=lora["r"], alpha=lora["lora_alpha"], layers=sorted(lora["target_modules"]))
        args = parser.parse_args(argv)
    if args.pairs and (args.together % 2 or args.sessions % args.together):
        parser.error("--together has to be even, and --sessions a multiple of it")
    if not args.pairs and (args.teach or args.beside):
        parser.error("--teach and --beside need --pairs")
    return args


def main(argv: Sequence[str] | None = None, write: Write = write_session) -> None:
    args = options(argv)
    card, cards = int(os.environ.get("LOCAL_RANK", 0)), int(os.environ.get("WORLD_SIZE", 1))
    if (args.out / "final").exists():
        if card == 0:
            print(f"{args.out} is finished")
        return
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
    os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
    import torch

    settings = Settings(max_views=args.max_views, max_output=args.max_output)
    train, train_list = load(args.train, ("train",), args.first)
    if args.pairs:
        require_pairs(train, args.together)
    others, beside_list = load(args.beside, ("train",)) if args.beside else ([], None)
    watched, watch_list = load(args.watch, ("train", "dev")) if args.watch else ([], None)
    if card == 0:
        begin(args.out, {
            "model": {"id": MODEL_ID, "revision": REVISION}, "format": asdict(settings), "train": train_list, "beside": beside_list, "watch": watch_list,
            "adapter": args.adapter and sha256(args.adapter / ADAPTER),
            "resampler": sha256(args.adapter / RESAMPLER) if args.adapter and (args.adapter / RESAMPLER).exists() else None,
            "training": {name: value for name, value in vars(args).items() if name not in NOT_TRAINING},
            "write": f"{write.__module__}.{write.__qualname__}", "code": code_version(write),
        })
    torch.cuda.set_device(card)
    if cards > 1:
        torch.distributed.init_process_group("nccl")

    model = Model(args.model, settings, args.positions, args.seed, args.rank, args.alpha, args.dropout, args.layers, args.adapter, bool(args.resampler_learning_rate))
    groups = [{"params": [*model.weights.values()], "highest": args.learning_rate}]
    if model.resampler:
        groups.append({"params": [*model.resampler.values()], "highest": args.resampler_learning_rate})
    optimizer = torch.optim.AdamW(groups, betas=args.betas, weight_decay=args.weight_decay, fused=True)

    def updates(sessions: list[Session], path: Path, plan: list[np.ndarray]) -> Updates:
        return Updates(sessions, path.parent, plan, args.positions, model.codec, model.processor, write, card, cards)

    def log(line: dict[str, Any]) -> None:
        if card:
            return
        text = json.dumps(line)
        print(text, flush=True)
        with open(args.out / "log.jsonl", "a") as file:
            print(text, file=file)

    @torch.no_grad()
    def watch(step: int) -> None:
        order = [np.arange(k, min(k + args.sessions, len(watched))) for k in range(0, len(watched), args.sessions)]
        counts, all_right = no_counts(), torch.tensor(0, device="cuda")
        model.llm.eval()
        for some, parts in zip(order, batches(updates(watched, args.watch, order), 0, args.workers)):
            wrong = torch.zeros(len(some), device="cuda")
            for part in parts:
                _, right, added = judge(model.scores(part), part)
                counts += added
                wrong.index_add_(0, torch.tensor(part["sessions"], device="cuda")[part["rows"]], (~right).float())
            all_right += (over_cards(wrong) == 0).sum()
        model.llm.train()
        log({"step": step, "watched": table(over_cards(counts)), "sessions": len(watched), "sessions_all_right": all_right.item()})

    model.llm.train()
    if args.pairs:
        torch._dynamo.config.recompile_limit *= 2  # PyTorch compiles the layers once more for passes without a gradient
        order = [np.arange(k, min(k + args.sessions, len(train))) for k in range(0, len(train), args.sessions)]
        before = torch.cat([log_probabilities(model, parts, len(some))[0] for some, parts in zip(order, batches(updates(train, args.train, order), 0, args.workers))])
    done, spent = 0, 0.0
    if saved := sorted((args.out / "checkpoints").glob("*.pt")):
        state = torch.load(saved[-1], map_location="cpu", weights_only=True)
        with torch.no_grad():
            for name, weight in model.learning.items():
                weight.copy_(state["weights"][name])
        optimizer.load_state_dict(state["optimizer"])
        if card == 0:
            os.truncate(args.out / "log.jsonl", state["log"])
        done, spent = state["step"], state["seconds"]
    else:
        if card == 0:
            (args.out / "log.jsonl").unlink(missing_ok=True)
        if watched:
            watch(0)

    learning = updates(train, args.train, plan(len(train), args.passes, args.sessions, args.seed, args.together if args.pairs else 1))
    steps, incoming, beside = len(learning), batches(learning, done, args.workers), repeat([])
    if args.beside:
        beside = batches(updates(others, args.beside, fill(len(others), args.beside_sessions, steps, args.seed)), done, args.workers)
    began = saved_at = since = time.monotonic()
    counts, sessions, positions, waited, gains = no_counts(), 0, 0, 0.0, []
    for step in range(done + 1, steps + 1):
        asked = time.monotonic()
        parts, imitated = next(incoming), next(beside)
        waited += time.monotonic() - asked
        torch.manual_seed(int(np.random.SeedSequence([args.seed, step, card]).generate_state(1)[0]))
        if args.pairs:
            then = before[torch.from_numpy(learning.plan[step - 1]).cuda()]
            now, tokens = log_probabilities(model, parts, len(then))
            weigh(parts, imitated, now, then, tokens, args.beta, args.hold, args.pairs_weight, args.teach)
            gains.append((now - then).reshape(-1, 2))
            parts = parts + imitated
        added, norms = learn(model, optimizer, parts, [rate(step, steps, group["highest"], args.warmup, args.floor) for group in optimizer.param_groups], args.clip)
        counts += added
        positions += sum(part["ids"].numel() for part in parts)
        sessions += len(learning.plan[step - 1]) + (args.beside_sessions if args.beside else 0)

        logged = step % args.log_every == 0 or step == steps
        if logged:
            learned = table(over_cards(counts))
            positions = over_cards(torch.tensor(positions, device="cuda")).item()
            memory = over_cards(torch.tensor(torch.cuda.max_memory_reserved(), device="cuda"), "MAX").item()
            seconds = time.monotonic() - since
            log({"step": step, "of": steps, "learned": learned, "learning_rate": optimizer.param_groups[0]["lr"],
                 **dict(zip(("gradient_norm", "resampler_gradient_norm"), map(float, norms))),
                 **({"gains": torch.cat(gains).mean(0).tolist()} if gains else {}),
                 "cards": cards, "sessions_per_second": round(sessions / seconds, 3), "positions_per_second": round(positions / seconds),
                 "waiting_for_data": round(waited / seconds, 3), "peak_memory_gb": round(memory / 1e9, 1),
                 "hours": round((spent + time.monotonic() - began) / 3600, 3)})
            counts, sessions, positions, waited, gains = no_counts(), 0, 0, 0.0, []
            since = time.monotonic()
        if watched and (step % args.watch_every == 0 or step == steps):
            paused = time.monotonic()
            watch(step)
            since += time.monotonic() - paused
        if card == 0 and logged and step < steps and time.monotonic() - saved_at > args.checkpoint_minutes * 60:
            save(args.out, {"step": step, "seconds": spent + time.monotonic() - began, "optimizer": optimizer.state_dict(),
                            "weights": {name: weight.detach() for name, weight in model.learning.items()},
                            "log": (args.out / "log.jsonl").stat().st_size})
            saved_at = time.monotonic()
    if card == 0:
        export(args.out, model, args.adapter)
    if cards > 1:
        torch.distributed.destroy_process_group()


if __name__ == "__main__":
    main()
