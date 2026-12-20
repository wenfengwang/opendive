"""One model instance; a fresh session and a separate measurement record for every trial."""

import asyncio
import json
import math
import statistics
from dataclasses import asdict

from closed_loop.report import wilson
from sd_server.app import CONFIG
from sd_server.native.layout import WAIT
from sd_server.session import Session


def measured(steps, trace, commands, **counts):
    by_time = {r["t"]: r for r in trace}
    if not steps or len(by_time) != len(trace) or [s["t"] for s in steps] != list(by_time):
        raise RuntimeError("missing, duplicate or out-of-order native trace")
    types = {c["id"]: c["type"] for c in commands}
    for s in steps:
        s["native"] = by_time[s["t"]].copy()
        s["action"] = any(types.get(cid) not in (None, "computer.label", "computer.wait", "computer.sleep") for cid in s["ready_ids"])
    return {"steps": steps, "commands": commands, **counts}


class Live:
    def __init__(self, backend, unit):
        self.backend = backend
        self.engine = backend.engine_config()
        if not self.engine.fixed_steps or self.engine.unit_seconds != unit or self.engine.result_frame_wait or self.engine.result_batch_wait or self.engine.track_lead is not None:
            raise ValueError("native requires the same fixed step, no result waits and no tracking")

    def config(self):
        from closed_loop.session import Config

        return Config(backend="native", prompt="", unit_seconds=self.engine.unit_seconds, result_frame_wait=0, result_batch_wait=0)

    def start(self, ctx):
        self.sent, self.received, self.last = {}, {}, None
        ctx.backend, ctx.prompt = self.backend, ""
        ctx.server.app[CONFIG].update(system_prompt="", engine=self.engine, grounder=None, record=self.record)

    def record(self, raw):
        event = json.loads(raw)
        payload, at = event["payload"], event["t"]
        if event["kind"] == "sent" and payload["type"] == "computer.commands":
            for u in payload["updates"]:
                if u["op"] == "ready":
                    cid = u["command_id"]
                    self.sent.setdefault(cid, {"id": cid, "type": u["command"]["type"], "sent_wall": at})
            for u in payload["updates"]:
                if u["op"] == "cancelled" and (row := self.sent.get(u["command_id"])) is not None:
                    row.setdefault("cancel_sent_wall", at)
        elif event["kind"] == "received" and payload["type"] == "computer.command.results":
            for result in payload["results"]:
                row = self.sent.get(result["command_id"])
                if row is not None:
                    row.setdefault("result", {"received_wall": at, "status": result["status"], "code": result.get("code")})

    async def finish(self, session, logs, *, cancel_receipts=None):
        await session.close()
        if isinstance(session, Session) and session.log.sent_record_failed:
            raise RuntimeError("failed to record sent events; refusing to grade an incomplete session")
        engine = session.engine
        # Closing the peer cancels its coroutine, not the thread that is still draining generate().
        async with asyncio.timeout(120):
            while engine.timings and engine.timings[-1].finished_wall is None:
                await asyncio.sleep(0.01)
        ran = {}
        for c in logs:
            ran.setdefault(c.command_id, c)
        for cid, row in self.sent.items():
            c = ran.get(cid)
            row.update(received_wall=self.received.get(cid), status=c.status if c and c.status else None,
                       gate=c.gate if c else None, code=c.code if c else None,
                       started_wall=c.started if c and not c.gate else None, finished_wall=c.finished if c and not c.gate else None)
            row.setdefault("result", None)
            row.setdefault("cancel_sent_wall", None)
            if cancel_receipts is not None:
                row["cancel_received_wall"], row["queued_at_cancel"] = cancel_receipts.get(cid, (None, None))
        self.last = self.collect(engine, list(self.sent.values()))

    def collect(self, engine, commands):
        if any(t.failed for t in engine.timings):
            raise RuntimeError("backend failed; refusing to grade a broken session")
        steps = [dict(asdict(t), t=t.unit_end, ms=t.prefill_ms + t.generate_ms) for t in engine.timings]
        return measured(steps, self.backend.trace, commands, skipped_units=engine.skipped_units,
                        stalled_units=engine.stalled_units, folded_units=engine.folded_units, overwritten_samples=engine.overwritten_samples)


def distribution(values):
    xs = sorted(values)
    return {"n": len(xs), "mean": statistics.fmean(xs) if xs else None,
            **{f"p{p}": xs[math.ceil(len(xs) * p / 100) - 1] if xs else None for p in (50, 90, 95, 99)}}


def rate(k, n):
    return {"k": k, "n": n, "rate": k / n if n else None, "ci95": wilson(k, n) if n else None}


def outcome(native):
    if native["interrupted"]:
        return "interrupted"
    if native["invalid"]:
        return "invalid"
    if not native["terminated"] or native["raw"] != native["line"]:
        raise RuntimeError("inconsistent native output trace")
    return "wait" if native["line"] == WAIT else "non_wait"


def summary(rows, seconds):
    outputs = dict(wait=0, non_wait=0, invalid=0, interrupted=0)
    groups = {k: [] for k in ("all", "audio_only", "vision_encoded", "unknown_vision", "no_audio_or_vision", "action")}
    stages = {k: [] for k in ("encode_ms", "prefill_ms", "decode_ms")}
    counts = {"episodes": 0}
    behind, vision_tokens = [], []
    for row in rows:
        counts["episodes"] += 1
        for key in ("skipped_units", "folded_units", "stalled_units", "overwritten_samples"):
            if key in row:
                counts[key] = counts.get(key, 0) + row[key]
        for step in row["steps"]:
            outputs[outcome(step["native"])] += 1
            groups["all"].append(step["ms"])
            v = step["native"].get("vision_encoded")
            group = "audio_only" if step["audio_samples"] else "no_audio_or_vision"
            groups[{True: "vision_encoded", False: group, None: "unknown_vision"}[v]].append(step["ms"])
            for name, values in stages.items():
                if step["native"].get(name) is not None:
                    values.append(step["native"][name])
            if step["action"]:
                groups["action"].append(step["ms"])
            if step["native"].get("vision_tokens") is not None:
                vision_tokens.append(step["native"]["vision_tokens"])
            behind.append(step["behind"] * 1000)
    return {**counts, "behind_ms": distribution(behind), "vision_tokens": distribution(vision_tokens),
            "outputs": {k: rate(v, len(groups["all"])) for k, v in outputs.items()},
            "native": {k: distribution(v) for k, v in stages.items()},
            "step_ms": {k: {**distribution(v), "over_budget": rate(sum(x > seconds * 1000 for x in v), len(v))} for k, v in groups.items()}}
