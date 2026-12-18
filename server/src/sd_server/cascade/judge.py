"""Completeness judges for the cascade's draft gate: `judge(said, audio, token) -> bool`, True when the user finished the sentence.

`TextJudge` reads the transcript (one short text-only call, thinking off); `AudioJudge` keeps the audio judge of the
Qwen3-Omni backend for a server that has an audio model.
"""

from collections.abc import Callable

import numpy as np

from ..model.openai_chat import OpenAIChat, completeness_judge
from ..model.prompt import JUDGE_PROMPT
from .calls import Token
from .executor import NO_THINKING, chat_deltas
from .prompt import TEXT_JUDGE_PROMPT

Judge = Callable[[str, np.ndarray, Token], bool]


class TextJudge:
    def __init__(self, url: str, model: str, *, prompt: str = TEXT_JUDGE_PROMPT, extra: dict | None = None, timeout: float = 3.0):
        self.url = url
        self.model = model
        self.prompt = prompt
        self.extra = NO_THINKING if extra is None else extra
        self.timeout = timeout

    def __call__(self, said: str, audio: np.ndarray, token: Token) -> bool:
        body = {"model": self.model, "stream": True, "max_tokens": 3, "temperature": 0.0,
                "messages": [{"role": "system", "content": self.prompt}, {"role": "user", "content": said}], **self.extra}
        answer = ""
        for text, _ in chat_deltas(self.url, body, token, self.timeout):
            answer += text
            if len(answer.strip()) >= 3:
                break
        return not answer.strip().lower().startswith("unf")


class AudioJudge:
    def __init__(self, url: str, model: str, *, prompt: str = JUDGE_PROMPT):
        self.judge = completeness_judge(OpenAIChat(url, model, max_tokens=4, temperature=0.0), prompt, normalise=True)

    def __call__(self, said: str, audio: np.ndarray, token: Token) -> bool:
        return self.judge(audio)
