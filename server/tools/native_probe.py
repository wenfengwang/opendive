"""Offline evaluation only. Whole-clip projections contain future audio within the clip.

Run with python -I server/tools/native_probe.py run --model DIR --clips DIR --font FILE --out FILE.
Never import these controls in a training or serving path.
"""

import argparse
import hashlib
import json
import sys
import wave
from dataclasses import dataclass
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from sd_server.model.commandlang import CommandParser, FrameRef
from sd_server.native.base import REVISION, load_base
from sd_server.native.layout import WAIT, Block, check_target
from sd_server.native.minicpm_encoder import LayoutConfig, MiniCPMEncoder

LABELS = {"en": ("Send", "Reset"), "zh": ("结算", "保持登录")}
CLIPS = {
    "en": (("abc71e3cc52f", "5e44717600cfbb5bd9d32f57f926776511da66cda5e3c22f01be9c345cfa1c6d"),
           ("af2ba08b54ac", "4d9bbf11fe2bc54d6d195c451de6ce543f5f61ead857cecbd8aa5278853ca26b")),
    "zh": (("a9c4a72382bd", "011cfb5235c91f7549ce09f818f3a79f9dfce38c037ead273631392d5c611ddd"),
           ("de9048b45888", "22cb560215ff5b79413cf289bcf411638297f08e19bb23a96e64b1f2fa0bd711")),
}
SCREENS = {
    "en": ("4cb4e369e0f2d2efc63a23888b7a63a2c3a34757b174c866515c0c15e636fa02",
           "16b5164d231a416fb3ab30a7aca0e72bc60fd55c482d9285a2c64d561e4038de"),
    "zh": ("58e80b9c65c19e76de2b5f955ba2c9ead06977dd1e3a3036d97a149cf05d2858",
           "b6b9f45ab01a0d923d8e22b7755bd3d9599855c2b1e8fe107b176dd31764f53a"),
}
RECTS = ((100, 260, 540, 460), (740, 260, 1180, 460))
WRAPS = ("flat", "segments", "empty", "gaps", "wait")
SAMPLES = 3200


def digest(data):
    return hashlib.sha256(data).hexdigest()


def recording(directory, name, sha):
    from scipy.signal import resample_poly

    path = directory / (name + ".wav")
    if digest(path.read_bytes()) != sha:
        raise ValueError(f"wrong recording: {path}")
    with wave.open(str(path)) as f:
        if (f.getnchannels(), f.getframerate(), f.getsampwidth()) != (1, 22050, 2):
            raise ValueError("unexpected clip format")
        audio = np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(np.float32) / 32768
    audio = resample_poly(audio, 320, 441).astype(np.float32)
    return np.pad(audio, (2 * SAMPLES, -len(audio) % SAMPLES)), -len(audio) % SAMPLES


def screen(lang, swap, font):
    image = Image.new("RGB", (1280, 720), "white")
    draw = ImageDraw.Draw(image)
    for side, rect in enumerate(RECTS):
        draw.rounded_rectangle(rect, 26, fill="#0044BB")
        draw.text((320 + 640 * side, 360), LABELS[lang][side ^ swap], anchor="mm", font=font, fill="white")
    if digest(image.tobytes()) != SCREENS[lang][swap]:
        raise ValueError("screen differs from the paired evaluation")
    return image


def projections(make_encoder, pcm):
    if len(pcm) % SAMPLES or not len(pcm):
        raise ValueError("expected a complete step boundary")
    steps = pcm.reshape(-1, SAMPLES)

    def project(enc, wave):
        ids, spans = enc.audio(wave)
        (start, values), = spans
        if len(values) * 1600 != len(wave):
            raise ValueError("misaligned audio projection")
        return ids[:start], values, ids[start + len(values):]

    prefix, whole, suffix = project(make_encoder(0), pcm)
    result = {"whole": tuple(whole[i:i + 2] for i in range(0, len(whole), 2))}
    for name, seconds in (("step", 0), ("history", 1), ("growing", 0)):
        enc = make_encoder(seconds)
        chunks = []
        for i, wave in enumerate(steps):
            data = pcm[:(i + 1) * SAMPLES] if name == "growing" else wave
            left, values, right = project(enc, data)
            if left != prefix or right != suffix:
                raise ValueError("inconsistent audio wrapper")
            chunks.append(values[-2:])
        result[name] = tuple(chunks)
    return prefix, suffix, result


@dataclass(frozen=True)
class Sequence:
    blocks: tuple
    positions: tuple
    cuts: tuple


def arrange(enc, image, prefix, suffix, chunks, wrap):
    if wrap not in WRAPS or not chunks or any(len(chunk) != 2 for chunk in chunks):
        raise ValueError("unsupported control or audio layout")
    blocks = [Block("header", enc.header), Block("results", enc.results(())), image]
    positions = list(range(sum(len(b.ids) for b in blocks)))
    cuts = []
    turns = wrap in ("empty", "gaps", "wait")
    wait = enc.target(WAIT)
    for i, values in enumerate(chunks):
        if i and turns:
            body = wait if wrap == "wait" else ()
            blocks.append(Block("target", body + enc.end))
            start = positions[-1] + 1 + (len(wait) if wrap == "gaps" else 0)
            positions.extend(range(start, start + len(body) + len(enc.end)))
            cuts.append(len(positions))
            user = enc.results(())
            blocks.append(Block("results", user))
            positions.extend(range(positions[-1] + 1, positions[-1] + 1 + len(user)))
        left = prefix if i == 0 or wrap != "flat" else ()
        right = suffix if turns or i == len(chunks) - 1 else suffix[:1] if wrap == "segments" else ()
        ids = left + (0, 0) + right
        blocks.append(Block("audio", ids, ((len(left), values),)))
        positions.extend(range(positions[-1] + 1, positions[-1] + 1 + len(ids)))
        cuts.append(len(positions))
    return Sequence(tuple(blocks), tuple(positions), tuple(cuts))


def mention(text, lang, target):
    found = [label.casefold() in text.casefold() for label in LABELS[lang]]
    if all(found):
        return "both"
    return "target" if found[target] else "other" if any(found) else "none"


def grade(enc, ids, lang, target, swap):
    ended = ids[-1:] == enc.end
    raw = enc.tokenizer.decode(ids, skip_special_tokens=False, clean_up_tokenization_spaces=False)
    body = enc.tokenizer.decode(ids[:-1], skip_special_tokens=False, clean_up_tokenization_spaces=False) if ended else raw
    row = dict(ids=ids, raw=raw, mention=mention(raw, lang, target), invalid=True, hit=False, action=False, ended=ended)
    try:
        check_target(body, enc, generated_ids=ids)
    except ValueError:
        return row
    row["invalid"] = False
    if body != WAIT:
        parser = CommandParser()
        updates = parser.feed(body, FrameRef(None, 1280, 720)) + parser.finish_line()
        command, = (u["command"] for u in updates if u["op"] == "ready")
        row["action"] = command["type"] != "computer.label"
        if command["type"] == "computer.click" and command["button"] == "left" and command.get("count", 1) == 1:
            x, y = command["at"]
            a, b, c, d = RECTS[target ^ swap]
            row["hit"] = a <= x < c and b <= y < d
    return row


def forward(llm, embeddings, positions, mask, cuts):
    cache = None
    start = 0
    for stop in cuts:
        out = llm(inputs_embeds=embeddings[:, start:stop], position_ids=positions[:, start:stop],
                  attention_mask=mask[:, :, start:stop, :stop], use_cache=True, past_key_values=cache,
                  logits_to_keep=1, return_dict=True)
        cache = out.past_key_values
        start = stop
    if start != embeddings.shape[1] or cache.get_seq_length() != start:
        raise ValueError("cache length does not match input")
    return out.logits[0, -1].float(), cache


def decode(llm, enc, logits, cache, position):
    ids = []
    for _ in range(enc.config.max_output):
        token = logits.argmax().reshape(1, 1)
        ids.append(token.item())
        if ids[-1] == enc.end[0] or len(ids) == enc.config.max_output:
            break
        position = position + 1
        out = llm(input_ids=token, position_ids=position, use_cache=True, past_key_values=cache,
                  logits_to_keep=1, return_dict=True)
        logits = out.logits[0, -1]
    return tuple(ids)


def contrasts(llm, tokenizer, embeddings, positions, lang):
    """Only fixed, answer-independent leads enter the LM. Candidate IDs index logits after the forward pass."""
    import torch

    result = {}
    for key, lead, labels in (("name", 'say "', LABELS[lang]), ("side", "click ", ("250", "750"))):
        ids = tokenizer.encode(lead, add_special_tokens=False)
        extra = llm.get_input_embeddings()(torch.tensor([ids], device=embeddings.device))
        pos = positions[:, -1:] + torch.arange(1, len(ids) + 1, device=embeddings.device)
        out = llm(inputs_embeds=torch.cat((embeddings, extra), dim=1), position_ids=torch.cat((positions, pos), dim=1),
                  use_cache=False, logits_to_keep=1, return_dict=True)
        first = [tokenizer.encode(s, add_special_tokens=False)[0] for s in labels]
        if first[0] == first[1]:
            raise ValueError("non-discriminative probe")
        result[key] = dict(lead=lead, first=first, logits=out.logits[0, -1, first].float().tolist())
    return result


def evaluate(llm, enc, seq, lang, target, swap):
    import torch

    embeddings = enc.embeddings(seq.blocks)
    positions = torch.tensor([seq.positions], device=embeddings.device)
    row = dict(cuts=seq.cuts, positions=seq.positions, input_ids=[i for b in seq.blocks for i in b.ids],
               embedding_sha256=digest(embeddings.view(torch.uint8).cpu().numpy().tobytes()))
    n = embeddings.shape[1]
    mask = embeddings.new_full((1, 1, n, n), torch.finfo(embeddings.dtype).min).triu(1)
    predictions = {key: forward(llm, embeddings, positions, mask, cuts)
                   for key, cuts in (("full", seq.cuts[-1:]), ("incremental", seq.cuts))}
    full, incremental = (last for last, cache in predictions.values())
    for key, (last, cache) in predictions.items():
        scores, tokens = last.topk(2)
        ids = decode(llm, enc, last, cache, positions[:, -1:])
        row[key] = dict(**grade(enc, ids, lang, target, swap), first_scores=scores.tolist(), first_tokens=tokens.tolist())
    row.update(max_logit_delta=(full - incremental).abs().max().item(),
               tv=0.5 * (full.softmax(0) - incremental.softmax(0)).abs().sum().item(),
               same_first=row["full"]["ids"][0] == row["incremental"]["ids"][0],
               same_sequence=row["full"]["ids"] == row["incremental"]["ids"],
               probes=contrasts(llm, enc.tokenizer, embeddings, positions, lang))
    return row


def summarize(rows, mode):
    by_case = {(r["lang"], r["target"], r["swap"]): r for r in rows}
    expected = {(lang, t, s) for lang in LABELS for t in range(2) for s in range(2)}
    if set(by_case) != expected or len(rows) != len(expected):
        raise ValueError("expected the four clips in both layouts exactly once")
    outcomes = [r[mode] for r in rows]
    result = {key: sum(o["mention"] == key for o in outcomes) for key in ("target", "other", "both", "none")}
    result.update({key: sum(o[key] for o in outcomes) for key in ("action", "hit", "invalid")})
    for name, grouped in (("voice", lambda lang, i: ((lang, t, i) for t in range(2))),
                          ("swap", lambda lang, i: ((lang, i, s) for s in range(2)))):
        pairs = [[by_case[k][mode] for k in grouped(lang, i)] for lang in LABELS for i in range(2)]
        result[name + "_mention"] = sum(all(o["mention"] == "target" for o in pair) for pair in pairs)
        result[name + "_hit"] = sum(all(o["hit"] for o in pair) for pair in pairs)
    if mode == "full":
        for key in ("name", "side"):
            margins = []
            for r in rows:
                first, second = r["probes"][key]["logits"]
                gold = r["target"] if key == "name" else r["target"] ^ r["swap"]
                margins.append((second - first) if gold else (first - second))
            result[key + "_margin"] = sum(margins) / len(margins)
    return result


def report(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for audio in ("whole", "step", "history", "growing"):
        for wrap in WRAPS:
            group = [r for r in rows if (r["audio"], r["wrap"]) == (audio, wrap)]
            for mode in ("full", "incremental"):
                print(audio, wrap, mode, json.dumps(summarize(group, mode)))
    print("cache", len(rows), {k: sum(r[k] for r in rows) for k in ("same_first", "same_sequence")},
          {k: max(r[k] for r in rows) for k in ("max_logit_delta", "tv")})


def run(args):
    import torch
    import transformers

    print(REVISION, torch.__version__, transformers.__version__, torch.cuda.get_device_name(), flush=True)
    model, processor = load_base(args.model)
    font = ImageFont.truetype(str(args.font), 66)

    def encoder(seconds):
        return MiniCPMEncoder(model, processor, LayoutConfig(history_seconds=seconds))

    enc = encoder(0)
    with torch.inference_mode(), args.out.open("x", encoding="utf-8", buffering=1) as stream:
        for lang, clips in CLIPS.items():
            images = [Block("image", *enc.image(screen(lang, swap, font))) for swap in range(2)]
            for target, clip in enumerate(clips):
                pcm, pad = recording(args.clips, *clip)
                prefix, suffix, banks = projections(encoder, pcm)
                if suffix[:1] != tuple(enc.tokenizer.encode(enc.tokenizer.audio_end, add_special_tokens=False)):
                    raise ValueError("unexpected audio delimiters")
                for swap, image in enumerate(images):
                    for audio, chunks in banks.items():
                        audio_hash = digest(torch.cat(chunks).contiguous().view(torch.uint8).cpu().numpy().tobytes())
                        for wrap in WRAPS:
                            seq = arrange(enc, image, prefix, suffix, chunks, wrap)
                            row = evaluate(model.llm, enc, seq, lang, target, swap)
                            row.update(lang=lang, target=target, swap=swap, audio=audio, wrap=wrap, clip=clip,
                                       screen=SCREENS[lang][swap], samples=len(pcm), right_pad=pad,
                                       audio_sha256=audio_hash, audio_positions=2 * len(chunks))
                            print(json.dumps(row, ensure_ascii=False), file=stream)
                        print(lang, target, swap, audio, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    experiment = commands.add_parser("run")
    for flag in ("model", "clips", "font", "out"):
        experiment.add_argument("--" + flag, type=Path, required=True)
    commands.add_parser("report").add_argument("path", type=Path)
    options = parser.parse_args()
    if options.command == "run":
        run(options)
    else:
        report(options.path)
