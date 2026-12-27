"""BoomCrash Android app — standalone graphical dashboard.

Everything runs on the phone: the spike engine, real Deriv market data
(WebSocket), the pre-spike strategy, settings and backtests. After installing
the APK you do not need a PC, a server or a terminal.
"""
from __future__ import annotations

import os
import sys
import threading
import traceback

BASE = os.path.dirname(os.path.abspath(__file__))

for p in (BASE, os.path.join(BASE, "_lib")):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Line, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.screenmanager import Screen, ScreenManager, SlideTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

from boomcrash.adapters import load_adapter
from boomcrash.config import AppConfig
from boomcrash.countdown import IntervalModel
from boomcrash.engine import Engine, EngineConfig
from boomcrash.memory import Memory
from boomcrash.spike import SpikeDetector
from boomcrash.strategy import PreSpikeStrategy
from boomcrash.symbols import all_symbols, resolve

Window.clearcolor = (0.027, 0.051, 0.102, 1)

COL_BG = (0.027, 0.051, 0.102, 1)
COL_CARD = (0.063, 0.106, 0.188, 1)
COL_CARD2 = (0.047, 0.086, 0.157, 1)
COL_LINE = (0.114, 0.173, 0.290, 1)
COL_TEXT = (0.918, 0.945, 1, 1)
COL_MUTED = (0.490, 0.573, 0.722, 1)
COL_ACCENT = (0.208, 0.761, 1, 1)
COL_BOOM = (0.137, 0.820, 0.545, 1)
COL_CRASH = (1, 0.365, 0.365, 1)
COL_WARN = (1, 0.690, 0.180, 1)


def card(w):
    with w.canvas.before:
        Color(*COL_CARD)
        w.bg = RoundedRectangle(pos=w.pos, size=w.size, radius=[dp(18)])
    w.bind(pos=lambda *_: setattr(w.bg, "pos", w.pos), size=lambda *_: setattr(w.bg, "size", w.size))
    return w


class RingWidget(Widget):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.progress = 0.0
        with self.canvas:
            Color(0.102, 0.153, 0.267, 1)
            self.bg_ring = Line(width=dp(12), circle=(0, 0, 1, 0, 360))
            self.fg_color = Color(*COL_ACCENT)
            self.fg_ring = Line(width=dp(12), circle=(0, 0, 1, 0, 0))
        self.bind(pos=self._redraw, size=self._redraw)

    def _redraw(self, *_):
        cx, cy = self.center
        r = min(self.size) * 0.40
        self.bg_ring.circle = (cx, cy, r, 0, 360)
        sweep = max(0.0, min(1.0, self.progress)) * 359.9
        self.fg_ring.circle = (cx, cy, r, 0, sweep)

    def set_progress(self, p, color=None):
        self.progress = p
        if color:
            self.fg_color.rgba = color
        self._redraw()


class SparkWidget(Widget):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.values = []
        self.spike_idx = set()
        self.is_boom = True
        with self.canvas:
            Color(*COL_ACCENT)
            self.line = Line(width=dp(2), points=[])
        self.bind(pos=self._redraw, size=self._redraw)

    def feed(self, value, spiked=False):
        self.values.append(value)
        if spiked:
            self.spike_idx.add(len(self.values) - 1)
        if len(self.values) > 220:
            drop = len(self.values) - 220
            self.values = self.values[drop:]
            self.spike_idx = {i - drop for i in self.spike_idx if i - drop >= 0}
        self._redraw()

    def clear(self):
        self.values = []
        self.spike_idx = set()
        self._redraw()

    def _redraw(self, *_):
        self.canvas.clear()
        if len(self.values) < 2:
            return
        x0, y0 = self.pos
        w, h = self.size
        pad = dp(10)
        vals = self.values
        lo, hi = min(vals), max(vals)
        span = (hi - lo) or 1e-9
        n = len(vals)
        pts = []
        for i, v in enumerate(vals):
            x = x0 + pad + (i / (n - 1)) * (w - 2 * pad)
            y = y0 + pad + ((v - lo) / span) * (h - 2 * pad)
            pts.extend([x, y])
        with self.canvas:
            Color(*COL_ACCENT)
            self.line = Line(width=dp(2), points=pts)
            for i in self.spike_idx:
                x = x0 + pad + (i / (n - 1)) * (w - 2 * pad)
                y = y0 + pad + ((vals[i] - lo) / span) * (h - 2 * pad)
                Color(*(COL_BOOM if self.is_boom else COL_CRASH))
                Line(circle=(x, y, dp(5)), width=dp(2))


class StatCard(BoxLayout):
    def __init__(self, title, **kw):
        super().__init__(orientation="vertical", size_hint_y=None, height=dp(86), padding=[dp(12), dp(8)], **kw)
        card(self)
        self.add_widget(Label(text=title, font_size=dp(11), color=COL_MUTED, size_hint_y=0.42, halign="left"))
        self.value = Label(text="—", font_size=dp(22), bold=True, color=COL_TEXT, size_hint_y=0.58, halign="left")
        self.value.bind(size=lambda *_: setattr(self.value, "text_size", self.value.size))
        self.add_widget(self.value)

    def set(self, text):
        self.value.text = str(text)


class Field(BoxLayout):
    def __init__(self, title, value="", password=False, numeric=False, **kw):
        super().__init__(orientation="vertical", size_hint_y=None, height=dp(78), **kw)
        self.add_widget(Label(text=title.upper(), font_size=dp(10), color=COL_MUTED, size_hint_y=0.34, halign="left"))
        self.input = TextInput(
            text=str(value),
            multiline=False,
            password=password,
            input_filter="float" if numeric else None,
            background_color=COL_CARD2,
            foreground_color=COL_TEXT,
            cursor_color=COL_ACCENT,
            padding=[dp(12), dp(10)],
            font_size=dp(15),
            size_hint_y=0.66,
        )
        self.add_widget(self.input)

    @property
    def text(self):
        return self.input.text.strip()


class DashboardScreen(Screen):
    def __init__(self, app_ref, **kw):
        super().__init__(name="dashboard", **kw)
        self.app_ref = app_ref
        root = BoxLayout(orientation="vertical", padding=[dp(12), dp(10)], spacing=dp(8))

        top = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        self.title_lbl = Label(text="BOOM/CRASH  SPIKE  AGENT", font_size=dp(16), bold=True, color=COL_TEXT, halign="left")
        self.conn_lbl = Label(text="● offline", font_size=dp(12), color=COL_MUTED, size_hint_x=0.42, halign="right")
        top.add_widget(self.title_lbl)
        top.add_widget(self.conn_lbl)
        root.add_widget(top)

        scroll = ScrollView()
        body = BoxLayout(orientation="vertical", spacing=dp(8), size_hint_y=None, padding=[0, dp(4)])
        body.bind(minimum_height=body.setter("height"))

        self.symbol_btn = Button(
            text="BOOM1000  ·  TAP TO START",
            size_hint_y=None,
            height=dp(52),
            background_normal="",
            background_color=COL_CARD,
            color=COL_TEXT,
            font_size=dp(15),
            bold=True,
        )
        self.symbol_btn.bind(on_release=lambda *_: app_ref.toggle_agent())
        body.add_widget(self.symbol_btn)

        ring_box = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(250), padding=[0, dp(6)])
        self.ring = RingWidget(size_hint_y=1)
        ring_box.add_widget(self.ring)
        self.phase_lbl = Label(text="STANDBY", font_size=dp(15), bold=True, color=COL_MUTED, size_hint_y=None, height=dp(28))
        ring_box.add_widget(self.phase_lbl)
        body.add_widget(ring_box)

        grid = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, row_default_height=dp(86))
        grid.bind(minimum_height=grid.setter("height"))
        self.since = StatCard("TICKS SINCE SPIKE")
        self.exp_left = StatCard("EXPECTED TICKS LEFT")
        self.p25 = StatCard("P(SPIKE NEXT 25)")
        self.p50 = StatCard("P(SPIKE NEXT 50)")
        self.signal = StatCard("SIGNAL")
        self.spikes = StatCard("SPIKES SEEN")
        for s in (self.since, self.exp_left, self.p25, self.p50, self.signal, self.spikes):
            grid.add_widget(s)
        body.add_widget(grid)

        chart_box = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(190), padding=[0, dp(4)])
        chart_box.add_widget(Label(text="LIVE TICKS", font_size=dp(10), color=COL_MUTED, size_hint_y=None, height=dp(18), halign="left"))
        self.spark = SparkWidget(size_hint_y=1)
        chart_box.add_widget(self.spark)
        body.add_widget(chart_box)

        btns = BoxLayout(size_hint_y=None, height=dp(52), spacing=dp(8))
        self.start_btn = Button(text="START", background_normal="", background_color=COL_ACCENT, color=(0.02, 0.07, 0.12, 1), bold=True)
        self.start_btn.bind(on_release=lambda *_: app_ref.start_agent())
        self.stop_btn = Button(text="STOP", background_normal="", background_color=COL_CRASH, color=(1, 1, 1, 1), bold=True, disabled=True)
        self.stop_btn.bind(on_release=lambda *_: app_ref.stop_agent())
        self.test_btn = Button(text="TEST ON REAL DATA", background_normal="", background_color=COL_CARD, color=COL_ACCENT, bold=True)
        self.test_btn.bind(on_release=lambda *_: app_ref.run_backtest())
        btns.add_widget(self.start_btn)
        btns.add_widget(self.stop_btn)
        btns.add_widget(self.test_btn)
        body.add_widget(btns)

        self.result_lbl = Label(text="", font_size=dp(12), color=COL_MUTED, size_hint_y=None, height=dp(20), halign="left")
        body.add_widget(self.result_lbl)

        self.log_lbl = Label(text="Pick a symbol in Setup, then START.\nReal Deriv data · no simulator.", font_size=dp(11), color=COL_MUTED, size_hint_y=None, halign="left", valign="top")
        self.log_lbl.bind(width=lambda *_: setattr(self.log_lbl, "text_size", (self.log_lbl.width, None)))
        self.log_lbl.bind(texture_size=lambda *_: setattr(self.log_lbl, "height", max(dp(60), self.log_lbl.texture_size[1])))
        body.add_widget(self.log_lbl)

        scroll.add_widget(body)
        root.add_widget(scroll)
        self.add_widget(root)


class SettingsScreen(Screen):
    def __init__(self, app_ref, **kw):
        super().__init__(name="setup", **kw)
        self.app_ref = app_ref
        root = BoxLayout(orientation="vertical", padding=[dp(12), dp(10)], spacing=dp(8))
        root.add_widget(Label(text="SETUP", font_size=dp(16), bold=True, color=COL_TEXT, size_hint_y=None, height=dp(36), halign="left"))

        scroll = ScrollView()
        body = BoxLayout(orientation="vertical", spacing=dp(6), size_hint_y=None)
        body.bind(minimum_height=body.setter("height"))

        keys = [s.key for s in all_symbols()]
        body.add_widget(Label(text="SYMBOL", font_size=dp(10), color=COL_MUTED, size_hint_y=None, height=dp(18), halign="left"))
        self.symbol = Spinner(text=app_ref.cfg.symbol if app_ref.cfg.symbol in keys else keys[0], values=keys, size_hint_y=None, height=dp(48), background_normal="", background_color=COL_CARD2, color=COL_TEXT)
        body.add_widget(self.symbol)

        self.token = Field("Deriv API token (read + trade)", app_ref.cfg.deriv_api_token, password=True)
        self.lots = Field("Lots", app_ref.cfg.lots, numeric=True)
        self.sl = Field("Stop loss (points)", app_ref.cfg.stop_loss, numeric=True)
        self.tp = Field("Take profit (points)", app_ref.cfg.take_profit, numeric=True)
        self.arm = Field("Arm at P(next 25)", app_ref.cfg.strategy.arm_p_next_25, numeric=True)
        self.entry = Field("Spike entry P(next 25)", app_ref.cfg.strategy.spike_p_next_25, numeric=True)
        self.timeout = Field("Spike timeout (ticks)", app_ref.cfg.strategy.spike_timeout, numeric=True)
        self.cool = Field("Cooldown (ticks)", app_ref.cfg.strategy.cooldown_ticks, numeric=True)
        self.drift = Field("Drift min progress", app_ref.cfg.strategy.drift_min_progress, numeric=True)
        self.maxlots = Field("Risk: max lots", app_ref.cfg.risk.max_lots, numeric=True)
        self.maxtrades = Field("Risk: max trades / day", app_ref.cfg.risk.max_trades_per_day, numeric=True)
        self.maxloss = Field("Risk: max daily loss", app_ref.cfg.risk.max_daily_loss, numeric=True)
        for f in (self.token, self.lots, self.sl, self.tp, self.arm, self.entry, self.timeout, self.cool, self.drift, self.maxlots, self.maxtrades, self.maxloss):
            body.add_widget(f)

        save_btn = Button(text="SAVE SETTINGS", size_hint_y=None, height=dp(54), background_normal="", background_color=COL_ACCENT, color=(0.02, 0.07, 0.12, 1), bold=True)
        save_btn.bind(on_release=lambda *_: self.save())
        body.add_widget(save_btn)

        back_btn = Button(text="BACK TO DASHBOARD", size_hint_y=None, height=dp(48), background_normal="", background_color=COL_CARD, color=COL_TEXT)
        back_btn.bind(on_release=lambda *_: setattr(self.manager, "current", "dashboard"))
        body.add_widget(back_btn)

        body.add_widget(
            Label(
                text="All market data is real (Deriv WebSocket). No simulator.\n"
                "Spike timing is statistical, not certain. Demo first.\n"
                "MT5 bridge URL: set mt5_bridge_url in config/boomcrash.json.",
                font_size=dp(11),
                color=COL_MUTED,
                size_hint_y=None,
                halign="left",
                valign="top",
            )
        )
        scroll.add_widget(body)
        root.add_widget(scroll)
        self.add_widget(root)

    def save(self):
        cfg = self.app_ref.cfg
        cfg.symbol = self.symbol.text
        cfg.deriv_api_token = self.token.text
        try:
            cfg.lots = float(self.lots.text or 0.1)
            cfg.stop_loss = float(self.sl.text or 0)
            cfg.take_profit = float(self.tp.text or 0)
            cfg.strategy.arm_p_next_25 = float(self.arm.text or 0.35)
            cfg.strategy.spike_p_next_25 = float(self.entry.text or 0.5)
            cfg.strategy.spike_timeout = int(float(self.timeout.text or 60))
            cfg.strategy.cooldown_ticks = int(float(self.cool.text or 20))
            cfg.strategy.drift_min_progress = float(self.drift.text or 0.15)
            cfg.risk.max_lots = float(self.maxlots.text or 0.2)
            cfg.risk.max_trades_per_day = int(float(self.maxtrades.text or 40))
            cfg.risk.max_daily_loss = float(self.maxloss.text or 200)
        except ValueError:
            self.app_ref.log("bad number in a field — settings not fully applied")
        try:
            cfg.save()
        except Exception:
            pass
        self.app_ref.log("settings saved")
        self.app_ref.apply_symbol_chip()


class BoomCrashApp(App):
    title = "BoomCrash"

    def build(self):
        self.cfg = AppConfig.load()
        self.memory = Memory.load(self.cfg.memory_path)
        self.engine = None
        self.worker = None
        self._stop_evt = threading.Event()
        self.model = None
        self.strategy = None
        self.detector = None
        self.spec = None

        self.sm = ScreenManager(transition=SlideTransition())
        self.dash = DashboardScreen(self)
        self.setup = SettingsScreen(self)
        self.sm.add_widget(self.dash)
        self.sm.add_widget(self.setup)

        nav = BoxLayout(size_hint_y=None, height=dp(56), spacing=dp(8), padding=[dp(12), dp(6)])
        b1 = Button(text="DASHBOARD", background_normal="", background_color=COL_CARD, color=COL_ACCENT, bold=True)
        b1.bind(on_release=lambda *_: setattr(self.sm, "current", "dashboard"))
        b2 = Button(text="SETUP", background_normal="", background_color=COL_CARD, color=COL_TEXT, bold=True)
        b2.bind(on_release=lambda *_: setattr(self.sm, "current", "setup"))
        nav.add_widget(b1)
        nav.add_widget(b2)

        root = BoxLayout(orientation="vertical")
        root.add_widget(self.sm)
        root.add_widget(nav)

        self.apply_symbol_chip()
        Clock.schedule_interval(self.refresh, 0.7)
        return root

    def apply_symbol_chip(self):
        try:
            self.spec = resolve(self.cfg.symbol)
            kind = self.spec.kind
            color = COL_BOOM if kind == "boom" else COL_CRASH
            self.dash.symbol_btn.text = f"{self.spec.key}  ·  {'TAP TO STOP' if self.engine else 'TAP TO START'}"
            self.dash.symbol_btn.color = color
            self.dash.spark.is_boom = kind == "boom"
        except Exception:
            pass

    def log(self, msg):
        def _do(*_a):
            old = self.dash.log_lbl.text
            self.dash.log_lbl.text = f"{msg}\n{old}"[:1200]

        Clock.schedule_once(_do, 0)

    def build_adapter(self):
        cfg = self.cfg
        if cfg.adapter in ("mt5", "mt5bridge", "bridge"):
            return load_adapter("mt5", cfg.symbol, base_url=cfg.mt5_bridge_url, token=cfg.mt5_bridge_token)
        return load_adapter("deriv", cfg.symbol, token=cfg.deriv_api_token, app_id=cfg.deriv_app_id or None)

    def toggle_agent(self):
        if self.engine:
            self.stop_agent()
        else:
            self.start_agent()

    def start_agent(self):
        if self.engine:
            return
        self.spec = resolve(self.cfg.symbol)
        self._stop_evt.clear()
        self.detector = SpikeDetector(spec=self.spec)
        self.model = IntervalModel(spec=self.spec)
        self.model.add_intervals(self.memory.symbol_intervals(self.spec.key))
        self.strategy = PreSpikeStrategy(spec=self.spec, config=self.cfg.strategy)
        self.dash.spark.clear()
        self.engine = Engine(
            symbol=self.spec.key,
            adapter=self.build_adapter(),
            config=EngineConfig(lots=self.cfg.lots, dry_run=False),
            memory=self.memory,
        )
        self.dash.start_btn.disabled = True
        self.dash.stop_btn.disabled = False
        self.dash.conn_lbl.text = "● connecting"
        self.dash.conn_lbl.color = COL_WARN
        self.apply_symbol_chip()
        self.log(f"starting on {self.spec.key} — real Deriv ticks")

        def _run():
            try:
                self.engine.connect()
                gen = self.engine.adapter.ticks(self.cfg.symbol)
                for epoch, price in gen:
                    if self._stop_evt.is_set():
                        break
                    st = self.engine.on_tick(epoch, price)
                    spiked = self.detector.update(price)
                    self.dash.spark.feed(price, spiked=spiked)
                    if spiked:
                        self.log(f"SPIKE at {price}")
            except Exception:
                self.log("engine error: " + traceback.format_exc(limit=1))
            finally:
                try:
                    self.engine.adapter.shutdown()
                except Exception:
                    pass

        self.worker = threading.Thread(target=_run, daemon=True)
        self.worker.start()

    def stop_agent(self):
        self._stop_evt.set()
        eng, self.engine = self.engine, None
        if eng is not None:
            try:
                eng.adapter.close_all(self.cfg.symbol)
                eng.adapter.shutdown()
            except Exception:
                pass
        try:
            self.memory.save()
        except Exception:
            pass
        self.dash.start_btn.disabled = False
        self.dash.stop_btn.disabled = True
        self.dash.conn_lbl.text = "● offline"
        self.dash.conn_lbl.color = COL_MUTED
        self.apply_symbol_chip()
        self.log("agent stopped")

    def run_backtest(self):
        self.dash.result_lbl.text = "fetching real ticks from Deriv…"
        self.dash.result_lbl.color = COL_WARN

        def _run():
            try:
                from boomcrash.adapters.deriv import fetch_history
                from boomcrash.backtest import BacktestConfig, run_backtest
                from boomcrash.ticks import Tick

                spec = resolve(self.cfg.symbol)
                rows = fetch_history(spec.key, count=1500, app_id=self.cfg.deriv_app_id or None)
                data = [Tick(epoch=e, price=p, index=i + 1) for i, (e, p) in enumerate(rows)]
                res = run_backtest(spec, data, config=BacktestConfig(lots=self.cfg.lots), memory=self.memory)
                d = res.to_dict()
                msg = (
                    f"real ticks {d['ticks']} · spikes {d['spikes']} · trades {d['trades']} · "
                    f"win {d['win_rate'] * 100:.1f}% · P/L {d['total_pnl']} · DD {d['max_drawdown']}"
                )

                def _ok(*_a):
                    self.dash.result_lbl.text = msg
                    self.dash.result_lbl.color = COL_BOOM

                Clock.schedule_once(_ok, 0)
            except Exception as exc:
                def _err(*_a):
                    self.dash.result_lbl.text = "backtest failed: " + str(exc)
                    self.dash.result_lbl.color = COL_CRASH

                Clock.schedule_once(_err, 0)

        threading.Thread(target=_run, daemon=True).start()

    def refresh(self, *_a):
        eng = self.engine
        if eng is None or self.spec is None:
            return
        st = eng.status()
        cd = st.countdown
        surv = cd.get("ticks_since_spike", 0)
        prog = cd.get("progress", 0.0)
        phase = cd.get("phase", "normal")
        self.dash.since.set(surv)
        self.dash.exp_left.set(int(cd.get("expected_remaining", 0)))
        self.dash.p25.set(f"{(cd.get('p_next_25') or 0) * 100:.1f}%")
        self.dash.p50.set(f"{(cd.get('p_next_50') or 0) * 100:.1f}%")
        self.dash.spikes.set(cd.get("spike_count", 0))
        sig = st.signal
        self.dash.signal.set(f"{sig.get('action', 'hold')}/{sig.get('side', 'flat')}")
        phase_color = {"warmup": COL_MUTED, "normal": COL_ACCENT, "due": COL_WARN, "overdue": COL_CRASH}.get(phase, COL_ACCENT)
        self.dash.phase_lbl.text = phase.upper()
        self.dash.phase_lbl.color = phase_color
        self.dash.ring.set_progress(prog, phase_color)
        self.dash.conn_lbl.text = "● live" if not self.cfg.dry_run else "● data only"
        self.dash.conn_lbl.color = COL_BOOM

    def on_pause(self):
        return True


if __name__ == "__main__":
    BoomCrashApp().run()
