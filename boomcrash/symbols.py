"""Boom / Crash symbol registry (Deriv synthetic indices and MT5 aliases)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class SymbolSpec:
    key: str
    label: str
    kind: str  # "boom" | "crash"
    mean_interval: int  # average ticks between spikes
    deriv_code: str
    mt5_aliases: tuple[str, ...] = field(default_factory=tuple)
    digits: int = 3
    spike_dir: int = 0  # +1 boom (up spikes), -1 crash (down spikes)

    def __post_init__(self) -> None:
        object.__setattr__(self, "spike_dir", 1 if self.kind == "boom" else -1)

    @property
    def drift_dir(self) -> int:
        return -self.spike_dir


SYMBOLS: dict[str, SymbolSpec] = {}


def _reg(spec: SymbolSpec) -> None:
    SYMBOLS[spec.key] = spec


for _k, _n in (("BOOM", 300), ("BOOM", 500), ("BOOM", 600), ("BOOM", 1000)):
    _reg(
        SymbolSpec(
            key=f"{_k}{_n}",
            label=f"{_k.title()} {_n}",
            kind="boom",
            mean_interval=_n,
            deriv_code=f"{_k}{_n}",
            mt5_aliases=(f"{_k}{_n} Index", f"{_k.title()} {_n} Index", f"{_k}{_n}"),
        )
    )
for _k, _n in (("CRASH", 300), ("CRASH", 500), ("CRASH", 600), ("CRASH", 1000)):
    _reg(
        SymbolSpec(
            key=f"{_k}{_n}",
            label=f"{_k.title()} {_n}",
            kind="crash",
            mean_interval=_n,
            deriv_code=f"{_k}{_n}",
            mt5_aliases=(f"{_k}{_n} Index", f"{_k.title()} {_n} Index", f"{_k}{_n}"),
        )
    )


def resolve(name: str) -> SymbolSpec:
    raw = name.strip().upper().replace(" ", "").replace("_", "").replace("-", "")
    if raw in SYMBOLS:
        return SYMBOLS[raw]
    for spec in SYMBOLS.values():
        aliases = {a.upper().replace(" ", "").replace("_", "") for a in spec.mt5_aliases}
        aliases |= {spec.deriv_code.upper(), spec.label.upper().replace(" ", "")}
        if raw in aliases:
            return spec
    raise KeyError(f"unknown Boom/Crash symbol: {name!r} (try one of {', '.join(SYMBOLS)})")


def all_symbols() -> list[SymbolSpec]:
    return list(SYMBOLS.values())
