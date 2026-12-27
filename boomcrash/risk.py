"""Risk guardian: hard limits the strategy can never override."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class RiskConfig:
    max_open_positions: int = 1
    max_lots: float = 0.20
    max_daily_loss: float = 200.0
    max_drawdown: float = 300.0
    max_trades_per_day: int = 40
    min_seconds_between_trades: float = 5.0


@dataclass
class RiskGuardian:
    config: RiskConfig = field(default_factory=RiskConfig)
    daily_pnl: float = 0.0
    peak_equity: float = 0.0
    trades_today: int = 0
    last_trade_epoch: float = float("-inf")
    latched: bool = False
    latch_reason: str = ""

    def reset_day(self) -> None:
        self.daily_pnl = 0.0
        self.trades_today = 0

    def _latch(self, reason: str) -> None:
        self.latched = True
        self.latch_reason = reason

    def check_open(self, lots: float, open_positions: int, equity: float, epoch: float) -> tuple[bool, str]:
        if self.latched:
            return False, f"risk latch: {self.latch_reason}"
        if open_positions >= self.config.max_open_positions:
            return False, "max open positions reached"
        if lots > self.config.max_lots:
            return False, f"lots {lots} > max {self.config.max_lots}"
        if self.trades_today >= self.config.max_trades_per_day:
            return False, "daily trade count limit"
        if epoch - self.last_trade_epoch < self.config.min_seconds_between_trades:
            return False, "trade rate limit"
        if self.daily_pnl <= -abs(self.config.max_daily_loss):
            self._latch("daily loss limit")
            return False, self.latch_reason
        if self.peak_equity and equity > 0 and (self.peak_equity - equity) >= abs(self.config.max_drawdown):
            self._latch("drawdown limit")
            return False, self.latch_reason
        return True, "ok"

    def register_open(self, epoch: float) -> None:
        self.last_trade_epoch = epoch
        self.trades_today += 1

    def register_close(self, pnl: float) -> None:
        self.daily_pnl += pnl

    def on_equity(self, equity: float) -> None:
        if equity > self.peak_equity:
            self.peak_equity = equity

    def to_dict(self) -> dict:
        return {
            "daily_pnl": round(self.daily_pnl, 2),
            "trades_today": self.trades_today,
            "latched": self.latched,
            "latch_reason": self.latch_reason,
            "peak_equity": round(self.peak_equity, 2),
        }
