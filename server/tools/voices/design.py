"""Makes adult Mandarin voices from descriptions. There is no real person behind them.

    python -m voices.design sentences.jsonl test 36

adds voices until 36 people on the list speak Mandarin in the test split, half of them women and half of them men. Run it
for one split after the other. Stopped half way, it goes on where it was.

Qwen3-TTS VoiceDesign says one sentence in a voice that fits a description, and speak.py clones the voice from that clip
like the voice of a real person. A program puts the description together: an age from 26 to 70, gender, pitch, pace,
timbre and, for every fifth voice, a slight regional accent. Whatever the description says, the model's voices for one
gender sound much alike. So every clip is also played a little slower or faster, which makes the voice deeper or higher,
like that of a bigger or a smaller person. No two voices share a description, a seed or a sentence. sentences.jsonl has
lines like {"split": "test", "text": "..."} with sentences that take 4 to 10 seconds.

A clip is thrown away and made again with another description, seed, speed and sentence if

  length   it is shorter than 4 or longer than 10 seconds
  words    Whisper hears anything else than exactly the words of the sentence
  alike    the voice is more like a voice of the other split than the two most similar real Mandarin speakers on the list
           are like each other (WeSpeaker)

The clips go to <VOICES_HOME>/people, the voices with their description, seed and speed to the end of people.jsonl. The
same line gives the same clip only on the same kind of GPU with the same software. The setup is the one for speak.py.
"""

import argparse
import hashlib
import json
import os
import random
import sys
import zlib
from collections import Counter, deque
from collections.abc import Callable
from pathlib import Path

import numpy as np

from . import audio as au
from . import people
from .bank import VoiceSpec, home
from .compare import pair

LIKENESS_MODEL = {"name": "Wespeaker/wespeaker-voxceleb-resnet221-LM", "version": "26732f43821f238bfb258c5ef54924a798e62118", "license": "Apache-2.0"}
LANG = "zh"
AGES = (26, 70)
SECONDS = (4.0, 10.0)
SPEEDS = {"female": (0.88, 1.04), "male": (0.92, 1.12)}
ATTEMPTS = 40
GENDERS = {"female": "女性", "male": "男性"}
PITCHES = ("声音低沉", "声音偏低", "音高适中", "声音偏高")
PACES = ("说话偏慢", "语速适中", "说话偏快")
TIMBRES = (
    "嗓音沙哑", "嗓音浑厚", "嗓音清亮", "嗓音温和", "嗓音厚实", "嗓音轻柔", "嗓音干脆", "嗓音圆润", "嗓音有些粗", "嗓音有些干涩", "略带鼻音", "气声比较多",
)
ACCENTS = {
    "northeast": "东北", "shandong": "山东", "henan": "河南", "shaanxi": "陕西", "sichuan": "四川", "hubei": "湖北", "hunan": "湖南",
    "jiangsu": "江苏", "guangdong": "广东", "fujian": "福建",
}
ONE_WITH_ACCENT_IN = 5
MANNER = "像平时跟熟人聊天一样随意自然，不像在朗读"


def describe(gender: str, accent: str | None, rng: random.Random) -> tuple[int, str]:
    age = rng.randint(*AGES)
    speech = f"普通话里带一点{ACCENTS[accent]}口音" if accent else "说普通话"
    return age, f"一位{age}岁的{GENDERS[gender]}，{rng.choice(PITCHES)}，{rng.choice(PACES)}，{rng.choice(TIMBRES)}，{speech}，{MANNER}。"


def places(split: str, count: int, listed: list[dict]) -> list[tuple[str, str]]:
    """Id and gender of the voices a split still needs until it has `count` of them."""
    have = Counter(p["gender"] for p in listed if p["lang"] == LANG and p["split"] == split)
    first = 1 + sum("description" in p for p in listed)
    return [(f"{people.DESIGNED}-{number:03d}", gender) for number, gender in enumerate((g for g in GENDERS for _ in range(count // 2 - have[g])), first)]


def design(
    missing: list[tuple[str, str]], split: str, sentences: list[str], listed: list[dict], clips: Path,
    say: Callable[[str, str, int], np.ndarray], hear: Callable[[np.ndarray], str], likeness: Callable[[np.ndarray], np.ndarray], add: Callable[[dict], None],
) -> Counter:
    """Makes the missing voices of a split and passes the line of each to `add`. Returns why clips were thrown away."""
    vectors = {p["id"]: likeness(au.load(clips / p["ref"])) for p in listed}
    real = np.stack([vectors[p["id"]] for p in listed if p["lang"] == LANG and "description" not in p])
    limit = np.max((real @ real.T)[np.triu_indices(len(real), 1)])
    others = np.stack([vectors[p["id"]] for p in listed if p["split"] != split])
    descriptions = {p.get("description") for p in listed}
    left = deque(s for s in sentences if s not in {p["text"] for p in listed})
    if len(left) < len(missing):
        sys.exit(f"{len(missing)} voices for {split} need as many new sentences, and there are {len(left)}")
    faults = Counter()
    for voice, gender in missing:
        rng = random.Random(voice)
        accent = rng.choice(sorted(ACCENTS)) if int(voice[-3:]) % ONE_WITH_ACCENT_IN == 0 else None
        for _ in range(ATTEMPTS):
            age, description = describe(gender, accent, rng)
            if description in descriptions:
                continue
            text, seed, speed = left.popleft(), rng.getrandbits(31), round(rng.uniform(*SPEEDS[gender]), 2)
            sound = au.resample(say(description, text, seed), round(people.CLIP_RATE * speed), people.CLIP_RATE)
            fault = _fault(sound, text, hear, likeness, others, limit)
            if fault is None:
                break
            left.append(text)
            faults[fault.split(":")[0]] += 1
            print(f"{voice}: {fault}", flush=True)
        else:
            sys.exit(f"{voice} failed {ATTEMPTS} times; {dict(faults)}")
        descriptions.add(description)
        ref = f"people/{voice}.wav"
        au.write_wav(clips / ref, sound, people.CLIP_RATE)
        add({
            "id": voice, "lang": LANG, "split": split, "gender": gender, "age": str(age), "accent": accent, "ref": ref, "text": text,
            "source": people.DESIGN_URL, "member": None, "sha256": hashlib.sha256((clips / ref).read_bytes()).hexdigest(),
            "license": people.CORPORA[people.DESIGNED]["license"], "description": description, "seed": seed, "speed": speed,
        })
    return faults


def _fault(sound: np.ndarray, text: str, hear: Callable, likeness: Callable, others: np.ndarray, limit: float) -> str | None:
    seconds = len(sound) / people.CLIP_RATE
    if not SECONDS[0] <= seconds <= SECONDS[1]:
        return f"length: {seconds:.1f} s for {text!r}"
    sound = au.resample(sound, people.CLIP_RATE)
    heard = hear(sound)
    wanted, got = pair(text, heard, LANG)
    if wanted != got:
        return f"words: heard {heard!r} for {text!r}"
    alike = np.max(others @ likeness(sound))
    return f"alike: {alike:.3f}, and real people reach {limit:.3f}" if alike > limit else None


class Likeness:
    """Turns a clip into a vector of length one. The product of two such vectors says how much alike the voices are."""

    def __init__(self, model: str):
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = int(os.environ.get("OMP_NUM_THREADS", 8))
        self._session = onnxruntime.InferenceSession(model, options, providers=["CPUExecutionProvider"])

    def __call__(self, sound: np.ndarray) -> np.ndarray:
        import torch
        from torchaudio.compliance.kaldi import fbank

        features = fbank(torch.from_numpy(sound)[None] * 32768, num_mel_bins=80, dither=0.0, sample_frequency=au.RATE, window_type="hamming", use_energy=False)
        features = features - features.mean(0, keepdim=True)
        [vector] = self._session.run(None, {self._session.get_inputs()[0].name: features[None].numpy()})[0]
        return vector / np.linalg.norm(vector)


def make(missing: list[tuple[str, str]], split: str, sentences: list[str], listed: list[dict], add: Callable[[dict], None]) -> Counter:
    from huggingface_hub import hf_hub_download, snapshot_download

    from .check import WhisperChecker
    from .engines.qwen3tts import Engine
    from .speak import TEXT_MODEL

    model = people.CORPORA[people.DESIGNED]
    os.environ["QWEN3TTS_DESIGN"] = snapshot_download(model["name"], revision=model["version"])
    likeness = Likeness(hf_hub_download(LIKENESS_MODEL["name"], "voxceleb_resnet221_LM.onnx", revision=LIKENESS_MODEL["version"]))
    engine, checker = Engine(), WhisperChecker(snapshot_download(TEXT_MODEL["name"], revision=TEXT_MODEL["version"]))

    def say(description: str, text: str, seed: int) -> np.ndarray:
        spec = VoiceSpec(people.DESIGNED, "qwen3tts", LANG, params={"mode": "design", "instruct": description, "seed": seed})
        return engine.render_batch(spec, [text], 1.0, None, people.CLIP_RATE)[0]

    return design(missing, split, sentences, listed, home(), say, lambda sound: checker.transcribe(sound, LANG), likeness, add)


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m voices.design", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("sentences", type=Path)
    parser.add_argument("split", choices=people.SPLITS)
    parser.add_argument("count", type=int, help="how many Mandarin voices the split has in the end")
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.sentences.read_text(encoding="utf-8").splitlines()]
    listed = list(people.people())

    def add(person: dict) -> None:
        with people.LIST.open("a", encoding="utf-8") as f:
            f.write(json.dumps(person, ensure_ascii=False) + "\n")
        print(person["id"], person["description"], flush=True)

    faults = make(places(args.split, args.count, listed), args.split, [r["text"] for r in rows if r["split"] == args.split], listed, add)
    print(f"{sum(faults.values())} clips thrown away {dict(faults)}")


if __name__ == "__main__":
    main()
