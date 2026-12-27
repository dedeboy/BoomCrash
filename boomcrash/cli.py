"""Terminal client for the Boom/Crash spike agent (real market data only)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .backtest import BacktestConfig, run_backtest
from .config import AppConfig
from .countdown import IntervalModel, build_countdown
from .engine import Engine, EngineConfig
from .memory import Memory
from .symbols import all_symbols, resolve
from .ticks import Tick, load_csv, save_csv


def _print(data) -> None:
    print(json.dumps(data, indent=2, default=str))


def cmd_symbols(_args: argparse.Namespace) -> int:
    rows = [
        {
            "symbol": s.key,
            "kind": s.kind,
            "spike_direction": "up" if s.spike_dir > 0 else "down",
            "mean_ticks_between_spikes": s.mean_interval,
            "deriv_code": s.deriv_code,
        }
        for s in all_symbols()
    ]
    _print(rows)
    return 0


def _load_memory(cfg: AppConfig, args: argparse.Namespace) -> Memory:
    path = getattr(args, "memory", None) or cfg.memory_path
    return Memory.load(path)


def _make_adapter(cfg: AppConfig, symbol: str):
    from .adapters import load_adapter

    if cfg.adapter in ("mt5", "mt5bridge", "bridge"):
        return load_adapter("mt5", symbol, base_url=cfg.mt5_bridge_url, token=cfg.mt5_bridge_token)
    return load_adapter("deriv", symbol, token=cfg.deriv_api_token, app_id=cfg.deriv_app_id or None)


def cmd_fetch(args: argparse.Namespace) -> int:
    from .adapters.deriv import fetch_history
    from .wsclient import WSError

    cfg = AppConfig.load(getattr(args, "config", None))
    spec = resolve(args.symbol or cfg.symbol)
    print(f"fetching {args.count} real ticks for {spec.key} from Deriv ...", file=sys.stderr)
    try:
        rows = fetch_history(spec.key, count=args.count, app_id=cfg.deriv_app_id or None)
    except (WSError, RuntimeError, OSError) as exc:
        print(f"fetch failed: {exc}", file=sys.stderr)
        print(
            "Deriv must be reachable from this machine (try another network/region "
            "or run the command on the machine that already streams Boom/Crash).",
            file=sys.stderr,
        )
        return 1
    if not rows:
        print("no ticks returned", file=sys.stderr)
        return 1
    ticks = [Tick(epoch=e, price=p, index=i + 1) for i, (e, p) in enumerate(rows)]
    out = args.out or f"data/{spec.key}.csv"
    save_csv(out, ticks)
    print(f"saved {len(ticks)} real ticks -> {out}", file=sys.stderr)
    _print({"symbol": spec.key, "ticks": len(ticks), "first": ticks[0].price, "last": ticks[-1].price, "out": out})
    return 0


def cmd_backtest(args: argparse.Namespace) -> int:
    cfg = AppConfig.load(getattr(args, "config", None))
    spec = resolve(args.symbol or cfg.symbol)
    memory = _load_memory(cfg, args)

    if not args.ticks:
        print("provide --ticks FILE.csv with real tick data (use: boomcrash fetch)", file=sys.stderr)
        return 2
    ticks = load_csv(args.ticks)
    if not ticks:
        print(f"no ticks in {args.ticks}", file=sys.stderr)
        return 1

    result = run_backtest(
        spec,
        ticks,
        config=BacktestConfig(lots=args.lots),
        memory=memory,
    )
    _print(result.to_dict())
    return 0


def cmd_learn(args: argparse.Namespace) -> int:
    cfg = AppConfig.load(getattr(args, "config", None))
    spec = resolve(args.symbol or cfg.symbol)
    memory = _load_memory(cfg, args)
    if not args.ticks:
        print("provide --ticks FILE.csv with real tick data", file=sys.stderr)
        return 2
    ticks = load_csv(args.ticks)
    eng = Engine(symbol=spec.key, adapter=_make_adapter(cfg, spec.key), memory=memory)
    info = eng.learn_from_ticks(ticks)
    memory.save()
    _print({"symbol": spec.key, **{k: v for k, v in info.items() if k != "intervals"}, "memory": memory.stats(spec.key)})
    return 0


def cmd_countdown(args: argparse.Namespace) -> int:
    cfg = AppConfig.load(getattr(args, "config", None))
    spec = resolve(args.symbol or cfg.symbol)
    memory = _load_memory(cfg, args)
    model = IntervalModel(spec=spec)
    model.add_intervals(memory.symbol_intervals(spec.key))
    cd = build_countdown(spec, model, ticks_since_spike=args.since, total_ticks=args.since, spike_count=0)
    _print(cd.to_dict())
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    cfg = AppConfig.load(getattr(args, "config", None))
    if args.symbol:
        cfg.symbol = args.symbol
    if args.adapter:
        cfg.adapter = args.adapter
    if args.lots is not None:
        cfg.lots = args.lots
    cfg.dry_run = bool(args.dry_run)
    memory = _load_memory(cfg, args)
    spec = resolve(cfg.symbol)
    adapter = _make_adapter(cfg, spec.key)
    engine = Engine(
        symbol=spec.key,
        adapter=adapter,
        config=EngineConfig(lots=cfg.lots, dry_run=cfg.dry_run, max_ticks=args.max_ticks),
        memory=memory,
    )
    try:
        engine.connect()
        if not engine.connected:
            print("adapter failed to connect", file=sys.stderr)
            return 1
        mode = "DRY-RUN (no orders)" if cfg.dry_run else "LIVE"
        print(
            f"boomcrash agent | {spec.key} ({spec.kind}) | adapter={cfg.adapter} | {mode} | "
            f"mean interval {spec.mean_interval} ticks",
            file=sys.stderr,
        )
        if not cfg.dry_run and cfg.adapter == "deriv" and not cfg.deriv_api_token:
            print("warning: no DERIV_API_TOKEN - market data is live but orders will be rejected", file=sys.stderr)
        gen = adapter.ticks(spec.key)
        for epoch, price in gen:
            st = engine.on_tick(epoch, price)
            if args.quiet:
                continue
            cd = st.countdown
            print(
                f"\r[{st.symbol}] ticks={st.uptime_ticks} since_spike={cd['ticks_since_spike']} "
                f"phase={cd['phase']:7s} p25={cd['p_next_25']:.2f} exp_left={cd['expected_remaining']:6.1f} "
                f"sig={st.signal.get('phase')}/{st.signal.get('action')}/{st.signal.get('side')}",
                end="",
                flush=True,
            )
            if engine.config.max_ticks and engine.ticks_seen >= engine.config.max_ticks:
                break
        print()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        if not cfg.dry_run:
            adapter.close_all(spec.key)
        adapter.shutdown()
        memory.save()
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from .server import serve

    cfg = AppConfig.load(getattr(args, "config", None))
    if args.symbol:
        cfg.symbol = args.symbol
    if args.adapter:
        cfg.adapter = args.adapter
    serve(host=args.host, port=args.port, cfg=cfg, open_pwa=not args.no_browser)
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    cfg = AppConfig.load(getattr(args, "config", None))
    if args.set:
        for pair in args.set:
            if "=" not in pair:
                print(f"bad --set {pair!r}, expected key=value", file=sys.stderr)
                return 2
            key, value = pair.split("=", 1)
            if not hasattr(cfg, key):
                print(f"unknown config key {key!r}", file=sys.stderr)
                return 2
            if key in ("strategy", "risk"):
                print(f"use the strategy/risk fields directly, not {key!r}", file=sys.stderr)
                return 2
            current = getattr(cfg, key)
            if isinstance(current, bool):
                setattr(cfg, key, value.lower() in ("1", "true", "yes", "on"))
            elif isinstance(current, (int, float)):
                setattr(cfg, key, type(current)(value))
            else:
                setattr(cfg, key, value)
        cfg.save(getattr(args, "config", None))
    _print(cfg.to_dict())
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="boomcrash",
        description="Boom/Crash spike-timing agent on real market data: counts ticks, estimates "
        "time-to-spike, closes the drift trade before the spike and opens in the spike direction.",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("symbols", help="list supported Boom/Crash symbols")
    sp.set_defaults(func=cmd_symbols)

    sp = sub.add_parser("fetch", help="download real tick history from Deriv into a CSV")
    sp.add_argument("--symbol", default=None)
    sp.add_argument("--count", type=int, default=5000, help="number of real ticks (max 5000/request)")
    sp.add_argument("--out", default=None)
    sp.add_argument("--config", default=None)
    sp.set_defaults(func=cmd_fetch)

    sp = sub.add_parser("backtest", help="backdate-test the pre-spike strategy on real tick CSVs")
    sp.add_argument("--symbol", default=None)
    sp.add_argument("--ticks", required=True, help="CSV of epoch,price ticks (from boomcrash fetch)")
    sp.add_argument("--lots", type=float, default=0.10)
    sp.add_argument("--memory", default=None)
    sp.add_argument("--config", default=None)
    sp.set_defaults(func=cmd_backtest)

    sp = sub.add_parser("learn", help="learn spike intervals from real backdated ticks")
    sp.add_argument("--symbol", default=None)
    sp.add_argument("--ticks", required=True)
    sp.add_argument("--memory", default=None)
    sp.add_argument("--config", default=None)
    sp.set_defaults(func=cmd_learn)

    sp = sub.add_parser("countdown", help="show the current spike countdown estimate")
    sp.add_argument("--symbol", default=None)
    sp.add_argument("--since", type=int, default=0, help="ticks observed since the last spike")
    sp.add_argument("--memory", default=None)
    sp.add_argument("--config", default=None)
    sp.set_defaults(func=cmd_countdown)

    sp = sub.add_parser("run", help="run the live agent on real market ticks (terminal dashboard)")
    sp.add_argument("--symbol", default=None)
    sp.add_argument("--adapter", default=None, choices=["deriv", "mt5"])
    sp.add_argument("--lots", type=float, default=None)
    sp.add_argument("--dry-run", action="store_true", help="market data real, orders skipped")
    sp.add_argument("--max-ticks", type=int, default=0)
    sp.add_argument("--quiet", action="store_true")
    sp.add_argument("--memory", default=None)
    sp.add_argument("--config", default=None)
    sp.set_defaults(func=cmd_run)

    sp = sub.add_parser("serve", help="run the local server + phone web app (PWA)")
    sp.add_argument("--host", default="0.0.0.0")
    sp.add_argument("--port", type=int, default=8899)
    sp.add_argument("--symbol", default=None)
    sp.add_argument("--adapter", default=None, choices=["deriv", "mt5"])
    sp.add_argument("--no-browser", action="store_true")
    sp.add_argument("--config", default=None)
    sp.set_defaults(func=cmd_serve)

    sp = sub.add_parser("config", help="show or edit configuration")
    sp.add_argument("--set", nargs="*", default=None, help="key=value pairs")
    sp.add_argument("--config", default=None)
    sp.set_defaults(func=cmd_config)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
