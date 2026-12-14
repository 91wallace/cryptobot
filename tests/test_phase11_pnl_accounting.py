"""Regression tests for signed bar PnL accounting in the Phase 11 pilots.

Positions change at the bar open, so the prior exposure earns the close-to-open gap
while the current exposure earns the open-to-close move. The earlier factor-product
formulation re-signed short exposure and dropped the gap on flattening bars.
"""

import numpy as np

from research.quant_lab.stats import signed_bar_pnl


def test_short_position_loses_when_price_rises() -> None:
    pnl = signed_bar_pnl(-1.0, -1.0, 0.01, 0.01)
    assert pnl < 0.0
    assert np.isclose(pnl, 0.99 * 0.99 - 1.0)


def test_short_position_gains_when_price_falls() -> None:
    pnl = signed_bar_pnl(-1.0, -1.0, -0.01, -0.02)
    assert pnl > 0.0
    assert np.isclose(pnl, 1.01 * 1.02 - 1.0)


def test_flatten_keeps_gap_pnl_of_prior_exposure() -> None:
    assert np.isclose(signed_bar_pnl(1.0, 0.0, 0.01, 0.0), 0.01)
    assert np.isclose(signed_bar_pnl(-1.0, 0.0, 0.01, 0.0), -0.01)


def test_entry_earns_only_intrabar_move() -> None:
    assert np.isclose(signed_bar_pnl(0.0, -1.0, 0.01, 0.02), -0.02)
    assert np.isclose(signed_bar_pnl(0.0, 1.0, -0.01, 0.02), 0.02)


def test_long_held_matches_close_to_close_return() -> None:
    assert np.isclose(signed_bar_pnl(1.0, 1.0, 0.01, 0.02), 1.01 * 1.02 - 1.0)


def test_vectorized_matches_scalar() -> None:
    prev = np.array([0.0, 1.0, 1.0, -1.0])
    pos = np.array([1.0, 1.0, 0.0, 1.0])
    gap = np.array([0.0, 0.01, 0.02, -0.01])
    intrabar = np.array([0.005, -0.01, 0.0, 0.03])
    expected = np.array([signed_bar_pnl(prev[i], pos[i], gap[i], intrabar[i]) for i in range(4)])
    assert np.allclose(signed_bar_pnl(prev, pos, gap, intrabar), expected)
