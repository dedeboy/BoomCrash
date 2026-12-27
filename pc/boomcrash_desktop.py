"""BoomCrash Desktop — Windows/macOS/Linux graphical app.

A standalone Tkinter app with the full spike-timing agent: real Deriv ticks,
tick countdown dial, pre-spike strategy, settings and real-data backtests.
No terminal needed after installation: double-click BoomCrash.exe.

Build (Windows):  pyinstaller packaging\\windows\\boomcrash.spec
"""
from __future__ import annotations

import math
import os
import queue
import sys
import threading
import time
import traceback
from collections import deque

if getattr(sys, "frozen", False):
    ROOT = os.path.dirname(os.path.abspath(sys.executable))
else:
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import tkinter as tk
from tkinter import messagebox, ttk

from boomcrash.adapters.deriv import DerivAdapter, fetch_history
from boomcrash.backtest import BacktestConfig, run_backtest
from boomcrash.config import AppConfig
from boomcrash.engine import Engine, EngineConfig
from boomcrash.memory import Memory
from boomcrash.symbols import all_symbols, resolve
from boomcrash.ticks import Tick

INK = "#070d18"
INK_2 = "#0b1526"
PANEL = "#0f1d33"
PANEL_2 = "#13233d"
WELL = "#060b14"
LINE = "#1d3354"
LINE_SOFT = "#162844"
TEXT = "#e9f1ff"
MUTED = "#8499b8"
AMBER = "#3b82f6"
AMBER_HI = "#60a5fa"
AQUA = "#22d3ee"
BOOM = "#22c55e"
CRASH = "#ef4444"
WARN = "#f59e0b"

PHASE_COLOR = {"warmup": MUTED, "normal": AQUA, "due": WARN, "overdue": CRASH}
FONT = "Segoe UI"
MONO = "Consolas"

STEP_NAMES = ("drift", "armed", "spike", "cool")


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("BoomCrash EA — algorithmic trading terminal")
        self.configure(bg=INK)
        self.geometry("1180x820")
        self.minsize(980, 680)
        self.cfg = AppConfig.load(os.path.join(ROOT, "config", "boomcrash.json"))
        self.memory = Memory.load(os.path.join(ROOT, self.cfg.memory_path))
        self.engine = None
        self.worker = None
        self._stop = threading.Event()
        self.spec = None
        self._ui_queue: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._history: deque[tuple[float, float, int]] = deque(maxlen=400)
        self._spike_marks: deque[int] = deque(maxlen=40)
        self._last_point_count = 0
        self._build_style()
        self._build_ui()
        self._draw_ring(0.0, MUTED)
        self._draw_tape()
        self.after(120, self._refresh)

    def _post(self, fn) -> None:
        self._ui_queue.put(fn)

    # ------------------------------------------------------------------ style
    def _build_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(".", background=INK, foreground=TEXT, fieldbackground=WELL, bordercolor=LINE)
        style.configure("TFrame", background=INK)
        style.configure("Card.TFrame", background=INK_2)
        style.configure("TLabel", background=INK, foreground=TEXT, font=(FONT, 10))
        style.configure("Muted.TLabel", background=INK_2, foreground=MUTED, font=(FONT, 8))
        style.configure("Card.TLabel", background=INK_2, foreground=TEXT, font=(FONT, 10))
        style.configure("Big.TLabel", background=INK_2, foreground=TEXT, font=(FONT, 22, "bold"))
        style.configure("Title.TLabel", background=INK_2, foreground=TEXT, font=(FONT, 11, "bold"))
        style.configure("Sub.TLabel", background=INK_2, foreground=MUTED, font=(FONT, 9))
        style.configure("TButton", background=PANEL_2, foreground=TEXT, bordercolor=LINE,
                        lightcolor=PANEL_2, darkcolor=PANEL_2, font=(FONT, 10, "bold"), padding=(12, 8))
        style.map("TButton", background=[("active", LINE)], foreground=[("active", TEXT)])
        style.configure("Start.TButton", background=AMBER, foreground="#f8fbff",
                        bordercolor=AMBER, lightcolor=AMBER_HI, darkcolor="#d99a37")
        style.map("Start.TButton", background=[("active", AMBER_HI)], foreground=[("active", "#f8fbff")])
        style.configure("Stop.TButton", background="", foreground=CRASH,
                        bordercolor="#5b3038", lightcolor=INK_2, darkcolor=INK_2)
        style.map("Stop.TButton", background=[("active", "#24181c")])
        style.configure("Ghost.TButton", background=INK_2, foreground=AQUA,
                        bordercolor=LINE, lightcolor=INK_2, darkcolor=INK_2)
        style.map("Ghost.TButton", background=[("active", PANEL_2)])
        style.configure("TEntry", fieldbackground=WELL, foreground=TEXT, insertcolor=AMBER,
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        style.configure("TCombobox", fieldbackground=WELL, background=PANEL_2, foreground=TEXT,
                        arrowcolor=AMBER, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE)
        style.map("TCombobox", fieldbackground=[("readonly", WELL)], foreground=[("readonly", TEXT)])
        style.configure("TNotebook", background=INK, borderwidth=0, tabmargins=(8, 8, 8, 0))
        style.configure("TNotebook.Tab", background=INK, foreground=MUTED, padding=(16, 9),
                        font=(FONT, 10, "bold"), borderwidth=0)
        style.map("TNotebook.Tab",
                  background=[("selected", PANEL), ("active", INK_2)],
                  foreground=[("selected", AMBER), ("active", TEXT)])
        style.configure("Vertical.TScrollbar", background=PANEL_2, troughcolor=INK,
                        bordercolor=INK, arrowcolor=MUTED)

    # ------------------------------------------------------------------- cards
    def _card(self, parent, title: str, subtitle: str = "") -> tk.Frame:
        frame = tk.Frame(parent, bg=INK_2, highlightbackground=LINE, highlightthickness=1)
        head = tk.Frame(frame, bg=INK_2)
        head.pack(fill="x", padx=16, pady=(13, 0))
        tk.Label(head, text=title, bg=INK_2, fg=TEXT, font=(FONT, 11, "bold")).pack(side="left")
        if subtitle:
            tk.Label(head, text=subtitle, bg=INK_2, fg=MUTED, font=(FONT, 8)).pack(side="right")
        return frame

    def _stat_card(self, parent, title: str, color: str = TEXT) -> tuple[tk.Frame, tk.StringVar]:
        card = tk.Frame(parent, bg=PANEL, highlightbackground=LINE_SOFT, highlightthickness=1)
        tk.Label(card, text=title, bg=PANEL, fg=MUTED, font=(FONT, 8)).pack(anchor="w", padx=13, pady=(10, 0))
        var = tk.StringVar(value="—")
        tk.Label(card, textvariable=var, bg=PANEL, fg=color, font=(FONT, 17, "bold")).pack(
            anchor="w", padx=13, pady=(2, 10)
        )
        return card, var

    # -------------------------------------------------------------------- UI
    def _build_ui(self) -> None:
        header = tk.Frame(self, bg=INK)
        header.pack(fill="x", padx=18, pady=(14, 8))

        brand = tk.Frame(header, bg=INK)
        brand.pack(side="left")
        mark = tk.Canvas(brand, width=42, height=42, bg=INK, highlightthickness=0)
        mark.pack(side="left", padx=(0, 10))
        mark.create_polygon(21, 2, 38, 11, 38, 31, 21, 40, 4, 31, 4, 11,
                            fill=PANEL, outline=AMBER, width=2)
        mark.create_rectangle(13, 15, 29, 28, outline=AQUA, width=2)
        mark.create_line(21, 15, 21, 10, fill=BOOM, width=2)
        mark.create_oval(18, 7, 24, 13, fill=BOOM, outline=BOOM)
        mark.create_oval(16, 19, 18, 22, fill=AQUA, outline=AQUA)
        mark.create_oval(24, 19, 26, 22, fill=AQUA, outline=AQUA)
        title_box = tk.Frame(brand, bg=INK)
        title_box.pack(side="left")
        tk.Label(title_box, text="BoomCrash EA", bg=INK, fg=TEXT, font=(FONT, 16, "bold")).pack(anchor="w")
        tk.Label(title_box, text="algorithmic trading terminal", bg=INK, fg=MUTED, font=(FONT, 9)).pack(anchor="w")

        self.conn_lbl = tk.Label(header, text="● offline", bg=INK, fg=MUTED, font=(FONT, 10, "bold"))
        self.conn_lbl.pack(side="right")
        self.sym_lbl = tk.Label(header, text="BOOM1000", bg=PANEL, fg=BOOM, font=(FONT, 10, "bold"),
                                padx=12, pady=6)
        self.sym_lbl.pack(side="right", padx=10)

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=14, pady=(0, 12))

        self._build_dashboard_tab()
        self._build_tape_tab()
        self._build_backtest_tab()
        self._build_setup_tab()

        self._log("Ready. Configure your broker and EA settings in EA setup, then press Start EA bot.", "info")
        self._apply_symbol_labels()

    def _build_dashboard_tab(self) -> None:
        page = tk.Frame(self.notebook, bg=INK)
        self.notebook.add(page, text="Terminal")

        left = tk.Frame(page, bg=INK)
        left.pack(side="left", fill="y", padx=(4, 10), pady=8)

        dial_card = self._card(left, "EA countdown", "live Deriv feed")
        dial_card.pack(fill="x")
        self.ring = tk.Canvas(dial_card, width=330, height=330, bg=INK_2, highlightthickness=0)
        self.ring.pack(padx=10, pady=(4, 2))
        self.phase_lbl = tk.Label(dial_card, text="standby", bg=INK_2, fg=MUTED, font=(FONT, 11, "bold"))
        self.phase_lbl.pack(pady=(0, 8))

        rail = tk.Frame(dial_card, bg=WELL, highlightbackground=LINE, highlightthickness=1)
        rail.pack(fill="x", padx=14, pady=(0, 14))
        self.phase_steps = {}
        for name in STEP_NAMES:
            lbl = tk.Label(rail, text="●  " + name, bg=WELL, fg=MUTED, font=(FONT, 9, "bold"), pady=7)
            lbl.pack(side="left", expand=True, fill="x")
            self.phase_steps[name] = lbl

        right = tk.Frame(page, bg=INK)
        right.pack(side="right", fill="both", expand=True, pady=8)

        stats = tk.Frame(right, bg=INK)
        stats.pack(fill="x")
        self.stat_vars: dict[str, tk.StringVar] = {}
        spec_list = (
            ("EXPECTED TICKS LEFT", "expected", TEXT),
            ("P(SPIKE NEXT 25)", "p25", AQUA),
            ("P(SPIKE NEXT 50)", "p50", AQUA),
            ("SPIKES SEEN", "spikes", BOOM),
        )
        for i, (label, key, color) in enumerate(spec_list):
            card, var = self._stat_card(stats, label, color)
            card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=4)
            self.stat_vars[key] = var
        for c in range(2):
            stats.columnconfigure(c, weight=1)

        signal_card = tk.Frame(right, bg=PANEL, highlightbackground=LINE_SOFT, highlightthickness=1)
        signal_card.pack(fill="x", padx=4, pady=(10, 4))
        tk.Label(signal_card, text="EA signal", bg=PANEL, fg=MUTED, font=(FONT, 8)).pack(
            anchor="w", padx=13, pady=(10, 0)
        )
        self.signal_var = tk.StringVar(value="standby")
        self.signal_reason_var = tk.StringVar(value="Pick a symbol in Setup, then start the agent.")
        row = tk.Frame(signal_card, bg=PANEL)
        row.pack(fill="x", padx=13, pady=(2, 10))
        tk.Label(row, textvariable=self.signal_var, bg=PANEL, fg=AMBER, font=(FONT, 12, "bold")).pack(side="left")
        self.side_lbl = tk.Label(row, text="flat", bg=PANEL_2, fg=MUTED, font=(FONT, 9, "bold"), padx=10, pady=4)
        self.side_lbl.pack(side="right")
        tk.Label(signal_card, textvariable=self.signal_reason_var, bg=PANEL, fg=MUTED,
                 font=(FONT, 9), anchor="w", justify="left", wraplength=520).pack(fill="x", padx=13, pady=(0, 10))

        btns = tk.Frame(right, bg=INK)
        btns.pack(fill="x", padx=4, pady=(6, 4))
        self.start_btn = ttk.Button(btns, text="Start EA bot", style="Start.TButton", command=self.start_agent)
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, 5), ipady=4)
        self.stop_btn = ttk.Button(btns, text="Stop EA bot", style="Stop.TButton",
                                   command=self.stop_agent, state="disabled")
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=(5, 0), ipady=4)

        log_card = self._card(right, "Bot log", "session events")
        log_card.pack(fill="both", expand=True, padx=4, pady=(10, 0))
        self.log_text = tk.Text(log_card, bg=WELL, fg=MUTED, font=(MONO, 9), relief="flat",
                                highlightthickness=0, wrap="word", height=10, padx=10, pady=8,
                                insertbackground=AMBER, state="disabled")
        self.log_text.pack(fill="both", expand=True, padx=12, pady=(6, 12))
        self.log_text.tag_configure("info", foreground=MUTED)
        self.log_text.tag_configure("action", foreground=AMBER)
        self.log_text.tag_configure("spike", foreground=BOOM)
        self.log_text.tag_configure("error", foreground=CRASH)

    def _build_tape_tab(self) -> None:
        page = tk.Frame(self.notebook, bg=INK)
        self.notebook.add(page, text="Tape")
        card = self._card(page, "Market tape", "last 260 ticks")
        card.pack(fill="both", expand=True, padx=4, pady=8)
        tk.Label(card, text="Real Deriv ticks with detected spikes marked.", bg=INK_2, fg=MUTED,
                 font=(FONT, 9)).pack(anchor="w", padx=16, pady=(8, 0))
        self.tape = tk.Canvas(card, bg=WELL, highlightbackground=LINE, highlightthickness=1)
        self.tape.pack(fill="both", expand=True, padx=14, pady=10)
        self.tape.bind("<Configure>", lambda *_: self._draw_tape())

        stats = tk.Frame(page, bg=INK)
        stats.pack(fill="x", padx=4)
        self.tape_vars: dict[str, tk.StringVar] = {}
        for label, key, color in (
            ("LAST PRICE", "last", TEXT),
            ("TICKS BUFFERED", "count", TEXT),
            ("MEAN INTERVAL", "mean", AQUA),
            ("MODEL SAMPLES", "samples", BOOM),
        ):
            card, var = self._stat_card(stats, label, color)
            card.pack(side="left", expand=True, fill="x", padx=4)
            self.tape_vars[key] = var

    def _build_backtest_tab(self) -> None:
        page = tk.Frame(self.notebook, bg=INK)
        self.notebook.add(page, text="Tester")
        card = self._card(page, "Strategy tester", "real tick data")
        card.pack(fill="x", padx=4, pady=8)
        tk.Label(card, text="Replay real Deriv tick history through the same spike model and pre-spike strategy.",
                 bg=INK_2, fg=MUTED, font=(FONT, 9)).pack(anchor="w", padx=16, pady=(8, 4))

        controls = tk.Frame(card, bg=INK_2)
        controls.pack(fill="x", padx=16, pady=8)
        tk.Label(controls, text="Real ticks to download", bg=INK_2, fg=MUTED,
                 font=(FONT, 8, "bold")).pack(anchor="w")
        row = tk.Frame(controls, bg=INK_2)
        row.pack(fill="x", pady=(4, 0))
        self.bt_count = tk.StringVar(value="1500")
        combo = ttk.Combobox(row, textvariable=self.bt_count, state="readonly", width=14,
                             values=("500", "1000", "1500", "2000", "5000"), font=(FONT, 10))
        combo.pack(side="left")
        self.test_btn = ttk.Button(row, text="Run strategy test", style="Ghost.TButton", command=self.run_backtest)
        self.test_btn.pack(side="left", padx=10, ipady=2)

        self.bt_status = tk.StringVar(value="Not run yet.")
        tk.Label(card, textvariable=self.bt_status, bg=INK_2, fg=MUTED, font=(FONT, 9),
                 anchor="w", justify="left", wraplength=880).pack(fill="x", padx=16, pady=(0, 6))

        grid = tk.Frame(card, bg=INK_2)
        grid.pack(fill="x", padx=12, pady=(4, 14))
        self.bt_vars: dict[str, tk.StringVar] = {}
        for i, (label, key, color) in enumerate((
            ("TICKS", "ticks", TEXT),
            ("SPIKES", "spikes", BOOM),
            ("TRADES", "trades", AMBER),
            ("WIN RATE", "win", AQUA),
            ("TOTAL P/L", "pnl", BOOM),
            ("MAX DRAWDOWN", "dd", CRASH),
            ("INTERVAL P50", "p50", TEXT),
            ("INTERVAL P90", "p90", TEXT),
        )):
            sc, var = self._stat_card(grid, label, color)
            sc.grid(row=i // 4, column=i % 4, sticky="nsew", padx=4, pady=4)
            self.bt_vars[key] = var
        for c in range(4):
            grid.columnconfigure(c, weight=1)

        tk.Label(card, text="Backtests on past ticks do not predict future fills — spreads and slippage on live accounts are not modelled.",
                 bg=INK_2, fg=MUTED, font=(FONT, 9)).pack(anchor="w", padx=16, pady=(0, 14))

    def _build_setup_tab(self) -> None:
        page = tk.Frame(self.notebook, bg=INK)
        self.notebook.add(page, text="EA setup")

        outer = tk.Frame(page, bg=INK)
        outer.pack(fill="both", expand=True, padx=4, pady=8)
        canvas = tk.Canvas(outer, bg=INK, highlightthickness=0)
        scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        inner = tk.Frame(canvas, bg=INK)
        window_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda *_: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window_id, width=e.width))

        def wheel(event):
            delta = -1 if getattr(event, "delta", 0) > 0 else 1
            canvas.yview_scroll(delta * 3, "units")

        canvas.bind_all("<MouseWheel>", wheel)

        self.field_vars: dict[str, tk.StringVar] = {}

        def make_field(parent, key, label, value, show=None, row=0, col=0, colspan=1):
            tk.Label(parent, text=label, bg=INK_2, fg=MUTED, font=(FONT, 8, "bold")).grid(
                row=row, column=col, columnspan=colspan, sticky="w", padx=10, pady=(8, 2)
            )
            var = tk.StringVar(value=str(value))
            entry = ttk.Entry(parent, textvariable=var, show=show or "", font=(FONT, 10))
            entry.grid(row=row + 1, column=col, columnspan=colspan, sticky="ew", padx=10, pady=(0, 4), ipady=4)
            self.field_vars[key] = var

        # Market and account
        market = self._card(inner, "Broker & symbol", "Deriv live account")
        market.pack(fill="x", pady=(0, 10))
        body = tk.Frame(market, bg=INK_2)
        body.pack(fill="x", padx=8, pady=(6, 12))
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        tk.Label(body, text="SYMBOL", bg=INK_2, fg=MUTED, font=(FONT, 8, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=10, pady=(8, 2)
        )
        keys = [s.key for s in all_symbols()]
        self.symbol_cb = ttk.Combobox(body, values=keys, state="readonly", font=(FONT, 10))
        self.symbol_cb.set(self.cfg.symbol if self.cfg.symbol in keys else keys[0])
        self.symbol_cb.grid(row=1, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 4), ipady=4)
        make_field(body, "token", "DERIV API TOKEN (READ AND TRADE)", self.cfg.deriv_api_token, show="*",
                   row=2, col=0, colspan=2)
        make_field(body, "lots", "LOTS", self.cfg.lots, row=4, col=0)
        make_field(body, "sl", "STOP LOSS (POINTS)", self.cfg.stop_loss, row=4, col=1)
        make_field(body, "tp", "TAKE PROFIT (POINTS)", self.cfg.take_profit, row=6, col=0)

        # Strategy
        strat = self._card(inner, "EA entry engine", "pre-spike cycle")
        strat.pack(fill="x", pady=(0, 10))
        sbody = tk.Frame(strat, bg=INK_2)
        sbody.pack(fill="x", padx=8, pady=(6, 12))
        sbody.columnconfigure(0, weight=1)
        sbody.columnconfigure(1, weight=1)
        make_field(sbody, "arm", "ARM AT P(NEXT 25)", self.cfg.strategy.arm_p_next_25, row=0, col=0)
        make_field(sbody, "entry", "SPIKE ENTRY P(NEXT 25)", self.cfg.strategy.spike_p_next_25, row=0, col=1)
        make_field(sbody, "timeout", "SPIKE TIMEOUT (TICKS)", self.cfg.strategy.spike_timeout, row=2, col=0)
        make_field(sbody, "cool", "COOLDOWN (TICKS)", self.cfg.strategy.cooldown_ticks, row=2, col=1)
        make_field(sbody, "drift", "DRIFT MIN PROGRESS", self.cfg.strategy.drift_min_progress, row=4, col=0)
        make_field(sbody, "attempts", "MAX SPIKE ATTEMPTS", self.cfg.strategy.max_spike_attempts, row=4, col=1)

        # Risk
        risk = self._card(inner, "Risk manager", "hard limits")
        risk.pack(fill="x", pady=(0, 10))
        rbody = tk.Frame(risk, bg=INK_2)
        rbody.pack(fill="x", padx=8, pady=(6, 12))
        rbody.columnconfigure(0, weight=1)
        rbody.columnconfigure(1, weight=1)
        make_field(rbody, "maxlots", "MAX LOTS", self.cfg.risk.max_lots, row=0, col=0)
        make_field(rbody, "maxtrades", "MAX TRADES PER DAY", self.cfg.risk.max_trades_per_day, row=0, col=1)
        make_field(rbody, "maxloss", "MAX DAILY LOSS", self.cfg.risk.max_daily_loss, row=2, col=0)
        make_field(rbody, "maxdd", "MAX DRAWDOWN", self.cfg.risk.max_drawdown, row=2, col=1)

        actions = tk.Frame(inner, bg=INK)
        actions.pack(fill="x", pady=(0, 12))
        ttk.Button(actions, text="Save EA settings", style="Start.TButton",
                   command=self.save_settings).pack(side="left", expand=True, fill="x", padx=(0, 5), ipady=5)
        ttk.Button(actions, text="Clear learned model", style="Ghost.TButton",
                   command=self.clear_learned).pack(side="left", expand=True, fill="x", padx=(5, 0), ipady=5)

        learned = self._card(inner, "Learned model", "adaptive memory")
        learned.pack(fill="x", pady=(0, 12))
        lrow = tk.Frame(learned, bg=INK_2)
        lrow.pack(fill="x", padx=12, pady=12)
        self.mem_samples_var = tk.StringVar(value="0")
        self.mem_mean_var = tk.StringVar(value="—")
        for label, var in (("SAMPLES", self.mem_samples_var), ("MEAN INTERVAL", self.mem_mean_var)):
            sc = tk.Frame(lrow, bg=PANEL, highlightbackground=LINE_SOFT, highlightthickness=1)
            sc.pack(side="left", expand=True, fill="x", padx=4)
            tk.Label(sc, text=label, bg=PANEL, fg=MUTED, font=(FONT, 8)).pack(anchor="w", padx=13, pady=(10, 0))
            tk.Label(sc, textvariable=var, bg=PANEL, fg=TEXT, font=(FONT, 16, "bold")).pack(
                anchor="w", padx=13, pady=(2, 10)
            )

        tk.Label(inner, text="Real Deriv market data only — no simulator. Spike timing is statistical, not certain. Demo first.",
                 bg=INK, fg=MUTED, font=(FONT, 9)).pack(anchor="w", padx=4, pady=(0, 14))

    # -------------------------------------------------------------------- log
    def _append_log_text(self, msg: str, kind: str = "info") -> None:
        stamp = time.strftime("%H:%M:%S")
        self.log_text.configure(state="normal")
        self.log_text.insert("end", f"[{stamp}] {msg}\n", kind)
        lines = int(self.log_text.index("end-1c").split(".")[0])
        if lines > 200:
            self.log_text.delete("1.0", f"{lines - 200}.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def log(self, msg: str, kind: str = "info") -> None:
        try:
            if threading.current_thread() is threading.main_thread():
                self._append_log_text(msg, kind)
            else:
                self._post(lambda: self._append_log_text(msg, kind))
        except RuntimeError:
            self._post(lambda: self._append_log_text(msg, kind))

    # --------------------------------------------------------------- settings
    def _apply_symbol_labels(self) -> None:
        try:
            spec = resolve(self.cfg.symbol)
            self.spec = spec
            self.sym_lbl.configure(text=spec.key, fg=BOOM if spec.kind == "boom" else CRASH)
            self._update_memory_labels()
        except Exception:
            pass

    def _update_memory_labels(self) -> None:
        try:
            stats = self.memory.stats(self.cfg.symbol).get("symbols", {}).get(self.cfg.symbol, {})
        except Exception:
            stats = {}
        self.mem_samples_var.set(str(stats.get("samples", 0)))
        self.mem_mean_var.set(str(stats.get("mean_interval", "—")) if stats else "—")

    def save_settings(self) -> None:
        cfg = self.cfg
        cfg.symbol = self.symbol_cb.get()
        cfg.deriv_api_token = self.field_vars["token"].get().strip()
        try:
            cfg.lots = max(0.01, float(self.field_vars["lots"].get() or 0.1))
            cfg.stop_loss = max(0.0, float(self.field_vars["sl"].get() or 0))
            cfg.take_profit = max(0.0, float(self.field_vars["tp"].get() or 0))
            cfg.strategy.arm_p_next_25 = max(0.0, min(1.0, float(self.field_vars["arm"].get() or 0.35)))
            cfg.strategy.spike_p_next_25 = max(0.0, min(1.0, float(self.field_vars["entry"].get() or 0.5)))
            cfg.strategy.spike_timeout = max(1, int(float(self.field_vars["timeout"].get() or 60)))
            cfg.strategy.cooldown_ticks = max(0, int(float(self.field_vars["cool"].get() or 20)))
            cfg.strategy.drift_min_progress = max(0.0, min(1.0, float(self.field_vars["drift"].get() or 0.15)))
            cfg.strategy.max_spike_attempts = max(1, int(float(self.field_vars["attempts"].get() or 1)))
            cfg.risk.max_lots = max(0.0, float(self.field_vars["maxlots"].get() or 0.2))
            cfg.risk.max_trades_per_day = max(1, int(float(self.field_vars["maxtrades"].get() or 40)))
            cfg.risk.max_daily_loss = max(0.0, float(self.field_vars["maxloss"].get() or 200))
            cfg.risk.max_drawdown = max(0.0, float(self.field_vars["maxdd"].get() or 300))
        except ValueError:
            messagebox.showwarning("BoomCrash EA", "Bad number in a field — nothing saved.")
            return False
        try:
            cfg.save(os.path.join(ROOT, "config", "boomcrash.json"))
        except Exception:
            pass
        self._apply_symbol_labels()
        self.log("EA settings saved.", "action")
        return True

    def clear_learned(self) -> None:
        try:
            self.memory.intervals[self.cfg.symbol] = []
            self.memory.save()
            eng = self.engine
            if eng is not None and eng.spec.key == self.cfg.symbol:
                eng.model.intervals = []
            self._update_memory_labels()
            self.log(f"Cleared learned model for {self.cfg.symbol}.", "action")
        except Exception as exc:
            self.log("Could not clear learned data: " + str(exc), "error")

    # ------------------------------------------------------------------ agent
    def start_agent(self) -> None:
        if self.engine is not None:
            return
        if not self.save_settings():
            return
        try:
            spec = resolve(self.cfg.symbol)
        except KeyError as exc:
            messagebox.showerror("BoomCrash EA", str(exc))
            return
        self.spec = spec
        self._stop.clear()
        with self._lock:
            self._history.clear()
            self._spike_marks.clear()
        self._last_point_count = 0
        self.sym_lbl.configure(text=spec.key, fg=BOOM if spec.kind == "boom" else CRASH)
        adapter = DerivAdapter(symbol=spec.key, token=self.cfg.deriv_api_token,
                               app_id=self.cfg.deriv_app_id or None)
        engine = Engine(
            symbol=spec.key,
            adapter=adapter,
            config=EngineConfig(lots=self.cfg.lots, dry_run=False),
            memory=self.memory,
        )
        self.engine = engine
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.conn_lbl.configure(text="● connecting", fg=WARN)
        self._set_signal("connecting…", "Waiting for the first real Deriv tick.", "flat")
        self.log(f"Starting EA on {spec.key} — real Deriv ticks.", "action")

        def _run() -> None:
            last_spikes = 0
            try:
                engine.connect()
                if self.cfg.deriv_api_token:
                    self.log("Authorized — live ticks and orders enabled.", "action")
                else:
                    self.log("No API token — live ticks only, orders disabled.", "action")
                for epoch, price in engine.adapter.ticks(spec.key):
                    if self._stop.is_set():
                        break
                    engine.on_tick(epoch, price)
                    with self._lock:
                        self._history.append((epoch, price, engine.ticks_seen))
                        if engine.detector.spike_count > last_spikes:
                            last_spikes = engine.detector.spike_count
                            self._spike_marks.append(engine.ticks_seen)
            except Exception:
                if not self._stop.is_set():
                    self.log("Engine error: " + traceback.format_exc(limit=1).strip(), "error")
            finally:
                try:
                    engine.adapter.shutdown()
                except Exception:
                    pass
                self._post(lambda eng=engine: self._worker_finished(eng))

        self.worker = threading.Thread(target=_run, daemon=True)
        self.worker.start()

    def _worker_finished(self, engine) -> None:
        if self.engine is engine:
            self.log("Live tick stream ended.", "info")
            self.stop_agent()

    def stop_agent(self) -> None:
        self._stop.set()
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
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.conn_lbl.configure(text="● offline", fg=MUTED)
        self._set_signal("standby", "EA bot stopped.", "flat")
        self.phase_lbl.configure(text="standby", fg=MUTED)
        self._draw_ring(0.0, MUTED)
        self._update_phase_rail("standby")
        self.log("EA bot stopped.", "info")

    def run_backtest(self) -> None:
        if not self.save_settings():
            return
        count = int(self.bt_count.get() or 1500)
        self.bt_status.set(f"Downloading {count} real ticks from Deriv…")
        self.test_btn.configure(state="disabled")
        self.log(f"Downloading {count} real ticks for backtest…", "info")

        def _run() -> None:
            try:
                spec = resolve(self.cfg.symbol)
                rows = fetch_history(spec.key, count=count, app_id=self.cfg.deriv_app_id or None)
                data = [Tick(epoch=e, price=p, index=i + 1) for i, (e, p) in enumerate(rows)]
                res = run_backtest(spec, data, config=BacktestConfig(lots=self.cfg.lots, strategy=self.cfg.strategy), memory=self.memory)
                d = res.to_dict()
                msg = (
                    f"Real ticks {d['ticks']} · spikes {d['spikes']} · trades {d['trades']} · "
                    f"win {d['win_rate'] * 100:.1f}% · P/L {d['total_pnl']} · DD {d['max_drawdown']}"
                )

                def _ok() -> None:
                    for key in ("ticks", "spikes", "trades", "p50", "p90"):
                        self.bt_vars[key].set(str(d.get(key, "—")))
                    self.bt_vars["win"].set(f"{d['win_rate'] * 100:.1f}%")
                    self.bt_vars["pnl"].set(str(d["total_pnl"]))
                    self.bt_vars["dd"].set(str(d["max_drawdown"]))
                    self.bt_status.set(msg)
                    self.log("Backtest done: " + msg, "action")
                    self._update_memory_labels()

                self._post(_ok)
            except Exception as exc:
                self.log("Backtest failed: " + str(exc), "error")
                self._post(lambda msg=str(exc): self.bt_status.set("Backtest failed: " + msg))
            finally:
                self._post(lambda: self.test_btn.configure(state="normal"))

        threading.Thread(target=_run, daemon=True).start()

    # ------------------------------------------------------------------- draw
    def _set_signal(self, text: str, reason: str, side: str) -> None:
        self.signal_var.set(text)
        self.signal_reason_var.set(reason)
        color = BOOM if side == "buy" else CRASH if side == "sell" else MUTED
        bg = "#123324" if side == "buy" else "#361a1f" if side == "sell" else PANEL_2
        self.side_lbl.configure(text=side, fg=color, bg=bg)

    def _update_phase_rail(self, phase: str) -> None:
        for name, lbl in self.phase_steps.items():
            if name == phase:
                lbl.configure(fg=AMBER, bg="#162a4a")
            else:
                lbl.configure(fg=MUTED, bg=WELL)

    def _draw_ring(self, progress: float, color: str) -> None:
        c = self.ring
        c.delete("all")
        cx, cy, r = 165, 160, 122
        c.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#162844", width=12)
        for i in range(12):
            ang = math.radians(i * 30)
            x0 = cx + (r + 18) * math.cos(ang)
            y0 = cy + (r + 18) * math.sin(ang)
            x1 = cx + (r + 25) * math.cos(ang)
            y1 = cy + (r + 25) * math.sin(ang)
            c.create_line(x0, y0, x1, y1, fill="#2a4f7a", width=2)
        sweep = max(0.0, min(1.0, progress)) * 359.9
        if sweep > 0.2:
            c.create_arc(cx - r, cy - r, cx + r, cy + r, start=90, extent=-sweep,
                         style="arc", width=12, outline=color)
        c.create_text(cx, cy - 14, text=getattr(self, "_ring_num", "0"), fill=TEXT, font=(FONT, 42, "bold"))
        c.create_text(cx, cy + 30, text="ticks since last spike", fill=MUTED, font=(FONT, 9))

    def _draw_tape(self) -> None:
        c = self.tape
        w = max(c.winfo_width(), 200)
        h = max(c.winfo_height(), 160)
        c.delete("all")
        with self._lock:
            rows = list(self._history)[-260:]
            marks = list(self._spike_marks)
        pad_l, pad_r, pad_t, pad_b = 56, 18, 18, 28
        if len(rows) < 2:
            for i in range(5):
                y = pad_t + (i / 4) * (h - pad_t - pad_b)
                c.create_line(pad_l, y, w - pad_r, y, fill="#0d1d33")
            c.create_text(w / 2, h / 2, text="waiting for real Deriv ticks…", fill=MUTED, font=(FONT, 11))
            return
        prices = [r[1] for r in rows]
        lo, hi = min(prices), max(prices)
        span = (hi - lo) or 1e-9

        def px(i: int) -> float:
            return pad_l + (i / (len(rows) - 1)) * (w - pad_l - pad_r)

        def py(p: float) -> float:
            return h - pad_b - ((p - lo) / span) * (h - pad_t - pad_b)

        for i in range(5):
            y = pad_t + (i / 4) * (h - pad_t - pad_b)
            c.create_line(pad_l, y, w - pad_r, y, fill="#0d1d33")
            val = hi - (i / 4) * span
            c.create_text(pad_l - 8, y, text=f"{val:.3f}", anchor="e", fill=MUTED, font=(FONT, 8))

        pts: list[float] = []
        for i, row in enumerate(rows):
            pts.extend((px(i), py(row[1])))
        area = pts + [px(len(rows) - 1), h - pad_b, pad_l, h - pad_b]
        c.create_polygon(*area, fill="#0b1d33", outline="")
        c.create_line(*pts, fill=AQUA, width=2, smooth=False)

        active_spec = self.engine.spec if self.engine is not None else self.spec
        up = active_spec is not None and active_spec.kind == "boom"
        first_idx = rows[0][2]
        color = BOOM if up else CRASH
        for mark in marks:
            i = mark - first_idx
            if i < 0 or i >= len(rows):
                continue
            x = px(i)
            y = py(prices[i])
            c.create_line(x, pad_t, x, h - pad_b, fill=color, dash=(3, 5))
            if up:
                c.create_polygon(x, y - 5, x - 7, y - 19, x + 7, y - 19, fill=color, outline="")
            else:
                c.create_polygon(x, y + 5, x - 7, y + 19, x + 7, y + 19, fill=color, outline="")

        last_x, last_y = px(len(rows) - 1), py(prices[-1])
        c.create_oval(last_x - 4, last_y - 4, last_x + 4, last_y + 4, fill=AMBER, outline=AMBER)
        c.create_text(min(last_x + 8, w - pad_r - 12), max(last_y - 12, pad_t + 4),
                      text=f"{prices[-1]:.3f}", anchor="w", fill=TEXT, font=(FONT, 9, "bold"))

    # ---------------------------------------------------------------- refresh
    def _refresh(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass
        eng = self.engine
        if eng is not None and self.spec is not None:
            try:
                st = eng.status()
                cd = st.countdown
                surv = int(cd.get("ticks_since_spike", 0))
                prog = float(cd.get("progress", 0.0))
                phase = str(cd.get("phase", "normal"))
                self._ring_num = str(surv)
                self._draw_ring(prog, PHASE_COLOR.get(phase, AMBER))
                self.phase_lbl.configure(text=phase, fg=PHASE_COLOR.get(phase, MUTED))
                self.stat_vars["expected"].set(str(int(cd.get("expected_remaining", 0))))
                self.stat_vars["p25"].set(f"{(cd.get('p_next_25') or 0) * 100:.1f}%")
                self.stat_vars["p50"].set(f"{(cd.get('p_next_50') or 0) * 100:.1f}%")
                self.stat_vars["spikes"].set(str(cd.get("spike_count", 0)))
                sig = st.signal
                action = sig.get("action", "hold")
                side = sig.get("side", "flat")
                label = action.replace("_", " ")
                if side != "flat":
                    label += f" · {side}"
                self._set_signal(label, sig.get("reason", "—"), side)
                phase_value = sig.get("phase", "drift")
                self._update_phase_rail(phase_value if phase_value in STEP_NAMES else "standby")
                self.conn_lbl.configure(
                    text="● live" if st.connected else "● connecting",
                    fg=BOOM if st.connected else WARN,
                )
                self.tape_vars["last"].set(f"{st.last_price:.3f}" if st.last_price else "—")
                self.tape_vars["count"].set(str(len(self._history)))
                self.tape_vars["mean"].set(str(round(float(cd.get("mean_interval", 0)))))
                self.tape_vars["samples"].set(str(cd.get("model_samples", 0)))
                self._update_memory_labels()
                if len(self._history) != self._last_point_count:
                    self._last_point_count = len(self._history)
                    self._draw_tape()
            except Exception:
                pass
        else:
            self._draw_tape()
        self.after(500, self._refresh)


def main() -> int:
    os.makedirs(os.path.join(ROOT, "config"), exist_ok=True)
    app = App()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
