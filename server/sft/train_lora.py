"""LoRA SFT of the MiniCPM-o 4.5 language model on cached duplex units.

    python train_lora.py MODEL_DIR TRAIN_CACHE EVAL_CACHE OUT_DIR [--epochs 2] [--lr 1e-4] [--rank 32] [--batch 4] [--accum 2]

Only the language model is loaded. A sample is the system prompt followed by its units (see layout.py); the loss is the
cross entropy of the tokens the model writes in each unit (listen, or speak + command + turn and chunk end). Checkpoints
(adapter, optimizer, step) are written every --save-every steps and the newest one is resumed from automatically.
"""

import argparse
import json
import math
import random
import sys
import time
from pathlib import Path

import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).parent))


def build(row: dict, embed, prompts: dict[str, torch.Tensor], ids: dict[str, int], device: str, tokenizer):
    frames = row.get("frames_vis") or [row["vis"]]
    n_units = len(row["targets"])
    unit_frame = row.get("unit_frame") or [0] * n_units
    texts = row.get("text") or [None] * n_units
    prompt_ids = prompts[row.get("prompt", "coord")]
    pieces = [embed(prompt_ids)]
    labels = [torch.full((len(prompt_ids),), -100)]

    def tokens(token_ids: list[int], supervised: bool):
        t = torch.tensor(token_ids, device=device)
        pieces.append(embed(t))
        labels.append(t.cpu() if supervised else torch.full((len(token_ids),), -100))

    def media(e: torch.Tensor):
        pieces.append(e.to(device))
        labels.append(torch.full((e.shape[0],), -100))

    for u, target in enumerate(row["targets"]):
        tokens([ids["<unit>"]], False)
        vis = frames[unit_frame[u]]
        for s in range(vis.shape[0]):
            open_, close = ("<image>", "</image>") if s == 0 else ("<slice>", "</slice>")
            tokens([ids[open_]], False)
            media(vis[s])
            tokens([ids[close]], False)
        media(row["audio"][u])
        if texts[u]:
            tokens(tokenizer.encode(texts[u], add_special_tokens=False), False)
        tokens(target, True)
        tokens([ids["</unit>"]], False)
    return torch.cat(pieces), torch.cat(labels)


def collate(batch):
    length = max(e.shape[0] for e, _ in batch)
    hidden = batch[0][0].shape[1]
    emb = torch.zeros(len(batch), length, hidden, dtype=batch[0][0].dtype, device=batch[0][0].device)
    lab = torch.full((len(batch), length), -100)
    mask = torch.zeros(len(batch), length, dtype=torch.long)
    for i, (e, l) in enumerate(batch):
        emb[i, : e.shape[0]] = e
        lab[i, : l.shape[0]] = l
        mask[i, : e.shape[0]] = 1
    return emb, lab, mask


def loss_of(llm, emb, lab, mask):
    logits = llm(inputs_embeds=emb, attention_mask=mask).logits
    shift_logits, shift_labels = logits[:, :-1].float(), lab[:, 1:].to(logits.device)
    loss = F.cross_entropy(shift_logits.reshape(-1, shift_logits.shape[-1]), shift_labels.reshape(-1), ignore_index=-100, reduction="sum")
    n = (shift_labels != -100).sum()
    correct = ((shift_logits.argmax(-1) == shift_labels) & (shift_labels != -100)).sum()
    return loss, n, correct


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("train_cache")
    ap.add_argument("eval_cache")
    ap.add_argument("out")
    ap.add_argument("--epochs", type=float, default=2.0)
    ap.add_argument("--max-steps", type=int)
    ap.add_argument("--lr", type=float, default=1e-4)
    ap.add_argument("--rank", type=int, default=32)
    ap.add_argument("--alpha", type=int, default=64)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--accum", type=int, default=2)
    ap.add_argument("--save-every", type=int, default=200)
    ap.add_argument("--eval-every", type=int, default=100)
    ap.add_argument("--eval-n", type=int, default=200)
    ap.add_argument("--init-adapter")
    ap.add_argument("--more-cache", nargs="*", default=[])
    ap.add_argument("--extra-cache")
    ap.add_argument("--extra-n", type=int, default=0)
    ap.add_argument("--extra-eval")
    ap.add_argument("--no-checkpointing", action="store_true")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    device = "cuda"

    from peft import LoraConfig, PeftModel, get_peft_model
    from transformers import AutoModel, AutoTokenizer
    from sd_server.model.prompt import GROUNDED_PROMPT, SYSTEM_PROMPT

    tok = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    full = AutoModel.from_pretrained(args.model, trust_remote_code=True, attn_implementation="sdpa", torch_dtype=torch.bfloat16)
    llm = full.llm
    del full
    llm.to(device)
    ids = {t: tok.convert_tokens_to_ids(t) for t in ("<unit>", "</unit>", "<image>", "</image>", "<slice>", "</slice>")}
    prompts = {name: torch.tensor(tok.encode("<|im_start|>system\n" + text + "<|im_end|>", add_special_tokens=False), device=device) for name, text in (("coord", SYSTEM_PROMPT), ("ground", GROUNDED_PROMPT))}

    ckpts = sorted(out.glob("step-*"), key=lambda p: int(p.name.split("-")[1]))
    config = LoraConfig(r=args.rank, lora_alpha=args.alpha, lora_dropout=0.05, target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"], task_type="CAUSAL_LM")
    if ckpts:
        model = PeftModel.from_pretrained(llm, ckpts[-1], is_trainable=True)
    elif args.init_adapter:
        model = PeftModel.from_pretrained(llm, args.init_adapter, is_trainable=True)
    else:
        model = get_peft_model(llm, config)
    model.print_trainable_parameters()
    if not args.no_checkpointing:
        model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
        model.enable_input_require_grads()
    embed = model.get_base_model().model.embed_tokens

    def listed(directory: str) -> list[Path]:
        valid = Path(directory) / "valid.json"
        if valid.exists():
            return [Path(directory) / name for name in json.loads(valid.read_text())]
        return sorted(Path(directory).glob("*.pt"))

    train_files = listed(args.train_cache)
    for more in args.more_cache:
        train_files += listed(more)
    if args.extra_cache:
        extra = sorted(Path(args.extra_cache).glob("*.pt"))
        random.Random(1).shuffle(extra)
        train_files += extra[: args.extra_n]
    eval_files = listed(args.eval_cache)[: args.eval_n]
    if args.extra_eval:
        eval_files += listed(args.extra_eval)[: args.eval_n]
    steps_per_epoch = len(train_files) // (args.batch * args.accum)
    total = args.max_steps or int(steps_per_epoch * args.epochs)
    print(f"{len(train_files)} train, {len(eval_files)} eval, {total} steps", flush=True)

    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=args.lr, weight_decay=0.0, betas=(0.9, 0.99))
    warmup = max(1, int(0.03 * total))
    sched = torch.optim.lr_scheduler.LambdaLR(opt, lambda s: min(1.0, (s + 1) / warmup) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, s / total)))))
    step = 0
    if ckpts:
        state = torch.load(ckpts[-1] / "state.pt", map_location="cpu")
        opt.load_state_dict(state["opt"])
        sched.load_state_dict(state["sched"])
        step = state["step"]
        print("resumed at", step, flush=True)

    def load(path: Path):
        row = torch.load(path)
        return build(row, embed, prompts, ids, device, tok)

    def evaluate() -> dict:
        model.eval()
        tot = n = correct = 0
        with torch.no_grad():
            for i in range(0, len(eval_files), args.batch):
                emb, lab, mask = collate([load(p) for p in eval_files[i:i + args.batch]])
                l, c, k = loss_of(model, emb, lab, mask)
                tot += l.item()
                n += c.item()
                correct += k.item()
        model.train()
        return {"eval_loss": tot / n, "eval_token_acc": correct / n}

    log = open(out / "log.jsonl", "a")
    model.train()
    order_rng = random.Random(0)
    seen = step * args.batch * args.accum
    start_seen = seen
    started = time.time()
    tokens_seen = 0
    window_loss = window_tokens = 0.0
    torch.cuda.reset_peak_memory_stats()
    while step < total:
        epoch, offset = divmod(seen, len(train_files))
        order = list(range(len(train_files)))
        random.Random(epoch).shuffle(order)
        micro = []
        for _ in range(args.accum):
            idx = [order[(offset + j) % len(order)] for j in range(args.batch)]
            offset += args.batch
            micro.append([train_files[i] for i in idx])
        seen += args.batch * args.accum
        batches = [collate([load(p) for p in m]) for m in micro]
        total_targets = sum((lab[:, 1:] != -100).sum().item() for _, lab, _ in batches)
        for emb, lab, mask in batches:
            l, c, _ = loss_of(model, emb, lab, mask)
            (l / total_targets).backward()
            window_loss += l.item()
            window_tokens += c.item()
            tokens_seen += int(mask.sum().item())
        torch.nn.utils.clip_grad_norm_(params, 1.0)
        opt.step()
        sched.step()
        opt.zero_grad(set_to_none=True)
        step += 1
        if step % 10 == 0:
            row = {"step": step, "loss": window_loss / window_tokens, "lr": sched.get_last_lr()[0], "tokens_per_s": tokens_seen / (time.time() - started), "samples_per_s": (seen - start_seen) / (time.time() - started),
                   "peak_mem_gb": torch.cuda.max_memory_allocated() / 1e9, "elapsed_s": time.time() - started}
            window_loss = window_tokens = 0.0
            if step % args.eval_every == 0:
                row.update(evaluate())
            print(json.dumps(row), flush=True)
            log.write(json.dumps(row) + "\n")
            log.flush()
        if step % args.save_every == 0 or step == total:
            d = out / f"step-{step}"
            model.save_pretrained(d)
            torch.save({"opt": opt.state_dict(), "sched": sched.state_dict(), "step": step}, d / "state.pt")
            for old in sorted(out.glob("step-*"), key=lambda p: int(p.name.split("-")[1]))[:-2]:
                for f in old.iterdir():
                    f.unlink()
                old.rmdir()
    model.save_pretrained(out / "final")
    print("done", flush=True)


if __name__ == "__main__":
    main()
