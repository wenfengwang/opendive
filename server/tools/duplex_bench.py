"""Runs the model card's full-duplex example on a video and logs per-unit timings and GPU memory as JSONL.

    python duplex_bench.py MODEL_DIR VIDEO OUT.jsonl [--audio] [--units N]
"""

import argparse
import json
import time

import librosa
import torch
from minicpmo.utils import get_video_frame_audio_segments
from transformers import AutoModel


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    parser.add_argument("video")
    parser.add_argument("out")
    parser.add_argument("--audio", action="store_true", help="also synthesise speech")
    parser.add_argument("--units", type=int, default=0)
    parser.add_argument("--attn", default="sdpa")
    args = parser.parse_args()

    started = time.perf_counter()
    model = AutoModel.from_pretrained(
        args.model, trust_remote_code=True, attn_implementation=args.attn, torch_dtype=torch.bfloat16,
    )
    model.eval().cuda()
    load_s = time.perf_counter() - started
    duplex = model.as_duplex(generate_audio=args.audio)
    ready_s = time.perf_counter() - started
    ref_path = f"{args.model}/assets/HT_ref_audio.wav"
    ref_audio, _ = librosa.load(ref_path, sr=16000, mono=True)
    frames, segments, stacked = get_video_frame_audio_segments(args.video, stack_frames=1, use_ffmpeg=True, adjust_audio_length=True)
    duplex.prepare(prefix_system_prompt="Streaming Omni Conversation.", ref_audio=ref_audio, prompt_wav_path=ref_path)
    torch.cuda.synchronize()
    header = {"load_s": load_s, "ready_s": ready_s, "mem_after_load_gb": torch.cuda.memory_allocated() / 2**30, "units": len(segments)}
    print(json.dumps(header), flush=True)

    with open(args.out, "w") as out:
        out.write(json.dumps(header) + "\n")
        for index in range(len(segments) if not args.units else min(args.units, len(segments))):
            torch.cuda.synchronize()
            t0 = time.perf_counter()
            prefill = duplex.streaming_prefill(
                audio_waveform=segments[index], frame_list=[frames[index]], max_slice_nums=1, batch_vision_feed=False,
            )
            torch.cuda.synchronize()
            t1 = time.perf_counter()
            result = duplex.streaming_generate(
                prompt_wav_path=ref_path, max_new_speak_tokens_per_chunk=20, decode_mode="sampling",
            )
            torch.cuda.synchronize()
            t2 = time.perf_counter()
            row = {
                "unit": index, "prefill_ms": (t1 - t0) * 1000, "generate_ms": (t2 - t1) * 1000,
                "is_listen": result["is_listen"], "text": result["text"], "end_of_turn": result["end_of_turn"],
                "n_tokens": result["n_tokens"], "audio_samples": 0 if result["audio_waveform"] is None else len(result["audio_waveform"]),
                "mem_gb": torch.cuda.memory_allocated() / 2**30, "peak_gb": torch.cuda.max_memory_allocated() / 2**30,
                "prefill_detail": {k: round(v, 4) for k, v in prefill.items() if k.startswith("cost")},
                "cost_llm": result["cost_llm"], "cost_tts": result["cost_tts"], "cost_token2wav": result["cost_token2wav"],
            }
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
            out.flush()
            print(index, "listen" if row["is_listen"] else f"speak> {row['text']}", f"{row['prefill_ms']:.0f}+{row['generate_ms']:.0f}ms", flush=True)


if __name__ == "__main__":
    main()
