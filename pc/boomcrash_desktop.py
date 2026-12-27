"""BoomCrash Desktop — Windows/PC version.

A standalone Tkinter app with the full spike-timing agent: real Deriv ticks,
tick countdown ring, pre-spike strategy, settings and real-data backtests.
No terminal needed after installation: double-click BoomCrash.exe.

Build (Windows):  pyinstaller packaging\\windows\\boomcrash.spec
"""
from __future__ import annotations

import os
import sys
import threading
import traceback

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
from boomcrash.countdown import IntervalModel, build_countdown
from boomcrash.engine import Engine, EngineConfig
from boomcrash.memory import Memory
from boomcrash.strategy import PreSpikeStrategy
from boomcrash.symbols import all_symbols, resolve
from boomcrash.ticks import Tick

BG = "#070d1a"
CARD = "#101b30"
CARD2 = "#0c1628"
LINE = "#1d2c4a"
TEXT = "#eaf1ff"
MUTED = "#7d92b8"
ACCENT = "#35c2ff"
BOOM = "#23d18b"
CRASH = "#ff5d5d"
WARN = "#ffb02e"

PHASE_COLOR = {"warmup": MUTED, "normal": ACCENT, "due": WARN, "overdue": CRASH}


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("BoomCrash — Spike Timing Agent")
        self.configure(bg=BG)
        self.geometry("1040x720")
        self.minsize(900, 620)
        self.cfg = AppConfig.load(os.path.join(ROOT, "config", "boomcrash.json"))
        self.memory = Memory.load(os.path.join(ROOT, self.cfg.memory_path))
        self.engine = None
        self.worker = None
        self._stop = threading.Event()
        self.spec = None
        self._build_style()
        self._build_ui()
        self.after(600, self._refresh)

    def _build_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure(".", background=BG, foreground=TEXT, fieldbackground=CARD2, bordercolor=LINE)
        style.configure("TFrame", background=BG)
        style.configure("Card.TFrame", background=CARD)
        style.configure("TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=("Segoe UI", 8))
        style.configure("Card.TLabel", background=CARD, foreground=TEXT)
        style.configure("Big.TLabel", background=CARD, foreground=TEXT, font=("Segoe UI", 22, "bold"))
        style.configure("Title.TLabel", background=BG, foreground=TEXT, font=("Segoe UI", 14, "bold"))
        style.configure("TButton", background=CARD, foreground=TEXT, bordercolor=LINE, font=("Segoe UI", 10, "bold"))
        style.map("TButton", background=[("active", LINE)])
        style.configure("Start.TButton", background=ACCENT, foreground="#04121c")
        style.configure("Stop.TButton", background=CRASH, foreground="#ffffff")
        style.configure("TEntry", insertcolor=TEXT)
        style.configure("TCombobox", fieldbackground=CARD2, background=CARD2, foreground=TEXT)

    def _card(self, parent, title: str) -> tk.Frame:
        frame = tk.Frame(parent, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        tk.Label(frame, text=title.upper(), bg=CARD, fg=MUTED, font=("Segoe UI", 8, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
        return frame

    def _build_ui(self) -> None:
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(top, text="BOOM/CRASH SPIKE AGENT", bg=BG, fg=TEXT, font=("Segoe UI", 15, "bold")).pack(side="left")
        self.conn_lbl = tk.Label(top, text="● offline", bg=BG, fg=MUTED, font=("Segoe UI", 10, "bold"))
        self.conn_lbl.pack(side="right")
        self.sym_lbl = tk.Label(top, text="BOOM1000", bg=BG, fg=BOOM, font=("Segoe UI", 11, "bold"))
        self.sym_lbl.pack(side="right", padx=14)

        body = tk.Frame(self, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=6)

        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True)

        ring_card = self._card(left, "Spike countdown")
        ring_card.pack(fill="x", pady=(0, 10))
        self.ring = tk.Canvas(ring_card, width=260, height=260, bg=CARD, highlightthickness=0)
        self.ring.pack(pady=8)
        self.ring_text = self.ring.create_text(130, 122, text="0", fill=TEXT, font=("Segoe UI", 34, "bold"))
        self.ring_cap = self.ring.create_text(130, 158, text="TICKS SINCE SPIKE", fill=MUTED, font=("Segoe UI", 8, "bold"))
        self.phase_lbl = tk.Label(ring_card, text="STANDBY", bg=CARD, fg=MUTED, font=("Segoe UI", 11, "bold"))
        self.phase_lbl.pack(pady=(0, 12))

        grid = tk.Frame(left, bg=BG)
        grid.pack(fill="x", pady=(0, 10))
        self.stat_vars = {}
        for i, key in enumerate(("EXPECTED TICKS LEFT", "P(SPIKE NEXT 25)", "P(SPIKE NEXT 50)", "SPIKES SEEN", "SIGNAL", "LAST PRICE")):
            card = self._card(grid, key)
            card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=4, pady=4)
            var = tk.StringVar(value="—")
            tk.Label(card, textvariable=var, bg=CARD, fg=TEXT, font=("Segoe UI", 13, "bold")).pack(anchor="w", padx=12, pady=(2, 12))
            self.stat_vars[key] = var
        grid.columnconfigure(0, weight=1)
        grid.columnconfigure(1, weight=1)

        btns = tk.Frame(left, bg=BG)
        btns.pack(fill="x")
        self.start_btn = ttk.Button(btns, text="START AGENT", style="Start.TButton", command=self.start_agent)
        self.start_btn.pack(side="left", expand=True, fill="x", padx=(0, 6))
        self.stop_btn = ttk.Button(btns, text="STOP", style="Stop.TButton", command=self.stop_agent, state="disabled")
        self.stop_btn.pack(side="left", expand=True, fill="x", padx=6)
        self.test_btn = ttk.Button(btns, text="TEST ON REAL DATA", command=self.run_backtest)
        self.test_btn.pack(side="left", expand=True, fill="x", padx=(6, 0))
        self.result_lbl = tk.Label(left, text="Real Deriv data · no simulator · spike timing is statistical, not certain.", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left")
        self.result_lbl.pack(fill="x", pady=8)
        self.log_lbl = tk.Label(left, text="Configure your account on the right, then press START.", bg=BG, fg=MUTED, font=("Segoe UI", 9), anchor="w", justify="left")
        self.log_lbl.pack(fill="x")

        right = tk.Frame(body, bg=BG, width=330)
        right.pack(side="right", fill="y", padx=(12, 0))
        form = self._card(right, "Setup")
        form.pack(fill="both", expand=True)

        self.fields = {}

        def add_field(key, label, value, show=None):
            tk.Label(form, text=label.upper(), bg=CARD, fg=MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=12, pady=(8, 0))
            entry = tk.Entry(form, bg=CARD2, fg=TEXT, insertbackground=TEXT, relief="flat", font=("Segoe UI", 10), show=show or "")
            entry.insert(0, str(value))
            entry.pack(fill="x", padx=12, pady=4, ipady=5)
            self.fields[key] = entry

        tk.Label(form, text="SYMBOL", bg=CARD, fg=MUTED, font=("Segoe UI", 7, "bold")).pack(anchor="w", padx=12, pady=(10, 0))
        keys = [s.key for s in all_symbols()]
        self.symbol_cb = ttk.Combobox(form, values=keys, state="readonly", font=("Segoe UI", 10))
        self.symbol_cb.set(self.cfg.symbol if self.cfg.symbol in keys else keys[0])
        self.symbol_cb.pack(fill="x", padx=12, pady=4, ipady=5)

        add_field("token", "Deriv API token (read + trade)", self.cfg.deriv_api_token, show="*")
        add_field("lots", "Lots", self.cfg.lots)
        add_field("sl", "Stop loss (points)", self.cfg.stop_loss)
        add_field("tp", "Take profit (points)", self.cfg.take_profit)
        add_field("arm", "Arm at P(next 25)", self.cfg.strategy.arm_p_next_25)
        add_field("entry", "Spike entry P(next 25)", self.cfg.strategy.spike_p_next_25)
        add_field("timeout", "Spike timeout (ticks)", self.cfg.strategy.spike_timeout)
        add_field("cool", "Cooldown (ticks)", self.cfg.strategy.cooldown_ticks)
        add_field("drift", "Drift min progress", self.cfg.strategy.drift_min_progress)
        add_field("maxlots", "Risk: max lots", self.cfg.risk.max_lots)
        add_field("maxtrades", "Risk: max trades / day", self.cfg.risk.max_trades_per_day)
        add_field("maxloss", "Risk: max daily loss", self.cfg.risk.max_daily_loss)

        save_btn = ttk.Button(form, text="SAVE SETTINGS", command=self.save_settings)
        save_btn.pack(fill="x", padx=12, pady=12, ipady=6)

    def log(self, msg: str) -> None:
        def _do() -> None:
            self.result_lbl.configure(text=msg)

        self.after(0, _do)

    def save_settings(self) -> None:
        cfg = self.cfg
        cfg.symbol = self.symbol_cb.get()
        cfg.deriv_api_token = self.fields["token"].get().strip()
        try:
            cfg.lots = float(self.fields["lots"].get() or 0.1)
            cfg.stop_loss = float(self.fields["sl"].get() or 0)
            cfg.take_profit = float(self.fields["tp"].get() or 0)
            cfg.strategy.arm_p_next_25 = float(self.fields["arm"].get() or 0.35)
            cfg.strategy.spike_p_next_25 = float(self.fields["entry"].get() or 0.5)
            cfg.strategy.spike_timeout = int(float(self.fields["timeout"].get() or 60))
            cfg.strategy.cooldown_ticks = int(float(self.fields["cool"].get() or 20))
            cfg.strategy.drift_min_progress = float(self.fields["drift"].get() or 0.15)
            cfg.risk.max_lots = float(self.fields["maxlots"].get() or 0.2)
            cfg.risk.max_trades_per_day = int(float(self.fields["maxtrades"].get() or 40))
            cfg.risk.max_daily_loss = float(self.fields["maxloss"].get() or 200)
        except ValueError:
            messagebox.showwarning("BoomCrash", "Bad number in a field — nothing saved.")
            return
        try:
            cfg.save(os.path.join(ROOT, "config", "boomcrash.json"))
        except Exception:
            pass
        self.log("Settings saved.")

    def start_agent(self) -> None:
        if self.engine:
            return
        self.save_settings()
        try:
            self.spec = resolve(self.cfg.symbol)
        except KeyError as exc:
            messagebox.showerror("BoomCrash", str(exc))
            return
        self._stop.clear()
        self.sym_lbl.configure(text=self.spec.key, fg=BOOM if self.spec.kind == "boom" else CRASH)
        adapter = DerivAdapter(symbol=self.spec.key, token=self.cfg.deriv_api_token, app_id=self.cfg.deriv_app_id or None)
        self.engine = Engine(
            symbol=self.spec.key,
            adapter=adapter,
            config=EngineConfig(lots=self.cfg.lots, dry_run=False),
            memory=self.memory,
        )
        self.start_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        self.conn_lbl.configure(text="● connecting", fg=WARN)
        self.log(f"Starting on {self.spec.key} — real Deriv ticks…")

        def _run() -> None:
            try:
                self.engine.connect()
                if self.cfg.deriv_api_token:
                    self.log("Authorized — live ticks and orders enabled.")
                else:
                    self.log("No API token — live ticks only, orders disabled.")
                for epoch, price in self.engine.adapter.ticks(self.cfg.symbol):
                    if self._stop.is_set():
                        break
                    self.engine.on_tick(epoch, price)
            except Exception:
                self.log("Engine error: " + traceback.format_exc(limit=1))
            finally:
                try:
                    self.engine.adapter.shutdown()
                except Exception:
                    pass

        self.worker = threading.Thread(target=_run, daemon=True)
        self.worker.start()

    def stop_agent(self) -> None:
        self._stop.set()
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
        self.start_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self.conn_lbl.configure(text="● offline", fg=MUTED)
        self.log("Agent stopped.")

    def run_backtest(self) -> None:
        self.save_settings()
        self.log("Downloading real ticks from Deriv…")
        self.test_btn.configure(state="disabled")

        def _run() -> None:
            try:
                spec = resolve(self.cfg.symbol)
                rows = fetch_history(spec.key, count=1500, app_id=self.cfg.deriv_app_id or None)
                data = [Tick(epoch=e, price=p, index=i + 1) for i, (e, p) in enumerate(rows)]
                res = run_backtest(spec, data, config=BacktestConfig(lots=self.cfg.lots), memory=self.memory)
                d = res.to_dict()
                self.log(
                    f"Real ticks {d['ticks']} · spikes {d['spikes']} · trades {d['trades']} · "
                    f"win {d['win_rate'] * 100:.1f}% · P/L {d['total_pnl']} · DD {d['max_drawdown']}"
                )
            except Exception as exc:
                self.log("Backtest failed: " + str(exc))
            finally:
                self.after(0, lambda: self.test_btn.configure(state="normal"))

        threading.Thread(target=_run, daemon=True).start()

    def _draw_ring(self, progress: float, color: str) -> None:
        self.ring.delete("arc")
        self.ring.create_arc(35, 35, 225, 225, start=90, extent=-359.9, style="arc", width=13, outline="#1a2744", tags="arc")
        sweep = max(0.0, min(1.0, progress)) * 359.9
        if sweep > 0.2:
            self.ring.create_arc(35, 35, 225, 225, start=90, extent=-sweep, style="arc", width=13, outline=color, tags="arc")

    def _refresh(self) -> None:
        eng = self.engine
        if eng is not None and self.spec is not None:
            try:
                st = eng.status()
                cd = st.countdown
                surv = int(cd.get("ticks_since_spike", 0))
                prog = float(cd.get("progress", 0.0))
                phase = str(cd.get("phase", "normal"))
                self.ring.itemconfigure(self.ring_text, text=str(surv))
                self._draw_ring(prog, PHASE_COLOR.get(phase, ACCENT))
                self.phase_lbl.configure(text=phase.upper(), fg=PHASE_COLOR.get(phase, MUTED))
                self.stat_vars["EXPECTED TICKS LEFT"].set(str(int(cd.get("expected_remaining", 0))))
                self.stat_vars["P(SPIKE NEXT 25)"].set(f"{(cd.get('p_next_25') or 0) * 100:.1f}%")
                self.stat_vars["P(SPIKE NEXT 50)"].set(f"{(cd.get('p_next_50') or 0) * 100:.1f}%")
                self.stat_vars["SPIKES SEEN"].set(str(cd.get("spike_count", 0)))
                sig = st.signal
                self.stat_vars["SIGNAL"].set(f"{sig.get('action', 'hold')}/{sig.get('side', 'flat')}")
                self.conn_lbl.configure(text="● live", fg=BOOM)
            except Exception:
                pass
        else:
            self._draw_ring(0.0, ACCENT)
        self.after(600, self._refresh)


def main() -> int:
    os.makedirs(os.path.join(ROOT, "config"), exist_ok=True)
    app = App()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
