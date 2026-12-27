"""Spike detection for Boom / Crash tick streams.

A spike is an outsised price jump against the prevailing small-tick drift:
Boom spikes upward, Crash spikes downward. Detection is scale-adaptive so it
works across symbols with different tick sizes.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field

from .symbols import SymbolSpec
from .ticks import Tick


@dataclass
class SpikeDetector:
    spec: SymbolSpec
    sigma: float = 6.0
    lookback: int = 200
    min_jump: float = 0.0
    _deltas: list[float] = field(default_factory=list, repr=False)
    _last_spike_price: float | None = field(default=None, repr=False)
    ticks_since_spike: int = 0
    total_ticks: int = 0
    spike_count: int = 0
    last_spike_index: int = 0
    last_spike_epoch: float | None = None

    def _scale(self) -> float:
        if len(self._deltas) < 10:
            return 0.0
        med = statistics.median(self._deltas)
        devs = [abs(d - med) for d in self._deltas]
        mad = statistics.median(devs)
        return max(mad * 1.4826, 1e-12)

    def update(self, tick: Tick) -> bool:
        self.total_ticks += 1
        self.ticks_since_spike += 1
        if self._last_spike_price is None:
            self._last_spike_price = tick.price
            return False
        delta = tick.price - self._last_spike_price
        self._last_spike_price = tick.price
        self._deltas.append(delta)
        if len(self._deltas) > self.lookback:
            del self._deltas[: len(self._deltas) - self.lookback]

        thr = max(self.sigma * self._scale(), self.min_jump)
        if len(self._deltas) < 10:
            return False
        if self.spec.spike_dir > 0 and delta >= thr:
            self._register(tick)
            return True
        if self.spec.spike_dir < 0 and -delta >= thr:
            self._register(tick)
            return True
        return False

    def _register(self, tick: Tick) -> None:
        self.spike_count += 1
        self.last_spike_index = tick.index
        self.last_spike_epoch = tick.epoch
        self.ticks_since_spike = 0

    def feed(self, ticks: list[Tick]) -> list[tuple[int, int]]:
        found: list[tuple[int, int]] = []
        for t in ticks:
            if self.update(t):
                found.append((t.index, self.spike_count))
        return found


@dataclass
class SpikeEvent:
    index: int
    epoch: float
    price: float
    interval: int


def detect_intervals(spec: SymbolSpec, ticks: list[Tick], sigma: float = 6.0) -> tuple[list[SpikeEvent], list[int]]:
    det = SpikeDetector(spec=spec, sigma=sigma)
    events: list[SpikeEvent] = []
    intervals: list[int] = []
    prev_index = 0
    for t in ticks:
        if det.update(t):
            interval = t.index - prev_index
            if prev_index == 0:
                interval = 0
            else:
                intervals.append(interval)
            events.append(SpikeEvent(index=t.index, epoch=t.epoch, price=t.price, interval=interval))
            prev_index = t.index
    return events, intervals
