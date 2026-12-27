"""Backtester: replay backdated ticks through the pre-spike strategy."""
from __future__ import annotations

from dataclasses import dataclass, field

from .countdown import IntervalModel, build_countdown
from .memory import Memory
from .spike import detect_intervals
from .strategy import Action, PreSpikeStrategy, StrategyConfig
from .symbols import SymbolSpec, resolve
from .ticks import Tick


@dataclass
class TradeRecord:
    index: int
    side: str
    lots: float
    open_price: float
    open_index: int
    close_price: float = 0.0
    close_index: int = 0
    pnl: float = 0.0
    reason: str = ""


@dataclass
class BacktestResult:
    symbol: str
    ticks: int
    spikes: int
    mean_interval: float
    trades: int
    wins: int
    losses: int
    total_pnl: float
    max_drawdown: float
    win_rate: float
    avg_pnl: float
    interval_p50: float
    interval_p90: float
    equity_curve: list[float] = field(default_factory=list)
    sample_trades: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "ticks": self.ticks,
            "spikes": self.spikes,
            "mean_interval": round(self.mean_interval, 2),
            "trades": self.trades,
            "wins": self.wins,
            "losses": self.losses,
            "win_rate": round(self.win_rate, 4),
            "total_pnl": round(self.total_pnl, 2),
            "avg_pnl": round(self.avg_pnl, 2),
            "max_drawdown": round(self.max_drawdown, 2),
            "interval_p50": round(self.interval_p50, 1),
            "interval_p90": round(self.interval_p90, 1),
            "sample_trades": self.sample_trades[:10],
        }


@dataclass
class BacktestConfig:
    lots: float = 0.10
    point_value: float = 100.0
    strategy: StrategyConfig = field(default_factory=StrategyConfig)


def run_backtest(
    symbol: str | SymbolSpec,
    ticks: list[Tick],
    config: BacktestConfig | None = None,
    memory: Memory | None = None,
) -> BacktestResult:
    spec = symbol if isinstance(symbol, SymbolSpec) else resolve(symbol)
    cfg = config or BacktestConfig()
    strat = PreSpikeStrategy(spec=spec, config=cfg.strategy)

    events, intervals = detect_intervals(spec, ticks)
    model = IntervalModel(spec=spec)
    if memory is not None:
        model.add_intervals(memory.symbol_intervals(spec.key))

    spike_at = {e.index for e in events}
    event_by_index = {e.index: e for e in events}
    last_spike_index = 0
    spikes_seen = 0
    tick_no = 0
    pos: TradeRecord | None = None
    trades: list[TradeRecord] = []
    equity = 0.0
    curve: list[float] = []
    peak = 0.0
    max_dd = 0.0

    def close_pos(idx: int, price: float, reason: str) -> None:
        nonlocal pos, equity
        if pos is None:
            return
        sign = 1.0 if pos.side == "buy" else -1.0
        pos.pnl = sign * (price - pos.open_price) * pos.lots * cfg.point_value
        pos.close_price = price
        pos.close_index = idx
        pos.reason = reason
        equity += pos.pnl
        trades.append(pos)
        pos = None

    for t in ticks:
        tick_no += 1
        if t.index in spike_at:
            ev = event_by_index.get(t.index)
            if ev is not None and ev.interval > 0:
                model.add_interval(ev.interval)
            last_spike_index = t.index
            spikes_seen += 1
            if pos is not None and pos.side != ("buy" if spec.spike_dir > 0 else "sell"):
                close_pos(t.index, t.price, "spike hit while in drift")
            elif pos is not None:
                close_pos(t.index, t.price, "spike captured")
            cd = build_countdown(
                spec,
                model,
                ticks_since_spike=0,
                total_ticks=tick_no,
                spike_count=spikes_seen,
            )
            strat.on_spike(cd)
            curve.append(equity)
            peak = max(peak, equity)
            max_dd = max(max_dd, peak - equity)
            continue

        survived = t.index - last_spike_index
        cd = build_countdown(
            spec,
            model,
            ticks_since_spike=survived,
            total_ticks=tick_no,
            spike_count=spikes_seen,
        )
        sig = strat.on_countdown(cd)

        if sig.action == Action.CLOSE_ALL:
            close_pos(t.index, t.price, sig.reason)
        elif sig.action == Action.OPEN_DRIFT and pos is None:
            pos = TradeRecord(
                index=t.index,
                side=sig.side,
                lots=cfg.lots,
                open_price=t.price,
                open_index=t.index,
            )
        elif sig.action == Action.OPEN_SPIKE:
            if pos is None:
                pos = TradeRecord(
                    index=t.index,
                    side=sig.side,
                    lots=cfg.lots,
                    open_price=t.price,
                    open_index=t.index,
                )
            elif pos.side != sig.side:
                close_pos(t.index, t.price, "flip to spike side")
                pos = TradeRecord(
                    index=t.index,
                    side=sig.side,
                    lots=cfg.lots,
                    open_price=t.price,
                    open_index=t.index,
                )

        curve.append(equity)
        peak = max(peak, equity)
        max_dd = max(max_dd, peak - equity)

    if pos is not None and ticks:
        close_pos(ticks[-1].index, ticks[-1].price, "end of data")

    wins = sum(1 for tr in trades if tr.pnl > 0)
    losses = sum(1 for tr in trades if tr.pnl <= 0)
    total = sum(tr.pnl for tr in trades)
    srt = sorted(intervals) if intervals else [spec.mean_interval]

    return BacktestResult(
        symbol=spec.key,
        ticks=tick_no,
        spikes=len(events),
        mean_interval=model.mean,
        trades=len(trades),
        wins=wins,
        losses=losses,
        total_pnl=total,
        max_drawdown=max_dd,
        win_rate=(wins / len(trades)) if trades else 0.0,
        avg_pnl=(total / len(trades)) if trades else 0.0,
        interval_p50=srt[len(srt) // 2],
        interval_p90=srt[int(0.9 * (len(srt) - 1))],
        equity_curve=curve[:: max(1, len(curve) // 400)],
        sample_trades=[
            {
                "open_index": tr.open_index,
                "close_index": tr.close_index,
                "side": tr.side,
                "pnl": round(tr.pnl, 2),
                "reason": tr.reason,
            }
            for tr in trades[:10]
        ],
    )
