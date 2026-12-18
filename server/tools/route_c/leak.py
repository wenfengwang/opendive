"""The training and evaluation boundary: generated sentences must not be S2 or S3 sentences, nor near copies of them.

    PYTHONPATH=tools:src python -m route_c.leak --start 0 --count 20000

Evaluation text is every request and cue of `closed_loop.tasks.TASKS` (S2, S3, S1, the ladders) and every sentence of the S3 replay
cast (`explore_f.cast`). A generated sentence is rejected when its character n-gram overlap with any of them reaches `LIMIT`
(Jaccard of 3-grams for English, 2-grams for Chinese, after case, punctuation and spaces are dropped), or when it names one of
the entities that S2 tasks are about (`ENTITIES`).
"""

import argparse
import re
import unicodedata
from functools import lru_cache

LIMIT = 0.5
ENTITIES = (
    "anna", "maria", "boston", "apollo", "alice", "carol", "bob", "david", "berlin", "peter", "lisa", "mike", "sarah", "headphones", "keyboard", "webcam",
    "buy milk", "hello world", "goodbye", "wireless mouse", "laptop", "express shipping", "japan", "reports", "budget file", "newsletter signup", "fix login bug",
    "1047", "7391", "5124", "stay signed in", "dark mode", "bluetooth", "location services", "dark", "张伟", "王芳", "上海", "阿波罗", "李娜", "陈静", "王强", "刘洋",
    "柏林", "郭靖", "丽莎", "小李", "小王", "莎拉", "耳机", "键盘", "摄像头", "音箱", "买牛奶", "你好世界", "再见", "无线鼠标", "笔记本电脑", "加急配送", "日本", "报告",
    "预算表", "修复登录问题", "保持登录", "深色模式", "蓝牙", "定位服务", "验证码",
)


def canon(text: str) -> str:
    return re.sub(r"\s+", "", "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if not unicodedata.category(c).startswith("P")))


def grams(text: str) -> frozenset[str]:
    s = canon(text)
    n = 2 if any("一" <= c <= "鿿" for c in s) else 3
    return frozenset(s[i:i + n] for i in range(max(1, len(s) - n + 1)))


@lru_cache(maxsize=1)
def evaluation_texts() -> tuple[str, ...]:
    from closed_loop.tasks import TASKS
    from explore_f.cast import all_texts

    texts = {x for t in TASKS.values() for x in (t.utterance, t.cue) if x}
    texts |= set(all_texts())
    return tuple(sorted(texts))


@lru_cache(maxsize=1)
def _indexed() -> tuple[tuple[str, frozenset[str]], ...]:
    return tuple((t, grams(t)) for t in evaluation_texts())


def closest(text: str) -> tuple[str, float]:
    mine = grams(text)
    best, score = "", 0.0
    for other, theirs in _indexed():
        union = len(mine | theirs)
        j = len(mine & theirs) / union if union else 0.0
        if j > score:
            best, score = other, j
    return best, score


def entity(text: str) -> str | None:
    low = " " + re.sub(r"[^\w一-鿿]+", " ", unicodedata.normalize("NFKC", text).casefold()) + " "
    for e in ENTITIES:
        if any("一" <= c <= "鿿" for c in e):
            if e in low:
                return e
        elif f" {e} " in low:
            return e
    return None


def verdict(text: str) -> tuple[bool, str]:
    hit = entity(text)
    if hit:
        return False, f"names S2 entity {hit!r}"
    other, score = closest(text)
    if score >= LIMIT:
        return False, f"{score:.2f} like {other!r}"
    return True, f"{score:.2f}"


def main() -> None:
    from .gen import generate

    p = argparse.ArgumentParser()
    p.add_argument("--start", type=int, default=0)
    p.add_argument("--count", type=int, default=2000)
    args = p.parse_args()
    bad = 0
    scores = []
    for seed in range(args.start, args.start + args.count):
        g = generate(seed)
        for text in (g.sentence, g.cue):
            if not text:
                continue
            ok, why = verdict(text)
            scores.append(closest(text)[1])
            if not ok:
                bad += 1
                print(seed, g.family, repr(text), why)
    scores.sort()
    print(f"rejected {bad} of {len(scores)} sentences; overlap median {scores[len(scores) // 2]:.2f}, p99 {scores[int(len(scores) * .99)]:.2f}, max {scores[-1]:.2f}")


if __name__ == "__main__":
    main()
