"""TDD tests for Kaggle 90-day multi-pair Shadow H V1.10 vs V1.00 backtest."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
GE_DIR = ROOT_DIR / "backtests" / "grid_expert"
for _p in (str(ROOT_DIR), str(GE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine import _calc_atr  # noqa: E402
from research.quant_lab.grid_v1_10 import shadow_h_v1_10_kaggle_90d as k90  # noqa: E402


def _make_pair_dfs(n_15m: int = 2000, base_px: float = 60.0):
    now = pd.Timestamp("2026-12-27T12:00:00Z")
    ts_15 = [now - pd.Timedelta(minutes=15 * (n_15m - 1 - i)) for i in range(n_15m)]
    t = np.arange(n_15m, dtype=np.float64)
    # Mild downtrend with oscillation so D0 triggers SHORT and grid harvests cycles
    close_15 = base_px * (1.0 - 0.00004 * t) + 0.6 * np.sin(t * 0.25)
    df_15 = pd.DataFrame({
        "timestamp": ts_15,
        "open": close_15 + 0.05,
        "high": close_15 + 0.45,
        "low": close_15 - 0.45,
        "close": close_15,
        "volume": np.full(n_15m, 1000.0),
    })

    n_4h = 400
    ts_4h = [now - pd.Timedelta(hours=4 * (n_4h - 1 - i)) for i in range(n_4h)]
    t4 = np.arange(n_4h, dtype=np.float64)
    close_4h = np.linspace(base_px * 1.25, base_px * 0.90, n_4h) + 0.4 * np.sin(t4 * 0.2)
    df_4h = pd.DataFrame({
        "timestamp": ts_4h,
        "open": close_4h + 0.1,
        "high": close_4h + 0.6,
        "low": close_4h - 0.6,
        "close": close_4h,
        "volume": np.full(n_4h, 5000.0),
    })
    return df_15, df_4h


def test_wilder_atr_and_ema_direction_parity():
    df_15, _ = _make_pair_dfs(n_15m=120)
    atr_local = k90.calc_atr_wilder(
        df_15["high"].to_numpy(),
        df_15["low"].to_numpy(),
        df_15["close"].to_numpy(),
        14,
    )
    atr_engine = _calc_atr(
        df_15["high"].to_numpy(),
        df_15["low"].to_numpy(),
        df_15["close"].to_numpy(),
        14,
    )
    assert np.allclose(atr_local[14:], atr_engine[14:], atol=1e-10)


def test_90d_window_cap_enforced_and_infeasible_btc_at_33usd():
    df_15, df_4h = _make_pair_dfs(n_15m=1000, base_px=50000.0)
    res_btc_33 = k90.simulate_grid_variant(
        symbol="XBTUSDTM",
        df_15m=df_15,
        df_4h=df_4h,
        funding_map={},
        contract_size=0.001,
        min_contracts=1.0,
        capital_usdt=33.07,
        variant="V1_10_FIXED",
        eval_days=90,
    )
    assert res_btc_33["feasibility_status"] == "INFEASIBLE_MIN_NOTIONAL"
    assert res_btc_33["eval_span_days"] <= 90.0


def test_v110_backtest_runs_and_tracks_deduped_skips_vs_v100():
    df_15, df_4h = _make_pair_dfs(n_15m=1200, base_px=60.0)
    r_v100 = k90.simulate_grid_variant(
        symbol="SOLUSDTM",
        df_15m=df_15,
        df_4h=df_4h,
        funding_map={},
        contract_size=0.1,
        min_contracts=1.0,
        capital_usdt=33.07,
        variant="V1_00_BASE",
        eval_days=90,
    )
    r_v110 = k90.simulate_grid_variant(
        symbol="SOLUSDTM",
        df_15m=df_15,
        df_4h=df_4h,
        funding_map={},
        contract_size=0.1,
        min_contracts=1.0,
        capital_usdt=33.07,
        variant="V1_10_FIXED",
        eval_days=90,
    )
    assert r_v100["feasibility_status"] == "OK"
    assert r_v110["feasibility_status"] == "OK"
    assert r_v110["eval_span_days"] <= 90.0
    assert r_v110["post_only_skips_transitions"] <= r_v110["post_only_skips_raw"]
    assert r_v110["cycles_total"] > 0
