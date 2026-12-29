"""BoomCrash phone app (Android / iOS) — standalone graphical desk.

Everything runs on the phone: the spike engine, real Deriv market data
(WebSocket), the pre-spike strategy, settings and backtests. After installing
the APK you do not need a PC, a server or a terminal.
"""
from __future__ import annotations

import os
import sys
import threading
import time
import traceback
from collections import deque

BASE = os.path.dirname(os.path.abspath(__file__))

for p in (BASE, os.path.join(BASE, "_lib")):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Line, Rectangle, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.screenmanager import Screen, ScreenManager, SlideTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget

from boomcrash.adapters import load_adapter
from boomcrash.config import AppConfig
from boomcrash.engine import Engine, EngineConfig
from boomcrash.memory import Memory
from boomcrash.symbols import all_symbols, resolve

Window.clearcolor = (0.0275, 0.0431, 0.0706, 1)

COL_INK = (0.0275, 0.0431, 0.0706, 1)
COL_INK2 = (0.0392, 0.0667, 0.1098, 1)
COL_PANEL = (0.051, 0.0863, 0.1412, 1)
COL_PANEL2 = (0.0667, 0.1098, 0.1765, 1)
COL_WELL = (0.0235, 0.0392, 0.0667, 1)
COL_LINE = (0.1059, 0.1647, 0.2549, 1)
COL_LINE_SOFT = (0.0784, 0.1255, 0.2039, 1)
COL_TEXT = (0.9176, 0.9490, 0.9843, 1)
COL_MUTED = (0.4941, 0.5765, 0.6784, 1)
COL_PRIMARY = (0.3020, 0.6235, 1.0, 1)
COL_AMBER = (0.9412, 0.7255, 0.0431, 1)
COL_AQUA = (0.1765, 0.8314, 0.7490, 1)
COL_BOOM = (0.0863, 0.7804, 0.5176, 1)
COL_CRASH = (0.9176, 0.2235, 0.2627, 1)
COL_WARN = COL_AMBER
COL_GRID = (0.050, 0.086, 0.141, 1)

PHASE_COLOR = {"warmup": COL_MUTED, "normal": COL_AQUA, "due": COL_AMBER, "overdue": COL_CRASH}
STEP_NAMES = ("drift", "armed", "spike", "cool")


def card(w, radius=18, bg=COL_INK2, border=COL_LINE):
    def _update(*_):
        w.bg.pos = w.pos
        w.bg.size = w.size
        w.border.rounded_rectangle = (w.x, w.y, w.width, w.height, dp(radius))

    with w.canvas.before:
        Color(*bg)
        w.bg = RoundedRectangle(pos=w.pos, size=w.size, radius=[dp(radius)])
        Color(*border)
        w.border = Line(rounded_rectangle=(w.x, w.y, w.width, w.height, dp(radius)), width=dp(1))
    w.bind(pos=_update, size=_update)
    return w


def make_label(text, size=12, color=COL_TEXT, bold=False, halign="left", valign="middle", **kw):
    lbl = Label(text=text, font_size=dp(size), color=color, bold=bold, halign=halign,
                valign=valign, **kw)
    lbl.bind(size=lambda inst, *_: setattr(inst, "text_size", inst.size))
    return lbl


class LogoWidget(Widget):
    def __init__(self, **kw):
        kw.setdefault("size_hint", (None, None))
        kw.setdefault("size", (dp(42), dp(42)))
        super().__init__(**kw)
        self.bind(pos=self._redraw, size=self._redraw)
        self._redraw()

    def _redraw(self, *_):
        self.canvas.clear()
        x, y = self.pos
        w, h = self.size
        if w < 2 or h < 2:
            return
        with self.canvas:
            Color(*COL_PANEL)
            RoundedRectangle(pos=(x, y), size=(w, h), radius=[dp(10)])
            Color(*COL_PRIMARY)
            Line(points=[
                x + w * 0.5, y + h * 0.94,
                x + w * 0.88, y + h * 0.73,
                x + w * 0.88, y + h * 0.27,
                x + w * 0.5, y + h * 0.06,
                x + w * 0.12, y + h * 0.27,
                x + w * 0.12, y + h * 0.73,
            ], close=True, width=dp(1.8))
            Color(*COL_AQUA)
            Line(rounded_rectangle=(x + w * 0.28, y + h * 0.36, w * 0.44, h * 0.34, dp(4)),
                 width=dp(1.5))
            Color(*COL_BOOM)
            Line(points=[x + w * 0.5, y + h * 0.70, x + w * 0.5, y + h * 0.82], width=dp(1.8))
            Line(circle=(x + w * 0.5, y + h * 0.84, dp(2.0)), width=dp(1.8))
            Color(*COL_AQUA)
            Line(circle=(x + w * 0.41, y + h * 0.53, dp(1.25)), width=dp(1.8))
            Line(circle=(x + w * 0.59, y + h * 0.53, dp(1.25)), width=dp(1.8))


class RingWidget(Widget):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.progress = 0.0
        with self.canvas:
            Color(*COL_LINE)
            self.bg_ring = Line(width=dp(12), circle=(0, 0, 1, 0, 360))
            self.fg_color = Color(*COL_PRIMARY)
            self.fg_ring = Line(width=dp(12), circle=(0, 0, 1, 0, 0))
        self.bind(pos=self._redraw, size=self._redraw)

    def _redraw(self, *_):
        cx, cy = self.center
        r = min(self.size) * 0.38
        self.bg_ring.circle = (cx, cy, r, 0, 360)
        sweep = max(0.0, min(1.0, self.progress)) * 359.9
        self.fg_ring.circle = (cx, cy, r, 0, sweep)

    def set_progress(self, p, color=None):
        self.progress = p
        if color is not None:
            self.fg_color.rgba = color
        self._redraw()


class DialWidget(FloatLayout):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.ring = RingWidget(size_hint=(1, 1), pos_hint={"x": 0, "y": 0})
        self.add_widget(self.ring)
        mid = BoxLayout(orientation="vertical", size_hint=(None, None), size=(dp(220), dp(120)),
                        pos_hint={"center_x": 0.5, "center_y": 0.5})
        self.num = make_label("0", size=46, bold=True, halign="center", size_hint_y=0.62)
        self.cap = make_label("ticks since last spike", size=11, color=COL_MUTED,
                              halign="center", size_hint_y=0.38)
        mid.add_widget(self.num)
        mid.add_widget(self.cap)
        self.add_widget(mid)

    def set_value(self, value):
        self.num.text = str(value)


class SparkWidget(Widget):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.values = []
        self.spike_idx = set()
        self.is_boom = True
        self.bind(pos=self._redraw, size=self._redraw)

    def set_data(self, values, spike_idx, is_boom):
        self.values = list(values)
        self.spike_idx = set(spike_idx)
        self.is_boom = is_boom
        self._redraw()

    def clear(self):
        self.values = []
        self.spike_idx = set()
        self._redraw()

    def _redraw(self, *_):
        self.canvas.clear()
        x0, y0 = self.pos
        w, h = self.size
        pad = dp(12)
        with self.canvas:
            Color(*COL_GRID)
            for i in range(1, 4):
                gy = y0 + pad + (i / 4) * (h - 2 * pad)
                Line(points=[x0 + pad, gy, x0 + w - pad, gy], width=dp(1))
        if len(self.values) < 2 or w <= 2 * pad or h <= 2 * pad:
            return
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
            Color(*COL_AQUA)
            Line(width=dp(2.4), points=pts)
            mark_color = COL_BOOM if self.is_boom else COL_CRASH
            for i in self.spike_idx:
                if i < 0 or i >= n:
                    continue
                x = x0 + pad + (i / (n - 1)) * (w - 2 * pad)
                y = y0 + pad + ((vals[i] - lo) / span) * (h - 2 * pad)
                Color(*mark_color)
                Line(circle=(x, y, dp(5)), width=dp(2))
            Color(*COL_PRIMARY)
            lx = x0 + w - pad
            ly = y0 + pad + ((vals[-1] - lo) / span) * (h - 2 * pad)
            Line(circle=(lx, ly, dp(4)), width=dp(2))


class StatCard(BoxLayout):
    def __init__(self, title, value_color=COL_TEXT, **kw):
        super().__init__(orientation="vertical", size_hint_y=None, height=dp(86),
                         padding=[dp(13), dp(9)], spacing=dp(2), **kw)
        card(self, radius=14, bg=COL_PANEL, border=COL_LINE_SOFT)
        self.add_widget(make_label(title, size=10, color=COL_MUTED, size_hint_y=0.36))
        self.value = make_label("—", size=21, color=value_color, bold=True, size_hint_y=0.64)
        self.add_widget(self.value)

    def set(self, text):
        self.value.text = str(text)


class Field(BoxLayout):
    def __init__(self, title, value="", password=False, numeric=False, **kw):
        super().__init__(orientation="vertical", size_hint_y=None, height=dp(78),
                         spacing=dp(3), **kw)
        self.add_widget(make_label(title.upper(), size=10, color=COL_MUTED, size_hint_y=0.32))
        self.input = TextInput(
            text=str(value),
            multiline=False,
            password=password,
            input_filter="float" if numeric else None,
            background_normal="",
            background_active="",
            background_color=COL_WELL,
            foreground_color=COL_TEXT,
            cursor_color=COL_PRIMARY,
            padding=[dp(12), dp(10)],
            font_size=dp(15),
            size_hint_y=0.68,
        )
        self.add_widget(self.input)

    @property
    def text(self):
        return self.input.text.strip()


class SectionCard(BoxLayout):
    def __init__(self, title, subtitle="", **kw):
        super().__init__(orientation="vertical", size_hint_y=None, spacing=dp(4),
                         padding=[dp(14), dp(12)], **kw)
        card(self)
        head = BoxLayout(size_hint_y=None, height=dp(26))
        head.add_widget(make_label(title, size=14, bold=True, size_hint_x=0.62))
        if subtitle:
            head.add_widget(make_label(subtitle, size=10, color=COL_MUTED, halign="right", size_hint_x=0.38))
        self.add_widget(head)
        self.body = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(4))
        self.body.bind(minimum_height=self.body.setter("height"))
        self.add_widget(self.body)
        self.bind(minimum_height=self.setter("height"))


def field_row(left, right):
    row = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(78), spacing=dp(8))
    left.size_hint_x = 0.5
    right.size_hint_x = 0.5
    row.add_widget(left)
    row.add_widget(right)
    return row


def make_scroll_body():
    scroll = ScrollView()
    body = BoxLayout(orientation="vertical", spacing=dp(9), size_hint_y=None, padding=[0, dp(4)])
    body.bind(minimum_height=body.setter("height"))
    scroll.add_widget(body)
    return scroll, body


class DashboardScreen(Screen):
    def __init__(self, app_ref, **kw):
        super().__init__(name="dashboard", **kw)
        self.app_ref = app_ref
        root = BoxLayout(orientation="vertical", padding=[dp(14), dp(12)], spacing=dp(9))

        top = BoxLayout(size_hint_y=None, height=dp(46))
        brand_row = BoxLayout(orientation="horizontal", spacing=dp(8))
        brand_row.add_widget(LogoWidget())
        brand = BoxLayout(orientation="vertical")
        brand.add_widget(make_label("BoomCrash EA", size=18, bold=True, size_hint_y=0.62))
        brand.add_widget(make_label("algorithmic trading terminal", size=9, color=COL_MUTED, size_hint_y=0.38))
        brand_row.add_widget(brand)
        top.add_widget(brand_row)
        self.conn_lbl = make_label("● offline", size=11, color=COL_MUTED, bold=True,
                                   halign="right", size_hint_x=0.42)
        top.add_widget(self.conn_lbl)
        root.add_widget(top)

        scroll_body = ScrollView()
        body = BoxLayout(orientation="vertical", spacing=dp(9), size_hint_y=None, padding=[0, dp(4)])
        body.bind(minimum_height=body.setter("height"))

        bar = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(8))
        bar_card = BoxLayout(padding=[dp(8), dp(6)], size_hint_x=0.68)
        card(bar_card, radius=14, bg=COL_PANEL, border=COL_LINE_SOFT)
        self.symbol_btn = Button(text="BOOM1000  ·  start EA", background_normal="",
                                 background_color=(0, 0, 0, 0), color=COL_BOOM,
                                 bold=True, font_size=dp(14))
        self.symbol_btn.bind(on_release=lambda *_: app_ref.toggle_agent())
        bar_card.add_widget(self.symbol_btn)
        bar.add_widget(bar_card)
        self.phase_pill = make_label("standby", size=12, color=COL_MUTED, bold=True,
                                     halign="center", size_hint_x=0.32)
        bar.add_widget(self.phase_pill)
        body.add_widget(bar)

        dial_card = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(352),
                              padding=[dp(10), dp(8)], spacing=dp(2))
        card(dial_card)
        self.dial = DialWidget(size_hint_y=0.86)
        dial_card.add_widget(self.dial)
        rail = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(4), padding=[dp(6), 0])
        self.phase_steps = {}
        for name in STEP_NAMES:
            lbl = make_label("● " + name, size=10, color=COL_MUTED, halign="center")
            rail.add_widget(lbl)
            self.phase_steps[name] = lbl
        dial_card.add_widget(rail)
        body.add_widget(dial_card)

        grid = GridLayout(cols=2, spacing=dp(9), size_hint_y=None)
        grid.bind(minimum_height=grid.setter("height"))
        self.exp_left = StatCard("EXPECTED TICKS LEFT", COL_TEXT)
        self.p25 = StatCard("P(SPIKE NEXT 25)", COL_AQUA)
        self.p50 = StatCard("P(SPIKE NEXT 50)", COL_AQUA)
        self.spikes = StatCard("SPIKES SEEN", COL_BOOM)
        for s in (self.exp_left, self.p25, self.p50, self.spikes):
            grid.add_widget(s)
        body.add_widget(grid)

        sig_card = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(92),
                             padding=[dp(14), dp(10)], spacing=dp(8))
        card(sig_card, radius=14, bg=COL_PANEL, border=COL_LINE_SOFT)
        sig_left = BoxLayout(orientation="vertical", spacing=dp(2))
        sig_left.add_widget(make_label("EA signal", size=10, color=COL_MUTED, size_hint_y=0.26))
        self.signal = make_label("standby", size=14, color=COL_PRIMARY, bold=True, size_hint_y=0.34)
        self.signal_reason = make_label("Pick a symbol in EA setup, then start the EA bot.",
                                        size=10, color=COL_MUTED, size_hint_y=0.40)
        sig_left.add_widget(self.signal)
        sig_left.add_widget(self.signal_reason)
        sig_card.add_widget(sig_left)
        self.side_tag = make_label("flat", size=11, color=COL_MUTED, bold=True,
                                   halign="center", size_hint_x=0.2)
        sig_card.add_widget(self.side_tag)
        body.add_widget(sig_card)

        btns = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(8))
        self.start_btn = Button(text="Start EA bot", background_normal="", background_color=COL_PRIMARY,
                                color=(0.97, 0.98, 1.0, 1), bold=True, font_size=dp(14))
        self.start_btn.bind(on_release=lambda *_: app_ref.start_agent())
        self.stop_btn = Button(text="Stop EA bot", background_normal="", background_color=COL_INK2,
                               color=COL_CRASH, bold=True, font_size=dp(14), disabled=True)
        self.stop_btn.bind(on_release=lambda *_: app_ref.stop_agent())
        btns.add_widget(self.start_btn)
        btns.add_widget(self.stop_btn)
        body.add_widget(btns)

        log_card = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(128),
                             padding=[dp(13), dp(10)])
        card(log_card, radius=14, bg=COL_WELL, border=COL_LINE_SOFT)
        self.log_lbl = make_label("Ready. Pick a symbol in EA setup, then start the EA bot.",
                                  size=10, color=COL_MUTED, halign="left", valign="top")
        log_card.add_widget(self.log_lbl)
        body.add_widget(log_card)

        scroll_body.add_widget(body)
        root.add_widget(scroll_body)
        self.add_widget(root)


class TapeScreen(Screen):
    def __init__(self, app_ref, **kw):
        super().__init__(name="tape", **kw)
        self.app_ref = app_ref
        root = BoxLayout(orientation="vertical", padding=[dp(14), dp(12)], spacing=dp(9))
        root.add_widget(make_label("Market tape", size=19, bold=True, size_hint_y=None, height=dp(34)))
        root.add_widget(make_label("Real Deriv ticks with detected spikes marked.",
                                   size=11, color=COL_MUTED, size_hint_y=None, height=dp(20)))
        scroll, body = make_scroll_body()

        chart_card = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(310),
                               padding=[dp(10), dp(10)])
        card(chart_card)
        self.spark = SparkWidget(size_hint_y=1)
        chart_card.add_widget(self.spark)
        body.add_widget(chart_card)

        grid = GridLayout(cols=2, spacing=dp(9), size_hint_y=None)
        grid.bind(minimum_height=grid.setter("height"))
        self.last_price = StatCard("LAST PRICE", COL_TEXT)
        self.buffered = StatCard("TICKS BUFFERED", COL_TEXT)
        self.mean_int = StatCard("MEAN INTERVAL", COL_AQUA)
        self.samples = StatCard("MODEL SAMPLES", COL_BOOM)
        for s in (self.last_price, self.buffered, self.mean_int, self.samples):
            grid.add_widget(s)
        body.add_widget(grid)
        root.add_widget(scroll)
        self.add_widget(root)


class BacktestScreen(Screen):
    def __init__(self, app_ref, **kw):
        super().__init__(name="backtest", **kw)
        self.app_ref = app_ref
        root = BoxLayout(orientation="vertical", padding=[dp(14), dp(12)], spacing=dp(9))
        root.add_widget(make_label("Strategy tester", size=19, bold=True, size_hint_y=None, height=dp(34)))
        scroll, body = make_scroll_body()

        section = SectionCard("Strategy tester", "real tick data")
        section.body.add_widget(make_label(
            "Replay real Deriv tick history through the same spike model and pre-spike strategy.",
            size=10, color=COL_MUTED, size_hint_y=None, height=dp(34)))
        section.body.add_widget(make_label("REAL TICKS TO DOWNLOAD", size=10, color=COL_MUTED,
                                           size_hint_y=None, height=dp(18)))
        controls = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        self.count = Spinner(text="1500", values=("500", "1000", "1500", "2000", "5000"),
                             background_normal="", background_color=COL_WELL, color=COL_TEXT,
                             bold=True, size_hint_x=0.42)
        controls.add_widget(self.count)
        self.run_btn = Button(text="Run strategy test", background_normal="", background_color=COL_PRIMARY,
                              color=(0.97, 0.98, 1.0, 1), bold=True, font_size=dp(13))
        self.run_btn.bind(on_release=lambda *_: app_ref.run_backtest())
        controls.add_widget(self.run_btn)
        section.body.add_widget(controls)
        self.status = make_label("Not run yet.", size=10, color=COL_MUTED, size_hint_y=None, height=dp(52))
        section.body.add_widget(self.status)
        body.add_widget(section)

        grid = GridLayout(cols=2, spacing=dp(9), size_hint_y=None)
        grid.bind(minimum_height=grid.setter("height"))
        self.vals = {}
        for key, title, color in (
            ("ticks", "TICKS", COL_TEXT),
            ("spikes", "SPIKES", COL_BOOM),
            ("trades", "TRADES", COL_PRIMARY),
            ("win", "WIN RATE", COL_AQUA),
            ("pnl", "TOTAL P/L", COL_BOOM),
            ("dd", "MAX DRAWDOWN", COL_CRASH),
            ("p50", "INTERVAL P50", COL_TEXT),
            ("p90", "INTERVAL P90", COL_TEXT),
        ):
            sc = StatCard(title, color)
            grid.add_widget(sc)
            self.vals[key] = sc
        body.add_widget(grid)

        note = make_label("Backtests on past ticks do not predict future fills — spreads and "
                          "slippage on live accounts are not modelled.", size=10, color=COL_MUTED,
                          size_hint_y=None, height=dp(52))
        body.add_widget(note)
        root.add_widget(scroll)
        self.add_widget(root)


class SettingsScreen(Screen):
    def __init__(self, app_ref, **kw):
        super().__init__(name="setup", **kw)
        self.app_ref = app_ref
        root = BoxLayout(orientation="vertical", padding=[dp(14), dp(12)], spacing=dp(9))
        root.add_widget(make_label("EA setup", size=19, bold=True, size_hint_y=None, height=dp(34)))
        scroll, body = make_scroll_body()

        market = SectionCard("Broker & symbol", "Deriv live account")
        keys = [s.key for s in all_symbols()]
        market.body.add_widget(make_label("SYMBOL", size=10, color=COL_MUTED, size_hint_y=None, height=dp(18)))
        self.symbol = Spinner(text=app_ref.cfg.symbol if app_ref.cfg.symbol in keys else keys[0],
                              values=keys, size_hint_y=None, height=dp(46), background_normal="",
                              background_color=COL_WELL, color=COL_TEXT, bold=True)
        market.body.add_widget(self.symbol)
        self.token = Field("Deriv API token (read and trade)", app_ref.cfg.deriv_api_token, password=True)
        market.body.add_widget(self.token)
        self.lots = Field("Lots", app_ref.cfg.lots, numeric=True)
        self.sl = Field("Stop loss (points)", app_ref.cfg.stop_loss, numeric=True)
        market.body.add_widget(field_row(self.lots, self.sl))
        self.tp = Field("Take profit (points)", app_ref.cfg.take_profit, numeric=True)
        market.body.add_widget(self.tp)
        body.add_widget(market)

        strat = SectionCard("EA entry engine", "pre-spike cycle")
        self.arm = Field("Arm at P(next 25)", app_ref.cfg.strategy.arm_p_next_25, numeric=True)
        self.entry = Field("Spike entry P(next 25)", app_ref.cfg.strategy.spike_p_next_25, numeric=True)
        strat.body.add_widget(field_row(self.arm, self.entry))
        self.timeout = Field("Spike timeout (ticks)", app_ref.cfg.strategy.spike_timeout, numeric=True)
        self.cool = Field("Cooldown (ticks)", app_ref.cfg.strategy.cooldown_ticks, numeric=True)
        strat.body.add_widget(field_row(self.timeout, self.cool))
        self.drift = Field("Drift min progress", app_ref.cfg.strategy.drift_min_progress, numeric=True)
        self.attempts = Field("Max spike attempts", app_ref.cfg.strategy.max_spike_attempts, numeric=True)
        strat.body.add_widget(field_row(self.drift, self.attempts))
        body.add_widget(strat)

        risk = SectionCard("Risk manager", "hard limits")
        self.maxlots = Field("Max lots", app_ref.cfg.risk.max_lots, numeric=True)
        self.maxtrades = Field("Max trades per day", app_ref.cfg.risk.max_trades_per_day, numeric=True)
        risk.body.add_widget(field_row(self.maxlots, self.maxtrades))
        self.maxloss = Field("Max daily loss", app_ref.cfg.risk.max_daily_loss, numeric=True)
        self.maxdd = Field("Max drawdown", app_ref.cfg.risk.max_drawdown, numeric=True)
        risk.body.add_widget(field_row(self.maxloss, self.maxdd))
        body.add_widget(risk)

        btns = BoxLayout(size_hint_y=None, height=dp(50), spacing=dp(8))
        save_btn = Button(text="Save EA settings", size_hint_x=0.52, background_normal="",
                          background_color=COL_PRIMARY, color=(0.97, 0.98, 1.0, 1), bold=True, font_size=dp(14))
        save_btn.bind(on_release=lambda *_: self.save())
        btns.add_widget(save_btn)
        clear_btn = Button(text="Clear learned model", size_hint_x=0.48, background_normal="",
                           background_color=COL_INK2, color=COL_AQUA, bold=True, font_size=dp(13))
        clear_btn.bind(on_release=lambda *_: app_ref.clear_learned())
        btns.add_widget(clear_btn)
        body.add_widget(btns)

        learned = SectionCard("Learned model", "adaptive memory")
        row = BoxLayout(size_hint_y=None, height=dp(86), spacing=dp(9))
        self.mem_samples = StatCard("SAMPLES", COL_TEXT)
        self.mem_mean = StatCard("MEAN INTERVAL", COL_AQUA)
        self.mem_samples.size_hint_x = 0.5
        self.mem_mean.size_hint_x = 0.5
        row.add_widget(self.mem_samples)
        row.add_widget(self.mem_mean)
        learned.body.add_widget(row)
        body.add_widget(learned)

        body.add_widget(make_label(
            "Real Deriv market data only — no simulator. Spike timing is statistical, not certain. Demo first.",
            size=10, color=COL_MUTED, size_hint_y=None, height=dp(40)))
        root.add_widget(scroll)
        self.add_widget(root)

    def save(self):
        cfg = self.app_ref.cfg
        cfg.symbol = self.symbol.text
        cfg.deriv_api_token = self.token.text
        try:
            cfg.lots = max(0.01, float(self.lots.text or 0.1))
            cfg.stop_loss = max(0.0, float(self.sl.text or 0))
            cfg.take_profit = max(0.0, float(self.tp.text or 0))
            cfg.strategy.arm_p_next_25 = max(0.0, min(1.0, float(self.arm.text or 0.35)))
            cfg.strategy.spike_p_next_25 = max(0.0, min(1.0, float(self.entry.text or 0.5)))
            cfg.strategy.spike_timeout = max(1, int(float(self.timeout.text or 60)))
            cfg.strategy.cooldown_ticks = max(0, int(float(self.cool.text or 20)))
            cfg.strategy.drift_min_progress = max(0.0, min(1.0, float(self.drift.text or 0.15)))
            cfg.strategy.max_spike_attempts = max(1, int(float(self.attempts.text or 1)))
            cfg.risk.max_lots = max(0.0, float(self.maxlots.text or 0.2))
            cfg.risk.max_trades_per_day = max(1, int(float(self.maxtrades.text or 40)))
            cfg.risk.max_daily_loss = max(0.0, float(self.maxloss.text or 200))
            cfg.risk.max_drawdown = max(0.0, float(self.maxdd.text or 300))
        except ValueError:
            self.app_ref.log("bad number in a field — EA settings not fully applied")
            return
        try:
            cfg.save(self.app_ref.cfg_path)
        except Exception:
            pass
        self.app_ref.log("settings saved")
        self.app_ref.apply_symbol_labels()
        self.app_ref.update_memory_labels()


class BoomCrashApp(App):
    title = "BoomCrash EA"

    def build(self):
        try:
            self.data_dir = self.user_data_dir or BASE
            os.makedirs(self.data_dir, exist_ok=True)
        except Exception:
            self.data_dir = BASE
        self.cfg_path = os.path.join(self.data_dir, "boomcrash.json")
        if os.path.exists(self.cfg_path):
            self.cfg = AppConfig.load(self.cfg_path)
        else:
            self.cfg = AppConfig.load()
        self.memory = Memory.load(os.path.join(self.data_dir, "memory.json"))
        self.engine = None
        self.worker = None
        self._stop_evt = threading.Event()
        self._ticks_lock = threading.Lock()
        self._history: deque[tuple[float, bool]] = deque(maxlen=400)
        self._log_lines: list[str] = []
        self._last_hist_len = -1
        self.spec = None

        self.sm = ScreenManager(transition=SlideTransition())
        self.dash = DashboardScreen(self)
        self.tape = TapeScreen(self)
        self.backtest = BacktestScreen(self)
        self.setup = SettingsScreen(self)
        for screen in (self.dash, self.tape, self.backtest, self.setup):
            self.sm.add_widget(screen)

        nav = BoxLayout(size_hint_y=None, height=dp(62), spacing=dp(6), padding=[dp(12), dp(8)])
        with nav.canvas.before:
            Color(*COL_LINE_SOFT)
            nav_bg = Rectangle(pos=nav.pos, size=nav.size)
        nav.bind(pos=lambda *_: setattr(nav_bg, "pos", nav.pos),
                 size=lambda *_: setattr(nav_bg, "size", nav.size))
        self.nav_buttons = {}
        for key, label in (("dashboard", "Terminal"), ("tape", "Tape"),
                           ("backtest", "Tester"), ("setup", "EA setup")):
            btn = Button(text=label, background_normal="", background_color=COL_INK2,
                         color=COL_MUTED, bold=True, font_size=dp(12))
            btn.bind(on_release=lambda *_a, name=key: self.show_screen(name))
            nav.add_widget(btn)
            self.nav_buttons[key] = btn

        root = BoxLayout(orientation="vertical")
        with root.canvas.before:
            Color(*COL_INK)
            self._app_bg = Rectangle(pos=root.pos, size=root.size)
        root.bind(pos=lambda *_: setattr(self._app_bg, "pos", root.pos),
                  size=lambda *_: setattr(self._app_bg, "size", root.size))
        root.add_widget(self.sm)
        root.add_widget(nav)

        self.apply_symbol_labels()
        self.update_memory_labels()
        self.show_screen("dashboard")
        Clock.schedule_interval(self.refresh, 0.5)
        return root

    def show_screen(self, name):
        self.sm.current = name
        for key, btn in self.nav_buttons.items():
            active = key == name
            btn.background_color = COL_PANEL if active else COL_INK2
            btn.color = COL_PRIMARY if active else COL_MUTED
        if name == "tape":
            self._update_sparks(force=True)

    def apply_symbol_labels(self):
        try:
            self.spec = resolve(self.cfg.symbol)
            kind = self.spec.kind
            color = COL_BOOM if kind == "boom" else COL_CRASH
            self.dash.symbol_btn.text = f"{self.spec.key}  ·  {'stop EA' if self.engine else 'start EA'}"
            self.dash.symbol_btn.color = color
        except Exception:
            pass

    def update_memory_labels(self):
        try:
            stats = self.memory.stats(self.cfg.symbol).get("symbols", {}).get(self.cfg.symbol, {})
        except Exception:
            stats = {}
        self.setup.mem_samples.set(stats.get("samples", 0))
        self.setup.mem_mean.set(stats.get("mean_interval", "—") if stats else "—")

    def log(self, msg):
        stamp = time.strftime("%H:%M:%S")
        line = f"[{stamp}] {msg}"

        def _do(*_a):
            self._log_lines.insert(0, line)
            del self._log_lines[12:]
            self.dash.log_lbl.text = "\n".join(self._log_lines)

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
        if self.engine is not None:
            return
        try:
            spec = resolve(self.cfg.symbol)
        except Exception as exc:
            self.log("unknown symbol: " + str(exc))
            return
        self.spec = spec
        self._stop_evt.clear()
        with self._ticks_lock:
            self._history.clear()
        self._last_hist_len = -1
        self.dash.start_btn.disabled = True
        self.dash.stop_btn.disabled = False
        self.dash.conn_lbl.text = "● connecting"
        self.dash.conn_lbl.color = COL_WARN
        self.dash.phase_pill.text = "connecting"
        self.dash.phase_pill.color = COL_WARN
        self.apply_symbol_labels()
        self.log(f"starting EA on {spec.key} — real Deriv ticks")

        try:
            adapter = self.build_adapter()
            engine = Engine(
                symbol=spec.key,
                adapter=adapter,
                config=EngineConfig(lots=self.cfg.lots, dry_run=False),
                memory=self.memory,
            )
        except Exception as exc:
            self.start_btn_reset()
            self.log("could not start: " + str(exc))
            return
        self.engine = engine
        symbol = spec.key

        def _run():
            last_spikes = 0
            last_err = ""
            while not self._stop_evt.is_set():
                try:
                    engine.connect()
                    last_err = ""
                    for epoch, price in engine.adapter.ticks(symbol):
                        if self._stop_evt.is_set():
                            break
                        engine.on_tick(epoch, price)
                        spiked = engine.detector.spike_count > last_spikes
                        if spiked:
                            last_spikes = engine.detector.spike_count
                            self.log(f"SPIKE at {price}")
                        with self._ticks_lock:
                            self._history.append((price, spiked))
                    if not self._stop_evt.is_set():
                        self.log("tick stream closed — reconnecting…")
                except Exception as exc:
                    engine.connected = False
                    msg = str(exc).strip() or exc.__class__.__name__
                    if not self._stop_evt.is_set() and msg != last_err:
                        last_err = msg
                        self.log("stream error: " + msg + " — reconnecting…")
                finally:
                    try:
                        engine.adapter.shutdown()
                    except Exception:
                        pass
                for _ in range(30):
                    if self._stop_evt.is_set():
                        break
                    time.sleep(0.1)

        self.worker = threading.Thread(target=_run, daemon=True)
        self.worker.start()

    def start_btn_reset(self):
        self.dash.start_btn.disabled = False
        self.dash.stop_btn.disabled = True
        self.dash.conn_lbl.text = "● offline"
        self.dash.conn_lbl.color = COL_MUTED
        self.apply_symbol_labels()

    def stop_agent(self):
        self._stop_evt.set()
        eng, self.engine = self.engine, None
        if eng is not None:
            try:
                eng.adapter.close_all(eng.spec.key)
                eng.adapter.shutdown()
            except Exception:
                pass
        try:
            self.memory.save()
        except Exception:
            pass
        self.start_btn_reset()
        self.dash.phase_pill.text = "standby"
        self.dash.phase_pill.color = COL_MUTED
        self.dash.dial.ring.set_progress(0.0, COL_MUTED)
        self._update_phase_rail("standby")
        self.dash.signal.text = "standby"
        self.dash.signal_reason.text = "EA bot stopped."
        self.dash.side_tag.text = "flat"
        self.dash.side_tag.color = COL_MUTED
        self.update_memory_labels()
        self.log("EA bot stopped")

    def clear_learned(self):
        key = self.cfg.symbol
        try:
            self.memory.intervals[key] = []
            self.memory.save()
            eng = self.engine
            if eng is not None and eng.spec.key == key:
                eng.model.intervals = []
            self.update_memory_labels()
            self.log("cleared learned model for " + key)
        except Exception as exc:
            self.log("could not clear learned data: " + str(exc))

    def run_backtest(self):
        if self.backtest.run_btn.disabled:
            return
        count = int(self.backtest.count.text or 1500)
        self.backtest.run_btn.disabled = True
        self.backtest.status.text = f"downloading {count} real ticks from Deriv…"
        self.backtest.status.color = COL_WARN
        self.log(f"downloading {count} real ticks for backtest")

        def _run():
            try:
                from boomcrash.adapters.deriv import fetch_history
                from boomcrash.backtest import BacktestConfig, run_backtest
                from boomcrash.ticks import Tick

                spec = resolve(self.cfg.symbol)
                rows = fetch_history(spec.key, count=count, app_id=self.cfg.deriv_app_id or None)
                data = [Tick(epoch=e, price=p, index=i + 1) for i, (e, p) in enumerate(rows)]
                res = run_backtest(spec, data,
                                   config=BacktestConfig(lots=self.cfg.lots, strategy=self.cfg.strategy),
                                   memory=self.memory)
                d = res.to_dict()

                def _ok(*_a):
                    self.backtest.vals["ticks"].set(d["ticks"])
                    self.backtest.vals["spikes"].set(d["spikes"])
                    self.backtest.vals["trades"].set(d["trades"])
                    self.backtest.vals["win"].set(f"{d['win_rate'] * 100:.1f}%")
                    self.backtest.vals["pnl"].set(d["total_pnl"])
                    self.backtest.vals["dd"].set(d["max_drawdown"])
                    self.backtest.vals["p50"].set(d["interval_p50"])
                    self.backtest.vals["p90"].set(d["interval_p90"])
                    msg = (f"real ticks {d['ticks']} · spikes {d['spikes']} · trades {d['trades']} · "
                           f"win {d['win_rate'] * 100:.1f}% · P/L {d['total_pnl']} · DD {d['max_drawdown']}")
                    self.backtest.status.text = msg
                    self.backtest.status.color = COL_BOOM
                    self.update_memory_labels()
                    self.log("strategy test done")

                Clock.schedule_once(_ok, 0)
            except Exception as exc:
                err = str(exc)

                def _err(*_a):
                    self.backtest.status.text = "backtest failed: " + err
                    self.backtest.status.color = COL_CRASH
                    self.backtest.run_btn.disabled = False
                    self.log("strategy test failed: " + err)

                Clock.schedule_once(_err, 0)
                return
            Clock.schedule_once(lambda *_: setattr(self.backtest.run_btn, "disabled", False), 0)

        threading.Thread(target=_run, daemon=True).start()

    def _update_phase_rail(self, phase):
        for name, lbl in self.dash.phase_steps.items():
            active = name == phase
            lbl.color = COL_PRIMARY if active else COL_MUTED
            lbl.text = ("● " if active else "○ ") + name

    def _update_sparks(self, force=False):
        with self._ticks_lock:
            rows = list(self._history)
        if not rows:
            if force:
                self.tape.spark.clear()
            return
        code = (len(rows), rows[-1][0])
        if not force and code == self._last_hist_len:
            return
        self._last_hist_len = code
        rows = rows[-260:]
        values = [r[0] for r in rows]
        spikes = {i for i, r in enumerate(rows) if r[1]}
        active_spec = self.engine.spec if self.engine is not None else self.spec
        is_boom = active_spec is not None and active_spec.kind == "boom"
        self.tape.spark.set_data(values, spikes, is_boom)

    def refresh(self, *_a):
        eng = self.engine
        if eng is not None and self.spec is not None:
            try:
                st = eng.status()
                cd = st.countdown
                surv = int(cd.get("ticks_since_spike", 0))
                prog = float(cd.get("progress", 0.0))
                phase = str(cd.get("phase", "normal"))
                self.dash.dial.set_value(surv)
                self.dash.dial.ring.set_progress(prog, PHASE_COLOR.get(phase, COL_PRIMARY))
                self.dash.phase_pill.text = phase
                self.dash.phase_pill.color = PHASE_COLOR.get(phase, COL_MUTED)
                self._update_phase_rail(phase)
                self.dash.exp_left.set(int(cd.get("expected_remaining", 0)))
                self.dash.p25.set(f"{(cd.get('p_next_25') or 0) * 100:.1f}%")
                self.dash.p50.set(f"{(cd.get('p_next_50') or 0) * 100:.1f}%")
                self.dash.spikes.set(cd.get("spike_count", 0))
                sig = st.signal
                action = str(sig.get("action", "hold")).replace("_", " ")
                side = str(sig.get("side", "flat"))
                self.dash.signal.text = action + (f" · {side}" if side != "flat" else "")
                self.dash.signal_reason.text = str(sig.get("reason", "—"))
                self.dash.side_tag.text = side
                side_color = COL_BOOM if side == "buy" else COL_CRASH if side == "sell" else COL_MUTED
                self.dash.side_tag.color = side_color
                self.dash.conn_lbl.text = "● live" if st.connected else "● connecting"
                self.dash.conn_lbl.color = COL_BOOM if st.connected else COL_WARN
                self.tape.last_price.set(f"{st.last_price:.3f}" if st.last_price else "—")
                with self._ticks_lock:
                    hist_len = len(self._history)
                self.tape.buffered.set(hist_len)
                self.tape.mean_int.set(str(round(float(cd.get("mean_interval", 0)))))
                self.tape.samples.set(cd.get("model_samples", 0))
                if phase in ("due", "overdue"):
                    self.dash.dial.ring.set_progress(prog, PHASE_COLOR.get(phase, COL_PRIMARY))
                self._update_sparks()
                self.update_memory_labels()
            except Exception as exc:
                self.dash.conn_lbl.text = "● error"
                self.dash.conn_lbl.color = COL_CRASH
                self.log("status error: " + str(exc))

    def on_pause(self):
        return True


if __name__ == "__main__":
    BoomCrashApp().run()
