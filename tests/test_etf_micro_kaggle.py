"""Unit tests for US Liquid ETFs Micro-Capital ($10) Kaggle backtest."""
from __future__ import annotations

import math
from typing import Dict, List

import numpy as np
import pytest

from research.quant_lab.etf_micro.etf_micro_kaggle import (
    benjamini_yekutieli,
    build_strategy_weights,
    compute_net_tax_returns,
    deflated_sharpe_ratio,
    simulate_portfolio,
)


def test_compute_net_tax_returns_applies_30pct_only_to_dividend_component() -> None:
    close_px = np.array([100.0, 100.0, 99.0, 101.0], dtype=np.float64)
    # Day 1: no div (+0%). Day 2: price drops 1%, div is +2% -> total gross = +1%.
    # Day 3: price +2.020202% (99 -> 101), no div.
    adj_close = np.array([100.0, 100.0, 101.0, 101.0 * (101.0 / 99.0)], dtype=np.float64)

    r_gross, r_price, r_net = compute_net_tax_returns(close_px, adj_close, tax_rate=0.30)

    assert r_gross[0] == 0.0 and r_net[0] == 0.0
    assert r_gross[1] == pytest.approx(0.0, abs=1e-12)
    assert r_net[1] == pytest.approx(0.0, abs=1e-12)
    # Day 2: r_price = -0.01, r_gross = +0.01 -> div_yield = 0.02 -> 30% tax = 0.006 -> r_net = +0.004
    assert r_price[2] == pytest.approx(-0.01, abs=1e-12)
    assert r_gross[2] == pytest.approx(0.01, abs=1e-12)
    assert r_net[2] == pytest.approx(0.004, abs=1e-12)
    # Day 3: pure capital gain, no dividend withholding tax
    assert r_net[3] == pytest.approx(r_gross[3], abs=1e-12)


def test_simulate_portfolio_causal_open_execution_and_gap_attribution() -> None:
    # 1 asset, 4 days: t=0 baseline, signal at t=1 close sets target 100%, executes at t=2 open.
    # Day 2 has +10% overnight gap (must NOT be captured by entry at t=2 open!) and +5% intrabar.
    # Day 3 has +10% overnight gap (MUST be captured!) and 0% intrabar.
    n = 4
    open_raw = np.array([[100.0], [100.0], [110.0], [127.05]], dtype=np.float64)
    close_raw = np.array([[100.0], [100.0], [115.5], [127.05]], dtype=np.float64)
    adj_close = close_raw.copy()
    # Signal weights decided at close t: 0 at t=0, 1.0 at t=1, 1.0 at t=2, 1.0 at t=3
    sig_w = np.array([[0.0], [1.0], [1.0], [1.0]], dtype=np.float64)

    res = simulate_portfolio(
        open_raw=open_raw,
        close_raw=close_raw,
        adj_close=adj_close,
        signal_weights=sig_w,
        init_capital=10.0,
        spread_bps=0.0,
        sec_taf_bps=0.0,
        ibkr_pro_1pct=False,
        min_order_usd=1.0,
        quantize_cents=False,
        tax_rate=0.0,
    )
    # Entry at t=2 open captures t=2 intrabar (+5% -> 10.50) and t=3 gap (+10% -> 11.55)
    assert res["final_equity"] == pytest.approx(11.55, rel=1e-9)
    assert res["trades"] == 1


def test_simulate_portfolio_enforces_1usd_min_order_and_ibkr_1pct_on_10usd() -> None:
    # 2 assets: equal 50/50 at $10 -> $5 each. Tiny rebalance target shift of $0.40 (< $1.00 min)
    # should be skipped when min_order_usd=1.0.
    n = 4
    open_raw = np.full((n, 2), 100.0, dtype=np.float64)
    close_raw = np.full((n, 2), 100.0, dtype=np.float64)
    adj_close = close_raw.copy()
    # t=0: buy 50/50 ($5 each at t=1 open). t=1: shift to 54/46 ($0.40 delta < $1.00 -> skipped!)
    sig_w = np.array([[0.50, 0.50], [0.54, 0.46], [0.54, 0.46], [0.54, 0.46]], dtype=np.float64)

    res_nomad = simulate_portfolio(
        open_raw=open_raw,
        close_raw=close_raw,
        adj_close=adj_close,
        signal_weights=sig_w,
        init_capital=10.0,
        spread_bps=3.0,
        sec_taf_bps=0.3,
        ibkr_pro_1pct=False,
        min_order_usd=1.0,
        quantize_cents=True,
        tax_rate=0.0,
    )
    # Only initial 2 buys at t=1 open execute; t=2 tiny $0.40 rebalance is skipped!
    assert res_nomad["trades"] == 2
    assert res_nomad["skipped_small_orders"] == 2

    # Single-asset $10 rotation with IBKR Pro 1% fee pays ~100 bps + 3 bps spread per side
    sig_1 = np.array([[1.0, 0.0], [0.0, 1.0], [0.0, 1.0], [0.0, 1.0]], dtype=np.float64)
    res_ibkr = simulate_portfolio(
        open_raw=open_raw,
        close_raw=close_raw,
        adj_close=adj_close,
        signal_weights=sig_1,
        init_capital=10.0,
        spread_bps=3.0,
        sec_taf_bps=0.0,
        ibkr_pro_1pct=True,
        min_order_usd=1.0,
        quantize_cents=True,
        tax_rate=0.0,
    )
    # 3 trades (~$10 buy A, ~$10 sell A, ~$10 buy B) -> ~3 * 1% = ~$0.30 cost drag
    assert res_ibkr["total_fees_usd"] > 0.25
    assert res_ibkr["final_equity"] < 9.75


def test_build_strategy_weights_produces_causal_valid_allocations() -> None:
    rng = np.random.default_rng(7)
    n = 320
    dates = [f"2024-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(n)]
    universe = ["SPY", "QQQ", "IWM", "EFA", "TLT", "IEF", "GLD", "SHV"]
    prices_adj: Dict[str, np.ndarray] = {}
    high_adj: Dict[str, np.ndarray] = {}
    low_adj: Dict[str, np.ndarray] = {}
    close_raw: Dict[str, np.ndarray] = {}
    high_raw: Dict[str, np.ndarray] = {}
    low_raw: Dict[str, np.ndarray] = {}

    for idx, tkr in enumerate(universe):
        drift = 0.0008 if tkr == "QQQ" else (0.00015 if tkr == "SHV" else 0.0003)
        rets = drift + rng.normal(0.0, 0.001 if tkr == "SHV" else 0.01, size=n)
        c = 100.0 * np.cumprod(1.0 + rets)
        prices_adj[tkr] = c
        high_adj[tkr] = c * 1.005
        low_adj[tkr] = c * 0.995
        close_raw[tkr] = c
        high_raw[tkr] = c * 1.005
        low_raw[tkr] = c * 0.995

    strats = build_strategy_weights(
        prices_adj=prices_adj,
        high_adj=high_adj,
        low_adj=low_adj,
        close_raw=close_raw,
        high_raw=high_raw,
        low_raw=low_raw,
        dates=dates,
        universe=universe,
        cash_ticker="SHV",
        warmup=252,
    )
    assert "DM_MULTI_12M" in strats
    assert "TREND_SPY_SMA200" in strats
    assert "MR_CONNORS_RSI2_SPY" in strats
    assert "RP_4ASSET_MONTHLY" in strats
    for name, w in strats.items():
        assert w.shape == (n, len(universe)), name
        assert np.all(np.isfinite(w)), name
        assert np.all(w >= -1e-12), name
        assert np.all(np.sum(w, axis=1) <= 1.0 + 1e-9), name


def test_deflated_sharpe_and_by_fdr_edge_cases() -> None:
    zero_rets = np.zeros(50, dtype=np.float64)
    assert math.isfinite(deflated_sharpe_ratio(zero_rets, n_trials=14))
    assert deflated_sharpe_ratio(zero_rets, n_trials=14) == pytest.approx(0.0, abs=1e-12)

    q_vals = benjamini_yekutieli([0.001, 0.02, 0.50])
    assert len(q_vals) == 3
    assert all(0.0 <= q <= 1.0 for q in q_vals)
    assert q_vals[0] <= q_vals[1] <= q_vals[2]
