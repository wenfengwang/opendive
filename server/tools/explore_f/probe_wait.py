import json, sys, time, wave
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).parents[2] / "src")); sys.path.insert(0, str(Path(__file__).parents[1])); sys.path.insert(0, str(Path(__file__).parent))
import scene, cast
from sd_server.model.openai_chat import OpenAIChat
from sd_server.model.prompt import SYSTEM_PROMPT

clips = Path("/home/user/work/trackF/clips"); idx = json.loads((clips / "clips.json").read_text())
def clip(text): return scene.load_audio(str(clips / idx[text]["file"]))
def sil(s): return np.zeros(int(s * 16000), np.float32)
base = Path("/home/user/work/trackD/server/tools/explore_d/prompt_none.txt").read_text() if False else None
NONE = SYSTEM_PROMPT.replace("stay silent", "answer with the single word: none")
V1 = NONE.replace("\nCoordinates", "\nIf the user's sentence is cut off or still incomplete (for example it ends in the middle of a request), answer with the single word: wait. Do not guess the rest.\nCoordinates", 1)
V2 = NONE.replace("\nCoordinates", "\nThe user may pause in the middle of a request. If the last thing you hear is an unfinished sentence, such as a verb with no object, answer with the single word: wait.\nWhen the request is complete, write the commands.\nCoordinates", 1)
page = scene.render_page(1280, 720)
chat = OpenAIChat("http://127.0.0.1:8000/v1", "qwen3omni", max_tokens=24)
V3 = NONE.replace("\nCoordinates", "\nThe user may pause in the middle of a request, in any language. If the last thing you hear is an unfinished sentence, such as a verb with no object (\"click\", \"click the\", \"请点击\", \"点一下那个\"), answer with the single word: wait.\nWhen the request is complete, write the commands.\nCoordinates", 1)
V4 = NONE.replace("\nCoordinates", "\nBefore answering, decide whether the user has finished the sentence. A sentence that stops after a verb or after \"the\" (English), or after 请点击 / 点击 / 请点 (Chinese), is unfinished: answer with the single word: wait. Only a request that names the target completely gets commands.\nCoordinates", 1)
cases = []
for lang in ("en", "zh"):
    for tgt in ("Submit", "Cancel", "OK", "Help"):
        a, b = cast.split(lang, tgt); h1, h2 = cast.half(lang, tgt)
        cases += [(lang + " full " + tgt, cast.full(lang, tgt), 0), (lang + " split1 " + tgt, a, 1), (lang + " half1 " + tgt, h1, 1)]
    cases += [(lang + " chatter", c, 0) for c in cast.CHATTER[lang]]
for name, prompt in (("V2", V2), ("V3", V3), ("V4", V4)):
    ok = bad = 0
    for label, text, want_wait in cases:
        audio = np.concatenate([sil(0.5), clip(text), sil(0.25)])
        out = "".join(chat(prompt, page, audio, [], [])).strip()
        got_wait = out == "wait"
        if label.startswith("zh") or "chatter" in label or True:
            print(f"{name} {label:18s} {out!r}")
