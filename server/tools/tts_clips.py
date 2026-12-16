"""Makes speech clips with MiniCPM-o's own text-to-speech, in a clean voice, for sessions that need intelligible speech.

    python tts_clips.py MODEL_DIR OUT_DIR TEXTS.json

TEXTS.json is a list of strings. Writes OUT_DIR/<sha1 prefix>.wav per text and adds it to OUT_DIR/clips.json, which maps text to file.
The reference voice is assets/HT_ref_audio.wav in the model directory, as in the model card's TTS example.
"""

import hashlib
import json
import sys
from pathlib import Path


def clip_name(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:12] + ".wav"


def main() -> None:
    model_dir, out_dir, texts_file = sys.argv[1:4]
    import librosa
    import torch
    from transformers import AutoModel

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    model = AutoModel.from_pretrained(
        model_dir, trust_remote_code=True, attn_implementation="sdpa", torch_dtype=torch.bfloat16,
        init_vision=False, init_audio=True, init_tts=True,
    ).eval().cuda()
    model.init_tts()
    ref, _ = librosa.load(str(Path(model_dir) / "assets" / "HT_ref_audio.wav"), sr=16000, mono=True)
    system = {"role": "system", "content": ["模仿音频样本的音色并生成新的内容。", ref, "请用这种声音风格来为用户提供帮助。 直接作答，不要有冗余内容"]}
    index_path = out / "clips.json"
    index = json.loads(index_path.read_text()) if index_path.exists() else {}
    for text in json.loads(Path(texts_file).read_text()):
        path = out / clip_name(text)
        model.chat(
            msgs=[system, {"role": "user", "content": ["请朗读以下内容。 " + text]}], do_sample=True, max_new_tokens=512,
            use_tts_template=True, generate_audio=True, temperature=0.1, output_audio_path=str(path),
        )
        index[text] = path.name
        print(text, "->", path.name, flush=True)
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
