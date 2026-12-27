from .base import Adapter, OrderResult, Position

__all__ = ["Adapter", "OrderResult", "Position", "load_adapter"]


def load_adapter(kind: str, symbol: str, **kwargs) -> Adapter:
    kind = (kind or "deriv").lower()
    if kind == "deriv":
        from .deriv import DerivAdapter

        return DerivAdapter(symbol=symbol, **kwargs)
    if kind in ("mt5", "mt5bridge", "bridge"):
        from .mt5bridge import MT5BridgeAdapter

        return MT5BridgeAdapter(symbol=symbol, **kwargs)
    raise ValueError(f"unknown adapter kind: {kind!r} (use 'deriv' or 'mt5')")
