"""Config loading: JSON file + environment overrides."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .risk import RiskConfig
from .strategy import StrategyConfig

def _default_path() -> Path:
    env = os.environ.get("BOOMCRASH_CONFIG")
    if env:
        return Path(env)
    candidates = [
        Path.cwd() / "config" / "boomcrash.json",
        Path(__file__).resolve().parent.parent / "config" / "boomcrash.json",
    ]
    import sys

    for entry in sys.path:
        if not entry:
            continue
        candidates.append(Path(entry) / "config" / "boomcrash.json")
    for candidate in candidates:
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            continue
    return candidates[0]


DEFAULT_PATH = _default_path()


@dataclass
class AppConfig:
    symbol: str = "BOOM1000"
    adapter: str = "deriv"
    lots: float = 0.10
    stop_loss: float = 0.0
    take_profit: float = 0.0
    dry_run: bool = False
    memory_path: str = "config/memory.json"
    deriv_app_id: str = ""
    deriv_api_token: str = ""
    mt5_bridge_url: str = "http://127.0.0.1:8787"
    mt5_bridge_token: str = ""
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)

    def to_dict(self) -> dict:
        return asdict(self)

    def to_public_dict(self) -> dict:
        data = asdict(self)
        for key in ("deriv_api_token", "mt5_bridge_token"):
            if data.get(key):
                data[key] = "***"
        return data

    @classmethod
    def load(cls, path: str | Path | None = None) -> "AppConfig":
        p = Path(path) if path else DEFAULT_PATH
        data: dict = {}
        if p.exists():
            try:
                loaded = json.loads(p.read_text() or "{}")
                if isinstance(loaded, dict):
                    data = loaded
            except (json.JSONDecodeError, OSError, UnicodeError):
                data = {}
        strat_data = data.pop("strategy", {}) if isinstance(data.get("strategy", {}), dict) else {}
        risk_data = data.pop("risk", {}) if isinstance(data.get("risk", {}), dict) else {}
        strat_known = set(StrategyConfig.__dataclass_fields__)
        risk_known = set(RiskConfig.__dataclass_fields__)
        strat = StrategyConfig(**{k: v for k, v in strat_data.items() if k in strat_known})
        risk = RiskConfig(**{k: v for k, v in risk_data.items() if k in risk_known})
        known = {f for f in cls.__dataclass_fields__ if f not in ("strategy", "risk")}
        filtered = {k: v for k, v in data.items() if k in known}
        cfg = cls(strategy=strat, risk=risk, **filtered)
        env_map = {
            "BOOMCRASH_SYMBOL": "symbol",
            "BOOMCRASH_ADAPTER": "adapter",
            "DERIV_API_TOKEN": "deriv_api_token",
            "DERIV_APP_ID": "deriv_app_id",
            "MT5_BRIDGE_URL": "mt5_bridge_url",
            "MT5_BRIDGE_TOKEN": "mt5_bridge_token",
        }
        for env, attr in env_map.items():
            if os.environ.get(env):
                setattr(cfg, attr, os.environ[env])
        return cfg

    def save(self, path: str | Path | None = None) -> None:
        p = Path(path) if path else DEFAULT_PATH
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), indent=2))
