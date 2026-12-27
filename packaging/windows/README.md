# BoomCrash for Windows (PC)

Standalone desktop app — real Deriv market data, spike countdown, pre-spike
strategy. **No terminal needed after installation.**

## Install (two ways)

### A. BoomCrash.exe (recommended)
Download `BoomCrash.exe` from the GitHub **Release** page, put it in any folder,
double-click. That is it — Python is not required.

### B. Portable / from source
1. Download `BoomCrash-windows-portable.zip` and extract it.
2. Install [Python 3](https://www.python.org/downloads/) (tick "Add to PATH").
3. Double-click `install.bat` inside `packaging\windows\`.
4. Open **BoomCrash** from the Desktop or Start menu.

## First run
1. **SETUP** panel on the right: paste your Deriv API token
   (Deriv → Settings → API token, scopes `read` + `trade`).
2. Pick your symbol (Boom/Crash 300/500/600/1000), lots, stop loss / take profit.
3. Tune the spike strategy and risk limits if you want.
4. **SAVE SETTINGS** → **START AGENT**.

The ring shows ticks since the last spike and the countdown estimate. Use
**TEST ON REAL DATA** to backtest the strategy on real Deriv ticks.

No simulator is included — every tick is real market data. Spike timing is
statistical, not certain. Test on a demo account first.
