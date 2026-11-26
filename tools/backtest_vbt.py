"""Vectorized backtesting powered by VectorBT (research/internal use only — Commons Clause v1.0)."""

from __future__ import annotations

from typing import Any, Dict

import numpy as np
import pandas as pd
import vectorbt as vbt


def _safe_float(val: Any) -> float | None:
    try:
        f = float(val)
        return None if (np.isnan(f) or np.isinf(f)) else round(f, 4)
    except Exception:
        return None


def run_ma_crossover(
    close: pd.Series,
    fast_window: int = 10,
    slow_window: int = 30,
    init_cash: float = 1000.0,
    fees: float = 0.0006,
) -> Dict[str, Any]:
    """Run a fast vectorized MA crossover backtest on a close price series."""
    if fast_window <= 0 or slow_window <= fast_window:
        raise ValueError("Exige 0 < fast_window < slow_window.")
    clean_close = close.dropna().astype("float64")
    if len(clean_close) <= slow_window + 2:
        raise ValueError("Serie de precos curta demais para slow_window informado.")

    fast_ma = vbt.MA.run(clean_close, fast_window)
    slow_ma = vbt.MA.run(clean_close, slow_window)
    entries = fast_ma.ma_crossed_above(slow_ma)
    exits = fast_ma.ma_crossed_below(slow_ma)

    pf = vbt.Portfolio.from_signals(
        clean_close,
        entries,
        exits,
        init_cash=init_cash,
        fees=fees,
    )

    trades_count = int(pf.trades.count())
    win_rate = _safe_float(pf.trades.win_rate() * 100.0) if trades_count > 0 else 0.0

    return {
        "bars": int(len(clean_close)),
        "fast_window": int(fast_window),
        "slow_window": int(slow_window),
        "init_cash": float(init_cash),
        "end_value": _safe_float(pf.final_value()),
        "total_return_pct": _safe_float(pf.total_return() * 100.0),
        "sharpe": _safe_float(pf.sharpe_ratio()),
        "max_drawdown_pct": _safe_float(pf.max_drawdown() * 100.0),
        "total_trades": trades_count,
        "win_rate_pct": win_rate,
        "license_note": "VectorBT usa Commons Clause v1.0 (apenas pesquisa/uso interno).",
    }
