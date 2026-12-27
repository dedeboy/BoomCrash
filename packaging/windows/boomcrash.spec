# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for the BoomCrash Windows desktop app.
# Build on Windows:  pyinstaller packaging\\windows\\boomcrash.spec
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))

a = Analysis(
    [os.path.join(ROOT, "pc", "boomcrash_desktop.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[(os.path.join(ROOT, "config", "boomcrash.json"), "config")],
    hiddenimports=[
        "boomcrash",
        "boomcrash.adapters",
        "boomcrash.adapters.base",
        "boomcrash.adapters.deriv",
        "boomcrash.adapters.mt5bridge",
        "boomcrash.wsclient",
        "boomcrash.engine",
        "boomcrash.strategy",
        "boomcrash.spike",
        "boomcrash.countdown",
        "boomcrash.backtest",
        "boomcrash.memory",
        "boomcrash.risk",
        "boomcrash.ticks",
        "boomcrash.symbols",
        "boomcrash.config",
        "boomcrash.cli",
    ],
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter.test", "pydoc_data"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="BoomCrash",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    icon=None,
)
