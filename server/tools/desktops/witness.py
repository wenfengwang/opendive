"""Runs next to the desktop program in its container and notes what really happens there. `timing.py` compares that with the log.

It asks the X server for every input, and paints a small window of its own, so that it knows when the screen changed:
once for the first input after a pause, or all the time after the line `count`. It first prints where that window is, and when its
input ends what it saw.
"""

import json
import sys
import threading
import time

from Xlib import X, display
from Xlib.ext import record
from Xlib.protocol import rq

SPOT = (1272, 8)
PAUSE_SECONDS = 0.1
# The server cuts its time off at a millisecond, and the clock it reads moves on once in a millisecond.
SERVER_SECONDS = 0.002
NOTHING = {"core_requests": (0, 0), "core_replies": (0, 0), "ext_requests": (0, 0, 0, 0), "ext_replies": (0, 0, 0, 0),
           "delivered_events": (0, 0), "errors": (0, 0), "client_started": False, "client_died": False}


def main() -> None:
    inputs, paints, counting = [], [], threading.Event()
    listener, control, painter = (display.Display(":1") for _ in range(3))
    window = painter.screen().root.create_window(SPOT[0] - 8, SPOT[1] - 8, 16, 16, 0, painter.screen().root_depth, override_redirect=1)
    window.map()

    def paint() -> None:
        before = time.monotonic()
        window.change_attributes(background_pixel=len(paints) + 1)
        window.clear_area()
        painter.sync()
        paints.append((before, time.monotonic()))

    def count() -> None:
        while counting.wait():
            paint()
            time.sleep(0.0005)

    def note(reply) -> None:
        told, data = time.monotonic(), reply.data
        while len(data):
            event, data = rq.EventField(None).parse_binary_value(data, listener.display, None, None)
            now = int(told * 1000)
            taken = (now - (now - event.time) % 2**32) / 1000
            if not counting.is_set() and (not inputs or taken - inputs[-1]["t"][0] > PAUSE_SECONDS):
                paint()
            inputs.append({"type": event.type, "detail": event.detail, "t": (taken, min(taken + SERVER_SECONDS, told))})

    paint()
    context = control.record_create_context(0, [record.AllClients], [NOTHING | {"device_events": (X.KeyPress, X.MotionNotify)}])
    control.sync()
    threading.Thread(target=listener.record_enable_context, args=(context, note), daemon=True).start()
    threading.Thread(target=count, daemon=True).start()
    print(json.dumps(SPOT), flush=True)
    for line in sys.stdin:
        (counting.set if line == "count\n" else counting.clear)()
    counting.clear()
    print(json.dumps({"inputs": inputs, "paints": paints}))


main()
