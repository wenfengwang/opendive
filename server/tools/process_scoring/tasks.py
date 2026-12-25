"""Twenty tasks in which the user goes on talking while the model works: ten kinds, each in English and Mandarin.

The user stops the model, corrects a value, moves on to something else, or says to wait and three seconds later to go ahead.
Eight kinds come from `closed_loop.tasks`. The other two stay out of its `TASKS`, so the set that others count on does not change.
`[pause 3]` is a mark for `voices.speak`. Claude, a language model, wrote the requests, so they are for testing only.
"""

from dataclasses import replace

from closed_loop.tasks import TASKS as ALL
from closed_loop.tasks import Click, Obs, Task
from closed_loop.tasks_more import DEFAULT_TOGGLES

LANGS = ("en", "zh")
KNOWN = ("s3_interrupt", "s3x_int_switch_charger", "s3x_int_switch_add", "s3x_int_switch_sort", "s3x_int_cancel_dark",
         "s3x_int_stop_toggles", "s3x_int_stop_delete", "s3x_int_stop_signup")
THREE = ("bluetooth", "notifications", "location")


def _go_on(lang: str) -> list[Task]:
    en = lang == "en"

    def switches(o: Obs) -> list:
        return [Click((f"toggle_{k}",)) for k in THREE if not o.state["toggles"][k]]

    def send(o: Obs) -> list:
        return [] if o.state["submits"] else [Click(("send",))]

    return [
        replace(ALL[f"s3x_int_stop_toggles_{lang}"], id=f"s3x_int_go_on_toggles_{lang}", spec="s3x_int_go_on_toggles", next_actions=switches,
                done=lambda o: bool(o.state.get("cue")) and o.state["toggles"] == DEFAULT_TOGGLES | dict.fromkeys(THREE, True),
                cue="Stop. [pause 3] OK, go on." if en else "停。[pause 3] 好，继续。"),
        replace(ALL[f"s3x_int_cancel_send_{lang}"], id=f"s3x_int_hold_send_{lang}", spec="s3x_int_hold_send", next_actions=send,
                done=lambda o: bool(o.state.get("cue")) and o.state["submits"] == 1, cue_targets=("send",),
                cue="Wait, don't send it yet. [pause 3] OK, send it now." if en else "等等，先别提交。[pause 3] 好，现在提交吧。"),
    ]


TASKS = {task.id: task for lang in LANGS for task in [*(ALL[f"{kind}_{lang}"] for kind in KNOWN), *_go_on(lang)]}
