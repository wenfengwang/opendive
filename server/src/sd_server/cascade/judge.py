"""Completeness judges for the cascade's draft gate: `judge(said, audio, token) -> bool`, True when the user finished the sentence.

`TextJudge` reads the transcript (one short text-only call, thinking off); `AudioJudge` keeps the audio judge of the
Qwen3-Omni backend for a server that has an audio model. `AddresseeJudge` answers a second question about the transcript,
`addressee(said, token) -> bool`: True when the speech is meant for the assistant, False when it is meant for someone else.
"""

from collections.abc import Callable

import numpy as np

from ..model.openai_chat import OpenAIChat, completeness_judge
from ..model.prompt import JUDGE_PROMPT
from .calls import Token
from .executor import NO_THINKING, chat_deltas
from .prompt import TEXT_JUDGE_PROMPT

Judge = Callable[[str, np.ndarray, Token], bool]


ADDRESSEE_PROMPT = (
    "You read what was said near a computer, written down by speech recognition. An assistant operates this computer for its user. Decide whether "
    "the speech is meant for the assistant or for another person. It is for another person when it calls someone else by name (\"Mike, ...\"), "
    "talks about someone else's screen, phone or form, asks a person about something they did or will do, or is conversation that asks for nothing "
    "on this computer. A request or instruction about this computer is for the assistant, with or without a name for the assistant. "
    "Answer with one word: assistant or other."
)


class TextJudge:
    def __init__(self, url: str, model: str, *, prompt: str = TEXT_JUDGE_PROMPT, extra: dict | None = None, timeout: float = 3.0):
        self.url = url
        self.model = model
        self.prompt = prompt
        self.extra = NO_THINKING if extra is None else extra
        self.timeout = timeout

    def ask(self, said: str, token: Token) -> str:
        body = {"model": self.model, "stream": True, "max_tokens": 3, "temperature": 0.0,
                "messages": [{"role": "system", "content": self.prompt}, {"role": "user", "content": said}], **self.extra}
        answer = ""
        for text, _ in chat_deltas(self.url, body, token, self.timeout):
            answer += text
            if len(answer.strip()) >= 3:
                break
        return answer.strip().lower()

    def __call__(self, said: str, audio: np.ndarray, token: Token) -> bool:
        return not self.ask(said, token).startswith("unf")


class AddresseeJudge(TextJudge):
    def __init__(self, url: str, model: str, *, prompt: str = ADDRESSEE_PROMPT, extra: dict | None = None, timeout: float = 3.0):
        super().__init__(url, model, prompt=prompt, extra=extra, timeout=timeout)

    def __call__(self, said: str, token: Token) -> bool:
        return not self.ask(said, token).startswith("oth")


class AudioJudge:
    def __init__(self, url: str, model: str, *, prompt: str = JUDGE_PROMPT):
        self.judge = completeness_judge(OpenAIChat(url, model, max_tokens=4, temperature=0.0), prompt, normalise=True)

    def __call__(self, said: str, audio: np.ndarray, token: Token) -> bool:
        return self.judge(audio)
