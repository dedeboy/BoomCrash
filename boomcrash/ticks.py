"""Tick ingestion, normalisation and CSV persistence."""
from __future__ import annotations

import csv
import json
import time
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Iterable, Iterator


@dataclass(frozen=True)
class Tick:
    epoch: float
    price: float
    index: int = 0

    def to_row(self) -> dict:
        return asdict(self)


class TickBuffer:
    def __init__(self, maxlen: int = 20000) -> None:
        self.maxlen = maxlen
        self._ticks: list[Tick] = []
        self._index = 0

    def __len__(self) -> int:
        return len(self._ticks)

    def __iter__(self) -> Iterator[Tick]:
        return iter(self._ticks)

    @property
    def ticks(self) -> list[Tick]:
        return self._ticks

    def push(self, epoch: float, price: float) -> Tick:
        self._index += 1
        t = Tick(epoch=float(epoch), price=float(price), index=self._index)
        self._ticks.append(t)
        if len(self._ticks) > self.maxlen:
            del self._ticks[: len(self._ticks) - self.maxlen]
        return t

    def extend(self, rows: Iterable[tuple[float, float]]) -> None:
        for epoch, price in rows:
            self.push(epoch, price)

    def last(self) -> Tick | None:
        return self._ticks[-1] if self._ticks else None

    def window(self, n: int) -> list[Tick]:
        return self._ticks[-n:] if n > 0 else list(self._ticks)

    def deltas(self, n: int = 0) -> list[float]:
        ts = self.window(n)
        return [ts[i].price - ts[i - 1].price for i in range(1, len(ts))]


def load_csv(path: str | Path) -> list[Tick]:
    p = Path(path)
    out: list[Tick] = []
    with p.open(newline="") as fh:
        sample = fh.read(4096)
        fh.seek(0)
        delim = "\t" if sample.count("\t") > sample.count(",") else ","
        reader = csv.DictReader(fh, delimiter=delim)
        for i, row in enumerate(reader):
            norm = {k.strip().lower(): v for k, v in row.items() if k}
            epoch = None
            for key in ("epoch", "timestamp", "time", "date"):
                if key in norm and norm[key] not in (None, ""):
                    val = norm[key]
                    try:
                        epoch = float(val)
                    except ValueError:
                        from datetime import datetime

                        for fmt in ("%Y.%m.%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
                            try:
                                epoch = datetime.strptime(val, fmt).timestamp()
                                break
                            except ValueError:
                                continue
                    break
            price = None
            for key in ("price", "last", "close", "bid", "ask"):
                if key in norm and norm[key] not in (None, ""):
                    price = float(norm[key])
                    break
            if price is None:
                continue
            out.append(Tick(epoch=epoch if epoch is not None else float(i), price=price, index=i + 1))
    return out


def save_csv(path: str | Path, ticks: Iterable[Tick]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["epoch", "price", "index"])
        w.writeheader()
        for t in ticks:
            w.writerow(t.to_row())


def save_jsonl(path: str | Path, ticks: Iterable[Tick]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w") as fh:
        for t in ticks:
            fh.write(json.dumps(t.to_row()) + "\n")


def now() -> float:
    return time.time()
