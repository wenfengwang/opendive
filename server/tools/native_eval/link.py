"""The model and the desktops run in two processes, because the first also runs code that comes with the weights.

They talk over a socket file, in JSON and raw samples and pixels, so nothing the model side sends is ever run on the other.
"""

import json
from collections.abc import Callable, Sequence
from contextlib import suppress
from dataclasses import asdict
from multiprocessing.connection import Client, Connection, Listener
from typing import Any

import numpy as np
from PIL import Image
from sd_server.native.format import Action, ContextFull, Reply, Result, Settings, action_from_json, action_to_json
from sd_server.native.realtime import Sampling
from sd_server.native.stream import Engine, Step


def tell(link: Connection, **message: Any) -> None:
    link.send_bytes(json.dumps(message, ensure_ascii=False).encode())


def hear(link: Connection) -> dict[str, Any]:
    return json.loads(link.recv_bytes())


def serve(engine: Engine, name: str, address: str) -> None:
    """Works until the other side is gone, so that no idle model holds a card."""
    with Client(address, "AF_UNIX") as link, suppress(EOFError):
        tell(link, name=name, settings=asdict(engine.codec.settings))

        def send(action: Action) -> bool:
            tell(link, action=action_to_json(action))
            return hear(link)["sent"]

        while True:
            asked = hear(link)
            if "start" in asked:
                engine.start(**{} if asked["start"] is True else {"sampling": Sampling(**asked["start"])})
                continue
            sound = np.frombuffer(link.recv_bytes(), np.float32).copy()
            screen = Image.frombytes("RGB", tuple(asked["screen"]), link.recv_bytes()) if asked["screen"] else None
            try:
                done = engine.step(sound, screen, asked["result"] and Result(**asked["result"]), send, asked["only_listen"], asked["given"])
            except ContextFull as error:
                tell(link, full=str(error))
                continue
            reply = asdict(done.reply) | {"action": done.reply.action and action_to_json(done.reply.action)}
            tell(link, reply=reply, wrote=done.wrote, problem=done.problem, odds=done.odds, ids=done.ids)


class Remote:
    """The engine, seen from the other process. Making one waits until the model has loaded."""

    def __init__(self, address: str):
        with Listener(address, "AF_UNIX") as listener:
            self.link = listener.accept()
        hello = hear(self.link)
        self.name, self.settings = hello["name"], Settings(**hello["settings"])

    def start(self, sampling: Sampling | None = None) -> None:
        """Only the real-time service can draw at random. That is for practice, never for a score."""
        tell(self.link, start=sampling is None or asdict(sampling))

    def step(self, sound: np.ndarray, screen: Image.Image | None, result: Result | None, send: Callable[[Action], bool], only_listen: bool = False,
             given: Sequence[int] = ()) -> Step:
        tell(self.link, screen=screen and screen.size, result=result and asdict(result), only_listen=only_listen, given=given)
        self.link.send_bytes(sound.astype(np.float32).tobytes())
        if screen:
            self.link.send_bytes(screen.tobytes())
        while "action" in (heard := hear(self.link)):
            tell(self.link, sent=send(action_from_json(heard["action"])))
        if "full" in heard:
            raise ContextFull(heard["full"])
        reply = heard["reply"]
        return Step(Reply(**reply | {"action": reply["action"] and action_from_json(reply["action"])}), heard["wrote"], heard["problem"], tuple(heard["odds"]), tuple(heard["ids"]))
