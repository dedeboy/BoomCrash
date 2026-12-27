"""Broker adapter interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Iterator


@dataclass
class OrderResult:
    ok: bool
    ticket: int = 0
    message: str = ""
    price: float = 0.0


@dataclass
class Position:
    ticket: int
    symbol: str
    side: str
    lots: float
    open_price: float
    open_epoch: float
    sl: float = 0.0
    tp: float = 0.0


class Adapter(ABC):
    name: str = "base"

    @abstractmethod
    def connect(self) -> bool: ...

    @abstractmethod
    def account(self) -> dict: ...

    @abstractmethod
    def ticks(self, symbol: str) -> Iterator[tuple[float, float]]: ...

    @abstractmethod
    def open(self, symbol: str, side: str, lots: float, sl: float = 0.0, tp: float = 0.0) -> OrderResult: ...

    @abstractmethod
    def close(self, ticket: int) -> OrderResult: ...

    @abstractmethod
    def positions(self) -> list[Position]: ...

    def close_all(self, symbol: str | None = None) -> list[OrderResult]:
        out = []
        for p in list(self.positions()):
            if symbol is None or p.symbol == symbol:
                out.append(self.close(p.ticket))
        return out

    def shutdown(self) -> None:
        return None
