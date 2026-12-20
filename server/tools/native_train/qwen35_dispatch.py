"""One fixed, caller-supplied Bridge in the controlled closed-loop research client only."""

from dataclasses import asdict
from math import isfinite

from native_eval.timing import Live
from sd_server.app import CONFIG
from sd_server.engine import EngineConfig
from sd_server.model.backend import InterleavedBackend
from sd_server.native.layout import Step


class _Dispatch(InterleavedBackend):
    def __init__(self, bridge, unit):
        self.bridge, self.unit = bridge, unit
        self.live = None
        self.trace = []

    def engine_config(self):
        return EngineConfig(unit_seconds=self.unit, fixed_steps=True, result_frame_wait=0)

    def reset(self, system_prompt):
        self.trace.clear()
        self.live = self.bridge.interleave()

    def interrupt(self):
        if self.live is not None:
            self.live.interrupt(if_open=True)

    def observe(self, audio, screen, results):
        self.live._accept(Step(audio, screen, results), owned=True)

    def read(self):
        ticket = self.live.read()
        record = dict(asdict(ticket), written=False)
        self.trace.append(record)

        def offer(try_write):
            record['written'] = self.live.write(ticket, try_write)
            return record['written']

        return ticket.consumed_observations, offer if ticket.status == 'candidate' else None


class Trial(Live):
    def __init__(self, bridge, unit_seconds=0.2):
        if not isfinite(unit_seconds) or unit_seconds <= 0:
            raise ValueError('expected a positive sampling period')
        super().__init__(_Dispatch(bridge, unit_seconds), unit_seconds)

    def start(self, ctx):
        ctx.server.app[CONFIG]['max_sessions'] = 1
        super().start(ctx)

    def collect(self, engine, commands):
        if engine.failed:
            raise RuntimeError('interleaved trial failed')
        return dict(reads=list(self.backend.trace), commands=commands, skipped_units=engine.skipped_units,
                    stalled_units=engine.stalled_units, folded_units=engine.folded_units,
                    overwritten_samples=engine.overwritten_samples)
