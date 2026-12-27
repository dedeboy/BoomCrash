"""Boom/Crash spike-timing trading agent."""
from .symbols import SymbolSpec, all_symbols, resolve
from .ticks import Tick, TickBuffer, load_csv, save_csv
from .spike import SpikeDetector, detect_intervals
from .countdown import IntervalModel, Countdown, build_countdown
from .strategy import PreSpikeStrategy, StrategyConfig, Phase, Action, Signal
from .risk import RiskGuardian, RiskConfig
from .memory import Memory
from .backtest import BacktestResult, run_backtest
from .engine import Engine, EngineConfig
from .config import AppConfig

__version__ = "1.2.1"

__all__ = [
    "SymbolSpec",
    "all_symbols",
    "resolve",
    "Tick",
    "TickBuffer",
    "load_csv",
    "save_csv",
    "SpikeDetector",
    "detect_intervals",
    "IntervalModel",
    "Countdown",
    "build_countdown",
    "PreSpikeStrategy",
    "StrategyConfig",
    "Phase",
    "Action",
    "Signal",
    "RiskGuardian",
    "RiskConfig",
    "Memory",
    "BacktestResult",
    "run_backtest",
    "Engine",
    "EngineConfig",
    "AppConfig",
    "__version__",
]
