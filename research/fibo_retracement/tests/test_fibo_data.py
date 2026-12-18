"""Section 2 data rules: duplicates, ordering, forming bars, gaps, funding."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from helpers import TF_MS  # noqa: F401
from fibo_data import build_bars, build_funding, last_closed_bar_open


def _raw_frame():
    tf = 3_600_000
    rows = [
        # timestamp, open, high, low, close, volume
        (9 * tf, 100, 101, 99, 100.5, 10),
        (0 * tf, 100, 100, 100, 100, 0),          # flat bar + zero volume
        (1 * tf, 100, 101, 99, 100.5, 0),          # zero volume
        (2 * tf, 100, 101, 99, 100.5, 10),
        (4 * tf, 100, 101, 99, 100.5, 10),
        (3 * tf, 100, 101, 99, 100.5, 10),
        (2 * tf, 100, 104, 99, 103.0, 11),         # duplicate timestamp (kept)
        (6 * tf, 100, 101, 99, 100.5, 10),
        (7 * tf, 100, 98, 99, 100.5, 10),          # invalid: high < low
        (8 * tf, 100, 101, 99, 100.5, 10),
        (10 * tf, 100, 101, 99, 100.5, 10),        # forming / beyond end
        (3 * tf + 1800_000, 100, 101, 99, 100.5, 10),  # off grid
    ]
    return pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"]), tf


def test_build_bars_cleaning_and_gaps():
    df, tf = _raw_frame()
    bars, q = build_bars(df, "T/USDT:USDT", "H1", tf, start_ms=0, end_ms=9 * tf)

    assert q["n_expected"] == 10
    assert q["duplicates_removed"] == 1
    assert q["out_of_order_fixed"] >= 1
    assert q["forming_dropped"] == 1
    assert q["off_grid_dropped"] == 1
    assert q["invalid_ohlc_dropped"] == 1
    assert q["missing"] == 2          # indices 5 and 7
    assert q["n_bars"] == 8
    assert q["missing_pct"] == pytest.approx(0.2)
    assert q["max_gap_bars"] == 1
    assert q["zero_volume"] == 2
    assert q["flat_bars"] == 1
    assert q["excluded"] is True     # 20% > 0.5%

    # Duplicate kept the last retransmission.
    assert bars.close[2] == 103.0
    # Missing slots are explicit on the grid.
    assert not bars.present[5] and not bars.present[7]
    assert np.isnan(bars.close[5])
    # Grid values land on the right slot.
    assert bars.close[9] == 100.5


def test_build_bars_accepts_complete_series():
    tf = 3_600_000
    ts = np.arange(0, 20) * tf
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 5.0,
        }
    )
    bars, q = build_bars(df, "T/USDT:USDT", "H1", tf, 0, 19 * tf)
    assert q["missing"] == 0
    assert q["excluded"] is False
    assert bars.n == 20


def test_funding_coverage_and_missing_cuts():
    h8 = 8 * 3600 * 1000
    df = pd.DataFrame(
        {
            "timestamp": [8 * 3600 * 1000, 16 * 3600 * 1000, 32 * 3600 * 1000],
            "rate": [0.001, -0.002, 0.003],
        }
    )
    funding, q = build_funding(df, "T/USDT:USDT", interval_ms=h8)
    assert q["funding_duplicates"] == 0
    expected, present, pct = funding.coverage(0, 40 * 3600 * 1000)
    assert expected == 5           # 8, 16, 24, 32, 40
    assert present == 3
    assert pct == pytest.approx(0.6)
    assert funding.missing_in_window(0, 40 * 3600 * 1000) == [24 * 3600 * 1000, 40 * 3600 * 1000]
    assert funding.rate_at(16 * 3600 * 1000) == pytest.approx(-0.002)
    assert funding.rate_at(24 * 3600 * 1000) is None


def test_funding_duplicates_removed():
    h8 = 8 * 3600 * 1000
    df = pd.DataFrame({"timepoint": [h8, h8, 2 * h8], "fundingRate": [0.1, 0.2, 0.3]})
    funding, q = build_funding(df, "T/USDT:USDT", interval_ms=h8)
    assert q["funding_duplicates"] == 1
    assert len(funding.ts) == 2
    assert funding.rate_at(h8) == pytest.approx(0.2)


def test_last_closed_bar_open():
    tf = 15 * 60 * 1000
    now = 10 * tf + 1234
    assert last_closed_bar_open(now, tf) == 9 * tf


def test_kucoin_kline_row_mapping():
    from fetch_kucoin_data import parse_kline_row

    ts, o, h, l, c, v = parse_kline_row([0, 100.0, 110.0, 90.0, 105.0, 7.0, 123.0])
    assert (ts, o, h, l, c, v) == (0, 100.0, 110.0, 90.0, 105.0, 7.0)
    assert h >= max(o, c) and l <= min(o, c)
