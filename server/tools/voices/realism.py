"""Compare speech recognition errors on real recordings and on synthetic readings of the same texts.

Error rates are word-level for English and character-level for Chinese after normalisation. Substitutions are split
into sound-alike (same toneless pinyin for Chinese, same consonant skeleton for English) and other.
"""

import math
import random
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import Callable

PUNCT = re.compile(r"[^\w\s]|_", re.U)
KINDS = ("sound_alike", "substitution", "deletion", "insertion")


def normalize(text: str, lang: str, t2s: Callable[[str], str] | None = None) -> list[str]:
    text = unicodedata.normalize("NFKC", text or "").lower()
    if t2s and lang == "zh":
        text = t2s(text)
    text = PUNCT.sub(" ", text)
    if lang == "zh":
        return [c for c in text if not c.isspace()]
    return text.split()


def align(ref: list[str], hyp: list[str]) -> list[tuple[str, str | None, str | None]]:
    n, m = len(ref), len(hyp)
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        cost[i][0] = i
    for j in range(1, m + 1):
        cost[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost[i][j] = min(cost[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]), cost[i - 1][j] + 1, cost[i][j - 1] + 1)
    ops = []
    i, j = n, m
    while i or j:
        if i and j and cost[i][j] == cost[i - 1][j - 1] + (ref[i - 1] != hyp[j - 1]):
            ops.append(("match" if ref[i - 1] == hyp[j - 1] else "sub", ref[i - 1], hyp[j - 1]))
            i, j = i - 1, j - 1
        elif i and cost[i][j] == cost[i - 1][j] + 1:
            ops.append(("del", ref[i - 1], None))
            i -= 1
        else:
            ops.append(("ins", None, hyp[j - 1]))
            j -= 1
    return ops[::-1]


def _skeleton(word: str) -> str:
    word = re.sub(r"[^a-z]", "", word.lower())
    if not word:
        return ""
    for a, b in (("ph", "f"), ("ck", "k"), ("q", "k"), ("c", "k"), ("z", "s"), ("v", "f"), ("d", "t"), ("b", "p"), ("g", "k"), ("x", "ks")):
        word = word.replace(a, b)
    head, rest = word[0], re.sub(r"[aeiouyhw]", "", word[1:])
    return head + re.sub(r"(.)\1+", r"\1", rest)


def _toneless(char: str) -> str:
    from pypinyin import Style, lazy_pinyin

    return lazy_pinyin(char, style=Style.NORMAL)[0]


def sound_alike(a: str, b: str, lang: str) -> bool:
    if lang == "zh":
        return _toneless(a) == _toneless(b)
    return _skeleton(a) == _skeleton(b)


@dataclass(frozen=True)
class Score:
    errors: int
    length: int
    kinds: Counter

    @property
    def rate(self) -> float:
        return self.errors / max(self.length, 1)


def score(reference: str, hypothesis: str, lang: str, t2s: Callable[[str], str] | None = None) -> Score:
    ref, hyp = normalize(reference, lang, t2s), normalize(hypothesis, lang, t2s)
    kinds = Counter()
    for op, r, h in align(ref, hyp):
        if op == "sub":
            kinds["sound_alike" if sound_alike(r, h, lang) else "substitution"] += 1
        elif op == "del":
            kinds["deletion"] += 1
        elif op == "ins":
            kinds["insertion"] += 1
    return Score(sum(kinds.values()), len(ref), kinds)


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (max(0.0, centre - half), min(1.0, centre + half))


def pooled_rate(scores: list[Score]) -> float:
    return sum(s.errors for s in scores) / max(1, sum(s.length for s in scores))


def bootstrap(values: list, stat: Callable[[list], float], n: int = 2000, seed: int = 0) -> tuple[float, float]:
    rng = random.Random(seed)
    samples = sorted(stat([values[rng.randrange(len(values))] for _ in values]) for _ in range(n))
    return samples[int(0.025 * n)], samples[int(0.975 * n) - 1]


def paired_difference(pairs: list[tuple[Score, Score]], n: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Pooled error rate of the second minus the first, with a bootstrap 95% interval over texts."""

    def diff(sample: list[tuple[Score, Score]]) -> float:
        return pooled_rate([b for _, b in sample]) - pooled_rate([a for a, _ in sample])

    low, high = bootstrap(pairs, diff, n, seed)
    return diff(pairs), low, high


def kind_shares(scores: list[Score]) -> dict[str, float]:
    total = Counter()
    for s in scores:
        total.update(s.kinds)
    n = sum(total.values())
    return {k: total[k] / n if n else 0.0 for k in KINDS}


def js_divergence(p: dict[str, float], q: dict[str, float]) -> float:
    m = {k: (p[k] + q[k]) / 2 for k in KINDS}

    def kl(a: dict[str, float]) -> float:
        return sum(a[k] * math.log2(a[k] / m[k]) for k in KINDS if a[k] > 0)

    return (kl(p) + kl(q)) / 2


def spearman(xs: list[float], ys: list[float]) -> float:
    def ranks(v: list[float]) -> list[float]:
        order = sorted(range(len(v)), key=v.__getitem__)
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            for k in range(i, j + 1):
                r[order[k]] = (i + j) / 2
            i = j + 1
        return r

    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    sy = math.sqrt(sum((b - my) ** 2 for b in ry))
    return cov / (sx * sy) if sx and sy else float("nan")
