"""A turn-based model served over an OpenAI-compatible endpoint (Qwen3-Omni on vLLM) with one of the turn-taking policies of `turn_policy`
and, optionally, one of the stop policies of `stop_policy`."""

from .gated_turn import GatedTurnBackend
from .openai_chat import OpenAIChat, completeness_judge, done_judge
from .prompt import DONE_PROMPT, DONE_PROMPT_STRICT, JUDGE_PROMPT, REMINDER_QUESTION, TURN_PROMPT
from .stop_policy import Chain, Confirm, DoneJudge, LoopGuard, Never, Reminder, StopPolicy
from .turn_policy import DraftGate, SilenceWindow

POLICIES = ("silence", "draft")
STOPS = ("none", "reminder", "judge", "loop", "judge+loop", "confirm", "strict", "strict+loop", "repeat", "retry")
PATIENCE = 2.5


def parse_patience(value: str) -> float | None:
    return None if value == "off" else float(value)


def stop_policy(name: str, url: str, model: str) -> StopPolicy:
    """`reminder`: ask after every result whether the request is done. `judge`: a separate one-word call (done or continue) on the request and the screen.
    `loop`: end the turn when the model repeats its last click or the screen stops changing. `repeat`: only the repeated-click rule. `retry`: the same, but a click that changed nothing may be repeated. `confirm`: the loop rule, but only when the done judge agrees. `strict`: the judge with a prompt that asks for the visible result."""
    if name == "none":
        return Never()
    if name == "confirm":
        return Confirm(LoopGuard(), done_judge(OpenAIChat(url, model, max_tokens=4, temperature=0.0), DONE_PROMPT))
    parts: list[StopPolicy] = []
    if "reminder" in name:
        parts.append(Reminder(REMINDER_QUESTION))
    if "judge" in name or "strict" in name:
        parts.append(DoneJudge(done_judge(OpenAIChat(url, model, max_tokens=4, temperature=0.0), DONE_PROMPT_STRICT if "strict" in name else DONE_PROMPT)))
    if "loop" in name:
        parts.append(LoopGuard())
    if name == "repeat":
        parts.append(LoopGuard(unchanged=0))
    if name == "retry":
        parts.append(LoopGuard(unchanged=0, retry=True))
    return parts[0] if len(parts) == 1 else Chain(*parts)


def qwen_backend(url: str, model: str, policy: str, seconds: float, stop: str = "none", temperature: float = 0.0, patience: float | None = PATIENCE) -> GatedTurnBackend:
    """`silence`: answer after `seconds` of silence. `draft`: draft the answer after 0.25 s of silence, let the completeness judge
    (which hears the speech with its surrounding silence normalised) clear it, and release pointer and keyboard commands once `seconds` of silence have passed.
    A draft the judge calls unfinished is released anyway after `patience` seconds of silence, longer than the pauses inside a request that the judge is there
    to wait out; None holds it until the turn is given up."""
    chat = OpenAIChat(url, model, max_tokens=64, temperature=temperature)
    follow = None if stop == "none" else stop_policy(stop, url, model)
    if policy == "silence":
        return GatedTurnBackend(chat, SilenceWindow(seconds), stop=follow)
    judge = completeness_judge(OpenAIChat(url, model, max_tokens=4, temperature=0.0), JUDGE_PROMPT, normalise=True)
    return GatedTurnBackend(chat, DraftGate(0.25, seconds, use_judge=True, patience=patience), judge=judge, warm=chat.warm, stop=follow)


SYSTEM_PROMPT = TURN_PROMPT
