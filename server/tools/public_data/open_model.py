"""Asks an open model that runs on a vLLM server. thoughts.py, personal.py, wording.py, midway.py, recorder.py, entered.py and osworld_shown.py
use it.

Qwen/Qwen3.6-35B-A3B-FP8 at revision c653bba46dfa06e9658dcc0b0dc87fe4685f14a2 wrote the sentences and requests in our training data:

    vllm serve MODEL --served-model-name qwen --reasoning-parser qwen3 --scheduling-policy priority --limit-mm-per-prompt '{"image": 8}'

google/gemma-4-12B-it-qat-w4a16-ct at revision 1d2c2d7f2466070e69d6fb3fd5ce9a7d75f2f6ee checked the requests. It only reads text:

    vllm serve MODEL --served-model-name gemma --limit-mm-per-prompt '{"image": 0}'
"""

import base64
import io
import json
import time
import urllib.error
import urllib.request

from PIL import Image

TRIES = 5


def packed(image: Image.Image) -> dict:
    data = io.BytesIO()
    image.save(data, "JPEG", quality=95, subsampling=0)
    return {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{base64.b64encode(data.getvalue()).decode()}"}}


def ask(url: str, images: list[Image.Image], text: str, shape: dict, temperature: float = 0.0, count: int = 1, tokens: int = 200, reason: int = 0, priority: int = 0, model: str = "qwen") -> list[dict]:
    """The answers of the model, each a JSON object of this shape, after at most `reason` tokens of reasoning. An answer that breaks off is left out.

    A question with a lower priority number is answered first.
    """
    body = {
        "model": model, "priority": priority, "messages": [{"role": "user", "content": [*map(packed, images), {"type": "text", "text": text}]}],
        "temperature": temperature, "top_p": 0.9, "n": count, "max_tokens": tokens + reason, "chat_template_kwargs": {"enable_thinking": reason > 0},
        "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": shape}},
    } | ({"thinking_token_budget": reason} if reason else {})
    request = urllib.request.Request(f"{url}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"})
    for attempt in range(TRIES):
        try:
            with urllib.request.urlopen(request, timeout=900) as reply:
                choices = json.load(reply)["choices"]
            break
        except urllib.error.HTTPError as error:
            raise ValueError(f"the model refused a question: {error.read()[:500]!r}") from None
        except OSError:
            if attempt + 1 == TRIES:
                raise
            time.sleep(2**attempt)
    answers = []
    for choice in choices:
        try:
            answers.append(json.loads(choice["message"]["content"] or ""))
        except ValueError:
            pass
    return answers
