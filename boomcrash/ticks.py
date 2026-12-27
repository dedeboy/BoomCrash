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


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "latin-1"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", errors="replace")


def _norm_key(key: object) -> str:
    return str(key).replace("\ufeff", "").strip().strip("<>").strip().lower().replace(" ", "_")


def _parse_epoch(val: object) -> float | None:
    if val is None:
        return None
    text = str(val).strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        pass
    from datetime import datetime

    for fmt in (
        "%Y.%m.%d %H:%M:%S",
        "%Y.%m.%d %H:%M:%S.%f",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%dT%H:%M:%S.%f",
        "%Y-%m-%dT%H:%M:%SZ",
        "%Y-%m-%dT%H:%M:%S.%fZ",
        "%Y/%m/%d %H:%M:%S",
    ):
        try:
            return datetime.strptime(text.rstrip("Z"), fmt).timestamp()
        except ValueError:
            continue
    return None


def _parse_price(val: object) -> float | None:
    if val is None:
        return None
    text = str(val).strip().replace(" ", "")
    if not text or text.lower() in ("na", "n/a", "nan", "null", "-", "--"):
        return None
    if "," in text and "." in text and text.rfind(",") > text.rfind("."):
        text = text.replace(".", "").replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def load_csv(path: str | Path) -> list[Tick]:
    p = Path(path)
    out: list[Tick] = []
    text = _read_text(p)
    sample = text[:4096]
    counts = {d: sample.count(d) for d in ("\t", ";", ",")}
    delim = max(counts, key=counts.get) if any(counts.values()) else ","
    reader = csv.DictReader(text.splitlines(), delimiter=delim)
    for i, row in enumerate(reader):
        norm = {_norm_key(k): v for k, v in row.items() if _norm_key(k)}
        epoch = None
        combined = " ".join(
            str(norm[k]).strip()
            for k in ("date", "time")
            if k in norm and norm[k] not in (None, "")
        )
        if combined:
            epoch = _parse_epoch(combined)
        if epoch is None:
            for key in ("epoch", "datetime", "date_time", "timestamp", "time", "date", "ts", "unix"):
                if key in norm and norm[key] not in (None, ""):
                    epoch = _parse_epoch(norm[key])
                    if epoch is not None:
                        break
        price = None
        for key in ("price", "quote", "last", "close", "bid", "ask"):
            if key in norm and norm[key] not in (None, ""):
                price = _parse_price(norm[key])
                if price is not None:
                    break
        if price is None:
            continue
        out.append(Tick(epoch=epoch if epoch is not None else float(i), price=price, index=len(out) + 1))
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
