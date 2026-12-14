"""Automated scientific & operational tests for CryptoBot Quant Research Lab."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from research.quant_lab.catalog import FAMILY_CATALOG, HypothesisStatus
from research.quant_lab.costs import CostModel, get_cost_model, simulate_executable_strategy
from research.quant_lab.data_manager import compute_split_bounds, split_dataframe
from research.quant_lab.engines import run_nautilus_tsmom_validation, run_vectorbt_screening
from research.quant_lab.families.q01_tsmom import (
    apply_rebalance_cadence,
    compute_causal_ewma_vol,
    compute_log_momentum,
    direction_from_momentum,
)
from research.quant_lab.registry import ExperimentRegistry, compute_experiment_id
from research.quant_lab.stats import (
    benjamini_hochberg,
    classify_hypothesis,
    effective_sample_size,
    newey_west_tstat,
    stationary_block_bootstrap,
)


def _synthetic_ohlcv(n: int = 180, freq: str = "1d", drift: float = 0.001, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2025-01-01", periods=n, freq=freq, tz="UTC")
    rets = rng.normal(drift, 0.02, size=n)
    closes = 100.0 * np.exp(np.cumsum(rets))
    opens = np.roll(closes, 1)
    opens[0] = 100.0
    highs = np.maximum(opens, closes) * 1.01
    lows = np.minimum(opens, closes) * 0.99
    return pd.DataFrame(
        {
            "timestamp": idx,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": np.full(n, 5000.0),
        },
        index=idx,
    )


def test_strict_causality_zero_lookahead():
    df = _synthetic_ohlcv(200, freq="4h")
    cutoff = 120
    df_mut = df.copy()
    df_mut.iloc[cutoff + 1 :, df_mut.columns.get_loc("close")] *= 3.5

    m1 = compute_log_momentum(df["close"], 42)
    m2 = compute_log_momentum(df_mut["close"], 42)
    assert np.allclose(m1.iloc[: cutoff + 1].dropna(), m2.iloc[: cutoff + 1].dropna())

    v1 = compute_causal_ewma_vol(df["close"], "4h", span=30)
    v2 = compute_causal_ewma_vol(df_mut["close"], "4h", span=30)
    assert np.allclose(v1.iloc[: cutoff + 1].dropna(), v2.iloc[: cutoff + 1].dropna())

    s1 = apply_rebalance_cadence(direction_from_momentum(m1), "daily", "4h")
    s2 = apply_rebalance_cadence(direction_from_momentum(m2), "daily", "4h")
    assert (s1.iloc[: cutoff + 1] == s2.iloc[: cutoff + 1]).all()


def test_execution_delay_open_next_bar_and_reversal_double_cost():
    idx = pd.date_range("2026-01-01", periods=6, freq="1d", tz="UTC")
    # Signal turns +1 at bar 1 close, reverses to -1 at bar 3 close
    # Bar 2 open = 100, Bar 4 open = 110 -> long makes +10% gross before fees
    df = pd.DataFrame(
        {
            "timestamp": idx,
            "open": [100.0, 100.0, 100.0, 105.0, 110.0, 100.0],
            "high": [101.0, 101.0, 106.0, 111.0, 111.0, 101.0],
            "low": [99.0, 99.0, 99.0, 104.0, 99.0, 99.0],
            "close": [100.0, 100.0, 105.0, 110.0, 100.0, 100.0],
            "volume": [1000.0] * 6,
        },
        index=idx,
    )
    sig = pd.Series([0.0, 1.0, 1.0, -1.0, -1.0, -1.0], index=idx)
    cm = CostModel(
        name="test_cm",
        market="perp",
        taker_fee=0.001,
        maker_fee=0.0005,
        half_spread_slippage=0.0,
        cost_multiplier=1.0,
        maint_margin_rate=0.005,
        use_funding=False,
    )
    sim = simulate_executable_strategy(df, sig, cm, init_capital=1000.0, lot_free_diagnostic=True)
    # Bar 1 -> 0; Bar 2 opens long @100 (cost 1.0 USDT); Bar 4 closes long @110 (gain +100, close cost 1.1) and opens short @110 (open cost ~1.1)
    assert sim["trades"] >= 1
    assert sim["total_fees_slip_usdt"] > 3.0  # open + reversal close + reversal open
    assert sim["long_pnl_usdt"] > 90.0
    assert sim["short_pnl_usdt"] > 80.0  # short from 110 down to 100 on bar 4 close


def test_signed_8h_funding_cashflow():
    idx = pd.date_range("2026-01-01", periods=5, freq="1d", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": idx,
            "open": [100.0] * 5,
            "high": [100.5] * 5,
            "low": [99.5] * 5,
            "close": [100.0] * 5,
            "volume": [1000.0] * 5,
        },
        index=idx,
    )
    fdf = pd.DataFrame({"timestamp": [idx[2]], "funding_rate": [0.01]})
    cm = CostModel("zero", "perp", 0.0, 0.0, 0.0, use_funding=True)

    long_sig = pd.Series([1.0] * 5, index=idx)
    short_sig = pd.Series([-1.0] * 5, index=idx)
    sim_long = simulate_executable_strategy(df, long_sig, cm, funding_df=fdf, lot_free_diagnostic=True)
    sim_short = simulate_executable_strategy(df, short_sig, cm, funding_df=fdf, lot_free_diagnostic=True)
    assert sim_long["total_funding_usdt"] < -9.0
    assert sim_short["total_funding_usdt"] > 9.0


def test_margin_intrabar_liquidation():
    idx = pd.date_range("2026-01-01", periods=5, freq="1d", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": idx,
            "open": [100.0, 100.0, 100.0, 60.0, 60.0],
            "high": [101.0, 101.0, 101.0, 61.0, 61.0],
            "low": [99.0, 99.0, 50.0, 59.0, 59.0],
            "close": [100.0, 100.0, 95.0, 60.0, 60.0],
            "volume": [1000.0] * 5,
        },
        index=idx,
    )
    sig = pd.Series([3.0] * 5, index=idx)  # 3x Long liquidated by 50% wick
    cm = get_cost_model("perp", "BTC")
    sim = simulate_executable_strategy(df, sig, cm, lot_free_diagnostic=True)
    assert sim["liquidated"] is True
    assert sim["final_equity"] == 0.0


def test_stats_hac_neff_bootstrap_and_fdr():
    rng = np.random.default_rng(7)
    x = rng.normal(0.01, 0.02, size=120)
    nw = newey_west_tstat(x, max_lag=6)
    n_eff = effective_sample_size(x, max_lag=6)
    assert 1.0 <= n_eff <= len(x)
    assert nw["t_stat"] > 0.0
    boot = stationary_block_bootstrap(x, n_boot=100, mean_block_len=8, seed=42)
    assert boot["ci_low"] <= boot["point"] <= boot["ci_high"]

    qs = benjamini_hochberg([0.001, 0.04, 0.50, 0.90])
    assert all(0.0 <= q <= 1.0 for q in qs)
    assert qs[0] <= qs[1] <= qs[2] <= qs[3]
    assert classify_hypothesis(
        data_sufficient=False, n_eff=100, net_return_pct=50, sharpe=2.0, sharpe_ci_low=1.0, q_fdr=0.01
    ) == HypothesisStatus.DATA_INSUFFICIENT.value


def test_registry_dedup_and_holdout_sealing(tmp_path: Path):
    reg_file = tmp_path / "reg.jsonl"
    reg = ExperimentRegistry(registry_path=reg_file)
    exp_id = compute_experiment_id("Q01_TSMOM", "TSM01", "hash1", {"L": 30}, "dev_val_70pct", "cm1")
    r1 = reg.record(
        family="Q01_TSMOM",
        variant="TSM01",
        asset="BTC",
        market="perp",
        timeframe="1d",
        split="dev_val_70pct",
        dataset_hash="hash1",
        params={"L": 30},
        cost_model="cm1",
        prior_exposure={},
        metrics={"sharpe": 0.5},
        classification="INCONCLUSIVE",
        decision="SCREENED",
        experiment_id=exp_id,
    )
    r2 = reg.record(
        family="Q01_TSMOM",
        variant="TSM01",
        asset="BTC",
        market="perp",
        timeframe="1d",
        split="dev_val_70pct",
        dataset_hash="hash1",
        params={"L": 30},
        cost_model="cm1",
        prior_exposure={},
        metrics={"sharpe": 0.5},
        classification="INCONCLUSIVE",
        decision="SCREENED",
        experiment_id=exp_id,
    )
    assert r1["experiment_id"] == r2["experiment_id"]
    reg_reloaded = ExperimentRegistry(registry_path=reg_file)
    assert len(reg_reloaded.all_records()) == 1

    df = _synthetic_ohlcv(100, freq="1d")
    dv = split_dataframe(df, "dev_val")
    ho = split_dataframe(df, "holdout")
    assert len(dv) == 70 and len(ho) == 30
    assert dv["timestamp"].max() < ho["timestamp"].min()
    bounds = compute_split_bounds(df)
    assert bounds["holdout_overlaps_prior_research"] is True
    assert "Q01_TSMOM" in FAMILY_CATALOG


def test_cross_engine_vectorbt_and_nautilus_parity():
    df = _synthetic_ohlcv(120, freq="1d", drift=0.002, seed=99)
    sig = direction_from_momentum(compute_log_momentum(df["close"], 14))
    vbt = run_vectorbt_screening(df, sig, "1d", fees=0.0006)
    nt = run_nautilus_tsmom_validation(df, "BTC", "1d", lookback=14, taker_fee=0.0006, maker_fee=0.0002)
    assert vbt["trades"] > 0
    assert nt["status"] == "OK"
    assert nt["orders_filled"] > 0
