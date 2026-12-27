"""Persistent memory: spike interval stats and trade journal."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path


@dataclass
class Memory:
    path: Path
    intervals: dict[str, list[int]] = field(default_factory=dict)
    trades: list[dict] = field(default_factory=list)

    @classmethod
    def load(cls, path: str | Path) -> "Memory":
        p = Path(path)
        mem = cls(path=p)
        if p.exists():
            try:
                data = json.loads(p.read_text() or "{}")
            except json.JSONDecodeError:
                data = {}
            mem.intervals = {k: list(map(int, v)) for k, v in data.get("intervals", {}).items()}
            mem.trades = list(data.get("trades", []))
        return mem

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "intervals": self.intervals,
            "trades": self.trades[-5000:],
        }
        self.path.write_text(json.dumps(payload, indent=2))

    def add_interval(self, symbol: str, n: int, cap: int = 5000) -> None:
        if n <= 0:
            return
        bucket = self.intervals.setdefault(symbol, [])
        bucket.append(int(n))
        if len(bucket) > cap:
            del bucket[: len(bucket) - cap]

    def add_trade(self, record: dict) -> None:
        rec = dict(record)
        rec.setdefault("epoch", time.time())
        self.trades.append(rec)

    def symbol_intervals(self, symbol: str) -> list[int]:
        return list(self.intervals.get(symbol, []))

    def stats(self, symbol: str | None = None) -> dict:
        keys = [symbol] if symbol else sorted(self.intervals)
        out = {"symbols": {}, "trade_count": len(self.trades)}
        for k in keys:
            vals = sorted(self.intervals.get(k, []))
            if not vals:
                continue
            n = len(vals)
            mean = sum(vals) / n
            out["symbols"][k] = {
                "samples": n,
                "mean_interval": round(mean, 2),
                "min_interval": vals[0],
                "median_interval": vals[n // 2],
                "p90_interval": vals[int(0.90 * (n - 1))],
                "max_interval": vals[-1],
            }
        return out
