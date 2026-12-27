"""Live agent loop: ticks -> spike model -> pre-spike strategy -> risk -> orders."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

from .adapters.base import Adapter
from .countdown import IntervalModel, build_countdown
from .memory import Memory
from .risk import RiskConfig, RiskGuardian
from .spike import SpikeDetector
from .strategy import Action, PreSpikeStrategy, StrategyConfig
from .symbols import SymbolSpec, resolve


@dataclass
class EngineConfig:
    lots: float = 0.10
    stop_loss: float = 0.0
    take_profit: float = 0.0
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    dry_run: bool = False
    max_ticks: int = 0
    tick_sleep: float = 0.0


@dataclass
class EngineStatus:
    symbol: str
    kind: str
    connected: bool
    dry_run: bool
    countdown: dict
    signal: dict
    risk: dict
    account: dict
    positions: list[dict]
    spikes_seen: int
    uptime_ticks: int
    last_price: float = 0.0

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "kind": self.kind,
            "connected": self.connected,
            "dry_run": self.dry_run,
            "countdown": self.countdown,
            "signal": self.signal,
            "risk": self.risk,
            "account": self.account,
            "positions": self.positions,
            "spikes_seen": self.spikes_seen,
            "uptime_ticks": self.uptime_ticks,
            "last_price": self.last_price,
        }


class Engine:
    def __init__(
        self,
        symbol: str,
        adapter: Adapter,
        config: EngineConfig | None = None,
        memory: Memory | None = None,
        on_status: Callable[[EngineStatus], None] | None = None,
    ) -> None:
        self.spec: SymbolSpec = resolve(symbol)
        self.adapter = adapter
        self.config = config or EngineConfig()
        self.memory = memory
        self.on_status = on_status
        self.detector = SpikeDetector(spec=self.spec)
        self.model = IntervalModel(spec=self.spec)
        self.strategy = PreSpikeStrategy(spec=self.spec, config=self.config.strategy)
        self.risk = RiskGuardian(config=self.config.risk)
        self.ticks_seen = 0
        self.spikes_seen = 0
        self.connected = False
        self.last_price = 0.0
        self._account_cache: dict = {}
        self._account_ts = 0.0
        self._last_signal = {"phase": "drift", "action": "hold", "side": "flat", "reason": "init"}
        if self.memory is not None:
            self.model.add_intervals(self.memory.symbol_intervals(self.spec.key))

    def connect(self) -> None:
        self.connected = self.adapter.connect()

    def status(self) -> EngineStatus:
        cd = build_countdown(
            self.spec,
            self.model,
            self.detector.ticks_since_spike,
            self.ticks_seen,
            self.spikes_seen,
        )
        now = time.monotonic()
        if not self._account_cache or now - self._account_ts > 5.0:
            try:
                self._account_cache = self.adapter.account()
            except Exception as exc:
                self._account_cache = {"error": str(exc)}
            self._account_ts = now
        acct = self._account_cache
        try:
            positions = [
                {
                    "ticket": p.ticket,
                    "side": p.side,
                    "lots": p.lots,
                    "open_price": p.open_price,
                }
                for p in self.adapter.positions()
            ]
        except Exception as exc:
            positions = []
            acct = dict(acct) if isinstance(acct, dict) else {}
            acct.setdefault("positions_error", str(exc))
        return EngineStatus(
            symbol=self.spec.key,
            kind=self.spec.kind,
            connected=self.connected,
            dry_run=self.config.dry_run,
            countdown=cd.to_dict(),
            signal=dict(self._last_signal),
            risk=self.risk.to_dict(),
            account=acct,
            positions=positions,
            spikes_seen=self.spikes_seen,
            uptime_ticks=self.ticks_seen,
            last_price=self.last_price,
        )

    def _blocked(self, side: str, why: str) -> None:
        self._last_signal = {
            "phase": self.strategy.phase.value,
            "action": "blocked",
            "side": side,
            "reason": why,
        }

    def _execute(self, side: str, action: Action, reason: str, price: float, epoch: float) -> None:
        if action == Action.CLOSE_ALL:
            if self.config.dry_run:
                return
            try:
                for res in self.adapter.close_all(self.spec.key):
                    if res.ok:
                        self.risk.register_close(0.0)
            except Exception as exc:
                self._blocked("flat", f"close error: {exc}")
            return

        if action == Action.HOLD or side == "flat":
            return

        if action in (Action.OPEN_DRIFT, Action.OPEN_SPIKE):
            if self.config.dry_run:
                ok, why = self.risk.check_open(
                    lots=self.config.lots,
                    open_positions=0,
                    equity=0.0,
                    epoch=epoch,
                )
                if not ok:
                    self._blocked(side, why)
                    return
                self.risk.register_open(epoch)
                return
            try:
                open_pos = self.adapter.positions()
                for p in open_pos:
                    if p.symbol == self.spec.key and p.side == side:
                        return
                equity = float(self.adapter.account().get("equity", 0.0) or 0.0)
                ok, why = self.risk.check_open(
                    lots=self.config.lots,
                    open_positions=sum(1 for p in open_pos if p.symbol == self.spec.key),
                    equity=equity,
                    epoch=epoch,
                )
                if not ok:
                    self._blocked(side, why)
                    return
                res = self.adapter.open(
                    self.spec.key,
                    side,
                    self.config.lots,
                    sl=self.config.stop_loss,
                    tp=self.config.take_profit,
                )
                if res.ok:
                    self.risk.register_open(epoch)
                else:
                    self._blocked(side, res.message or "order rejected")
            except Exception as exc:
                self._blocked(side, f"order error: {exc}")

    def on_tick(self, epoch: float, price: float) -> EngineStatus:
        from .ticks import Tick

        self.ticks_seen += 1
        self.last_price = price
        interval = self.detector.ticks_since_spike + 1
        spiked = self.detector.update(Tick(epoch=epoch, price=price, index=self.ticks_seen))
        if spiked:
            self.spikes_seen += 1
            self.model.add_interval(interval)
            if self.memory is not None:
                self.memory.add_interval(self.spec.key, interval)
            cd = build_countdown(
                self.spec,
                self.model,
                self.detector.ticks_since_spike,
                self.ticks_seen,
                self.spikes_seen,
            )
            sig = self.strategy.on_spike(cd)
            self._last_signal = {
                "phase": sig.phase.value,
                "action": sig.action.value,
                "side": sig.side,
                "reason": sig.reason,
            }
            self._execute(sig.side, sig.action, sig.reason, price, epoch)
            st = self.status()
            if self.on_status is not None:
                self.on_status(st)
            return st

        cd = build_countdown(
            self.spec,
            self.model,
            self.detector.ticks_since_spike,
            self.ticks_seen,
            self.spikes_seen,
        )
        sig = self.strategy.on_countdown(cd)
        self._last_signal = {
            "phase": sig.phase.value,
            "action": sig.action.value,
            "side": sig.side,
            "reason": sig.reason,
        }
        self._execute(sig.side, sig.action, sig.reason, price, epoch)
        st = self.status()
        if self.on_status is not None:
            self.on_status(st)
        return st

    def run(self) -> EngineStatus:
        self.connect()
        if not self.connected:
            raise RuntimeError("adapter failed to connect")
        last = self.status()
        try:
            for epoch, price in self.adapter.ticks(self.spec.key):
                last = self.on_tick(epoch, price)
                if self.config.tick_sleep:
                    time.sleep(self.config.tick_sleep)
                if self.config.max_ticks and self.ticks_seen >= self.config.max_ticks:
                    break
        finally:
            if not self.config.dry_run:
                self.adapter.close_all(self.spec.key)
            self.adapter.shutdown()
        return last

    def learn_from_ticks(self, ticks) -> dict:
        from .spike import detect_intervals

        events, intervals = detect_intervals(self.spec, list(ticks))
        self.model.add_intervals(intervals)
        if self.memory is not None:
            for n in intervals:
                self.memory.add_interval(self.spec.key, n)
            self.memory.save()
        return {"spikes": len(events), "intervals": intervals}
