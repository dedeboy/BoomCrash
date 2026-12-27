# BoomCrash for macOS

Graphical desktop app (same features as Windows/PC): spike countdown ring,
live tick panel, setup screen, real-data backtests. No terminal needed.

## Install

1. Download `BoomCrash-macOS.dmg` from the GitHub **Release** page.
2. Open the DMG and drag **BoomCrash** into Applications.
3. First launch: right-click -> Open (the app is not notarized with an Apple
   developer certificate yet, Gatekeeper will ask once).

Alternative: `BoomCrash-macOS-unix.tar.gz` contains the bare binary —
extract and run it from anywhere.

## First run
1. **SETUP** panel: paste your Deriv API token (read + trade scopes).
2. Pick symbol (Boom/Crash 300/500/600/1000), lots, stop loss / take profit.
3. **SAVE SETTINGS** -> **START AGENT**.

Real Deriv market data only — no simulator. Spike timing is statistical,
not certain. Test on a demo account first.
