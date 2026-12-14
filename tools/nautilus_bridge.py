"""Event-driven engine bridge powered by NautilusTrader."""

from __future__ import annotations

from typing import Any, Dict

import nautilus_trader
from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
from nautilus_trader.model.identifiers import TraderId


def run_nautilus_smoke() -> Dict[str, Any]:
    """Instantiate a real NautilusTrader BacktestEngine to verify runtime readiness."""
    config = BacktestEngineConfig(trader_id=TraderId("CRYPTOBOT-001"))
    engine = BacktestEngine(config=config)
    try:
        trader_id = str(engine.trader.id)
        return {
            "status": "OPERACIONAL",
            "version": getattr(nautilus_trader, "__version__", "instalado"),
            "trader_id": trader_id,
            "engine_class": type(engine).__name__,
        }
    finally:
        engine.dispose()
