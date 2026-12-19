"""Records which other processes use the GPU during a run, so latency numbers can be split into exclusive and contended runs.

Own processes are this one and those listed in SD_OWN_GPU_PIDS (comma separated, for example the grounder server).
"""

import os
import subprocess
import threading
import time


def _compute_apps() -> dict[int, int]:
    out = subprocess.run(
        ["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"], capture_output=True, text=True,
    ).stdout
    apps = {}
    for line in out.splitlines():
        pid, _, mem = line.partition(",")
        if pid.strip().isdigit():
            apps[int(pid)] = int(mem.strip() or 0)
    return apps


class GpuPeers:
    def __init__(self, interval: float = 0.5):
        self.own = {os.getpid()} | {int(p) for p in os.environ.get("SD_OWN_GPU_PIDS", "").split(",") if p}
        self.interval = interval
        self.samples: list[tuple[float, int, int]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> "GpuPeers":
        self._thread.start()
        return self

    def _run(self) -> None:
        while not self._stop.is_set():
            apps = _compute_apps()
            foreign = {p: m for p, m in apps.items() if p not in self.own}
            self.samples.append((time.time(), len(foreign), sum(foreign.values())))
            self._stop.wait(self.interval)

    def stop(self) -> dict:
        self._stop.set()
        self._thread.join()
        busy = [s for s in self.samples if s[1] > 0]
        return {"samples": len(self.samples), "foreign_samples": len(busy), "foreign_max": max((s[1] for s in self.samples), default=0),
                "foreign_mem_mb_max": max((s[2] for s in self.samples), default=0), "exclusive": not busy}
