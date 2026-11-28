"""Unit tests for Grid Expert v2.0 backtester, PnL reconciliation, funding & paper runner."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

_GE_DIR = Path(__file__).resolve().parent.parent / "backtests" / "grid_expert"
if str(_GE_DIR) not in sys.path:
    sys.path.insert(0, str(_GE_DIR))

from engine import (
    GridBacktestConfig,
    align_htf_signal_to_ltf,
    run_benchmark_directional,
    run_grid_v2,
)
from tools.grid_expert import compute_ema_direction_series
from tools.grid_paper_runner import load_paper_state, save_paper_state


def _make_osc_df(n: int = 280) -> pd.DataFrame:
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    t = np.linspace(0, 12 * np.pi, n)
    closes = 100.0 + 3.0 * np.sin(t)
    highs = closes + 0.8
    lows = closes - 0.8
    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    return pd.DataFrame(
        {
            "timestamp": idx,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": np.full(n, 1000.0),
        },
        index=idx,
    )


def test_no_lookahead_htf_alignment():
    idx_15m = pd.date_range("2026-01-01 00:00", periods=40, freq="15min", tz="UTC")
    idx_1h = pd.date_range("2026-01-01 00:00", periods=10, freq="1h", tz="UTC")
    htf_sig = pd.Series(["LONG" if i >= 5 else "STANDBY" for i in range(10)], index=idx_1h + pd.Timedelta(minutes=60))
    df_15m = pd.DataFrame({"timestamp": idx_15m})
    aligned = align_htf_signal_to_ltf(df_15m, htf_sig)
    # Vela 1h das 05:00 fecha somente as 06:00 (idx 24 em 15m)
    assert aligned[23] == "STANDBY"
    assert aligned[24] == "LONG"


def test_pnl_reconciliation_and_conservative_mode():
    df = _make_osc_df(280)
    sig = ["LONG"] * len(df)
    cfg = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=False)
    res = run_grid_v2(df, sig, {}, cfg, eval_start_idx=200, name="test_reconcile")
    attr = res["pnl_attribution"]
    assert abs(attr["reconciled_total"] - res["net_pnl_usdt"]) < 1e-3
    assert res["cycles_total"] > 0


def test_funding_cashflow_sign():
    df = _make_osc_df(260)
    ts_target = pd.Timestamp(df["timestamp"].iloc[210])
    funding_map = {ts_target: 0.01}  # +1% funding extremo para testar sinal
    cfg = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=True)
    res_long = run_grid_v2(df, ["LONG"] * len(df), funding_map, cfg, eval_start_idx=200)
    res_short = run_grid_v2(df, ["SHORT"] * len(df), funding_map, cfg, eval_start_idx=200)
    # Long paga funding positivo (< 0) e Short recebe (> 0) quando ha inventario aberto
    assert res_long["net_funding_usdt"] <= 0.0
    assert res_short["net_funding_usdt"] >= 0.0


def test_paper_runner_state_persistence(tmp_path: Path):
    state_file = tmp_path / "grid_paper_state.json"
    st = load_paper_state(state_file, capital_usdt=150.0)
    assert st["capital_initial"] == 150.0
    st["realized_pnl"] = 12.5
    save_paper_state(st, state_file)
    reloaded = load_paper_state(state_file)
    assert reloaded["realized_pnl"] == 12.5
    assert reloaded["last_updated_utc"] is not None


def test_liquidation_stops_trading_no_negative_equity_long_and_short():
    n = 260
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    # Crash de 50% para liquidar Long 3x
    closes_crash = np.concatenate([np.full(205, 100.0), np.linspace(100.0, 45.0, n - 205)])
    df_crash = pd.DataFrame({
        "timestamp": idx, "open": closes_crash, "high": closes_crash * 1.01,
        "low": closes_crash * 0.99, "close": closes_crash, "volume": np.full(n, 500.0),
    })
    b_long = run_benchmark_directional(df_crash, "B02_LONG_3X", leverage=3.0, eval_start_idx=200)
    assert b_long["capital_final"] == 0.0
    assert b_long["net_return_pct"] == -100.0
    assert b_long["liquidations"] == 1
    assert b_long["bankrupt"] is True

    # Rally de +80% para liquidar Short 3x
    closes_pump = np.concatenate([np.full(205, 100.0), np.linspace(100.0, 180.0, n - 205)])
    df_pump = pd.DataFrame({
        "timestamp": idx, "open": closes_pump, "high": closes_pump * 1.01,
        "low": closes_pump * 0.99, "close": closes_pump, "volume": np.full(n, 500.0),
    })
    b_short = run_benchmark_directional(df_pump, "B03_SHORT_3X", leverage=3.0, eval_start_idx=200)
    assert b_short["capital_final"] == 0.0
    assert b_short["net_return_pct"] == -100.0
    assert b_short["liquidations"] == 1
    assert b_short["bankrupt"] is True


def test_infeasible_min_notional_classification():
    n = 250
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    closes = np.full(n, 90000.0) + np.sin(np.linspace(0, 10, n)) * 500.0
    df_btc = pd.DataFrame({
        "timestamp": idx, "open": closes, "high": closes + 200.0,
        "low": closes - 200.0, "close": closes, "volume": np.full(n, 100.0),
    })
    cfg = GridBacktestConfig(capital_usdt=100.0, leverage=1.0, contract_size=0.001, min_contracts=1.0, min_order_notional_usdt=5.0)
    res = run_grid_v2(df_btc, ["LONG"] * n, {}, cfg, eval_start_idx=200)
    assert res["feasibility_status"] == "INFEASIBLE_MIN_NOTIONAL"
    assert res["orders_filled"] == 0
    assert res["min_required_capital_usdt"] > 100.0
