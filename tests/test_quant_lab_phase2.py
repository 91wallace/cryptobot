"""Automated Phase 2 tests: funding causality, two-leg ledger, basis MtM, engine reconciliation & holdouts."""

from __future__ import annotations

import numpy as np
import pandas as pd

from research.quant_lab.costs import get_cost_model, simulate_executable_strategy
from research.quant_lab.data_manager import split_dataframe
from research.quant_lab.families.q01_tsmom import (
    compute_causal_ewma_vol,
    compute_log_momentum,
    direction_from_momentum,
)
from research.quant_lab.phase2.funding_carry_ledger import TwoLegCarryConfig, simulate_two_leg_carry_ledger
from research.quant_lab.phase2.nautilus_reconciled import run_reconciled_nautilus
from research.quant_lab.phase2.tsmom_validation import _run_reconciled_vectorbt


def _make_sync_1h_frame(n: int = 120, basis_jump_at: int | None = None, funding_rate: float = 0.0005) -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=n, freq="1h", tz="UTC")
    spot = np.full(n, 100.0)
    perp = np.full(n, 100.0)
    if basis_jump_at is not None:
        perp[basis_jump_at:] = 105.0  # +500 bps basis widening
    is_f = (idx.hour % 8) == 0
    f_arr = np.where(is_f, funding_rate, 0.0)
    # Causal MA21 strictly shifted prior to bar t
    f_series = pd.Series(f_arr, index=idx)
    settled = f_series[is_f]
    ma21 = settled.rolling(3, min_periods=1).mean().reindex(idx).ffill().shift(1).fillna(0.0)
    return pd.DataFrame(
        {
            "timestamp": idx,
            "spot_open": spot,
            "spot_high": spot * 1.002,
            "spot_low": spot * 0.998,
            "spot_close": spot,
            "perp_open": perp,
            "perp_high": perp * 1.002,
            "perp_low": perp * 0.998,
            "perp_close": perp,
            "mark_high": perp * 1.002,
            "mark_low": perp * 0.998,
            "mark_close": perp,
            "funding_rate": f_arr,
            "is_funding_bar": is_f,
            "causal_ma21_funding": ma21.to_numpy(),
        },
        index=idx,
    )


def test_funding_causality_no_future_leakage():
    df1 = _make_sync_1h_frame(96, funding_rate=0.0002)
    df2 = df1.copy()
    cutoff = 48
    df2.iloc[cutoff + 1 :, df2.columns.get_loc("funding_rate")] = 0.05

    # Signal up to cutoff must not use future funding settlements
    s1 = pd.Series((df1["causal_ma21_funding"] > 0.0001).astype(float).to_numpy(), index=df1.index)
    cfg = TwoLegCarryConfig(init_capital=1000.0, spot_taker_fee=0.0, perp_taker_fee=0.0, half_spread_slip=0.0, contract_size=0.01)
    r1 = simulate_two_leg_carry_ledger(df1, s1, cfg)
    r2 = simulate_two_leg_carry_ledger(df2, s1, cfg)
    assert np.allclose(r1["equity_curve"].iloc[: cutoff + 1], r2["equity_curve"].iloc[: cutoff + 1])


def test_two_leg_ledger_no_capital_duplication_and_basis_mtm():
    # +500 bps basis widening on bar 20 while Spot-Long + Perp-Short is open => MtM loss on basis!
    df = _make_sync_1h_frame(60, basis_jump_at=20, funding_rate=0.0)
    sig = pd.Series(1.0, index=df.index)
    cfg = TwoLegCarryConfig(
        init_capital=1000.0,
        spot_taker_fee=0.0,
        perp_taker_fee=0.0,
        half_spread_slip=0.0,
        contract_size=0.01,
        min_spot_notional=10.0,
    )
    res = simulate_two_leg_carry_ledger(df, sig, cfg)
    # 500 USDT committed per leg -> +5% basis widening causes -25 USDT MtM loss (-2.5% of 1,000 USDT)
    assert -30.0 < res["net_pnl_usdt"] < -20.0
    assert res["max_margin_util"] <= 1.15
    assert res["liquidated"] is False


def test_two_leg_partial_fill_and_single_leg_failure_unwind():
    df = _make_sync_1h_frame(48, funding_rate=0.0002)
    sig = pd.Series(1.0, index=df.index)
    cfg_fail = TwoLegCarryConfig(
        init_capital=1000.0, contract_size=0.01, fail_leg_mode="perp_fail_once", partial_fill_ratio=0.80
    )
    res_fail = simulate_two_leg_carry_ledger(df, sig, cfg_fail)
    assert res_fail["emergency_unwinds"] >= 1
    assert res_fail["max_abs_residual_delta_usdt"] > 100.0


def test_min_lot_rejection_at_tiny_capital():
    df = _make_sync_1h_frame(48, funding_rate=0.0005)
    sig = pd.Series(1.0, index=df.index)
    cfg_tiny = TwoLegCarryConfig(init_capital=10.0, min_spot_notional=10.0, contract_size=0.01)
    res_tiny = simulate_two_leg_carry_ledger(df, sig, cfg_tiny)
    assert res_tiny["min_lot_rejections"] > 0
    assert res_tiny["active_time_pct"] == 0.0


def test_tsmom_cross_engine_reconciliation_and_vol_scaling():
    rng = np.random.default_rng(12)
    n = 140
    idx = pd.date_range("2025-01-01", periods=n, freq="1d", tz="UTC")
    closes = 100.0 * np.exp(np.cumsum(rng.normal(0.003, 0.025, size=n)))
    opens = np.roll(closes, 1)
    opens[0] = 100.0
    df = pd.DataFrame(
        {
            "timestamp": idx,
            "open": opens,
            "high": np.maximum(opens, closes) * 1.01,
            "low": np.minimum(opens, closes) * 0.99,
            "close": closes,
            "volume": np.full(n, 2000.0),
        },
        index=idx,
    )
    mom = compute_log_momentum(df["close"], 20)
    ewma_vol = compute_causal_ewma_vol(df["close"], "1d", span=30).clip(lower=0.10)
    sig = direction_from_momentum(mom) * (0.10 / ewma_vol).clip(upper=1.5)
    cm = get_cost_model("perp", "SOL")

    sim_lf = simulate_executable_strategy(df, sig, cm, allow_short=True, lot_free_diagnostic=True)
    vbt_r = _run_reconciled_vectorbt(df, sig, cm.effective_one_way_rate)
    nt_r = run_reconciled_nautilus(df, sig, "SOL", "1d", one_way_rate=cm.effective_one_way_rate, allow_short=True)

    # Reconciled ExecSim vs NautilusTrader must match within < 0.5% and correlate > 0.99
    assert abs(sim_lf["net_return_pct"] - nt_r["net_return_pct"]) < 0.5
    eq_corr = sim_lf["equity_curve"].pct_change().corr(nt_r["equity_curve"].pct_change())
    assert eq_corr > 0.99
    assert vbt_r["trades"] > 0


def test_full_calendar_annualization_and_holdout_preserved():
    df = _make_sync_1h_frame(24 * 60, funding_rate=0.0003)  # 60 days
    # Active only first 10 days, idle 50 days -> Sharpe must be annualized across all 60 calendar days
    sig = pd.Series(0.0, index=df.index)
    sig.iloc[: 24 * 10] = 1.0
    cfg = TwoLegCarryConfig(init_capital=1000.0, contract_size=0.01)
    res = simulate_two_leg_carry_ledger(df, sig, cfg)
    assert res["n_eff_days"] <= 60.0
    assert res["idle_time_pct"] > 75.0
    dv = split_dataframe(df, "dev_val")
    ho = split_dataframe(df, "holdout")
    assert dv.index.max() < ho.index.min()
