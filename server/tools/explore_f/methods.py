"""The turn-taking methods under comparison: a policy, a prompt, and what the backend may do before the commit."""

from sd_server.model import prompt as prompts
from sd_server.model.gated_turn import GatedTurnBackend
from sd_server.model.openai_chat import OpenAIChat, completeness_judge
from sd_server.model.qwen_turn import stop_policy
from sd_server.model.turn_policy import DraftGate, Judged, SilenceWindow


def chat(config: dict) -> OpenAIChat:
    return OpenAIChat(config["url"], "qwen3omni", max_tokens=64, temperature=0.0)


def judge(config: dict, normalise: bool = False):
    return completeness_judge(OpenAIChat(config["url"], "qwen3omni", max_tokens=4, temperature=0.0), prompts.JUDGE_PROMPT, normalise=normalise)


def window(seconds: float):
    return lambda config: (GatedTurnBackend(chat(config), SilenceWindow(seconds)), prompts.TURN_PROMPT)


def gate(prompt: str, *, judged: bool = False, early=("say",), settle: bool = True, warm: bool = False, normalise: bool = False, stop: str = "none", **policy):
    def build(config):
        model = chat(config)
        return GatedTurnBackend(model, DraftGate(**policy), judge=judge(config, normalise) if judged else None, early_verbs=early, settle=settle, warm=model.warm if warm else None,
                                stop=None if stop == "none" else stop_policy(stop, config["url"], "qwen3omni")), prompt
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
    "H050": {"name": "H050", "build": gate(prompts.TURN_PROMPT, judged=True, draft_at=0.25, release_at=0.5, use_judge=True)},
    "H100": {"name": "H100", "build": gate(prompts.TURN_PROMPT, judged=True, draft_at=0.25, release_at=1.0, use_judge=True)},
    "H125": {"name": "H125", "build": gate(prompts.TURN_PROMPT, judged=True, draft_at=0.25, release_at=1.25, use_judge=True)},
    "P15": {"name": "P15", "build": gate(prompts.TURN_PROMPT, judged=True, draft_at=0.25, release_at=0.25, use_judge=True, patience=1.5)},
    "W1": {"name": "W1", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, draft_at=0.25, release_at=0.25, use_judge=True)},
    "E1": {"name": "E1", "unit": 0.1, "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, draft_at=0.2, release_at=0.2, use_judge=True)},
    "E2": {"name": "E2", "unit": 0.1, "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, early=("say", "move"), draft_at=0.2, release_at=0.6, use_judge=True)},
    "G3": {"name": "G3", "unit": 0.1, "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, draft_at=0.3, release_at=0.3, use_judge=True)},
    "G4": {"name": "G4", "unit": 0.1, "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, draft_at=0.4, release_at=0.4, use_judge=True)},
    "C1k": {"name": "C1k", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, draft_at=0.25, release_at=0.25, use_judge=True)},
    "C1k_reminder": {"name": "C1k_reminder", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, stop="reminder", draft_at=0.25, release_at=0.25, use_judge=True)},
    "C1k_judge": {"name": "C1k_judge", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, stop="judge", draft_at=0.25, release_at=0.25, use_judge=True)},
    "C1k_loop": {"name": "C1k_loop", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, stop="loop", draft_at=0.25, release_at=0.25, use_judge=True)},
    "C1k_judgeloop": {"name": "C1k_judgeloop", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, stop="judge+loop", draft_at=0.25, release_at=0.25, use_judge=True)},
    "C1k_retry": {"name": "C1k_retry", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, stop="retry", draft_at=0.25, release_at=0.25, use_judge=True)},
    "C1kP20": {"name": "C1kP20", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, draft_at=0.25, release_at=0.25, use_judge=True, patience=2.0)},
    "C1kP25": {"name": "C1kP25", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, draft_at=0.25, release_at=0.25, use_judge=True, patience=2.5)},
    "C2k": {"name": "C2k", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, draft_at=0.25, release_at=0.75, use_judge=True)},
    "C4k": {"name": "C4k", "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, draft_at=0.25, release_at=0.5, use_judge=True)},
    "G4k": {"name": "G4k", "unit": 0.1, "build": gate(prompts.TURN_PROMPT, judged=True, warm=True, normalise=True, draft_at=0.4, release_at=0.4, use_judge=True)},
}
