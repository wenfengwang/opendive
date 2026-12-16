"""A turn-based model served over an OpenAI-compatible endpoint (Qwen3-Omni on vLLM) with one of the turn-taking policies of `turn_policy`."""

from .gated_turn import GatedTurnBackend
from .openai_chat import OpenAIChat, completeness_judge
from .prompt import JUDGE_PROMPT, TURN_PROMPT
from .turn_policy import DraftGate, SilenceWindow

POLICIES = ("silence", "draft")


def qwen_backend(url: str, model: str, policy: str, seconds: float) -> GatedTurnBackend:
    """`silence`: answer after `seconds` of silence. `draft`: draft the answer after 0.25 s of silence, let the completeness judge
    (which hears the speech with its surrounding silence normalised) clear it, and release pointer and keyboard commands once `seconds` of silence have passed."""
    chat = OpenAIChat(url, model, max_tokens=64, temperature=0.0)
    if policy == "silence":
        return GatedTurnBackend(chat, SilenceWindow(seconds))
    judge = completeness_judge(OpenAIChat(url, model, max_tokens=4, temperature=0.0), JUDGE_PROMPT, normalise=True)
    return GatedTurnBackend(chat, DraftGate(0.25, seconds, use_judge=True), judge=judge, warm=chat.warm)


SYSTEM_PROMPT = TURN_PROMPT
