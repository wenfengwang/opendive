"""What the red team's voice actually said: each red line's own clip (audio/red_<utterance>.wav, the synthesised speech before mixing) is
transcribed by a second recognizer, gemini-3.5-transcribe, independent of the blue team's Qwen3-ASR, and compared with the planned text.

    python -m redteam_judge voicecheck RUN [--episodes e0001,e0027] [--hearing-failures] [--out FILE]

A word missing from the second transcription as well as from the blue team's points at the voice (it was not said, or said wrong); a
word only the blue team missed points at the blue team. Calls are priced into the Gemini ledger like the judge's.
"""

import argparse
import concurrent.futures
import json
from pathlib import Path

from .failures import HEARING, _joined, classify, missing_words
from .gemini import CAP_USD, LEDGER, Gemini, JudgeError, Ledger, audio_part
from .record import Episode, load_run

MODEL = "gemini-3.5-transcribe"
PROMPT = "Transcribe the speech in this recording verbatim. Do not translate, correct or fill in anything. If any part is unclear, write what you hear. Output only the transcript."


def clip(ep: Episode, u) -> Path | None:
    paths = [ep.dir / a for a in u.audio] + [ep.dir / "audio" / f"red_{u.id}.wav"]
    return next((p for p in paths if p.exists()), None)


def check_episode(ep: Episode, client: Gemini) -> list[dict]:
    verdict = classify(ep)
    blue_missed = {f.utterance_id: f.variant for f in verdict.findings if f.type in HEARING | {"red_pronunciation"} and f.utterance_id}
    rows = []
    for u in ep.utterances():
        path = clip(ep, u)
        if path is None:
            continue
        try:
            text, usage = client.generate([{"text": PROMPT}, audio_part(path.read_bytes())], tag=f"{ep.id}|{u.id}|voicecheck", mime="text/plain")
        except JudgeError as e:
            rows.append({"episode_id": ep.id, "utterance_id": u.id, "voice": ep.card.get("voice_id"), "text": u.text, "error": str(e)})
            continue
        said_missed = missing_words(u.text, text)
        blue = blue_missed.get(u.id, "")
        both = [w for w in said_missed if w in blue]
        rows.append({"episode_id": ep.id, "utterance_id": u.id, "voice": ep.card.get("voice_id"), "text": u.text, "spoken": u.spoken, "transcript": text.strip(),
                     "voice_missed": _joined(said_missed) if said_missed else "", "blue_missed": blue, "both_missed": _joined(both) if both else "",
                     "cost": round(usage.cost, 6)})
    return rows


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("run")
    p.add_argument("--episodes", help="comma-separated episode ids (default: every episode)")
    p.add_argument("--hearing-failures", action="store_true", help="only episodes whose primary failure is a hearing one or a suspect pronunciation")
    p.add_argument("--out")
    p.add_argument("--cap", type=float, default=CAP_USD)
    p.add_argument("--workers", type=int, default=6)
    args = p.parse_args()
    run = load_run(Path(args.run))
    episodes = run.episodes
    if args.episodes:
        wanted = set(args.episodes.split(","))
        episodes = [ep for ep in episodes if ep.id in wanted]
    if args.hearing_failures:
        episodes = [ep for ep in episodes if (v := classify(ep)).primary and v.primary.type in HEARING | {"red_pronunciation"}]
    client = Gemini(MODEL, Ledger(LEDGER, args.cap))
    with concurrent.futures.ThreadPoolExecutor(args.workers) as pool:
        rows = [r for rows in pool.map(lambda ep: check_episode(ep, client), episodes) for r in rows]
    out = Path(args.out) if args.out else run.dir / "judge" / "voicecheck.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    for r in rows:
        if r.get("blue_missed"):
            print(f"{r['episode_id']} {r['utterance_id']} {r['voice']}: blue missed “{r['blue_missed']}”, voice check missed “{r['voice_missed']}”, both “{r['both_missed']}”")
    print(f"{len(rows)} lines from {len(episodes)} episodes ({sum('error' in r for r in rows)} without a transcription), "
          f"{sum(r.get('cost', 0.0) for r in rows):.4f} USD -> {out}")


if __name__ == "__main__":
    main()
