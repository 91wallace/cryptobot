"""FIMATHE v1.2.1 RAIZ pivot/structure tests: T26 and T30 (synthetic)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "research") not in sys.path:
    sys.path.insert(0, str(ROOT / "research"))

from fimathe_v121.geometry import breakout_trigger  # noqa: E402
from fimathe_v121.pivots import Pivot, confirmed_pivot_at, raiz_channel  # noqa: E402


def test_t26_pivot_confirmed_only_at_i_plus_l():
    lookback = 4
    highs = [100, 101, 102, 103, 104, 115, 110, 109, 108, 107]
    lows = [90, 91, 92, 93, 94, 100, 95, 94, 93, 92]
    p = confirmed_pivot_at(highs, lows, 5, lookback)
    assert p is not None
    assert p.kind == "HIGH" and p.price == 115
    assert p.confirmation_index == 9
    # no pivot can be confirmed before i+L (pure function: index bounds)
    assert confirmed_pivot_at(highs, lows, 9, lookback) is None


def test_t30_raiz_uptrend_channel_and_buy():
    pivots = [
        Pivot(bar_index=10, price=90, kind="LOW", confirmation_index=14),
        Pivot(bar_index=20, price=105, kind="HIGH", confirmation_index=24),
        Pivot(bar_index=30, price=100, kind="LOW", confirmation_index=34),
        Pivot(bar_index=40, price=110, kind="HIGH", confirmation_index=44),
    ]
    ch = raiz_channel(pivots)
    assert ch is not None and ch.trend == "ALTA"
    assert (ch.car, ch.cas, ch.h) == (110, 100, 10)
    assert (ch.box_low, ch.box_high) == (90, 110)
    assert breakout_trigger(prev_close=108, close=111, box_low=90, box_high=110) == "BUY"


def test_raiz_neutral_and_non_alternating():
    # T2 > T1 but F2 < F1 -> neutral
    neutral = [
        Pivot(10, 90, "LOW", 14),
        Pivot(20, 105, "HIGH", 24),
        Pivot(30, 85, "LOW", 34),
        Pivot(40, 110, "HIGH", 44),
    ]
    ch = raiz_channel(neutral)
    assert ch is not None and ch.trend == "NEUTRA"
    # two consecutive highs -> not alternating -> no channel
    non_alt = [
        Pivot(10, 90, "LOW", 14),
        Pivot(20, 105, "HIGH", 24),
        Pivot(30, 108, "HIGH", 34),
        Pivot(40, 110, "HIGH", 44),
    ]
    assert raiz_channel(non_alt) is None
