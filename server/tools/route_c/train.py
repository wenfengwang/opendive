"""Supervised fine-tuning of the student executor on `dataset.py` samples, rendered exactly as the serving engine renders a request.

    python -m route_c.train --model DIR --data train.jsonl --dev dev.jsonl --out RUN --mode lora|full [--rank 64] [--lr 1e-4] ...

A sample's prompt is the model's own chat template over the recorded `messages` with the generation prompt and
`enable_thinking=False` (the `chat_template_kwargs` the cascade sends), and its answer is `target` plus the end-of-turn token; the
loss covers the answer only. The picture is the recorded JPEG, through the model's own processor. The vision tower stays frozen.
`--mode lora` trains low-rank adapters on every linear layer of the language model; `full` trains all language-model weights.
Every `--save-every` steps the trainable weights, optimizer and position go to RUN/ckpt (the machine is preemptible); a run started
again with the same RUN resumes from there. Every `--log-every` steps a line goes to RUN/log.jsonl (loss, learning rate, tokens per second, memory); every `--eval-every` steps
the answer-token loss and accuracy on `--dev` go there too. The final weights (adapters merged) go to RUN/final with the processor
files, ready for SGLang or vLLM; the base checkpoint's multi-token-prediction weights are copied over unchanged so speculative
decoding still works.
"""

import argparse
import json
import math
import random
import shutil
import time
from pathlib import Path

import torch
from PIL import Image

END = "<|im_end|>"


def load(path: str, limit: int | None = None, seed: int = 0) -> list[dict]:
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    if limit is not None and len(rows) > limit:
        rows = random.Random(seed).sample(rows, limit)
    return rows


def template_messages(messages: list[dict]) -> tuple[list[dict], list[Image.Image]]:
    out, images = [], []
    for m in messages:
        if isinstance(m["content"], list):
            parts = []
            for part in m["content"]:
                if part["type"] == "image":
                    images.append(Image.open(part["image"]).convert("RGB"))
                    parts.append({"type": "image"})
                else:
                    parts.append({"type": "text", "text": part["text"]})
            out.append({"role": m["role"], "content": parts})
        else:
            out.append({"role": m["role"], "content": m["content"]})
    return out, images


def encode(processor, sample: dict, max_len: int) -> dict | None:
    messages, images = template_messages(sample["messages"])
    prompt = processor.apply_chat_template(messages, add_generation_prompt=True, tokenize=False, enable_thinking=False)
    full = prompt + sample["target"] + END
    kw = {"images": images} if images else {}
    whole = processor(text=[full], return_tensors="pt", **kw)
    head = processor(text=[prompt], return_tensors="pt", **kw)
    n = head["input_ids"].shape[1]
    ids = whole["input_ids"][0]
    if ids.shape[0] > max_len or not torch.equal(ids[:n], head["input_ids"][0]):
        return None
    labels = ids.clone()
    labels[:n] = -100
    out = {k: v for k, v in whole.items()}
    out["labels"] = labels[None]
    return out


class Samples(torch.utils.data.Dataset):
    def __init__(self, rows: list[dict], processor, max_len: int):
        self.rows, self.processor, self.max_len = rows, processor, max_len

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, i: int) -> dict | None:
        return encode(self.processor, self.rows[i], self.max_len)


def first(batch: list) -> dict | None:
    return batch[0]


def lora_targets(model) -> list[str]:
    names = set()
    for name, module in model.named_modules():
        if isinstance(module, torch.nn.Linear) and "visual" not in name and "lm_head" not in name and "mtp" not in name:
            names.add(name.split(".")[-1])
    return sorted(names)


def to_device(batch: dict, device: str) -> dict:
    return {k: (v.to(device) if torch.is_tensor(v) else v) for k, v in batch.items()}


@torch.no_grad()
def evaluate(model, loader, device: str, limit: int) -> dict:
    model.eval()
    loss_sum = tokens = right = 0.0
    lines_right = lines = 0
    for i, batch in enumerate(loader):
        if i >= limit:
            break
        if batch is None:
            continue
        batch = to_device(batch, device)
        labels = batch.pop("labels")
        logits = model(**batch).logits[0, :-1].float()
        target = labels[0, 1:]
        mask = target != -100
        loss_sum += torch.nn.functional.cross_entropy(logits[mask], target[mask], reduction="sum").item()
        guess = logits[mask].argmax(-1)
        right += (guess == target[mask]).sum().item()
        tokens += mask.sum().item()
        lines += 1
        lines_right += int(bool((guess == target[mask]).all()))
    model.train()
    return {"dev_loss": loss_sum / max(tokens, 1), "dev_token_acc": right / max(tokens, 1), "dev_exact": lines_right / max(lines, 1), "dev_n": lines}


def copy_mtp(base: Path, out: Path) -> int:
    from safetensors import safe_open
    from safetensors.torch import save_file

    index = json.loads((base / "model.safetensors.index.json").read_text())
    keys = [k for k in index["weight_map"] if k.startswith("mtp.")]
    if not keys:
        return 0
    tensors = {}
    for shard in sorted({index["weight_map"][k] for k in keys}):
        with safe_open(str(base / shard), "pt") as f:
            for k in keys:
                if index["weight_map"][k] == shard:
                    tensors[k] = f.get_tensor(k)
    save_file(tensors, str(out / "mtp.safetensors"), metadata={"format": "pt"})
    mine = out / "model.safetensors.index.json"
    if mine.exists():
        data = json.loads(mine.read_text())
    else:
        single = out / "model.safetensors"
        from safetensors import safe_open as so

        with so(str(single), "pt") as f:
            data = {"metadata": {}, "weight_map": {k: "model.safetensors" for k in f.keys()}}
    data["weight_map"].update({k: "mtp.safetensors" for k in keys})
    mine.write_text(json.dumps(data, indent=1))
    return len(keys)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", required=True)
    p.add_argument("--data", required=True)
    p.add_argument("--dev")
    p.add_argument("--out", required=True)
    p.add_argument("--mode", choices=["lora", "full"], default="lora")
    p.add_argument("--rank", type=int, default=64)
    p.add_argument("--alpha", type=int, default=128)
    p.add_argument("--dropout", type=float, default=0.05)
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--min-lr-ratio", type=float, default=0.1)
    p.add_argument("--warmup", type=float, default=0.03)
    p.add_argument("--epochs", type=float, default=1.0)
    p.add_argument("--accum", type=int, default=8)
    p.add_argument("--max-len", type=int, default=6144)
    p.add_argument("--limit", type=int)
    p.add_argument("--keep-none", type=float, default=1.0, help="share of executor samples whose answer is only `none` to keep (the rest are dropped at random)")
    p.add_argument("--split", default="train", help="train only on samples of this split (`dataset.split_of`); dev, holdout and other samples are never trained on")
    p.add_argument("--log-every", type=int, default=10)
    p.add_argument("--eval-every", type=int, default=200)
    p.add_argument("--eval-n", type=int, default=300)
    p.add_argument("--save-every", type=int, default=100)
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args()

    from transformers import AutoModelForImageTextToText, AutoProcessor

    torch.manual_seed(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "args.json").write_text(json.dumps(vars(args), indent=1))
    device = "cuda"
    processor = AutoProcessor.from_pretrained(args.model)
    model = AutoModelForImageTextToText.from_pretrained(args.model, dtype=torch.bfloat16, attn_implementation="sdpa").to(device)
    model.config.use_cache = False
    for name, param in model.named_parameters():
        param.requires_grad = args.mode == "full" and "visual" not in name
    if args.mode == "lora":
        from peft import LoraConfig, get_peft_model

        targets = lora_targets(model)
        config = LoraConfig(r=args.rank, lora_alpha=args.alpha, lora_dropout=args.dropout, target_modules=targets,
                            exclude_modules=r".*(visual|mtp).*", bias="none")
        model = get_peft_model(model, config)
        print("lora targets", targets, flush=True)
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    if args.mode == "lora":
        model.enable_input_require_grads()
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total = sum(p.numel() for p in model.parameters())
    print(f"trainable {trainable / 1e6:.1f} M of {total / 1e6:.1f} M", flush=True)

    rows = [r for r in load(args.data) if r.get("split", "train") == args.split]
    pick = random.Random(args.seed + 1)
    rows = [r for r in rows if r.get("kind") != "exec" or r["target"] != "none" or pick.random() < args.keep_none]
    if args.limit is not None and len(rows) > args.limit:
        rows = random.Random(args.seed).sample(rows, args.limit)
    random.Random(args.seed).shuffle(rows)
    print(f"{len(rows)} training samples ({sum(r.get('kind') == 'judge' for r in rows)} judge, {sum(r['target'] == 'none' for r in rows)} none)", flush=True)
    train = torch.utils.data.DataLoader(Samples(rows * math.ceil(args.epochs), processor, args.max_len), batch_size=1, shuffle=False, num_workers=args.workers,
                                        collate_fn=first, prefetch_factor=4, persistent_workers=True)
    dev = None
    if args.dev:
        dev = torch.utils.data.DataLoader(Samples(load(args.dev, args.eval_n, 1), processor, args.max_len), batch_size=1, num_workers=4, collate_fn=first)
    steps = math.ceil(len(rows) * args.epochs / args.accum)
    params = [p for p in model.parameters() if p.requires_grad]
    optim = torch.optim.AdamW(params, lr=args.lr, betas=(0.9, 0.99), weight_decay=0.0, fused=True)
    warm = max(1, int(steps * args.warmup))

    def lr_at(step: int) -> float:
        if step < warm:
            return args.lr * (step + 1) / warm
        progress = (step - warm) / max(1, steps - warm)
        return args.lr * (args.min_lr_ratio + (1 - args.min_lr_ratio) * 0.5 * (1 + math.cos(math.pi * progress)))

    log = (out / "log.jsonl").open("a")
    model.train()
    step = micro = skipped = 0
    ckpt = out / "ckpt"
    if (ckpt / "state.pt").exists():
        state = torch.load(ckpt / "state.pt", map_location="cpu", weights_only=False)
        named = dict(model.named_parameters())
        with torch.no_grad():
            for k, v in torch.load(ckpt / "weights.pt", map_location="cpu").items():
                named[k].copy_(v)
        optim.load_state_dict(state["optim"])
        step, micro, skipped = state["step"], state["micro"], state["skipped"]
        log.write(json.dumps({"resumed": True, "step": step, "micro": micro, "at": time.time()}) + "\n")
        print(f"resumed at step {step}", flush=True)
        train = torch.utils.data.DataLoader(Samples((rows * math.ceil(args.epochs + 1))[micro + skipped:], processor, args.max_len), batch_size=1, shuffle=False,
                                            num_workers=args.workers, collate_fn=first, prefetch_factor=4, persistent_workers=True)
    window_loss = window_tokens = window_answer = 0.0
    window_start = time.time()
    began = time.time()
    if dev is not None:
        record = {"step": 0, **evaluate(model, dev, device, args.eval_n)}
        log.write(json.dumps(record) + "\n")
        log.flush()
        print(record, flush=True)
    epoch = 0
    while step < steps:
        for batch in train:
            if batch is None:
                skipped += 1
                continue
            batch = to_device(batch, device)
            n_answer = int((batch["labels"] != -100).sum())
            loss = model(**batch).loss
            (loss / args.accum).backward()
            window_loss += loss.item() * n_answer
            window_answer += n_answer
            window_tokens += batch["input_ids"].shape[1]
            micro += 1
            if micro % args.accum:
                continue
            for group in optim.param_groups:
                group["lr"] = lr_at(step)
            norm = torch.nn.utils.clip_grad_norm_(params, 1.0)
            optim.step()
            optim.zero_grad(set_to_none=True)
            step += 1
            if step % args.log_every == 0:
                elapsed = time.time() - window_start
                record = {"step": step, "of": steps, "epoch": epoch, "loss": window_loss / max(window_answer, 1), "answer_tokens": window_answer, "lr": lr_at(step - 1),
                          "grad_norm": float(norm), "tokens_per_s": window_tokens / elapsed, "samples": micro, "skipped": skipped,
                          "mem_gb": torch.cuda.max_memory_allocated() / 1e9, "elapsed_s": time.time() - began}
                log.write(json.dumps(record) + "\n")
                log.flush()
                print(record, flush=True)
                window_loss = window_tokens = window_answer = 0.0
                window_start = time.time()
            if dev is not None and step % args.eval_every == 0:
                record = {"step": step, **evaluate(model, dev, device, args.eval_n)}
                log.write(json.dumps(record) + "\n")
                log.flush()
                print(record, flush=True)
            if args.save_every and step % args.save_every == 0:
                ckpt.mkdir(exist_ok=True)
                torch.save({k: v.detach().cpu() for k, v in model.named_parameters() if v.requires_grad}, ckpt / "weights.tmp")
                torch.save({"optim": optim.state_dict(), "step": step, "micro": micro, "skipped": skipped}, ckpt / "state.tmp")
                (ckpt / "weights.tmp").replace(ckpt / "weights.pt")
                (ckpt / "state.tmp").replace(ckpt / "state.pt")
            if step >= steps:
                break
        epoch += 1
    if dev is not None:
        record = {"step": step, "final": True, **evaluate(model, dev, device, args.eval_n)}
        log.write(json.dumps(record) + "\n")
        log.flush()
        print(record, flush=True)
    final = out / "final"
    if args.mode == "lora":
        model.save_pretrained(out / "adapter")
        model = model.merge_and_unload()
    model.save_pretrained(final, safe_serialization=True)
    processor.save_pretrained(final)
    for name in ("chat_template.jinja", "generation_config.json", "preprocessor_config.json", "video_preprocessor_config.json", "tokenizer.json", "tokenizer_config.json", "vocab.json", "merges.txt"):
        if (Path(args.model) / name).exists() and not (final / name).exists():
            shutil.copy(Path(args.model) / name, final / name)
    print("mtp tensors copied", copy_mtp(Path(args.model), final), flush=True)
    print(f"done in {(time.time() - began) / 60:.1f} min, {step} steps, {skipped} samples skipped", flush=True)


if __name__ == "__main__":
    main()
