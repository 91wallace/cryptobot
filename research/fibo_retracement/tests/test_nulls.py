"""Section 7.6 null tests.

(a) a driftless random walk built from fine intrabar steps and
(b) a day-block shuffle of its returns (volatility preserved).

In both cases the 95% CI of E_bruta must contain zero and the strategy must
never look significantly *positive* at alpha = 0.05.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from helpers import make_bars, make_context, make_meta, zero_funding
from fibo_sim import simulate_variant
from fibo_spec import variant_by_name
from fibo_stats import WeeklyBootstrap
from fibo_swings import detect_pivots, generate_signals, wilder_atr

TF = 3_600_000
N_BARS = 6_000


def random_walk_bars(n: int = N_BARS, seed: int = 11):
    """Consistent OHLC from fine intrabar steps (driftless log random walk)."""
    rng = np.random.default_rng(seed)
    price = 100.0
    rows = []
    for _ in range(n):
        open_ = price
        path = [open_]
        for _ in range(6):
            path.append(path[-1] * np.exp(rng.normal(0, 0.0015)))
        close = path[-1]
        high = max(path) * (1 + abs(rng.normal(0, 0.0002)))
        low = min(path) * (1 - abs(rng.normal(0, 0.0002)))
        rows.append((open_, high, low, close, 100.0))
        price = close
    return make_bars(rows)


def shuffle_days(bars, seed: int = 5, bars_per_day: int = 24):
    """Shuffle daily return blocks, preserving each day's volatility."""
    rng = np.random.default_rng(seed)
    closes = bars.close.copy()
    logret = np.diff(np.log(closes))
    n_days = len(logret) // bars_per_day
    usable = n_days * bars_per_day
    blocks = logret[:usable].reshape(n_days, bars_per_day)
    order = rng.permutation(n_days)
    shuffled = blocks[order].reshape(-1)
    new_closes = closes[0] * np.exp(np.concatenate([[0.0], np.cumsum(shuffled)]))
    rows = []
    prev = closes[0]
    for c in new_closes:
        hi = c * 1.0003
        lo = c * 0.9997
        o = min(max(prev, lo), hi)
        rows.append((o, hi, lo, c, 100.0))
        prev = c
    return make_bars(rows)


def _check_null(bars, variants=("F0382_A", "F050_A", "F0618_A", "BASE_A"), B: int = 500, seed: int = 99):
    atr = wilder_atr(bars)
    piv = detect_pivots(bars)
    signals = generate_signals(bars, atr, piv)
    assert len([s for s in signals if s.valid]) > 20
    ctx = make_context(bars, signals, make_meta(), zero_funding(bars.n, bars.tf_ms), piv, atr)
    boot = WeeklyBootstrap.build(int(bars.ts[0]), int(bars.ts[-1]), B=B, seed=seed)
    checked = 0
    for name in variants:
        res = simulate_variant(ctx, variant_by_name(name), "S0")
        frame = pd.DataFrame(res.trades)
        if len(frame) < 10:
            continue
        sums, counts = boot.per_week(frame, "R_gross")
        st = boot.stats(sums, counts)
        assert st["ci_low"] <= 0.0, f"{name}: CI lower {st['ci_low']} > 0 on null data (E={st['E']})"
        assert not (st["p_raw"] < 0.05 and st["E"] > 0), f"{name}: significantly positive on null data"
        checked += 1
    assert checked >= 2


def test_null_random_walk():
    _check_null(random_walk_bars())


def test_null_day_shuffled_returns():
    _check_null(shuffle_days(random_walk_bars()))
