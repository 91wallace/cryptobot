"""Section 3.7/4.3/4.4/4.5: costs, sizing, funding and liquidation."""

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest

from helpers import flat_rows, make_bars, make_context, make_funding, make_meta, make_signal
from fibo_sim import (
    compute_sizing,
    funding_cost,
    liquidation_eligible,
    liquidation_price,
    simulate_variant,
)
from fibo_spec import variant_by_name

H8 = 8 * 3600 * 1000
H1 = 3600 * 1000


def _bars(n=60, overrides=None):
    rows = flat_rows(n)
    rows[0] = (100, 101, 90, 100, 10)
    for i in range(16, n):
        rows[i] = (99.0, 100.0, 96.0, 99.0, 10.0)
    for idx, row in (overrides or {}).items():
        rows[int(idx)] = row
    return make_bars(rows)


def _run(bars, variant="F050_A", scenario="S0", funding=None):
    ctx = make_context(bars, [make_signal(t=10, o_idx=0, direction=1, E=100, S=10, origin_price=90)], funding=funding)
    return simulate_variant(ctx, variant_by_name(variant), scenario)


# ---------------------------------------------------------------------------
# Hand-checked fees / slippage
# ---------------------------------------------------------------------------
def test_maker_fees_hand_checked():
    bars = _bars(overrides={16: (96, 99, 94, 96, 10), 17: (99, 101, 96, 100, 10)})
    trade = _run(bars).trades[0]
    assert trade["qty"] == pytest.approx(20)
    assert trade["maker_fee"] == pytest.approx(20 * 95 * 0.0002 + 20 * 100 * 0.0002)
    assert trade["taker_fee"] == pytest.approx(0)
    assert trade["slippage_cost"] == pytest.approx(0)
    assert trade["R_gross"] == pytest.approx(1.0)
    assert trade["R_net"] == pytest.approx((100 - 0.78) / 100)


def test_s1_doubles_stop_slippage():
    bars = _bars(overrides={16: (96, 99, 94, 96, 10), 17: (99, 99, 89, 99, 10)})
    s0 = _run(bars, scenario="S0").trades[0]
    s1 = _run(bars, scenario="S1").trades[0]
    assert s0["slippage_cost"] == pytest.approx(20 * 90 * 0.0002)
    assert s1["slippage_cost"] == pytest.approx(20 * 90 * 0.0004)


def test_s2_target_is_taker_with_slippage():
    bars = _bars(overrides={16: (96, 99, 94, 96, 10), 17: (99, 101, 96, 100, 10)})
    s0 = _run(bars, scenario="S0").trades[0]
    s2 = _run(bars, scenario="S2").trades[0]
    assert s0["taker_fee"] == pytest.approx(0)
    assert s2["taker_fee"] == pytest.approx(20 * 100 * (1 - 0.0002) * 0.0006)
    assert s2["slippage_cost"] == pytest.approx(20 * 100 * 0.0002)
    assert s2["exit_price_exec"] == pytest.approx(100 * (1 - 0.0002))


# ---------------------------------------------------------------------------
# Funding
# ---------------------------------------------------------------------------
def _funding_ctx(times, rates):
    bars = make_bars(flat_rows(40))
    funding = make_funding(times, rates)
    return make_context(bars, [], funding=funding), bars


def test_funding_zero_one_and_three_cuts():
    times = [8 * H1, 16 * H1, 24 * H1]
    rates = [0.001, -0.002, 0.0005]
    ctx, _ = _funding_ctx(times, rates)
    c = Counter()
    assert funding_cost(ctx, 0, 4 * H1, 1, 10, c) == pytest.approx(0.0)
    assert funding_cost(ctx, 0, 9 * H1, 1, 10, c) == pytest.approx(1.0)
    total_long = funding_cost(ctx, 0, 24 * H1, 1, 10, c)
    assert total_long == pytest.approx(1000 * (0.001 - 0.002 + 0.0005))
    total_short = funding_cost(ctx, 0, 24 * H1, -1, 10, c)
    assert total_short == pytest.approx(-1000 * (0.001 - 0.002 + 0.0005))


def test_funding_missing_cut_assumed_zero_and_counted():
    ctx, _ = _funding_ctx([8 * H1, 24 * H1], [0.001, 0.0005])
    c = Counter()
    cost = funding_cost(ctx, 0, 24 * H1, 1, 10, c)
    assert cost == pytest.approx(1000 * (0.001 + 0.0005))
    assert c["funding_cuts_missing"] == 1
    assert c["funding_cuts_touched"] == 3


# ---------------------------------------------------------------------------
# Liquidation / sizing
# ---------------------------------------------------------------------------
def test_liquidation_price_and_eligibility():
    p_liq = liquidation_price(100, 1, 0.004, 0.0006)
    assert p_liq == pytest.approx(80.46)
    assert not liquidation_eligible(100, 84, p_liq)   # 16 > 0.8 * 19.54
    assert liquidation_eligible(100, 85, p_liq)
    p_liq_s = liquidation_price(100, -1, 0.004, 0.0006)
    assert p_liq_s == pytest.approx(119.54)


def test_five_x_notional_cap():
    meta = make_meta()
    sized = compute_sizing(meta, entry=100, stop=99.9)
    assert sized is not None
    assert sized["capped"] is True
    assert sized["notional"] == pytest.approx(50_000)
    assert sized["effective_risk"] == pytest.approx(50)


def test_lot_rounding_down_and_min_lot():
    meta = make_meta(lot=1.0, multiplier=0.001)
    exact = compute_sizing(meta, entry=100, stop=90)
    assert exact["contracts"] == pytest.approx(10_000)
    assert exact["qty"] == pytest.approx(10)
    frac = compute_sizing(meta, entry=100, stop=89.9999)
    assert frac["contracts"] == pytest.approx(9_999)
    assert frac["qty"] == pytest.approx(9.999)
    assert compute_sizing(meta, entry=100, stop=200_100) is None


def test_mmr_uses_risk_tier():
    meta = make_meta(
        tiers=[
            {"min_risk_limit": 0, "max_risk_limit": 250_000, "maintain_margin": 0.004},
            {"min_risk_limit": 250_000, "max_risk_limit": 600_000, "maintain_margin": 0.005},
        ]
    )
    assert meta.mmr_for_notional(1_000) == pytest.approx(0.004)
    assert meta.mmr_for_notional(300_000) == pytest.approx(0.005)
