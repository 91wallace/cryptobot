"""FIMATHE v1.2.1 geometry tests: T01-T07 and T31 (synthetic, no evidential value)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "research") not in sys.path:
    sys.path.insert(0, str(ROOT / "research"))

from fimathe_v121.geometry import (  # noqa: E402
    Candle,
    ChannelStatus,
    PriceMode,
    breakout_trigger,
    build_opening_range,
    form_c1,
)


def _candles(rows, start: int = 0):
    return [
        Candle(bar_index=start + i, open=o, high=h, low=l, close=c)
        for i, (o, h, l, c) in enumerate(rows)
    ]


T01_ROWS = [
    (103, 106, 100, 105),
    (105, 108, 103, 107),
    (107, 110, 105, 109),
    (109, 110, 104, 106),
]


def test_t01_wick_channel_and_no_entry():
    ca = _candles(T01_ROWS)
    r = build_opening_range(ca, atr_d1=100, alpha_min=0.05, alpha_max=0.15)
    assert r.status == ChannelStatus.ACCEPTED
    assert (r.car0, r.cas0, r.h0) == (110, 100, 10)
    assert r.h == 10
    c1 = form_c1(r, Candle(4, open=106, high=113, low=106, close=113))
    assert c1 is not None and c1.direction == "ALTA"
    assert (c1.box_low, c1.box_high, c1.c1_ext) == (100, 120, 120)
    assert breakout_trigger(prev_close=106, close=113, box_low=100, box_high=120) is None


def test_t02_low_c1():
    r = build_opening_range(_candles(T01_ROWS), atr_d1=100)
    c1 = form_c1(r, Candle(4, open=106, high=106, low=97, close=97))
    assert c1 is not None and c1.direction == "BAIXA"
    assert c1.c1_ext == 90
    assert (c1.box_low, c1.box_high) == (90, 110)
    assert breakout_trigger(prev_close=106, close=97, box_low=90, box_high=110) is None


def test_t03_below_min_invalid():
    rows = [(100, 102, 98, 101), (101, 102, 98, 100), (100, 101, 99, 100), (100, 101, 99, 100)]
    r = build_opening_range(_candles(rows), atr_d1=100)
    assert r.status == ChannelStatus.INVALID
    assert r.invalid_reason == "H0_BELOW_MIN"  # H=4 < 5


def test_t04_above_max_without_slicing_invalid():
    rows = [(100, 115, 85, 101), (101, 114, 86, 100), (100, 113, 87, 100), (100, 112, 88, 100)]
    r = build_opening_range(_candles(rows), atr_d1=100, slice_oversized=False)
    assert r.status == ChannelStatus.INVALID
    assert r.invalid_reason == "H0_ABOVE_MAX"  # H=30 > 15


def test_t05_single_slice_high():
    rows = [(101, 124, 100, 102), (102, 123, 101, 101), (102, 122, 101, 102), (102, 121, 100, 101)]
    r = build_opening_range(_candles(rows), atr_d1=100, slice_oversized=True)
    assert r.status == ChannelStatus.ACCEPTED and r.sliced
    assert r.midpoint == 112 and r.h == 12
    c1 = form_c1(r, Candle(4, open=101, high=126, low=101, close=126))
    assert c1 is not None and c1.direction == "ALTA"
    assert (c1.box_low, c1.box_high) == (112, 136)
    assert c1.box_high - c1.box_low == 24


def test_t06_sliced_still_above_max_no_second_slice():
    rows = [(101, 140, 100, 102), (102, 139, 101, 101), (101, 138, 101, 101), (101, 137, 101, 101)]
    r = build_opening_range(_candles(rows), atr_d1=100, slice_oversized=True)
    assert r.status == ChannelStatus.INVALID
    assert r.invalid_reason == "SLICED_H_OUT_OF_RANGE"
    assert r.h == 20  # only one slice, 20 > 15


def test_t07_stretched_c1():
    r = build_opening_range(_candles(T01_ROWS), atr_d1=100)
    c1 = form_c1(r, Candle(4, open=113, high=121, low=113, close=121))
    assert c1 is not None and c1.stretched
    # exact touch at the limit is accepted (not stretched)
    c1_eq = form_c1(r, Candle(4, open=113, high=120, low=113, close=120))
    assert c1_eq is not None and not c1_eq.stretched


def test_t31_body_mode():
    r = build_opening_range(_candles(T01_ROWS), atr_d1=100, price_mode=PriceMode.BODY)
    assert r.status == ChannelStatus.ACCEPTED
    assert (r.car0, r.cas0, r.h) == (109, 103, 6)


def test_c1_only_after_ca_candles():
    r = build_opening_range(_candles(T01_ROWS), atr_d1=100)
    with pytest.raises(ValueError):
        form_c1(r, Candle(3, open=106, high=113, low=106, close=113))
