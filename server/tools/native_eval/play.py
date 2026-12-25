"""One task on a desktop, with the model working in real time."""

import time
from collections.abc import Mapping
from itertools import count
from pathlib import Path
from typing import Any

from closed_loop.tasks import Task
from desktops.episode import Session, lines, run, said
from desktops.voice import Clip
from PIL import Image
from sd_server import eventlog
from sd_server.native.format import Action, ContextFull, Result, ScreenTimer, Status, to_commands, to_result

from .link import Remote


def play(engine: Remote, session: Session, pictures: dict[int, Image.Image], after: int = 0) -> str:
    """Gives the model one unit after the other, and returns why it ended. pictures collects the screens the model was given.

    A unit goes in as soon as its time is over. If the model is still busy then, the unit waits, and its screen is the newest one once
    the model is ready. Once the model has said that the task is over, it gets `after` more units.
    """
    desktop, voice, log, seconds = session.desktop, session.voice, session.log, engine.settings.unit_seconds
    timer, commands, replies, talking, ended = ScreenTimer(engine.settings), [], [], False, None

    def send(action: Action) -> bool:
        now = time.monotonic()
        if action == Status("interrupt"):
            desktop.cancel(requested=now, step=unit)
        elif isinstance(action, Status):
            log.write("model.status", log.at(now), status=action.value, step=unit)
        else:
            commands.extend(desktop.send(command, requested=now, step=unit) for command in to_commands(action, picture.size))
        return True

    engine.start()
    for unit in count():
        start, end = voice.zero + unit * seconds, voice.zero + (unit + 1) * seconds
        sound, given, result = voice.hear(start, end), {}, None
        if session.over.is_set():
            return ended or "limit"
        if commands and not any(command.open for command in commands):
            result = to_result([Result(r.status, r.code) for r in (command.wait() for command in commands)])
            given["results"] = [command.id for command in commands]
            commands.clear()
        screen = desktop.screen()
        picture = Image.fromarray(screen.pixels)
        if due := timer.due(unit, screen.pixels.tobytes()):
            pictures[screen.id] = picture
            given["screens"] = [screen.id]
        asked = time.monotonic()
        try:
            done = engine.step(sound, picture if due else None, result, send)
        except ContextFull:
            return "context full"
        answered = time.monotonic()
        log.write("model.step", log.at(asked), id=unit, end=log.at(answered), audio=[log.at(start), log.at(end)], **given, wrote=done.wrote,
                  **({"problem": done.problem} if done.problem else {}))
        reply = done.reply
        if reply.speech:
            log.write("model.speech", log.at(answered), end=log.at(answered + seconds), text=reply.speech, step=unit)
            replies = [*replies[:-1], replies[-1] + reply.speech] if talking else [*replies, reply.speech]
            desktop.annotate(said=replies)
        talking = bool(reply.speech) and not reply.speech_ends
        if ended:
            after -= 1
        elif reply.action in (Status("finish"), Status("impossible")) and user_is_done(session):
            ended = reply.action.value
        if ended and not after:
            return ended


def user_is_done(session: Session) -> bool:
    """Whether everything has been said. The model never learns this."""
    state = session.user.quiet()
    return state is not None and said(state) == len(session.task.cues())


def episode(engine: Remote, task: Task, folder: Path, clips: Mapping[str, Clip], limit: float) -> dict[str, Any]:
    """Runs one task. The folder gets its log and the pictures the model was given."""
    pictures: dict[int, Image.Image] = {}
    ended = []

    def agent(session: Session) -> None:
        ended.append(play(engine, session, pictures))

    agent.__name__ = engine.name
    path = folder / "log.jsonl"
    done = run(task, agent, path, clips=clips, limit=limit)
    for screen, picture in pictures.items():
        picture.save(folder / f"{screen}.png")
    log = eventlog.load(path)
    steps = log.all("model.step")
    return {
        "task": task.id, "lines": lines(task), "tier": task.tier, "done": done, "ended": ended[0], "seconds": log.all("end")[0]["t"],
        "actions": len({event["step"] for event in log.all("action.requested")}), "units": len(steps), "with a problem": sum("problem" in step for step in steps),
        "behind": round(max(step["t"] - step["audio"][1] for step in steps), 3), "log": eventlog.check(log),
    }
