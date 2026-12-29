# BoomCrash — Boom / Crash spike-timing trading agent

Counts ticks on Boom and Crash synthetic indices, estimates **how many ticks are
likely left before the next spike**, closes the drift trade just before the
expected spike and opens in the spike direction.

## What’s new in v1.3.0

* **Rebuilt the EA trading terminal UI** across the installable web app (`pwa/`):
  desktop-style workstation layout with a sidebar workspace, top status bar
  (symbol, live equity, connection), spike countdown dial with model threshold
  markers, live telemetry grid, risk & execution meters, account/feed panel and
  an EA journal.
* **New Market tape** chart: axes and UTC time labels, spike triangles and
  dashed markers, last-price tag, session high/low/range and live tick rate.
* **Rebuilt Strategy tester and EA setup**: grouped settings panels with
  strategy presets (Conservative / Balanced / Aggressive), token show/hide,
  sample-trades table, cleaner result tiles and a dedicated save bar.
* **Refreshed identity**: redesigned EA robot terminal launcher icon, slate-navy
  terminal palette, tabular monospace market data, focus-visible states and
  reduced-motion support.
* Android signing remains stable from v1.2.1 onward (older v1.0–v1.2.0 APKs used
  ephemeral CI debug keys, so uninstall those once before installing v1.3.0).

**Fixes carried from v1.2.1 and earlier:** broker/order and position errors are
contained instead of stopping the engine; the phone app auto-reconnects the
Deriv tick stream with backoff; Android TLS loads the bundled `certifi` CA
store; Android Kivy startup crash (`make_label` duplicate `valign`), causal
backtests, PWA live interval learning, stream shutdown, server token redaction
and MT5 tick de-duplication.

**Real market data only. No paper trading, no simulator.** Every tick comes from
Deriv (live WebSocket + `ticks_history`) or from your MT5 account through the
bridge. Backtests replay real downloaded ticks.

**Install and use — nothing else to run.** Every version is a **graphical app**
with the same visual dashboard (countdown ring, charts, setup screens):

| Deliverable | What | After install |
|---|---|---|
| `BoomCrash.exe` (release asset) | **Windows** desktop app | double-click — standalone |
| `BoomCrash-macOS.dmg` (release asset) | **macOS** desktop app | drag to Applications — standalone |
| `BoomCrash-linux-x86_64.tar.gz` (release asset) | **Linux** desktop app | `sudo ./install-linux.sh` — standalone |
| `boomcrash-pwa.zip` / `pwa/` | **iOS + Android** web app | Add to Home Screen — standalone |
| `app/` + APK (release asset) | **Android** native app | tap the icon — standalone |
| `ios/` | native iOS project files (optional) | TestFlight/AltStore install |
| `boomcrash` CLI | terminal version | optional, for servers/power users |
| `bridge/mt5_bridge.py` | real MT5 account adapter | only if you trade via MT5 |
| `ea/BoomCrashAgent.mq5` | MQL5 EA with the same tick-count logic | attach to an MT5 chart |

No profitability is promised. Spike timing is **statistical, not certain** — see
"How the spike model works". Test on a demo account first.

---

## The phone app (start here)

1. **Install**
   * **Android**: install the APK from the GitHub Actions artifact (or build
     `./build-apk.sh`), or open the web app link below.
   * **iPhone**: Safari → open the web app → Share → **Add to Home Screen**.
   * The web app is a real app: ring countdown, live tick chart, Strategy tester
     (real-data backtests) and EA setup for everything.
2. **Open EA setup** inside the app:
   * pick your symbol (Boom/Crash 300/500/600/1000)
   * paste your **Deriv API token** (Settings → API token, `read` + `trade`)
   * set lots, stop loss / take profit
   * tune the spike strategy (arm threshold, spike timeout, cooldown, drift)
   * set risk limits (max lots, max trades/day, max daily loss)
   * **Save EA settings**
3. **Press Start EA bot** on the dashboard. It streams **real Deriv ticks**, counts
   them, shows the spike countdown ring, and trades the pre-spike strategy.

To install the web app you can host the `pwa/` folder anywhere (GitHub Pages
works) or run `boomcrash serve` once from a PC — after "Add to Home Screen" the
app keeps working on its own (the engine runs in the phone; only the market
data connection is live).

---

## Desktop apps (Windows, macOS, Linux)

All three are the **same graphical app** — countdown ring, live panel, setup
screens, real-data backtests. Download from the GitHub **Releases** page:

* **Windows** — `BoomCrash.exe`, double-click, done. Or
  `BoomCrash-windows-portable.zip` + `install.bat` for Desktop/Start-menu
  shortcuts (`packaging/windows/README.md`).
* **macOS** — `BoomCrash-macOS.dmg`, drag BoomCrash into Applications
  (`packaging/macos/README.md`).
* **Linux** — `BoomCrash-linux-x86_64.tar.gz`, then
  `sudo ./install-linux.sh` (adds the app-menu entry).

First run on every platform: **EA setup** panel → paste Deriv API token →
**Save EA settings** → **Start EA bot**.

---

## How the spike model works

* On **Boom** the price ticks down in small steps and spikes **up**. On **Crash**
  it ticks up in small steps and spikes **down**. The name (`Boom 1000`,
  `Crash 500`, ...) is the *average* number of ticks between spikes.
* The agent detects spikes adaptively (a tick move far outside the recent tick
  scale) and records the **interval** between them.
* From those intervals it estimates:
  * `ticks since spike` — the live counter
  * `expected ticks left` — mean residual life of the interval distribution
  * `P(spike next 10/25/50 ticks)` — probability window
  * `phase` — `warmup` → `normal` → `due` → `overdue`
* Until enough real intervals are learned (≥ 12), it falls back to a geometric
  prior with the symbol's nominal interval.
* Counting ticks does **not** give a clock. Spikes are pseudorandom; the model
  gives you a probability window, and the strategy only takes one spike-side
  attempt per cycle so a late spike cannot bleed repeated entries.

### The pre-spike strategy

1. **drift** — ride the small ticks against the spike (Boom: sell, Crash: buy)
2. **armed** — when the spike window opens, close the drift trade (protection)
3. **spike** — open toward the spike (Boom: buy, Crash: sell) to catch it
4. **cool** — if the spike fires, take it; if the window passes, stand down and
   wait for the next cycle (one attempt per cycle)

A risk guardian (max lots, max trades/day, daily loss + drawdown latches) sits
in front and can block any entry.

---

## 1. Terminal version (anyone can clone and install)

```bash
git clone <this-repo>
cd boom_crash
./install.sh                 # installs the `boomcrash` command
export DERIV_API_TOKEN=...   # Deriv -> API token with read + trade scope
```

Real tick history (backdating):

```bash
boomcrash fetch --symbol BOOM1000 --count 5000 --out data/BOOM1000.csv
boomcrash learn --symbol BOOM1000 --ticks data/BOOM1000.csv   # learn real intervals
boomcrash backtest --symbol BOOM1000 --ticks data/BOOM1000.csv
```

Live agent on real ticks (terminal dashboard):

```bash
boomcrash run --symbol BOOM1000            # live orders (needs DERIV_API_TOKEN)
boomcrash run --symbol CRASH500 --dry-run  # real ticks, orders skipped
boomcrash countdown --symbol BOOM1000 --since 450
boomcrash symbols
boomcrash config --set lots=0.05 adapter=deriv
```

Phone web app (works on iOS Safari and Android):

```bash
boomcrash serve --port 8899
# on your phone: http://<your-pc-ip>:8899  ->  Add to Home Screen
```

Supported symbols: Boom/Crash `300`, `500`, `600`, `1000` (Deriv codes
`BOOM1000` etc., MT5 aliases like `Boom 1000 Index` resolve automatically).

---

## 2. Connect your accounts

### Deriv (real ticks + real orders, no PC needed)

1. Deriv account -> **Settings -> API token** -> create a token with
   **read** + **trade** scope.
2. `export DERIV_API_TOKEN=...` (or put it in `config/boomcrash.json`).
3. Tick streaming and history work without a token; **orders require it**.

### MetaTrader 5 (real MT5 account, Windows)

MT5's Python API only runs on Windows, so the bridge runs there:

```powershell
pip install MetaTrader5
python bridge\mt5_bridge.py --login 12345678 --password secret --server "Deriv-Server-01" --token CHANGE_ME
```

Then point the agent at it: `boomcrash config --set adapter=mt5 mt5_bridge_url=http://<windows-ip>:8787 mt5_bridge_token=CHANGE_ME`

Always set `--token` when the bridge is reachable from a network. Put it behind
TLS (reverse tunnel / HTTPS proxy) for remote access.

### Native MQL5 EA (runs inside MT5)

Copy `ea/BoomCrashAgent.mq5` into `MQL5/Experts`, compile, attach to a Boom or
Crash chart. It shows the same tick counter / countdown panel and can trade the
same pre-spike logic (`Mode: Monitor only` / `Full strategy`).

---

## 3. Android APK

```bash
./build-apk.sh            # debug APK -> app/bin/*.apk
# or push to GitHub and download the artifact from the build-apk workflow
```

The APK embeds the engine, so the agent runs **on the phone** against real Deriv
ticks. Install with "unknown sources" allowed.

---

## 4. iOS

Apple does not allow installing iOS apps straight from GitHub like an APK.
Two real options:

* **Web app (recommended, no Mac)** — the `pwa/` app is a full standalone app
  (engine included, talks straight to Deriv from the phone). Open it once in
  Safari -> Share -> **Add to Home Screen**. From then on it runs from its own
  icon with no server and no PC.
* **Native build** — `ios/README.md` has the Xcode/kivy-ios steps; install via
  TestFlight or AltStore/SideStore.

---

## Project layout

```
boomcrash/           engine: symbols, ticks, spike detection, countdown model,
                     pre-spike strategy, risk guardian, backtester, memory
boomcrash/adapters/  deriv.py (real WS ticks/history/orders), mt5bridge.py
boomcrash/wsclient.py  zero-dependency WebSocket client (RFC 6455)
bridge/mt5_bridge.py   Windows-side MetaTrader 5 bridge
ea/BoomCrashAgent.mq5  MQL5 expert advisor
app/                   Android client (Kivy) + buildozer.spec
pwa/                   installable web app (iOS + Android)
ios/                   native iOS build files
tests/                 unit tests (deterministic fixtures + optional real CSV)
```

### Tests

```bash
python3 -m unittest tests.test_core -v
node tests/test_engine_js.js
node tests/test_pwa_dom.js
python3 tests/test_kivy_startup.py
```

Unit tests use fixed tick fixtures (not a market simulator). To validate the
whole pipeline on **real** data, export ticks and drop them in:

```bash
boomcrash fetch --symbol BOOM1000 --count 5000 --out tests/fixtures/real_ticks.csv
python3 -m unittest tests.test_core -v     # the real-data test runs instead of skipping
```

---

## Honesty notes

* **No win rate is claimed.** Backtest results on past ticks do not predict
  future fills; slippage and spread on live accounts matter.
* The spike process is pseudorandom with a target average interval. The
  countdown is a probability window, not a promise that "spike comes in 40 ticks".
* One spike-side attempt per inter-spike cycle caps the damage of a late spike.
* The risk guardian limits are there because the strategy can lose; raise them
  only deliberately (`boomcrash config --set ...`).
* Never risk money you cannot afford to lose. Demo first.
