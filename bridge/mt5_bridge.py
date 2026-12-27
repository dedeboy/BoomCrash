"""MT5 bridge: run this ON THE WINDOWS MACHINE that has MetaTrader 5.

  pip install MetaTrader5
  python mt5_bridge.py --login 12345678 --password secret --server "Deriv-Server-01"

Exposes a tiny HTTPS-ish JSON API (plain HTTP on localhost by default; put it
behind a TLS reverse tunnel for remote access and always set --token):

  GET  /health      -> {"ok": true}
  GET  /account     -> balance, equity, login
  POST /tick        -> {"symbol": "BOOM1000"} -> {"epoch":..., "price":...}
  POST /order       -> {"symbol","side","lots","sl","tp"} -> {"ok","ticket","price"}
  POST /close       -> {"ticket"} -> {"ok"}
  GET  /positions   -> open positions
"""
from __future__ import annotations

import argparse
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import MetaTrader5 as mt5  # type: ignore
except ImportError:
    mt5 = None

STATE = {"token": "", "symbol_map": {}}


def _map_symbol(name: str) -> str:
    if not STATE["symbol_map"]:
        return name
    return STATE["symbol_map"].get(name.upper(), name)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args) -> None:
        return None

    def _authed(self) -> bool:
        if not STATE["token"]:
            return True
        return self.headers.get("X-Bridge-Token", "") == STATE["token"]

    def _json(self, data: dict, code: int = 200) -> None:
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _payload(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode() or "{}")
        except json.JSONDecodeError:
            return {}

    def do_GET(self) -> None:
        if not self._authed():
            self._json({"error": "unauthorized"}, 401)
            return
        path = self.path.split("?", 1)[0]
        if mt5 is None:
            self._json({"error": "MetaTrader5 package not installed"}, 500)
            return
        if path == "/health":
            self._json({"ok": True, "terminal": "mt5"})
        elif path == "/account":
            info = mt5.account_info()
            if info is None:
                self._json({"error": mt5.last_error()}, 500)
                return
            self._json(
                {
                    "login": info.login,
                    "balance": info.balance,
                    "equity": info.equity,
                    "currency": info.currency,
                    "server": info.server,
                }
            )
        elif path == "/positions":
            rows = []
            for p in mt5.positions_get() or []:
                rows.append(
                    {
                        "ticket": p.ticket,
                        "symbol": p.symbol,
                        "side": "buy" if p.type == 0 else "sell",
                        "lots": p.volume,
                        "open_price": p.price_open,
                        "open_epoch": p.time,
                        "sl": p.sl,
                        "tp": p.tp,
                    }
                )
            self._json({"positions": rows})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        if not self._authed():
            self._json({"error": "unauthorized"}, 401)
            return
        if mt5 is None:
            self._json({"error": "MetaTrader5 package not installed"}, 500)
            return
        path = self.path.split("?", 1)[0]
        req = self._payload()
        if path == "/tick":
            sym = _map_symbol(str(req.get("symbol", "")))
            tick = mt5.symbol_info_tick(sym)
            if tick is None:
                self._json({"error": f"no tick for {sym}", "detail": str(mt5.last_error())}, 502)
                return
            self._json({"epoch": tick.time, "price": tick.last or tick.bid})
        elif path == "/order":
            sym = _map_symbol(str(req.get("symbol", "")))
            side = str(req.get("side", "buy")).lower()
            lots = float(req.get("lots", 0.01))
            sl = float(req.get("sl", 0.0) or 0.0)
            tp = float(req.get("tp", 0.0) or 0.0)
            info = mt5.symbol_info(sym)
            tick = mt5.symbol_info_tick(sym)
            if info is None or tick is None:
                self._json({"ok": False, "message": f"symbol unavailable: {sym}"}, 502)
                return
            price = tick.ask if side == "buy" else tick.bid
            order_type = mt5.ORDER_TYPE_BUY if side == "buy" else mt5.ORDER_TYPE_SELL
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": sym,
                "volume": lots,
                "type": order_type,
                "price": price,
                "deviation": 20,
                "magic": 20261227,
                "comment": "boomcrash",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            if sl > 0:
                request["sl"] = sl
            if tp > 0:
                request["tp"] = tp
            result = mt5.order_send(request)
            if result is None or result.retcode != mt5.TRADE_RETCODE_DONE:
                msg = str(result) if result is not None else str(mt5.last_error())
                self._json({"ok": False, "message": msg}, 500)
                return
            self._json({"ok": True, "ticket": result.order, "price": result.price})
        elif path == "/close":
            ticket = int(req.get("ticket", 0))
            pos = mt5.positions_get(ticket=ticket)
            if not pos:
                self._json({"ok": False, "message": "position not found"})
                return
            p = pos[0]
            tick = mt5.symbol_info_tick(p.symbol)
            price = tick.bid if p.type == 0 else tick.ask
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": p.symbol,
                "volume": p.volume,
                "type": mt5.ORDER_TYPE_SELL if p.type == 0 else mt5.ORDER_TYPE_BUY,
                "position": ticket,
                "price": price,
                "deviation": 20,
                "magic": 20261227,
                "comment": "boomcrash-close",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            result = mt5.order_send(request)
            ok = bool(result and result.retcode == mt5.TRADE_RETCODE_DONE)
            self._json({"ok": ok, "message": str(result)})
        else:
            self._json({"error": "not found"}, 404)


def main() -> int:
    ap = argparse.ArgumentParser(description="Boom/Crash MT5 bridge (Windows + MetaTrader 5)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--token", default="")
    ap.add_argument("--login", type=int, default=0)
    ap.add_argument("--password", default="")
    ap.add_argument("--server", default="")
    ap.add_argument("--timeout", type=int, default=60000)
    ap.add_argument("--symbol-map", default="", help='JSON like {"BOOM1000":"Boom 1000 Index"}')
    args = ap.parse_args()

    if mt5 is None:
        print("MetaTrader5 is not installed. On Windows: pip install MetaTrader5")
        return 1

    STATE["token"] = args.token
    if args.symbol_map:
        STATE["symbol_map"] = json.loads(args.symbol_map)

    init_kwargs = {}
    if args.login:
        init_kwargs = {
            "login": args.login,
            "password": args.password,
            "server": args.server,
            "timeout": args.timeout,
        }
    if not mt5.initialize(**init_kwargs):
        print(f"mt5.initialize failed: {mt5.last_error()}")
        return 1

    info = mt5.account_info()
    print(f"connected: {info.login} {info.server} equity={info.equity}")
    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"bridge listening on http://{args.host}:{args.port} (set --token when exposing)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        mt5.shutdown()
        time.sleep(0.2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
