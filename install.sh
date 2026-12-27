#!/usr/bin/env bash
# Install the BoomCrash terminal agent (Linux / macOS / Termux).
#   ./install.sh          # engine + CLI in ./.venv
#   ./install.sh --dev    # + test tools
#   ./install.sh --user   # install into the user site-packages instead of a venv
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"
MODE="${1:-}"

if [ "$MODE" = "--user" ]; then
  "$PY" -m pip install --user -e .
  BIN="$("$PY" -c 'import site,os;print(os.path.join(site.USER_BASE,"bin"))')"
else
  if [ ! -d .venv ]; then
    "$PY" -m venv .venv
  fi
  # shellcheck disable=SC1091
  source .venv/bin/activate
  "$PY" -m pip install -q --upgrade pip
  "$PY" -m pip install -q -e .
  BIN="$(pwd)/.venv/bin"
fi

if [ "$MODE" = "--dev" ]; then
  "$PY" -m pip install -q -e ".[dev]"
fi

mkdir -p config data

echo
echo "boomcrash installed -> $BIN/boomcrash"
echo
echo "Next steps:"
echo "  export PATH=\"$BIN:\$PATH\""
echo "  export DERIV_API_TOKEN=...        # Deriv -> API token (read + trade)"
echo "  boomcrash fetch --symbol BOOM1000 --count 5000 --out data/BOOM1000.csv"
echo "  boomcrash learn --ticks data/BOOM1000.csv"
echo "  boomcrash run --symbol BOOM1000"
echo "  boomcrash serve --port 8899"
echo
echo "No simulation / paper trading: all market data is real (Deriv or MT5)."
