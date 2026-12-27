"""Tick-countdown model: how many ticks are likely left before the next spike.

Boom/Crash spikes are pseudorandom. The honest model is a distribution over
inter-spike intervals, not a clock. This module keeps an empirical interval
history (learned from backdated data) and falls back to a geometric prior with
the symbol's nominal mean until enough samples exist.

Key queries:
  - P(spike within next k ticks | survived n ticks since last spike)
  - expected remaining ticks (mean residual life)
  - phase: warmup / normal / due / overdue
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from .symbols import SymbolSpec

PHASES = ("warmup", "normal", "due", "overdue")


@dataclass
class IntervalModel:
    spec: SymbolSpec
    intervals: list[int] = field(default_factory=list)
    min_samples: int = 12
    warmup_q: float = 0.25
    due_q: float = 0.60
    overdue_q: float = 0.85
    _prefix_cache: list[float] | None = field(default=None, repr=False)
    _prefix_len: int = field(default=-1, repr=False)

    @property
    def prior_mean(self) -> float:
        return float(self.spec.mean_interval)

    @property
    def mean(self) -> float:
        if len(self.intervals) >= self.min_samples:
            return sum(self.intervals) / len(self.intervals)
        return self.prior_mean

    @property
    def samples(self) -> int:
        return len(self.intervals)

    def add_interval(self, n: int) -> None:
        if n > 0:
            self.intervals.append(int(n))

    def add_intervals(self, values: list[int]) -> None:
        for v in values:
            self.add_interval(v)

    def _sorted(self) -> list[int]:
        return sorted(self.intervals)

    @property
    def _prefix(self) -> list[float]:
        if self._prefix_cache is None or self._prefix_len != len(self.intervals):
            s = self._sorted()
            pref = [0.0]
            acc = 0.0
            for v in s:
                acc += v
                pref.append(acc)
            self._prefix_cache = pref
            self._prefix_len = len(self.intervals)
        return self._prefix_cache

    def quantile(self, q: float) -> float:
        if len(self.intervals) < self.min_samples:
            p = 1.0 / max(self.prior_mean, 1.0)
            return math.log(max(1.0 - q, 1e-12)) / math.log(max(1.0 - p, 1e-12))
        s = self._sorted()
        if not s:
            return self.prior_mean
        pos = q * (len(s) - 1)
        lo = int(math.floor(pos))
        hi = min(lo + 1, len(s) - 1)
        frac = pos - lo
        return s[lo] * (1 - frac) + s[hi] * frac

    def survival(self, n: int) -> float:
        """P(interval > n)."""
        if n <= 0:
            return 1.0
        if len(self.intervals) < self.min_samples:
            p = 1.0 / max(self.prior_mean, 1.0)
            return (1.0 - p) ** n
        s = self._sorted()
        total = len(s)
        over = total - _bisect_right(s, n)
        return over / total if total else 0.0

    def hazard(self, n: int) -> float:
        """P(spike at tick n+1 | no spike through tick n)."""
        s_now = self.survival(n)
        if s_now <= 0:
            return 1.0
        return 1.0 - self.survival(n + 1) / s_now

    def prob_within(self, survived: int, k: int) -> float:
        if k <= 0:
            return 0.0
        s_now = self.survival(survived)
        if s_now <= 0:
            return 1.0
        return 1.0 - self.survival(survived + k) / s_now

    def expected_remaining(self, survived: int) -> float:
        """Mean residual life E[X - survived | X > survived] (mean excess)."""
        if len(self.intervals) < self.min_samples:
            return self.prior_mean
        s = self._sorted()
        total = len(s)
        over = total - _bisect_right(s, survived)
        if over <= 0:
            return 0.0
        start = total - over
        tail_sum = self._prefix[total] - self._prefix[start]
        return tail_sum / over - survived

    def phase(self, survived: int) -> str:
        if len(self.intervals) < self.min_samples:
            ratio = survived / max(self.prior_mean, 1.0)
            if ratio < 0.25:
                return "warmup"
            if ratio < 0.60:
                return "normal"
            if ratio < 0.85:
                return "due"
            return "overdue"
        if survived < self.quantile(self.warmup_q):
            return "warmup"
        if survived < self.quantile(self.due_q):
            return "normal"
        if survived < self.quantile(self.overdue_q):
            return "due"
        return "overdue"


@dataclass
class Countdown:
    symbol: str
    kind: str
    ticks_since_spike: int
    total_ticks: int
    spike_count: int
    mean_interval: float
    model_samples: int
    expected_remaining: float
    p_next_10: float
    p_next_25: float
    p_next_50: float
    phase: str
    hazard_now: float
    progress: float

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "kind": self.kind,
            "ticks_since_spike": self.ticks_since_spike,
            "total_ticks": self.total_ticks,
            "spike_count": self.spike_count,
            "mean_interval": round(self.mean_interval, 2),
            "model_samples": self.model_samples,
            "expected_remaining": round(self.expected_remaining, 1),
            "p_next_10": round(self.p_next_10, 4),
            "p_next_25": round(self.p_next_25, 4),
            "p_next_50": round(self.p_next_50, 4),
            "phase": self.phase,
            "hazard_now": round(self.hazard_now, 6),
            "progress": round(self.progress, 4),
        }


def build_countdown(
    spec: SymbolSpec,
    model: IntervalModel,
    ticks_since_spike: int,
    total_ticks: int,
    spike_count: int,
) -> Countdown:
    n = max(0, ticks_since_spike)
    return Countdown(
        symbol=spec.key,
        kind=spec.kind,
        ticks_since_spike=n,
        total_ticks=total_ticks,
        spike_count=spike_count,
        mean_interval=model.mean,
        model_samples=model.samples,
        expected_remaining=model.expected_remaining(n),
        p_next_10=model.prob_within(n, 10),
        p_next_25=model.prob_within(n, 25),
        p_next_50=model.prob_within(n, 50),
        phase=model.phase(n),
        hazard_now=model.hazard(n),
        progress=min(1.0, n / max(model.mean, 1.0)),
    )


def _bisect_right(a: list[int], x: int) -> int:
    lo, hi = 0, len(a)
    while lo < hi:
        mid = (lo + hi) // 2
        if a[mid] <= x:
            lo = mid + 1
        else:
            hi = mid
    return lo
