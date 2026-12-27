"""Local HTTP server: JSON API + hosted PWA for phone clients.

Run: boomcrash serve --port 8899
Phone: open http://<your-ip>:8899  -> Add to Home Screen (iOS/Android).
"""
from __future__ import annotations

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .adapters import load_adapter
from .config import AppConfig
from .engine import Engine, EngineConfig
from .memory import Memory
from .symbols import all_symbols
from .ticks import load_csv

PWA_DIR = Path(__file__).resolve().parent.parent / "pwa"
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".webmanifest": "application/manifest+json",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


class AppState:
    def __init__(self, cfg: AppConfig) -> None:
        self.cfg = cfg
        self.lock = threading.RLock()
        self.engine: Engine | None = None
        self.thread: threading.Thread | None = None
        self.error: str = ""
        self.memory = Memory.load(cfg.memory_path)

    def start(self) -> dict:
        with self.lock:
            if self.engine is not None:
                return self.status()
            self.error = ""
            adapter = self._adapter(self.cfg.symbol)
            engine = Engine(
                symbol=self.cfg.symbol,
                adapter=adapter,
                config=EngineConfig(lots=self.cfg.lots, dry_run=self.cfg.dry_run),
                memory=self.memory,
            )

            def _run() -> None:
                try:
                    engine.run()
                except Exception as exc:
                    with self.lock:
                        self.error = str(exc)
                finally:
                    with self.lock:
                        if self.engine is engine:
                            self.engine = None

            self.engine = engine
            self.thread = threading.Thread(target=_run, daemon=True)
            self.thread.start()
            return self.status()

    def stop(self) -> dict:
        with self.lock:
            eng = self.engine
            self.engine = None
        if eng is not None:
            eng.config.max_ticks = eng.ticks_seen
            if not eng.config.dry_run:
                eng.adapter.close_all(eng.spec.key)
            eng.adapter.shutdown()
        return {"stopped": True}

    def status(self) -> dict:
        with self.lock:
            if self.engine is None:
                return {
                    "running": False,
                    "error": self.error,
                    "config": self.cfg.to_public_dict(),
                }
            st = self.engine.status().to_dict()
            st["running"] = True
            st["error"] = self.error
            return st

    def backtest(self, payload: dict) -> dict:
        from .backtest import BacktestConfig, run_backtest

        symbol = payload.get("symbol") or self.cfg.symbol
        ticks_path = payload.get("ticks")
        if ticks_path and Path(ticks_path).exists():
            ticks = load_csv(ticks_path)
        else:
            from .adapters.deriv import fetch_history
            from .ticks import Tick

            count = int(payload.get("count", 2000) or 2000)
            rows = fetch_history(symbol, count=count, app_id=self.cfg.deriv_app_id or None)
            ticks = [Tick(epoch=e, price=p, index=i + 1) for i, (e, p) in enumerate(rows)]
        if not ticks:
            return {"error": "no real tick data"}
        result = run_backtest(
            symbol,
            ticks,
            config=BacktestConfig(lots=float(payload.get("lots", 0.10)), strategy=self.cfg.strategy),
            memory=self.memory,
        )
        return result.to_dict()

    def _adapter(self, symbol: str):
        cfg = self.cfg
        if cfg.adapter in ("mt5", "mt5bridge", "bridge"):
            return load_adapter("mt5", symbol, base_url=cfg.mt5_bridge_url, token=cfg.mt5_bridge_token)
        return load_adapter("deriv", symbol, token=cfg.deriv_api_token, app_id=cfg.deriv_app_id or None)


def make_handler(state: AppState):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            return None

        def _send_json(self, data: dict | list, code: int = 200) -> None:
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, rel: str) -> None:
            root = PWA_DIR.resolve()
            target = (root / rel).resolve()
            try:
                target.relative_to(root)
            except ValueError:
                self._send_json({"error": "not found"}, 404)
                return
            if not target.is_file():
                self._send_json({"error": "not found"}, 404)
                return
            body = target.read_bytes()
            ctype = CONTENT_TYPES.get(target.suffix, "application/octet-stream")
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/api/status":
                self._send_json(state.status())
            elif path == "/api/symbols":
                self._send_json(
                    [
                        {
                            "symbol": s.key,
                            "kind": s.kind,
                            "spike_direction": "up" if s.spike_dir > 0 else "down",
                            "mean_interval": s.mean_interval,
                        }
                        for s in all_symbols()
                    ]
                )
            elif path == "/api/memory":
                self._send_json(state.memory.stats())
            elif path == "/api/config":
                self._send_json(state.cfg.to_public_dict())
            elif path in ("/", "/index.html"):
                self._send_file("index.html")
            else:
                self._send_file(path.lstrip("/"))

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw.decode() or "{}")
            except json.JSONDecodeError:
                self._send_json({"error": "bad json"}, 400)
                return
            if path == "/api/start":
                if payload.get("symbol"):
                    state.cfg.symbol = str(payload["symbol"])
                if payload.get("adapter"):
                    state.cfg.adapter = str(payload["adapter"])
                if payload.get("dry_run") is not None:
                    state.cfg.dry_run = bool(payload["dry_run"])
                if payload.get("lots") is not None:
                    state.cfg.lots = float(payload["lots"])
                self._send_json(state.start())
            elif path == "/api/stop":
                self._send_json(state.stop())
            elif path == "/api/backtest":
                try:
                    self._send_json(state.backtest(payload))
                except Exception as exc:
                    self._send_json({"error": str(exc)}, 502)
            else:
                self._send_json({"error": "not found"}, 404)

    return Handler


def serve(host: str = "0.0.0.0", port: int = 8899, cfg: AppConfig | None = None, open_pwa: bool = False) -> None:
    state = AppState(cfg or AppConfig.load())
    httpd = ThreadingHTTPServer((host, port), make_handler(state))
    url = f"http://127.0.0.1:{port}/"
    print(f"boomcrash server on {url}  (PWA: open this from your phone's browser)", flush=True)
    if open_pwa:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        state.stop()
        httpd.shutdown()
