"""The turn-taking methods under comparison: a policy, a prompt, and what the backend may do before the commit."""

from sd_server.model import prompt as prompts
from sd_server.model.gated_turn import GatedTurnBackend
from sd_server.model.openai_chat import OpenAIChat, completeness_judge
from sd_server.model.turn_policy import DraftGate, Judged, SilenceWindow


def chat(config: dict) -> OpenAIChat:
    return OpenAIChat(config["url"], "qwen3omni", max_tokens=64, temperature=0.0)


def judge(config: dict):
    return completeness_judge(OpenAIChat(config["url"], "qwen3omni", max_tokens=4, temperature=0.0), prompts.JUDGE_PROMPT)


def window(seconds: float):
    return lambda config: (GatedTurnBackend(chat(config), SilenceWindow(seconds)), prompts.TURN_PROMPT)


def gate(prompt: str, *, judged: bool = False, early=("say",), settle: bool = True, **policy):
    def build(config):
        return GatedTurnBackend(chat(config), DraftGate(**policy), judge=judge(config) if judged else None, early_verbs=early, settle=settle), prompt
    return build


METHODS = {
    "A025": {"name": "A025", "build": window(0.25)},
    "A075": {"name": "A075", "build": window(0.75)},
    "A150": {"name": "A150", "build": window(1.5)},
    "B1": {"name": "B1", "build": gate(prompts.TURN_PROMPT_TUNED, draft_at=0.25, release_at=0.25, use_verdict=True)},
    "B2": {"name": "B2", "build": lambda config: (GatedTurnBackend(chat(config), Judged(judge(config), 0.25)), prompts.TURN_PROMPT)},
    "C0": {"name": "C0", "build": gate(prompts.TURN_PROMPT, settle=False, draft_at=0.25, release_at=0.75)},
    "C1": {"name": "C1", "build": gate(prompts.TURN_PROMPT, judged=True, draft_at=0.25, release_at=0.25, use_judge=True)},
    "C2": {"name": "C2", "build": gate(prompts.TURN_PROMPT, judged=True, draft_at=0.25, release_at=0.75, use_judge=True)},
    "D1": {"name": "D1", "build": gate(prompts.TURN_PROMPT, judged=True, early=("say", "move"), draft_at=0.25, release_at=0.75, use_judge=True)},
}
