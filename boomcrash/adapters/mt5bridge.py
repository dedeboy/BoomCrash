"""HTTPS adapter for the Windows-side MT5 bridge (see bridge/mt5_bridge.py)."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Iterator

from ..symbols import resolve
from .base import Adapter, OrderResult, Position


class MT5BridgeAdapter(Adapter):
    name = "mt5bridge"

    def __init__(self, symbol: str, base_url: str, token: str = "", timeout: float = 15.0) -> None:
        self.spec = resolve(symbol)
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.timeout = timeout

    def _request(self, path: str, payload: dict | None = None) -> dict:
        url = f"{self.base_url}{path}"
        data = None if payload is None else json.dumps(payload).encode()
        req = urllib.request.Request(
            url,
            data=data,
            method="GET" if payload is None else "POST",
            headers={
                "Content-Type": "application/json",
                "X-Bridge-Token": self.token,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.URLError as exc:
            raise RuntimeError(f"mt5 bridge unreachable: {exc}") from exc

    def connect(self) -> bool:
        self._request("/health")
        return True

    def account(self) -> dict:
        data = self._request("/account")
        data.setdefault("adapter", self.name)
        data.setdefault("symbol", self.spec.key)
        return data

    def ticks(self, symbol: str) -> Iterator[tuple[float, float]]:
        spec = resolve(symbol)
        last: tuple[float, float] | None = None
        while True:
            data = self._request("/tick", {"symbol": spec.deriv_code})
            if "price" not in data:
                raise RuntimeError(f"bridge tick error: {data}")
            row = (float(data.get("epoch", 0.0)), float(data["price"]))
            if row != last:
                last = row
                yield row
            time.sleep(0.2)

    def open(self, symbol: str, side: str, lots: float, sl: float = 0.0, tp: float = 0.0) -> OrderResult:
        spec = resolve(symbol)
        data = self._request(
            "/order",
            {
                "symbol": spec.deriv_code,
                "side": side,
                "lots": lots,
                "sl": sl,
                "tp": tp,
            },
        )
        return OrderResult(
            ok=bool(data.get("ok")),
            ticket=int(data.get("ticket", 0)),
            price=float(data.get("price", 0.0)),
            message=str(data.get("message", "")),
        )

    def close(self, ticket: int) -> OrderResult:
        data = self._request("/close", {"ticket": ticket})
        return OrderResult(
            ok=bool(data.get("ok")),
            ticket=ticket,
            message=str(data.get("message", "")),
        )

    def positions(self) -> list[Position]:
        data = self._request("/positions")
        out: list[Position] = []
        for row in data.get("positions", []):
            out.append(
                Position(
                    ticket=int(row.get("ticket", 0)),
                    symbol=str(row.get("symbol", "")),
                    side=str(row.get("side", "")),
                    lots=float(row.get("lots", 0.0)),
                    open_price=float(row.get("open_price", 0.0)),
                    open_epoch=float(row.get("open_epoch", 0.0)),
                    sl=float(row.get("sl", 0.0)),
                    tp=float(row.get("tp", 0.0)),
                )
            )
        return out
