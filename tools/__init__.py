"""Operational trading & quantitative tools integrated from ferramentas/ (lazy optional imports for lightweight VMs)."""

from __future__ import annotations

import importlib
from typing import Any

from .registry import TOOLS_CATALOG, probe_tool, probe_all
from .market import get_exchange, fetch_ticker, fetch_ohlcv_df, fetch_contract_info, fetch_ohlcv_paginated
from .notebooklm_bridge import NotebookLMBridge, NotebookLMCLIProvider, NotebookLMError

_LAZY_SUBMODULES = {
    "compute_indicators": (".indicators", "compute_indicators"),
    "load_returns_from_bot_db": (".metrics", "load_returns_from_bot_db"),
    "compute_metrics": (".metrics", "compute_metrics"),
    "compute_monthly_return_metrics": (".metrics", "compute_monthly_return_metrics"),
    "compute_monthly_return_metrics_from_equity": (".metrics", "compute_monthly_return_metrics_from_equity"),
    "generate_html_report": (".metrics", "generate_html_report"),
    "optimize_portfolio": (".portfolio", "optimize_portfolio"),
    "price_european_option": (".pricing", "price_european_option"),
    "run_ma_crossover": (".backtest_vbt", "run_ma_crossover"),
    "run_nautilus_smoke": (".nautilus_bridge", "run_nautilus_smoke"),
    "run_hft_smoke": (".hft_bridge", "run_hft_smoke"),
    "analyze_grid_regime": (".grid_expert", "analyze_grid_regime"),
    "compute_ema_direction_series": (".grid_expert", "compute_ema_direction_series"),
    "compute_glft_skew": (".grid_expert", "compute_glft_skew"),
    "design_grid_plan": (".grid_expert", "design_grid_plan"),
    "simulate_grid_backtest": (".grid_expert", "simulate_grid_backtest"),
}


def __getattr__(name: str) -> Any:
    if name in _LAZY_SUBMODULES:
        mod_rel, attr = _LAZY_SUBMODULES[name]
        mod = importlib.import_module(mod_rel, __name__)
        val = getattr(mod, attr)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "TOOLS_CATALOG",
    "probe_tool",
    "probe_all",
    "NotebookLMBridge",
    "NotebookLMCLIProvider",
    "NotebookLMError",
    "get_exchange",
    "fetch_ticker",
    "fetch_ohlcv_df",
    "fetch_contract_info",
    "fetch_ohlcv_paginated",
    "compute_indicators",
    "load_returns_from_bot_db",
    "compute_metrics",
    "compute_monthly_return_metrics",
    "compute_monthly_return_metrics_from_equity",
    "generate_html_report",
    "optimize_portfolio",
    "price_european_option",
    "run_ma_crossover",
    "run_nautilus_smoke",
    "run_hft_smoke",
    "analyze_grid_regime",
    "compute_ema_direction_series",
    "compute_glft_skew",
    "design_grid_plan",
    "simulate_grid_backtest",
]
