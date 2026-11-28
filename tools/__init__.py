"""Operational trading & quantitative tools integrated from ferramentas/."""

from .registry import TOOLS_CATALOG, probe_tool, probe_all
from .market import get_exchange, fetch_ticker, fetch_ohlcv_df, fetch_contract_info, fetch_ohlcv_paginated
from .indicators import compute_indicators
from .metrics import load_returns_from_bot_db, compute_metrics, generate_html_report
from .portfolio import optimize_portfolio
from .pricing import price_european_option
from .backtest_vbt import run_ma_crossover
from .nautilus_bridge import run_nautilus_smoke
from .hft_bridge import run_hft_smoke
from .grid_expert import (
    analyze_grid_regime,
    compute_ema_direction_series,
    compute_glft_skew,
    design_grid_plan,
    simulate_grid_backtest,
)

__all__ = [
    "TOOLS_CATALOG",
    "probe_tool",
    "probe_all",
    "get_exchange",
    "fetch_ticker",
    "fetch_ohlcv_df",
    "fetch_contract_info",
    "fetch_ohlcv_paginated",
    "compute_indicators",
    "load_returns_from_bot_db",
    "compute_metrics",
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
