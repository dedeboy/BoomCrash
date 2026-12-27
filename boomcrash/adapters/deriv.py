"""Deriv WebSocket adapter: real Boom/Crash tick streams, real tick history,
and real order placement.

Transport is the stdlib WebSocket client (boomcrash.wsclient) - no pip installs.

Auth: set DERIV_API_TOKEN (read + trade scope) for account/order calls.
      Tick streaming and history work without a token.
"""
from __future__ import annotations

import json
import os
import threading
from typing import Iterator

from ..symbols import resolve
from ..wsclient import WSClient
from .base import Adapter, OrderResult, Position

DEFAULT_APP_ID = os.environ.get("DERIV_APP_ID", "1089")
WS_URL = "wss://ws.derivws.com/websockets/v3?app_id={app_id}"


class DerivAdapter(Adapter):
    name = "deriv"

    def __init__(
        self,
        symbol: str,
        token: str | None = None,
        app_id: str | None = None,
        lot_size: float = 0.01,
        currency: str = "USD",
        contract_duration: int = 5,
    ) -> None:
        self.spec = resolve(symbol)
        self.token = token or os.environ.get("DERIV_API_TOKEN", "")
        self.app_id = app_id or DEFAULT_APP_ID
        self.lot_size = lot_size
        self.currency = currency
        self.contract_duration = contract_duration
        self._ws: WSClient | None = None
        self._tick_ws: WSClient | None = None
        self._req_id = 0
        self._lock = threading.Lock()
        self._positions: dict[int, Position] = {}
        self._ticket = 1
        self._account_info: dict | None = None

    def _open_ws(self) -> WSClient:
        ws = WSClient(WS_URL.format(app_id=self.app_id), timeout=30.0)
        ws.connect()
        return ws

    def connect(self) -> bool:
        ws = self._open_ws()
        info = None
        try:
            if self.token:
                data = self._call({"authorize": self.token}, ws=ws)
                info = data.get("authorize", {})
        except Exception:
            try:
                ws.close()
            except Exception:
                pass
            raise
        self._ws = ws
        self._account_info = info
        return True

    def _call(self, payload: dict, ws: WSClient | None = None) -> dict:
        sock = ws or self._ws
        if sock is None:
            raise RuntimeError("not connected")
        with self._lock:
            self._req_id += 1
            payload["req_id"] = self._req_id
            sock.send_json(payload)
            while True:
                msg = sock.recv_json()
                if msg.get("req_id") != payload["req_id"]:
                    continue
                if msg.get("error"):
                    raise RuntimeError(msg["error"].get("message", "deriv error"))
                return msg

    def account(self) -> dict:
        if not self.token:
            return {"adapter": self.name, "authorized": False, "symbol": self.spec.key}
        if self._account_info is None:
            if self._ws is None:
                return {"adapter": self.name, "authorized": False, "symbol": self.spec.key}
            try:
                data = self._call({"authorize": self.token})
                self._account_info = data.get("authorize", {})
            except Exception as exc:
                return {"adapter": self.name, "authorized": False, "error": str(exc), "symbol": self.spec.key}
        acct = self._account_info
        return {
            "adapter": self.name,
            "authorized": True,
            "loginid": acct.get("loginid"),
            "balance": acct.get("balance"),
            "currency": acct.get("currency"),
            "symbol": self.spec.key,
        }

    def history(self, symbol: str, count: int = 5000, end: str = "latest") -> list[tuple[float, float]]:
        """Real historical ticks from Deriv (ticks_history)."""
        spec = resolve(symbol)
        count = max(1, min(int(count), 5000))
        ws = self._open_ws()
        try:
            out: list[tuple[float, float]] = []
            seen: set[tuple[float, float]] = set()
            end_marker = end
            while len(out) < count:
                need = count - len(out)
                try:
                    data = self._call(
                        {
                            "ticks_history": spec.deriv_code,
                            "count": need,
                            "end": end_marker,
                            "style": "ticks",
                        },
                        ws=ws,
                    )
                except RuntimeError:
                    if out:
                        break
                    raise
                hist = data.get("history") or data.get("ticks_history", {})
                if not isinstance(hist, dict):
                    break
                prices = hist.get("prices", []) or []
                times = hist.get("times", []) or []
                if not prices:
                    break
                if not times:
                    times = [0] * len(prices)
                batch: list[tuple[float, float]] = []
                for t, p in zip(times, prices):
                    try:
                        item = (float(t), float(p))
                    except (TypeError, ValueError):
                        continue
                    if item in seen:
                        continue
                    seen.add(item)
                    batch.append(item)
                if not batch:
                    break
                out = batch + out
                try:
                    first_t = float(times[0])
                except (TypeError, ValueError, IndexError):
                    break
                next_end = str(int(first_t) - 1)
                if next_end == str(end_marker) or first_t <= 0:
                    break
                end_marker = next_end
            return out[-count:]
        finally:
            ws.close()

    def ticks(self, symbol: str) -> Iterator[tuple[float, float]]:
        spec = resolve(symbol)
        ws = self._open_ws()
        self._tick_ws = ws
        req_id = 900000
        ws.send_json({"ticks": spec.deriv_code, "subscribe": 1, "req_id": req_id})
        try:
            while True:
                msg = ws.recv_json()
                if msg.get("msg_type") == "tick" and "tick" in msg:
                    t = msg["tick"]
                    yield float(t.get("epoch", 0.0)), float(t["quote"])
                elif msg.get("error"):
                    raise RuntimeError(msg["error"].get("message", "deriv tick error"))
        finally:
            if self._tick_ws is ws:
                self._tick_ws = None
            ws.close()

    def open(self, symbol: str, side: str, lots: float, sl: float = 0.0, tp: float = 0.0) -> OrderResult:
        if not self.token:
            return OrderResult(ok=False, message="DERIV_API_TOKEN not set - real orders need a token")
        spec = resolve(symbol)
        contract = "CALL" if side == "buy" else "PUT"
        amount = round(max(lots, self.lot_size), 2)
        try:
            proposal = self._call(
                {
                    "proposal": 1,
                    "amount": amount,
                    "basis": "stake",
                    "contract_type": contract,
                    "currency": self.currency,
                    "symbol": spec.deriv_code,
                    "duration": self.contract_duration,
                    "duration_unit": "t",
                }
            )
            pid = proposal.get("proposal", {}).get("id")
            if not pid:
                return OrderResult(ok=False, message="no proposal id")
            buy = self._call({"buy": pid, "price": proposal["proposal"]["ask_price"]})
            data = buy.get("buy", {})
        except Exception as exc:
            return OrderResult(ok=False, message=f"order rejected: {exc}")
        with self._lock:
            self._ticket += 1
            self._positions[self._ticket] = Position(
                ticket=self._ticket,
                symbol=spec.key,
                side=side,
                lots=amount,
                open_price=float(data.get("buy_price", 0.0)),
                open_epoch=float(data.get("start_time", 0.0)),
                sl=sl,
                tp=tp,
            )
        return OrderResult(
            ok=True,
            ticket=self._ticket,
            price=float(data.get("buy_price", 0.0)),
            message=str(data.get("contract_id", "")),
        )

    def close(self, ticket: int) -> OrderResult:
        pos = self._positions.pop(ticket, None)
        if pos is None:
            return OrderResult(ok=False, message="no such local ticket")
        return OrderResult(ok=True, ticket=ticket, message="deriv contracts settle on their own duration")

    def positions(self) -> list[Position]:
        return list(self._positions.values())

    def shutdown(self) -> None:
        for attr in ("_tick_ws", "_ws"):
            ws = getattr(self, attr)
            setattr(self, attr, None)
            if ws is not None:
                try:
                    ws.close()
                except Exception:
                    pass
        self._account_info = None


def fetch_history(symbol: str, count: int = 5000, app_id: str | None = None) -> list[tuple[float, float]]:
    adapter = DerivAdapter(symbol=symbol, app_id=app_id)
    return adapter.history(symbol, count=count)
