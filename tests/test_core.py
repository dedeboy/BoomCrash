"""Unit tests on deterministic tick fixtures.

The product itself is real-data-only (Deriv / MT5). These fixtures are fixed
test inputs, not a market simulator. To validate against real ticks, drop a CSV
exported by `boomcrash fetch` at tests/fixtures/real_ticks.csv and the real-data
test below will run.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from boomcrash.backtest import BacktestConfig, run_backtest
from boomcrash.countdown import IntervalModel, build_countdown
from boomcrash.memory import Memory
from boomcrash.risk import RiskConfig, RiskGuardian
from boomcrash.spike import SpikeDetector, detect_intervals
from boomcrash.strategy import Action, Phase, PreSpikeStrategy, StrategyConfig
from boomcrash.symbols import all_symbols, resolve
from boomcrash.ticks import Tick, TickBuffer, load_csv, save_csv

FIXTURE_REAL = os.path.join(os.path.dirname(__file__), "fixtures", "real_ticks.csv")


def boom_ticks(n=2000, spikes_at=()):
    """Deterministic Boom-shaped fixture: small downward ticks with big up-jumps."""
    out = []
    price = 8000.0
    spike_set = set(spikes_at)
    for i in range(1, n + 1):
        if i in spike_set:
            price += 8.0
        else:
            price -= 0.02
        out.append(Tick(epoch=1_700_000_000.0 + i, price=price, index=i))
    return out


def crash_ticks(n=2000, spikes_at=()):
    out = []
    price = 8000.0
    spike_set = set(spikes_at)
    for i in range(1, n + 1):
        if i in spike_set:
            price -= 8.0
        else:
            price += 0.02
        out.append(Tick(epoch=1_700_000_000.0 + i, price=price, index=i))
    return out


class TestSymbols(unittest.TestCase):
    def test_all_variants_present(self):
        keys = {s.key for s in all_symbols()}
        for k in ("BOOM300", "BOOM500", "BOOM600", "BOOM1000", "CRASH300", "CRASH500", "CRASH600", "CRASH1000"):
            self.assertIn(k, keys)

    def test_resolve_aliases(self):
        self.assertEqual(resolve("Boom 1000 Index").key, "BOOM1000")
        self.assertEqual(resolve("crash500").key, "CRASH500")
        self.assertEqual(resolve("BOOM1000").spike_dir, 1)
        self.assertEqual(resolve("CRASH1000").spike_dir, -1)

    def test_unknown_raises(self):
        with self.assertRaises(KeyError):
            resolve("XAUUSD")


class TestTicks(unittest.TestCase):
    def test_csv_roundtrip(self):
        ticks = boom_ticks(50, spikes_at=(25,))
        os.makedirs("/tmp/opencode", exist_ok=True)
        path = "/tmp/opencode/bc_ticks.csv"
        save_csv(path, ticks)
        back = load_csv(path)
        self.assertEqual(len(back), 50)
        self.assertAlmostEqual(back[-1].price, ticks[-1].price)

    def test_buffer_deltas(self):
        buf = TickBuffer()
        for i in range(10):
            buf.push(float(i), 100.0 + i)
        self.assertEqual(len(buf), 10)
        self.assertAlmostEqual(buf.deltas()[-1], 1.0)


class TestSpikeDetector(unittest.TestCase):
    def test_detects_boom_spikes(self):
        spec = resolve("BOOM1000")
        ticks = boom_ticks(2000, spikes_at=(300, 900, 1500))
        events, intervals = detect_intervals(spec, ticks, sigma=6.0)
        self.assertEqual(len(events), 3)
        self.assertEqual([e.index for e in events], [300, 900, 1500])
        self.assertEqual(intervals, [600, 600])

    def test_detects_crash_spikes(self):
        spec = resolve("CRASH500")
        ticks = crash_ticks(1200, spikes_at=(400, 1000))
        events, intervals = detect_intervals(spec, ticks, sigma=6.0)
        self.assertEqual(len(events), 2)
        self.assertEqual(intervals, [600])

    def test_no_false_spikes_on_noise(self):
        spec = resolve("BOOM500")
        ticks = boom_ticks(500)
        events, intervals = detect_intervals(spec, ticks, sigma=6.0)
        self.assertEqual(len(events), 0)
        self.assertEqual(intervals, [])

    def test_detector_resets_counter(self):
        spec = resolve("BOOM500")
        det = SpikeDetector(spec=spec, sigma=6.0)
        spiked = det.feed(boom_ticks(1000, spikes_at=(250, 750)))
        self.assertEqual(len(spiked), 2)
        self.assertEqual(det.ticks_since_spike, 250)


class TestCountdown(unittest.TestCase):
    def test_prior_is_geometric(self):
        spec = resolve("BOOM1000")
        model = IntervalModel(spec=spec)
        self.assertAlmostEqual(model.mean, 1000.0)
        self.assertGreater(model.prob_within(0, 50), model.prob_within(0, 10))
        self.assertGreaterEqual(model.prob_within(0, 50), 0.0)
        self.assertLessEqual(model.prob_within(0, 50), 1.0)

    def test_expected_remaining_positive(self):
        spec = resolve("CRASH500")
        model = IntervalModel(spec=spec)
        self.assertGreater(model.expected_remaining(0), 50)

    def test_expected_remaining_mean_excess(self):
        spec = resolve("BOOM300")
        model = IntervalModel(spec=spec)
        model.add_intervals([100, 200, 300, 400] * 4)
        self.assertAlmostEqual(model.expected_remaining(0), 250.0)
        self.assertAlmostEqual(model.expected_remaining(250), (50 + 150) / 2)

    def test_learns_from_intervals(self):
        spec = resolve("BOOM500")
        model = IntervalModel(spec=spec)
        model.add_intervals([5, 8, 10, 12, 15] * 6)
        self.assertAlmostEqual(model.mean, 10.0)
        self.assertEqual(model.phase(1), "warmup")
        self.assertEqual(model.phase(9), "normal")
        self.assertEqual(model.phase(13), "due")
        self.assertEqual(model.phase(16), "overdue")

    def test_build_countdown_dict(self):
        spec = resolve("BOOM300")
        model = IntervalModel(spec=spec)
        cd = build_countdown(spec, model, ticks_since_spike=150, total_ticks=400, spike_count=1)
        d = cd.to_dict()
        self.assertEqual(d["symbol"], "BOOM300")
        self.assertIn(d["phase"], ("warmup", "normal", "due", "overdue"))
        self.assertGreaterEqual(d["p_next_50"], d["p_next_10"])


class TestStrategy(unittest.TestCase):
    def test_lifecycle(self):
        spec = resolve("BOOM1000")
        model = IntervalModel(spec=spec)
        model.add_intervals([100] * 20)
        strat = PreSpikeStrategy(spec=spec, config=StrategyConfig(arm_at_due=True, spike_timeout=10, cooldown_ticks=3))
        cd_early = build_countdown(spec, model, ticks_since_spike=20, total_ticks=20, spike_count=0)
        sig = strat.on_countdown(cd_early)
        self.assertEqual(sig.phase, Phase.DRIFT)
        self.assertEqual(sig.action, Action.OPEN_DRIFT)
        self.assertEqual(sig.side, "sell")

        cd_hot = build_countdown(spec, model, ticks_since_spike=95, total_ticks=95, spike_count=0)
        sig = strat.on_countdown(cd_hot)
        self.assertEqual(sig.phase, Phase.ARMED)
        self.assertEqual(sig.action, Action.CLOSE_ALL)

        sig = strat.on_countdown(cd_hot)
        self.assertEqual(sig.phase, Phase.SPIKE)
        self.assertEqual(sig.action, Action.OPEN_SPIKE)
        self.assertEqual(sig.side, "buy")

        sig = strat.on_countdown(cd_hot)
        self.assertEqual(sig.phase, Phase.SPIKE)
        self.assertEqual(sig.action, Action.HOLD)

        cd = build_countdown(spec, model, ticks_since_spike=0, total_ticks=0, spike_count=1)
        sig = strat.on_spike(cd)
        self.assertEqual(sig.action, Action.CLOSE_ALL)
        self.assertEqual(strat.phase, Phase.COOL)

    def test_drift_sides(self):
        boom = PreSpikeStrategy(spec=resolve("BOOM500"))
        crash = PreSpikeStrategy(spec=resolve("CRASH500"))
        self.assertEqual(boom._drift_side(), "sell")
        self.assertEqual(boom._spike_side(), "buy")
        self.assertEqual(crash._drift_side(), "buy")
        self.assertEqual(crash._spike_side(), "sell")

    def test_spike_timeout_flats_once_per_cycle(self):
        spec = resolve("BOOM1000")
        model = IntervalModel(spec=spec)
        model.add_intervals([100] * 20)
        strat = PreSpikeStrategy(spec=spec, config=StrategyConfig(spike_timeout=2, cooldown_ticks=1))
        cd_hot = build_countdown(spec, model, 99, 99, 0)
        strat.on_countdown(cd_hot)
        sig = strat.on_countdown(cd_hot)
        self.assertEqual(sig.action, Action.OPEN_SPIKE)
        self.assertEqual(strat.on_countdown(cd_hot).action, Action.HOLD)
        self.assertEqual(strat.on_countdown(cd_hot).action, Action.CLOSE_ALL)
        self.assertEqual(strat.phase, Phase.COOL)
        strat.on_countdown(cd_hot)
        sig = strat.on_countdown(cd_hot)
        self.assertEqual(sig.action, Action.HOLD)
        self.assertIn("already used", sig.reason)


class TestRisk(unittest.TestCase):
    def test_limits(self):
        g = RiskGuardian(config=RiskConfig(max_lots=0.2, max_daily_loss=100))
        ok, _ = g.check_open(0.1, 0, 10000, 1.0)
        self.assertTrue(ok)
        ok, why = g.check_open(0.5, 0, 10000, 1.0)
        self.assertFalse(ok)
        self.assertIn("lots", why)
        g.register_open(1.0)
        ok, why = g.check_open(0.1, 1, 10000, 2.0)
        self.assertFalse(ok)
        ok, why = g.check_open(0.1, 0, 10000, 2.0)
        self.assertFalse(ok)
        self.assertIn("trade rate limit", why)

    def test_daily_loss_latch(self):
        g = RiskGuardian(config=RiskConfig(max_daily_loss=50))
        g.register_close(-60)
        ok, why = g.check_open(0.1, 0, 10000, 10.0)
        self.assertFalse(ok)
        self.assertTrue(g.latched)


class TestMemory(unittest.TestCase):
    def test_persistence(self):
        path = "/tmp/opencode/bc_mem.json"
        os.makedirs("/tmp/opencode", exist_ok=True)
        if os.path.exists(path):
            os.remove(path)
        mem = Memory.load(path)
        mem.add_interval("BOOM1000", 800)
        mem.add_interval("BOOM1000", 1200)
        mem.add_trade({"symbol": "BOOM1000", "side": "buy", "pnl": 12.5})
        mem.save()
        back = Memory.load(path)
        self.assertEqual(back.symbol_intervals("BOOM1000"), [800, 1200])
        stats = back.stats("BOOM1000")
        self.assertEqual(stats["symbols"]["BOOM1000"]["samples"], 2)
        self.assertEqual(stats["trade_count"], 1)


class TestBacktest(unittest.TestCase):
    def test_runs_and_reports(self):
        ticks = boom_ticks(4000, spikes_at=(500, 1500, 2500, 3500))
        res = run_backtest("BOOM1000", ticks, config=BacktestConfig(lots=0.1))
        d = res.to_dict()
        self.assertEqual(d["symbol"], "BOOM1000")
        self.assertGreaterEqual(d["spikes"], 3)
        self.assertGreaterEqual(d["trades"], 1)
        self.assertIn("win_rate", d)

    def test_captures_spike_direction(self):
        os.makedirs("/tmp/opencode", exist_ok=True)
        mem = Memory.load("/tmp/opencode/bc_cap.json")
        mem.intervals["BOOM1000"] = [400] * 20
        ticks = boom_ticks(1600, spikes_at=(400, 800, 1200))
        res = run_backtest("BOOM1000", ticks, config=BacktestConfig(lots=0.1), memory=mem)
        reasons = [t["reason"] for t in res.sample_trades]
        self.assertIn("spike captured", reasons)
        self.assertNotIn("spike hit while in drift", reasons)

    def test_works_with_memory(self):
        mem = Memory.load("/tmp/opencode/bc_mem2.json")
        mem.add_interval("CRASH500", 480)
        res = run_backtest("CRASH500", crash_ticks(1500, spikes_at=(300, 900, 1400)), memory=mem)
        self.assertGreaterEqual(res.spikes, 2)


class TestEngine(unittest.TestCase):
    def test_tick_stream_with_stub_adapter(self):
        from boomcrash.adapters.base import Adapter, OrderResult, Position
        from boomcrash.engine import Engine, EngineConfig

        class StubAdapter(Adapter):
            name = "stub"

            def __init__(self, rows):
                self.rows = rows
                self._positions = {}
                self._ticket = 0

            def connect(self):
                return True

            def account(self):
                return {"balance": 10000.0, "equity": 10000.0, "adapter": self.name}

            def ticks(self, symbol):
                for epoch, price in self.rows:
                    yield epoch, price

            def open(self, symbol, side, lots, sl=0.0, tp=0.0):
                self._ticket += 1
                self._positions[self._ticket] = Position(
                    ticket=self._ticket, symbol=symbol, side=side, lots=lots, open_price=0.0, open_epoch=0.0
                )
                return OrderResult(ok=True, ticket=self._ticket)

            def close(self, ticket):
                self._positions.pop(ticket, None)
                return OrderResult(ok=True, ticket=ticket)

            def positions(self):
                return list(self._positions.values())

        rows = [(t.epoch, t.price) for t in boom_ticks(1200, spikes_at=(400, 900))]
        adapter = StubAdapter(rows)
        mem = Memory.load("/tmp/opencode/bc_mem3.json")
        eng = Engine(symbol="BOOM500", adapter=adapter, config=EngineConfig(lots=0.1, dry_run=True), memory=mem)
        eng.connect()
        last = None
        for epoch, price in adapter.ticks("BOOM500"):
            last = eng.on_tick(epoch, price)
        self.assertIsNotNone(last)
        self.assertEqual(last.countdown["symbol"], "BOOM500")
        self.assertGreaterEqual(last.spikes_seen, 2)
        self.assertIn(last.signal["action"], ("hold", "open_drift", "open_spike", "close_all", "blocked"))


class TestConfig(unittest.TestCase):
    def test_defaults_are_real_market(self):
        from boomcrash.config import AppConfig

        cfg = AppConfig()
        self.assertEqual(cfg.adapter, "deriv")
        self.assertFalse(cfg.dry_run)

    def test_roundtrip(self):
        from boomcrash.config import AppConfig

        path = "/tmp/opencode/bc_cfg.json"
        cfg = AppConfig(symbol="CRASH300", lots=0.05, adapter="deriv")
        cfg.save(path)
        back = AppConfig.load(path)
        self.assertEqual(back.symbol, "CRASH300")
        self.assertAlmostEqual(back.lots, 0.05)
        self.assertFalse(back.dry_run)


class TestRealData(unittest.TestCase):
    def test_real_ticks_if_present(self):
        if not os.path.exists(FIXTURE_REAL):
            self.skipTest("no real tick export yet - run: boomcrash fetch --out tests/fixtures/real_ticks.csv")
        ticks = load_csv(FIXTURE_REAL)
        self.assertGreater(len(ticks), 50)
        spec = resolve("BOOM1000")
        events, intervals = detect_intervals(spec, ticks)
        self.assertIsInstance(events, list)
        res = run_backtest(spec, ticks)
        self.assertGreater(res.ticks, 0)


class TestRegressionFixes(unittest.TestCase):
    def test_backtest_does_not_double_count_intervals(self):
        spikes = (300, 700, 1300, 2100, 2500, 3100, 3900, 4300, 4900, 5700, 6100, 6700, 7500)
        ticks = boom_ticks(8000, spikes_at=spikes)
        spec = resolve("BOOM1000")
        events, intervals = detect_intervals(spec, ticks)
        self.assertEqual(len(intervals), 12)
        res = run_backtest(spec, ticks)
        self.assertAlmostEqual(res.mean_interval, sum(intervals) / len(intervals))
        self.assertAlmostEqual(res.mean_interval, 600.0)

    def test_dry_run_never_closes_real_positions(self):
        from boomcrash.adapters.base import Adapter, OrderResult, Position
        from boomcrash.engine import Engine, EngineConfig
        from boomcrash.strategy import Action

        class TrackingAdapter(Adapter):
            name = "tracking"

            def __init__(self):
                self.closed = []
                self.opened = []

            def connect(self):
                return True

            def account(self):
                return {"balance": 1.0, "equity": 1.0}

            def ticks(self, symbol):
                return iter(())

            def open(self, symbol, side, lots, sl=0.0, tp=0.0):
                self.opened.append(side)
                return OrderResult(ok=True, ticket=1)

            def close(self, ticket):
                self.closed.append(ticket)
                return OrderResult(ok=True, ticket=ticket)

            def positions(self):
                return [Position(ticket=7, symbol="BOOM1000", side="sell", lots=0.1, open_price=1.0, open_epoch=0.0)]

        adapter = TrackingAdapter()
        eng = Engine(symbol="BOOM1000", adapter=adapter, config=EngineConfig(dry_run=True))
        eng._execute("flat", Action.CLOSE_ALL, "test", 100.0, 1.0)
        eng._execute("buy", Action.OPEN_SPIKE, "test", 100.0, 1.0)
        self.assertEqual(adapter.closed, [])
        self.assertEqual(adapter.opened, [])
        self.assertEqual(eng.risk.trades_today, 1)

    def test_status_includes_last_price(self):
        from boomcrash.adapters.base import Adapter, OrderResult, Position
        from boomcrash.engine import Engine, EngineConfig

        class Stub(Adapter):
            name = "stub"

            def connect(self):
                return True

            def account(self):
                return {"equity": 1.0}

            def ticks(self, symbol):
                return iter(())

            def open(self, *a, **k):
                return OrderResult(ok=True)

            def close(self, ticket):
                return OrderResult(ok=True, ticket=ticket)

            def positions(self):
                return []

        eng = Engine(symbol="BOOM1000", adapter=Stub(), config=EngineConfig(dry_run=True))
        eng.on_tick(1.0, 1234.5)
        self.assertAlmostEqual(eng.status().last_price, 1234.5)
        self.assertAlmostEqual(eng.status().to_dict()["last_price"], 1234.5)

    def test_public_config_redacts_tokens(self):
        from boomcrash.config import AppConfig
        cfg = AppConfig(deriv_api_token="secret-token", mt5_bridge_token="bridge-secret")
        public = cfg.to_public_dict()
        self.assertEqual(public["deriv_api_token"], "***")
        self.assertEqual(public["mt5_bridge_token"], "***")
        self.assertNotIn("secret-token", str(public))

    def test_server_status_redacts_tokens(self):
        import json
        from boomcrash.config import AppConfig
        from boomcrash.server import AppState
        state = AppState(AppConfig(deriv_api_token="tok-secret", mt5_bridge_token="bridge-secret"))
        payload = json.dumps(state.status())
        self.assertNotIn("tok-secret", payload)
        self.assertNotIn("bridge-secret", payload)

    def test_order_and_status_errors_are_contained(self):
        from boomcrash.adapters.base import Adapter, OrderResult
        from boomcrash.engine import Engine, EngineConfig
        from boomcrash.strategy import Action

        class BrokenAdapter(Adapter):
            name = "broken"

            def connect(self):
                return True

            def account(self):
                return {"equity": 1000.0}

            def ticks(self, symbol):
                return iter(())

            def open(self, *args, **kwargs):
                raise RuntimeError("broker rejected order")

            def close(self, ticket):
                raise RuntimeError("broker rejected close")

            def positions(self):
                raise RuntimeError("positions unavailable")

        eng = Engine(symbol="BOOM1000", adapter=BrokenAdapter(), config=EngineConfig(dry_run=False, lots=0.1))
        eng.connect()
        eng._execute("buy", Action.OPEN_SPIKE, "test", 100.0, 1.0)
        self.assertEqual(eng._last_signal["action"], "blocked")
        self.assertIn("order error", eng._last_signal["reason"])
        st = eng.status()
        self.assertEqual(st.positions, [])
        self.assertIn("positions_error", st.account)

    def test_deriv_order_failure_returns_result(self):
        from boomcrash.adapters.deriv import DerivAdapter
        adapter = DerivAdapter("BOOM1000", token="tok")

        def fail(*args, **kwargs):
            raise RuntimeError("market closed")

        adapter._call = fail
        res = adapter.open("BOOM1000", "buy", 0.1)
        self.assertFalse(res.ok)
        self.assertIn("market closed", res.message)

    def test_kivy_startup_builds(self):
        import subprocess
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        proc = subprocess.run(
            [sys.executable, os.path.join(root, "tests", "test_kivy_startup.py")],
            cwd=root, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_cli_rejects_whole_strategy_override(self):
        from boomcrash.cli import build_parser
        parser = build_parser()
        args = parser.parse_args(["config", "--set", "strategy=oops"])
        self.assertEqual(args.func(args), 2)


if __name__ == "__main__":
    unittest.main()
