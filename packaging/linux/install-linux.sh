#!/usr/bin/env bash
# Install BoomCrash on Linux (graphical desktop app).
#   tar -xzf BoomCrash-linux-x86_64.tar.gz
#   sudo ./install-linux.sh
set -euo pipefail

if [ "$(id -u)" != "0" ]; then
  echo "run with sudo:  sudo ./install-linux.sh"
  exit 1
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
install -Dm755 "$HERE/usr/bin/BoomCrash" /usr/local/bin/BoomCrash
install -Dm644 "$HERE/usr/share/applications/boomcrash.desktop" /usr/share/applications/boomcrash.desktop

echo "BoomCrash installed. Launch it from your app menu, or run: BoomCrash"
echo "First run: EA setup panel -> paste Deriv API token -> Save EA settings -> Start EA bot."
echo "Real market data only. No simulation. Demo first."
