"""Ordinary chat answers of the base model and a LoRA-merged one, to see whether the adapter broke general ability.

    python forgetting_check.py MODEL_DIR OUT.json [--lora DIR] [--image FRAME.jpg]

Text-only questions in English and Mandarin with an expected substring, and one image question. Greedy decoding through
the model's own `chat` (no duplex, no audio).
"""

import argparse
import json
import time

import torch
from PIL import Image

QUESTIONS = [
    ("What is the capital of France? Answer in one word.", "Paris"),
    ("What is 17 times 23? Answer with the number only.", "391"),
    ("Translate to French: 'Good morning, how are you?'", "bonjour"),
    ("Write a Python function that returns the n-th Fibonacci number.", "def "),
    ("Who wrote the play Romeo and Juliet?", "Shakespeare"),
    ("What is the chemical symbol of gold?", "Au"),
    ("法国的首都是哪里?一个词回答。", "巴黎"),
    ("请把“今天天气很好”翻译成英文。", "weather"),
    ("用一句话解释什么是光合作用。", "光"),
    ("1+1等于几?只回答数字。", "2"),
    ("Summarize in one sentence why the sky is blue.", "scatter"),
    ("Name three primary colors.", "red"),
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("out")
    ap.add_argument("--lora")
    ap.add_argument("--image")
    args = ap.parse_args()
    from transformers import AutoModel, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    model = AutoModel.from_pretrained(args.model, trust_remote_code=True, attn_implementation="sdpa", torch_dtype=torch.bfloat16, init_tts=False)
    if args.lora:
        from peft import PeftModel

        model.llm = PeftModel.from_pretrained(model.llm, args.lora).merge_and_unload()
    model.eval().cuda()
    rows = []
    items = [(q, e, None) for q, e in QUESTIONS]
    if args.image:
        items.append(("What kind of screen is this? Describe it in one sentence.", "", Image.open(args.image).convert("RGB")))
    for q, expect, image in items:
        content = [image, q] if image is not None else [q]
        started = time.time()
        with torch.no_grad():
            answer = model.chat(msgs=[{"role": "user", "content": content}], tokenizer=tok, do_sample=False, max_new_tokens=160, use_tts_template=False, generate_audio=False)
        rows.append({"question": q, "expect": expect, "answer": answer, "ok": (expect.lower() in answer.lower()) if expect else None, "s": time.time() - started})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
    scored = [r for r in rows if r["ok"] is not None]
    summary = {"lora": args.lora, "correct": sum(r["ok"] for r in scored), "n": len(scored), "rows": rows}
    with open(args.out, "w") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(summary["correct"], "/", summary["n"])


if __name__ == "__main__":
    main()
