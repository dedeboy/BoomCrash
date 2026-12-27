"""iOS entry point: reuses the Kivy UI from the Android app.

Build with kivy-ios on macOS (see ios/README.md). Apple does not allow direct
install from GitHub: ship through TestFlight or sideload with AltStore/SideStore.
"""
from __future__ import annotations

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, os.path.join(ROOT, "app"), os.path.join(HERE, "_lib")):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

from main import BoomCrashApp  # type: ignore  (app/main.py)

if __name__ == "__main__":
    BoomCrashApp().run()
