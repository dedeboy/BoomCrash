#!/usr/bin/env bash
# Build the BoomCrash Android APK (any Linux/ARM64 box, or Termux + proot).
#   ./build-apk.sh          -> debug APK (installs on any phone, 'unknown sources')
#   RELEASE=1 ./build-apk.sh -> signed release APK (needs ci/keystore + passwords)
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"

echo "==> preflight: checking host build tools"
missing=()
for t in gcc make zip unzip autoconf automake libtoolize pkg-config patch; do
  command -v "$t" >/dev/null 2>&1 || missing+=("$t")
done
if [ ${#missing[@]} -gt 0 ]; then
  echo "missing system packages: ${missing[*]}"
  echo "Debian/Ubuntu: sudo apt-get install -y build-essential zlib1g-dev libffi-dev libssl-dev autoconf automake libtool libltdl-dev pkg-config zip unzip cmake gettext"
  exit 1
fi
if ! command -v java >/dev/null 2>&1 && [ -z "${JAVA_HOME:-}" ]; then
  echo "java 17 not found - install openjdk-17-jdk or set JAVA_HOME"
  exit 1
fi

echo "==> staging engine + dependencies into app/_lib"
rm -rf app/_lib
mkdir -p app/_lib
cp -R boomcrash config app/_lib/
"$PY" -m pip install -q -t app/_lib websocket-client 2>/dev/null || true
find app/_lib -name '*.so' -delete
find app/_lib -name '__pycache__' -type d -prune -exec rm -rf {} + 2>/dev/null || true

if ! "$PY" -c "import buildozer" >/dev/null 2>&1; then
  echo "==> installing buildozer"
  "$PY" -m pip install -q buildozer cython==0.29.34
fi

MODE="debug"
TARGET=(android debug)
if [ "${RELEASE:-0}" = "1" ]; then
  KEYSTORE="$(pwd)/ci/keystore/boomcrash.p12"
  if [ ! -f "$KEYSTORE" ]; then
    echo "release keystore missing: ci/keystore/boomcrash.p12"
    echo "build a debug APK instead (unset RELEASE) or place the keystore + export"
    echo "P4A_RELEASE_KEYSTORE_PASSWD / P4A_RELEASE_KEYALIAS_PASSWD"
    exit 1
  fi
  : "${P4A_RELEASE_KEYSTORE_PASSWD:?set P4A_RELEASE_KEYSTORE_PASSWD}"
  : "${P4A_RELEASE_KEYALIAS_PASSWD:?set P4A_RELEASE_KEYALIAS_PASSWD}"
  export P4A_RELEASE_KEYSTORE_PASSWD P4A_RELEASE_KEYALIAS_PASSWD
  export P4A_RELEASE_KEYSTORE="$KEYSTORE"
  export P4A_RELEASE_KEYALIAS="${P4A_RELEASE_KEYALIAS:-boomcrash}"
  MODE="release"
  TARGET=(android release)
fi

echo "==> building $MODE APK (first build downloads the Android SDK/NDK, be patient)"
cd app
"$PY" -m buildozer "${TARGET[@]}"

APK="$(ls -1t bin/*.apk 2>/dev/null | head -1 || true)"
if [ -z "$APK" ]; then
  echo "build failed: no APK produced in app/bin"
  exit 1
fi
echo
echo "==> done: $APK"
echo "Install on your phone (allow 'unknown sources'), then:"
echo "  1. pick a Boom/Crash symbol"
echo "  2. choose adapter: deriv / mt5 in config/boomcrash.json"
echo "  3. Start EA bot - watch the spike countdown"
