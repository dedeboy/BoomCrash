"""Pre-spike strategy: close the drift trade just before the spike, then open
in the spike direction.

Phases (per symbol, driven by the countdown model):
  drift  -> ride the small-tick drift (Boom: sell, Crash: buy)
  armed  -> drift closed, waiting for the highest-probability spike entry
  spike  -> open toward the spike (Boom: buy, Crash: sell)
  cool   -> spike fired or the window missed: stand down until the next cycle

One spike-direction attempt per inter-spike cycle: a missed window does not
re-arm, so a long interval cannot burn repeated entries against the drift.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .countdown import Countdown
from .symbols import SymbolSpec


class Phase(str, Enum):
    DRIFT = "drift"
    ARMED = "armed"
    SPIKE = "spike"
    COOL = "cool"


class Action(str, Enum):
    CLOSE_ALL = "close_all"
    OPEN_DRIFT = "open_drift"
    OPEN_SPIKE = "open_spike"
    HOLD = "hold"


@dataclass
class Signal:
    phase: Phase
    action: Action
    side: str  # "buy" | "sell" | "flat"
    reason: str
    countdown: Countdown

    def to_dict(self) -> dict:
        return {
            "phase": self.phase.value,
            "action": self.action.value,
            "side": self.side,
            "reason": self.reason,
            "countdown": self.countdown.to_dict(),
        }


@dataclass
class StrategyConfig:
    arm_at_due: bool = True
    arm_p_next_25: float = 0.35
    spike_entry_overdue: bool = True
    spike_p_next_25: float = 0.50
    spike_timeout: int = 60
    max_spike_attempts: int = 1
    allow_drift: bool = True
    drift_min_progress: float = 0.15
    cooldown_ticks: int = 20


@dataclass
class PreSpikeStrategy:
    spec: SymbolSpec
    config: StrategyConfig = field(default_factory=StrategyConfig)
    _phase: Phase = Phase.DRIFT
    _spike_ticks: int = 0
    _cool_ticks: int = 0
    _attempts: int = 0

    @property
    def phase(self) -> Phase:
        return self._phase

    def _drift_side(self) -> str:
        return "sell" if self.spec.kind == "boom" else "buy"

    def _spike_side(self) -> str:
        return "buy" if self.spec.kind == "boom" else "sell"

    def _hot(self, cd: Countdown) -> tuple[bool, str]:
        if self.config.arm_at_due and cd.phase in ("due", "overdue"):
            return True, f"phase={cd.phase}"
        if cd.p_next_25 >= self.config.arm_p_next_25:
            return True, f"p_next_25={cd.p_next_25:.2f}"
        return False, ""

    def _spike_ready(self, cd: Countdown) -> bool:
        if self.config.spike_entry_overdue and cd.phase == "overdue":
            return True
        return cd.p_next_25 >= self.config.spike_p_next_25

    def _attempts_left(self) -> bool:
        return self._attempts < max(1, self.config.max_spike_attempts)

    def on_countdown(self, cd: Countdown) -> Signal:
        cfg = self.config

        if self._phase == Phase.COOL:
            self._cool_ticks += 1
            if self._cool_ticks >= cfg.cooldown_ticks:
                self._phase = Phase.DRIFT
                self._cool_ticks = 0
            return Signal(Phase.COOL, Action.HOLD, "flat", "cooldown after spike cycle", cd)

        if self._phase == Phase.SPIKE:
            self._spike_ticks += 1
            if self._spike_ticks >= cfg.spike_timeout:
                self._phase = Phase.COOL
                self._cool_ticks = 0
                self._spike_ticks = 0
                return Signal(
                    Phase.COOL,
                    Action.CLOSE_ALL,
                    "flat",
                    f"spike did not arrive within {cfg.spike_timeout} ticks",
                    cd,
                )
            return Signal(Phase.SPIKE, Action.HOLD, self._spike_side(), "holding spike-direction position", cd)

        hot, why = self._hot(cd)

        if self._phase == Phase.ARMED:
            if not hot:
                self._phase = Phase.DRIFT
                self._attempts = 0
                return Signal(Phase.DRIFT, Action.CLOSE_ALL, "flat", "hazard eased, stand down", cd)
            if self._spike_ready(cd) and self._attempts_left():
                self._phase = Phase.SPIKE
                self._spike_ticks = 0
                self._attempts += 1
                return Signal(Phase.SPIKE, Action.OPEN_SPIKE, self._spike_side(), f"spike entry: {why}", cd)
            return Signal(Phase.ARMED, Action.HOLD, "flat", f"armed: {why}", cd)

        if hot:
            if self._attempts_left():
                self._phase = Phase.ARMED
                return Signal(Phase.ARMED, Action.CLOSE_ALL, "flat", f"pre-spike arming: {why}", cd)
            return Signal(self._phase, Action.HOLD, "flat", "flat, spike attempt already used this cycle", cd)

        if not cfg.allow_drift or cd.progress < cfg.drift_min_progress:
            return Signal(Phase.DRIFT, Action.HOLD, "flat", "drift window not open", cd)
        return Signal(Phase.DRIFT, Action.OPEN_DRIFT, self._drift_side(), "riding small-tick drift", cd)

    def on_spike(self, cd: Countdown) -> Signal:
        self._phase = Phase.COOL
        self._cool_ticks = 0
        self._spike_ticks = 0
        self._attempts = 0
        return Signal(Phase.COOL, Action.CLOSE_ALL, "flat", "spike fired", cd)
