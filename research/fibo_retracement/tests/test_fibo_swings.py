"""Section 3.2 swing rules + the truncation (no look-ahead) proof."""

from __future__ import annotations

import numpy as np
import pytest

from helpers import flat_rows, make_bars, path_rows
from fibo_swings import _validate_long, _validate_short, detect_pivots, generate_signals, wilder_atr


# ---------------------------------------------------------------------------
# Validation rules (long)
# ---------------------------------------------------------------------------
def _long_setup(**overrides):
    n = 90
    rows = flat_rows(n)
    rows[5] = (100, 101, 95, 100, 10)     # origin low
    rows[15] = (100, 110, 99, 105, 10)    # swing extreme high
    for idx, row in overrides.items():
        rows[int(idx)] = row
    bars = make_bars(rows)
    atr = np.ones(n)
    return bars, atr


def test_long_valid():
    bars, atr = _long_setup()
    ok, reason, E, S = _validate_long(bars, t=15, o=5, atr=atr)
    assert ok and reason is None
    assert E == pytest.approx(110)
    assert S == pytest.approx(15)


def test_long_origin_touched_rejects():
    bars, atr = _long_setup(**{"10": (100, 101, 95, 100, 10)})
    ok, reason, _, _ = _validate_long(bars, 15, 5, atr)
    assert not ok and reason == "origin_violated"


def test_long_close_below_0786_rejects():
    bars, atr = _long_setup(**{"20": (100, 101, 99, 98.0, 10)})
    ok, reason, _, _ = _validate_long(bars, 15, 5, atr)
    assert not ok and reason == "close_below_0786"


def test_long_extreme_must_exceed_absolute_max_since_origin():
    bars, atr = _long_setup(**{"8": (100, 111, 99, 100, 10)})
    ok, reason, _, _ = _validate_long(bars, 15, 5, atr)
    assert not ok and reason == "extreme_not_absolute_max"


def test_long_duration_limit():
    n = 90
    rows = flat_rows(n)
    rows[5] = (100, 101, 95, 100, 10)
    rows[66] = (100, 110, 99, 105, 10)
    bars = make_bars(rows)
    atr = np.ones(n)
    ok, reason, _, _ = _validate_long(bars, 66, 5, atr)
    assert not ok and reason == "duration"


def test_long_amplitude_requires_two_atr():
    bars, _ = _long_setup()
    atr = np.ones(90)
    atr[20] = 10.0
    ok, reason, _, _ = _validate_long(bars, 15, 5, atr)
    assert not ok and reason == "amplitude_atr"


def test_long_gap_in_formation_rejects():
    rows = flat_rows(90)
    rows[5] = (100, 101, 95, 100, 10)
    rows[15] = (100, 110, 99, 105, 10)
    rows[12] = None
    bars = make_bars(rows)
    ok, reason, _, _ = _validate_long(bars, 15, 5, np.ones(90))
    assert not ok and reason == "gap_in_formation"


# ---------------------------------------------------------------------------
# Validation rules (short, exact mirror)
# ---------------------------------------------------------------------------
def _short_setup(**overrides):
    n = 90
    rows = flat_rows(n)
    rows[5] = (100, 105, 99, 100, 10)     # origin high
    rows[15] = (100, 101, 90, 95, 10)     # swing extreme low
    for idx, row in overrides.items():
        rows[int(idx)] = row
    bars = make_bars(rows)
    atr = np.ones(n)
    return bars, atr


def test_short_valid():
    bars, atr = _short_setup()
    ok, reason, E, S = _validate_short(bars, 15, 5, atr)
    assert ok and reason is None
    assert E == pytest.approx(90)
    assert S == pytest.approx(15)


def test_short_origin_touched_rejects():
    bars, atr = _short_setup(**{"10": (100, 105, 99, 100, 10)})
    ok, reason, _, _ = _validate_short(bars, 15, 5, atr)
    assert not ok and reason == "origin_violated"


def test_short_close_above_0786_rejects():
    bars, atr = _short_setup(**{"20": (100, 101, 99, 102.0, 10)})
    ok, reason, _, _ = _validate_short(bars, 15, 5, atr)
    assert not ok and reason == "close_above_0786"


def test_short_extreme_must_undercut_absolute_min_since_origin():
    bars, atr = _short_setup(**{"8": (100, 101, 89, 100, 10)})
    ok, reason, _, _ = _validate_short(bars, 15, 5, atr)
    assert not ok and reason == "extreme_not_absolute_min"


# ---------------------------------------------------------------------------
# Pivots
# ---------------------------------------------------------------------------
def _pivot_path():
    closes = [120 - i for i in range(10)]
    closes += [110 + i for i in range(11)]      # bottom at 10, top at 20
    closes += [120 - i for i in range(1, 20)]
    rows = path_rows(closes)
    rows[30] = (100, 200, 50, 100, 10)          # double fractal
    return make_bars(rows)


def test_fractal_detection_and_availability():
    bars = _pivot_path()
    piv = detect_pivots(bars)
    assert piv.bottom[10]
    assert piv.top[20]
    assert piv.top_confirmed_at[25]       # available only at t+5
    assert piv.bottom_confirmed_at[15]
    assert not piv.top_confirmed_at[20]


def test_double_fractal_discards_both_and_is_never_origin():
    bars = _pivot_path()
    piv = detect_pivots(bars)
    assert piv.double[30]
    assert not piv.top[30] and not piv.bottom[30]
    assert piv.last_bottom_before[20] == 10
    assert piv.last_bottom_before[35] != 30


def test_origin_is_strictly_before_extreme():
    bars = _pivot_path()
    signals = generate_signals(bars)
    assert signals
    for sig in signals:
        assert sig.o_idx < sig.t


# ---------------------------------------------------------------------------
# Truncation test: recomputing at t+5 reproduces the exact same swing
# ---------------------------------------------------------------------------
def test_truncation_reproduces_signals_exactly():
    rng = np.random.default_rng(7)
    closes = 100 + np.cumsum(rng.normal(0, 1.0, 320))
    bars = make_bars(path_rows(closes))
    atr = wilder_atr(bars)
    signals = generate_signals(bars, atr)
    assert len(signals) > 20
    for sig in signals[:20]:
        trunc = make_bars(path_rows(closes[: sig.c + 1]))
        trunc_atr = wilder_atr(trunc)
        trunc_signals = generate_signals(trunc, trunc_atr)
        match = [s for s in trunc_signals if s.t == sig.t and s.direction == sig.direction]
        assert len(match) == 1
        m = match[0]
        assert m.o_idx == sig.o_idx
        assert m.E == pytest.approx(sig.E)
        assert m.S == pytest.approx(sig.S)
        assert m.valid == sig.valid
        assert m.reject_reason == sig.reject_reason
