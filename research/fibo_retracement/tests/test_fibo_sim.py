"""Section 4 execution rules: event order, conservatism, gaps, liquidity,
concurrency, pending replacement and baseline revalidation."""

from __future__ import annotations

import numpy as np
import pytest

from helpers import empty_pivots, flat_rows, make_bars, make_context, make_signal
from fibo_sim import simulate_variant
from fibo_spec import variant_by_name

N = 90


def sim_bars(overrides=None, missing=(), short=False):
    rows = flat_rows(N)
    if short:
        rows[0] = (100, 105, 99, 100, 10)
        for i in range(1, 16):
            rows[i] = (94, 94.5, 93.5, 94, 10)
    else:
        rows[0] = (100, 101, 90, 100, 10)
    for i in range(16, N):
        rows[i] = (99.0, 100.0, 96.0, 99.0, 10.0)
    for idx, row in (overrides or {}).items():
        rows[int(idx)] = row
    for idx in missing:
        rows[int(idx)] = None
    return make_bars(rows)


def run(bars, signals, variant="F050_A", scenario="S0", pivots=None):
    ctx = make_context(bars, signals, pivots=pivots)
    return simulate_variant(ctx, variant_by_name(variant), scenario)


def long_signal(t=10):
    return make_signal(t=t, o_idx=0, direction=1, E=100.0, S=10.0, origin_price=90.0)


def short_signal(t=10):
    return make_signal(t=t, o_idx=0, direction=-1, E=90.0, S=10.0, origin_price=100.0)


# ---------------------------------------------------------------------------
# Intrabar event order
# ---------------------------------------------------------------------------
def test_break_of_extreme_cancels_before_fill_on_same_bar():
    bars = sim_bars({16: (99, 101, 94, 99, 10)})  # breaks E and touches P_L
    res = run(bars, [long_signal()])
    assert res.counters["cancel_break_extreme"] == 1
    assert res.counters["filled"] == 0
    assert res.trades == []


def test_fill_plus_stop_same_bar_is_stop_and_target_blocked():
    bars = sim_bars({16: (96, 100, 89, 96, 10)})
    res = run(bars, [long_signal()])
    assert len(res.trades) == 1
    trade = res.trades[0]
    assert trade["exit_reason"] == "stop"
    assert trade["fill_stop_same_bar"] == 1
    assert trade["R_gross"] == pytest.approx(-1.0)
    assert res.counters["fill_stop_same_bar"] == 1


def test_target_not_eligible_on_fill_bar():
    # S2 triggers on the exact touch, so this bar would be a target if the
    # fill-bar exclusion did not exist.
    bars = sim_bars({16: (96, 100.0, 94, 99, 10), 17: (99, 100.5, 96, 100, 10)})
    res = run(bars, [long_signal()], scenario="S2")
    assert len(res.trades) == 1
    assert res.trades[0]["exit_idx"] == 17
    assert res.trades[0]["exit_reason"] == "target"


def test_stop_wins_over_target_on_next_bar():
    bars = sim_bars({16: (96, 99, 94, 96, 10), 17: (99, 110, 89, 99, 10)})
    res = run(bars, [long_signal()])
    trade = res.trades[0]
    assert trade["exit_reason"] == "stop"
    assert trade["stop_target_same_bar"] == 1
    assert res.counters["stop_target_same_bar"] == 1


def test_one_tick_rule_for_limit_fill():
    exact = sim_bars({16: (99, 100, 95.0, 99, 10)})
    assert run(exact, [long_signal()]).trades == []
    beyond = sim_bars({16: (99, 100, 94.9, 99, 10), 30: (99, 101, 96, 100, 10)})
    assert len(run(beyond, [long_signal()]).trades) == 1


def test_short_setup_is_exact_mirror():
    bars = sim_bars({16: (94, 96, 91, 94, 10), 17: (91, 92, 89, 90, 10)}, short=True)
    res = run(bars, [short_signal()])
    assert len(res.trades) == 1
    trade = res.trades[0]
    assert trade["direction"] == -1
    assert trade["exit_reason"] == "target"
    assert trade["R_gross"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Gaps and illiquidity
# ---------------------------------------------------------------------------
def test_gap_entry_fills_at_limit_and_gap_stop_at_open():
    bars = sim_bars({16: (93, 96, 92, 94, 10), 17: (88, 90, 87, 88, 10)})
    res = run(bars, [long_signal()])
    trade = res.trades[0]
    assert trade["entry_price"] == pytest.approx(95.0)   # no improvement
    assert trade["gap_entry"] == 1
    assert trade["exit_price_ideal"] == pytest.approx(88.0)
    assert trade["gap_stop"] == 1
    assert trade["R_gross"] == pytest.approx(-1.4)


def test_zero_volume_stop_gets_double_slippage():
    normal = sim_bars({16: (96, 99, 94, 96, 10), 17: (99, 99, 89, 99, 10)})
    illiquid = sim_bars({16: (96, 99, 94, 96, 10), 17: (99, 99, 89, 99, 0)})
    t_normal = run(normal, [long_signal()]).trades[0]
    t_illiquid = run(illiquid, [long_signal()]).trades[0]
    assert t_illiquid["zero_vol_exit"] == 1
    assert t_illiquid["slippage_cost"] == pytest.approx(2 * t_normal["slippage_cost"])


def test_flat_bar_does_not_fill_target():
    bars = sim_bars({16: (96, 99, 94, 96, 10), 17: (110, 110, 110, 110, 10), 18: (99, 101, 96, 100, 10)})
    res = run(bars, [long_signal()])
    assert res.trades[0]["exit_idx"] == 18


def test_gap_during_open_position_is_flagged_not_discarded():
    bars = sim_bars({16: (96, 99, 94, 96, 10), 18: (88, 90, 87, 88, 10)}, missing=(17,))
    res = run(bars, [long_signal()])
    assert len(res.trades) == 1
    trade = res.trades[0]
    assert trade["gap_during_position"] == 1
    assert trade["gap_stop"] == 1
    assert res.counters["gap_during_position_bars"] == 1


def test_gap_while_pending_cancels_order():
    bars = sim_bars(missing=(18,))
    res = run(bars, [long_signal()])
    assert res.counters["cancel_gap"] == 1
    assert res.trades == []


def test_gap_through_liquidation_price():
    bars = sim_bars({16: (96, 99, 94, 96, 10), 17: (70, 72, 69, 70, 10)})
    res = run(bars, [long_signal()])
    trade = res.trades[0]
    assert trade["exit_reason"] == "liquidation"
    assert trade["liquidated"] == 1
    assert res.counters["liquidated"] == 1
    # loss = initial margin + liquidation fee
    assert trade["gross_pnl"] == pytest.approx(-trade["notional"] / 5)
    assert trade["taker_fee"] == pytest.approx(trade["notional"] * 0.0006)


def test_liquidation_ineligible_setup_is_discarded():
    rows = flat_rows(N)
    rows[0] = (155, 156, 100, 155, 10)
    for i in range(1, 16):
        rows[i] = (155, 156, 154, 155, 10)
    bars = make_bars(rows)
    sig = make_signal(t=10, o_idx=0, direction=1, E=200, S=100, origin_price=100)
    res = run(bars, [sig])
    assert res.counters["discard_liq_ineligible"] == 1
    assert res.trades == []


# ---------------------------------------------------------------------------
# Concurrency / replacement / cancellation reasons
# ---------------------------------------------------------------------------
def test_open_position_blocks_new_signal():
    bars = sim_bars({16: (96, 99, 94, 96, 10), 50: (99, 101, 96, 100, 10)})
    res = run(bars, [long_signal(t=10), long_signal(t=20)])
    assert res.counters["discard_position_open"] == 1
    assert len(res.trades) == 1
    assert res.trades[0]["signal_t"] == 10


def test_new_swing_replaces_pending():
    bars = sim_bars({26: (99, 100, 94, 99, 10), 50: (99, 101, 96, 100, 10)})
    res = run(bars, [long_signal(t=10), long_signal(t=20)])
    assert res.counters["cancel_new_swing"] == 1
    assert len(res.trades) == 1
    assert res.trades[0]["signal_t"] == 20


def test_opposite_pivot_cancels_pending():
    bars = sim_bars()
    piv = empty_pivots(N)
    piv.bottom_confirmed_at[18] = True
    res = run(bars, [long_signal()], pivots=piv)
    assert res.counters["cancel_opposite_pivot"] == 1
    assert res.trades == []


def test_pending_expires_after_48_bars():
    res = run(sim_bars(), [long_signal()])
    assert res.counters["cancel_expiry"] == 1
    assert res.trades == []


def test_close_below_0786_cancels_pending():
    bars = sim_bars({18: (99, 100, 96, 91, 10)})
    res = run(bars, [long_signal()])
    assert res.counters["cancel_0786"] == 1
    assert res.trades == []


# ---------------------------------------------------------------------------
# Baseline revalidation
# ---------------------------------------------------------------------------
def test_baseline_revalidation_rules():
    sig = [long_signal()]
    assert run(sim_bars({16: (89, 95, 88, 90, 10)}), sig, "BASE_A").counters[
        "discard_baseline_reval_stop"
    ] == 1
    assert run(sim_bars({16: (92, 95, 91, 93, 10)}), sig, "BASE_A").counters[
        "discard_baseline_reval_0786"
    ] == 1
    assert run(sim_bars({16: (100, 101, 99, 100, 10)}), sig, "BASE_A").counters[
        "discard_baseline_reval_target"
    ] == 1
    assert run(sim_bars({16: (96, 97, 95, 96, 10)}), sig, "BASE_A_1R").counters[
        "discard_baseline_1r"
    ] == 1


def test_baseline_enters_at_open_with_taker_slippage():
    bars = sim_bars({16: (96, 97, 95, 96, 10), 17: (99, 101, 96, 100, 10)})
    res = run(bars, [long_signal()], "BASE_A")
    assert len(res.trades) == 1
    trade = res.trades[0]
    assert trade["entry_exec"] == pytest.approx(96 * (1 + 0.0002))
    assert trade["slippage_cost"] == pytest.approx(16 * 96 * 0.0002)
    assert trade["exit_reason"] == "target"
    # target leg is maker in S0
    assert trade["maker_fee"] == pytest.approx(16 * 100 * 0.0002)


def test_baseline_same_bar_stop_is_recorded():
    bars = sim_bars({16: (96, 96, 89, 90, 10)})
    res = run(bars, [long_signal()], "BASE_A")
    assert len(res.trades) == 1
    assert res.trades[0]["fill_stop_same_bar"] == 1


# ---------------------------------------------------------------------------
# Accounting identity
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("variant", ["F0382_A", "F050_B", "F0618_A", "P044_A", "BASE_A", "BASE_B"])
@pytest.mark.parametrize("scenario", ["S0", "S1", "S2"])
def test_accounting_identity_all_trades(variant, scenario):
    bars = sim_bars(
        {
            16: (96, 99, 94, 96, 10),
            17: (99, 108, 89, 99, 10),
            30: (99, 100, 94, 99, 10),
            31: (99, 105, 96, 101, 10),
        }
    )
    res = run(bars, [long_signal(), long_signal(t=20)], variant, scenario)
    for trade in res.trades:
        lhs = trade["R_gross"] - (trade["fees_R"] + trade["slippage_R"] + trade["funding_R"])
        assert lhs == pytest.approx(trade["R_net"], abs=1e-12)
        assert trade["R_net"] == pytest.approx(trade["net_pnl"] / trade["effective_risk"], abs=1e-12)
