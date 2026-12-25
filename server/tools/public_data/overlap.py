"""Compares the goals of AgentNet with the instructions of OSWorld, which must not enter training in other words either.

Each goal gets two scores with the closest OSWorld task: the cosine of two sentence vectors, and the share of common words,
where a word counts more the rarer it is.
"""

import json
import math
import re
import tarfile
import urllib.request
from collections import Counter
from pathlib import Path

from public_data.tasks import load

OSWORLD = ("61d031b59b60e8fa350181fbcb522d116552a789", "824274da89357f35f0be3d2dcb5c1f568c0ebf80")
MODEL = ("sentence-transformers/paraphrase-multilingual-mpnet-base-v2", "4328cf26390c98c5e3c738b4460a05b95f4911f5")


def osworld() -> list[tuple[str, str]]:
    """The id and the text of every task in either version."""
    found = set()
    for commit in OSWORLD:
        with urllib.request.urlopen(f"https://codeload.github.com/xlang-ai/OSWorld/tar.gz/{commit}", timeout=120) as packed:
            with tarfile.open(fileobj=packed, mode="r|gz") as archive:
                for member in archive:
                    parts = Path(member.name).parts
                    if member.isfile() and parts[1:2] == ("evaluation_examples",) and len(parts) > 3 and member.name.endswith(".json"):
                        task = json.loads(archive.extractfile(member).read())
                        if isinstance(task, dict) and task.get("instruction"):
                            found.add((Path(member.name).stem, task["instruction"]))
    return sorted(found)


def bag(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.lower()))


def by_words(goals: list[str], tests: list[str]) -> list[tuple[float, int]]:
    ours, theirs = list(map(bag, goals)), list(map(bag, tests))
    seen = Counter(word for words in ours + theirs for word in words)
    weight = {word: math.log(len(ours + theirs) / count) for word, count in seen.items()}
    totals = [sum(weight[word] for word in words) for words in theirs]
    best = []
    for words in ours:
        own, top = sum(weight[word] for word in words), (0.0, 0)
        for index, (other, total) in enumerate(zip(theirs, totals)):
            both = sum(weight[word] for word in words & other)
            if both and both / (own + total - both) > top[0]:
                top = both / (own + total - both), index
        best.append(top)
    return best


def by_meaning(goals: list[str], tests: list[str]) -> list[tuple[float, int]]:
    import torch
    from transformers import AutoModel, AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(MODEL[0], revision=MODEL[1])
    model = AutoModel.from_pretrained(MODEL[0], revision=MODEL[1], use_safetensors=True).eval()

    @torch.inference_mode()
    def vectors(texts: list[str]) -> torch.Tensor:
        order = sorted(range(len(texts)), key=lambda index: len(texts[index]))
        out = torch.empty(len(texts), model.config.hidden_size)
        for at in range(0, len(order), 128):
            batch = tokenizer([texts[index] for index in order[at : at + 128]], padding=True, truncation=True, max_length=256, return_tensors="pt")
            mask = batch["attention_mask"].unsqueeze(-1).float()
            summed = (model(**batch).last_hidden_state * mask).sum(1)
            out[order[at : at + 128]] = torch.nn.functional.normalize(summed / mask.sum(1), dim=1)
        return out

    score, index = (vectors(goals) @ vectors(tests).T).max(1)
    return list(zip(score.tolist(), index.tolist()))


def write(root: Path):
    tests = osworld()
    tasks = [(task["id"], task["goal"]) for task in load(root) if not task["repeat"]]
    goals, texts = [goal for _, goal in tasks], [text for _, text in tests]
    with open(root / "overlap.jsonl", "w", encoding="utf-8") as sink:
        for (name, _), meaning, words in zip(tasks, by_meaning(goals, texts), by_words(goals, texts)):
            row = {"id": name, "meaning": round(meaning[0], 4), "closest": tests[meaning[1]][0], "words": round(words[0], 4)}
            sink.write(json.dumps(row | {"closest in words": tests[words[1]][0]}) + "\n")
