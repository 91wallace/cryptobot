"""Section 6: Holm-Bonferroni, weekly bootstrap reproducibility, local-peak test."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from helpers import PAIR
from fibo_stats import (
    WeeklyBootstrap,
    holm_bonferroni,
    leave_one_out_E,
    monotonic_curve,
    opportunity_cost,
    top_winner_removal_E,
    trade_metrics,
    week_index,
    week_start_ms,
)

WEEK_MS = 7 * 24 * 3600 * 1000
MONDAY_2025_01_06 = 1736121600000


# ---------------------------------------------------------------------------
# Holm-Bonferroni
# ---------------------------------------------------------------------------
def test_holm_known_values():
    p = {"a": 0.01, "b": 0.02, "c": 0.03, "d": 0.04}
    adj = holm_bonferroni(p, m=4)
    assert adj["a"] == pytest.approx(0.04)
    assert adj["b"] == pytest.approx(0.06)
    assert adj["c"] == pytest.approx(0.06)
    assert adj["d"] == pytest.approx(0.06)


def test_holm_with_fixed_m():
    p = {"a": 0.01, "b": 0.02, "c": 0.03}
    adj = holm_bonferroni(p, m=12)
    assert adj["a"] == pytest.approx(0.12)
    assert adj["b"] == pytest.approx(0.22)
    assert adj["c"] == pytest.approx(0.30)


def test_holm_monotone_and_capped():
    p = {"a": 0.0001, "b": 0.9}
    adj = holm_bonferroni(p, m=2)
    assert adj["a"] == pytest.approx(0.0002)
    assert adj["b"] == pytest.approx(0.9)
    capped = holm_bonferroni({"a": 0.6, "b": 0.9}, m=2)
    assert capped["a"] == pytest.approx(1.0)
    assert capped["b"] == pytest.approx(1.0)


# ---------------------------------------------------------------------------
# Weekly bootstrap
# ---------------------------------------------------------------------------
def test_week_calendar_alignment():
    assert week_start_ms(MONDAY_2025_01_06 + 3 * 24 * 3600 * 1000) == MONDAY_2025_01_06
    assert week_index(MONDAY_2025_01_06 + 3 * 24 * 3600 * 1000, MONDAY_2025_01_06) == 0
    assert week_index(MONDAY_2025_01_06 + 8 * 24 * 3600 * 1000, MONDAY_2025_01_06) == 1


def test_bootstrap_is_reproducible_with_fixed_seed():
    a = WeeklyBootstrap.build(0, 50 * WEEK_MS, B=200, seed=42)
    b = WeeklyBootstrap.build(0, 50 * WEEK_MS, B=200, seed=42)
    c = WeeklyBootstrap.build(0, 50 * WEEK_MS, B=200, seed=43)
    assert np.array_equal(a.draws, b.draws)
    assert not np.array_equal(a.draws, c.draws)
    sums = np.arange(a.n_weeks, dtype=float)
    counts = np.ones(a.n_weeks)
    assert a.stats(sums, counts)["p_raw"] == pytest.approx(b.stats(sums, counts)["p_raw"])


def test_empty_weeks_are_included():
    boot = WeeklyBootstrap.build(MONDAY_2025_01_06, MONDAY_2025_01_06 + 6 * WEEK_MS, B=50, seed=1)
    frame = pd.DataFrame(
        {
            "signal_confirm_ts": [MONDAY_2025_01_06 + 1000, MONDAY_2025_01_06 + 5 * WEEK_MS + 1000],
            "R_net": [1.0, 2.0],
        }
    )
    sums, counts = boot.per_week(frame)
    assert len(sums) == boot.n_weeks == 7
    assert counts.tolist() == [1, 0, 0, 0, 0, 1, 0]
    assert sums[0] == pytest.approx(1.0)
    assert sums[5] == pytest.approx(2.0)


def test_bootstrap_estimate_matches_ratio_definition():
    boot = WeeklyBootstrap.build(0, 2 * WEEK_MS, B=100, seed=3)
    sums = np.array([1.0, 2.0, 0.0])
    counts = np.array([2.0, 1.0, 0.0])
    est = boot.estimates(sums, counts)
    den = counts[boot.draws].sum(axis=1)
    num = sums[boot.draws].sum(axis=1)
    mask = den > 0
    assert np.allclose(est[mask], num[mask] / den[mask])
    assert np.all(est[~mask] == 0.0)


# ---------------------------------------------------------------------------
# Local peak diagnostic
# ---------------------------------------------------------------------------
def test_peak_test_planted_peak_rejects():
    boot = WeeklyBootstrap.build(0, 20 * WEEK_MS, B=500, seed=11)
    w = boot.n_weeks
    sums_a = np.full(w, 5.0)
    sums_n = np.zeros(w)
    counts = np.ones(w)
    st = boot.diff_stats(sums_a, counts, [sums_n, sums_n], [counts, counts])
    assert st["D"] == pytest.approx(5.0)
    assert st["D_p_raw"] < 0.05


def test_peak_test_no_peak_does_not_reject_in_at_least_95pct():
    boot = WeeklyBootstrap.build(0, 20 * WEEK_MS, B=200, seed=7)
    rng = np.random.default_rng(123)
    counts = np.ones(boot.n_weeks)
    rejections = 0
    reps = 100
    for _ in range(reps):
        st = boot.diff_stats(
            rng.normal(size=boot.n_weeks),
            counts,
            [rng.normal(size=boot.n_weeks), rng.normal(size=boot.n_weeks)],
            [counts, counts],
        )
        if st["D_p_raw"] < 0.05:
            rejections += 1
    assert rejections / reps <= 0.10   # nominal 5% + finite Monte-Carlo tolerance


def test_monotonic_curve():
    increasing = {0.33: -0.2, 0.382: -0.1, 0.44: 0.0, 0.5: 0.1, 0.57: 0.2, 0.618: 0.3, 0.67: 0.4}
    peak = dict(increasing)
    peak[0.5] = 1.0
    assert monotonic_curve(increasing)[0] is True
    assert monotonic_curve(peak)[0] is False


# ---------------------------------------------------------------------------
# Metrics
# ---------------------------------------------------------------------------
def _trades(pnl, r, ts=None):
    ts = ts or list(range(len(pnl)))
    return pd.DataFrame(
        {
            "pair": [PAIR] * len(pnl),
            "net_pnl": pnl,
            "R_net": r,
            "R_gross": r,
            "exit_ts": [t * 86_400_000 for t in ts],
            "entry_ts": [t * 86_400_000 for t in ts],
        }
    )


def test_max_drawdown_on_fixed_base():
    frame = _trades([100, -300, 100], [0.01, -0.03, 0.01])
    m = trade_metrics(frame)
    assert m["max_dd_pct"] == pytest.approx(3.0)
    assert m["return_pct"] == pytest.approx(-1.0)


def test_opportunity_cost_counts_unfilled_as_zero():
    frame = _trades([200, -100], [2.0, -1.0])
    assert opportunity_cost(frame, 4) == pytest.approx(0.25)
    assert opportunity_cost(frame, 2) == pytest.approx(0.5)


def test_leave_one_out_and_top_winner_removal():
    frame = pd.DataFrame(
        {
            "pair": ["A"] * 3 + ["B"] * 1,
            "R_net": [1.0, 1.0, 1.0, -1.0],
            "net_pnl": [1.0, 1.0, 1.0, -1.0],
            "R_gross": [1.0, 1.0, 1.0, -1.0],
            "exit_ts": [1, 2, 3, 4],
            "entry_ts": [1, 2, 3, 4],
        }
    )
    loo = leave_one_out_E(frame)
    assert loo["A"] == pytest.approx(-1.0)
    assert loo["B"] == pytest.approx(1.0)
    big = pd.DataFrame(
        {
            "pair": ["A"] * 100,
            "R_net": [10.0] + [0.1] * 99,
            "net_pnl": [10.0] + [0.1] * 99,
            "R_gross": [10.0] + [0.1] * 99,
            "exit_ts": range(100),
            "entry_ts": range(100),
        }
    )
    assert top_winner_removal_E(big) == pytest.approx(0.1)
