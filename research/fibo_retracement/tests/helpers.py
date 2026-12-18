"""Shared fixtures for the Fibonacci study tests."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fibo_data import Bars, ContractMeta, FundingSeries  # noqa: E402
from fibo_swings import PivotSet, Signal  # noqa: E402

TF_MS = 3_600_000
PAIR = "TEST/USDT:USDT"
TIMEFRAME = "H1"


# ---------------------------------------------------------------------------
# Bars
# ---------------------------------------------------------------------------
def make_bars(
    rows: Sequence[Optional[Tuple[float, float, float, float, float]]],
    tf_ms: int = TF_MS,
    start_ts: int = 0,
    pair: str = PAIR,
    timeframe: str = TIMEFRAME,
) -> Bars:
    """Build a Bars object from ``(open, high, low, close, volume)`` rows.

    ``None`` marks a missing bar on the grid.
    """
    n = len(rows)
    o = np.full(n, np.nan)
    h = np.full(n, np.nan)
    l = np.full(n, np.nan)
    c = np.full(n, np.nan)
    v = np.full(n, np.nan)
    present = np.zeros(n, dtype=bool)
    for i, row in enumerate(rows):
        if row is None:
            continue
        o[i], h[i], l[i], c[i], v[i] = row
        present[i] = True
    ts = np.arange(start_ts, start_ts + n * tf_ms, tf_ms, dtype=np.int64)
    return Bars(pair, timeframe, tf_ms, ts, o, h, l, c, v, present)


def flat_rows(n: int, price: float = 100.0, spread: float = 0.5, volume: float = 10.0):
    return [(price, price + spread, price - spread, price, volume) for _ in range(n)]


def path_rows(closes: Sequence[float], spread: float = 0.5, volume: float = 10.0):
    """Consistent OHLC rows around a close path.

    ``high``/``low`` hug the close so that local extrema of the path are also
    strict fractal extrema; ``open`` is the previous close clipped into range.
    """
    rows = []
    prev = closes[0]
    for c in closes:
        hi = c + spread
        lo = c - spread
        o = min(max(prev, lo), hi)
        rows.append((o, hi, lo, c, volume))
        prev = c
    return rows


# ---------------------------------------------------------------------------
# Metadata / funding
# ---------------------------------------------------------------------------
def make_meta(
    tick: float = 0.1,
    lot: float = 1.0,
    multiplier: float = 1.0,
    mmr: float = 0.004,
    maker: float = 0.0002,
    taker: float = 0.0006,
    tiers: Optional[List[dict]] = None,
    min_contracts: Optional[float] = None,
) -> ContractMeta:
    return ContractMeta(
        pair=PAIR,
        symbol="TESTM",
        tick_size=tick,
        lot_size=lot,
        multiplier=multiplier,
        max_leverage=125,
        maker_fee=maker,
        taker_fee=taker,
        maintain_margin=mmr,
        mmr_tiers=tiers or [],
        min_contracts=min_contracts if min_contracts is not None else lot,
        funding_interval_ms=8 * 3600 * 1000,
    )


def zero_funding(n_bars: int, tf_ms: int = TF_MS) -> FundingSeries:
    """Zero-rate settlements on the 8h grid covering the bar history."""
    end = n_bars * tf_ms
    cuts = np.arange(0, end + 1, 8 * 3600 * 1000, dtype=np.int64)
    return FundingSeries(PAIR, cuts, np.zeros(len(cuts)), 8 * 3600 * 1000)


def make_funding(times: Sequence[int], rates: Sequence[float], interval_ms: int = 8 * 3600 * 1000) -> FundingSeries:
    return FundingSeries(PAIR, np.asarray(times, dtype=np.int64), np.asarray(rates, dtype=float), interval_ms)


# ---------------------------------------------------------------------------
# Signals / pivots / contexts
# ---------------------------------------------------------------------------
def make_signal(
    t: int = 10,
    o_idx: int = 0,
    direction: int = 1,
    E: float = 100.0,
    S: float = 10.0,
    origin_price: float = 90.0,
    valid: bool = True,
    reject_reason: Optional[str] = None,
    tf_ms: int = TF_MS,
    start_ts: int = 0,
) -> Signal:
    c = t + 5
    p0786 = E - 0.786 * S if direction == 1 else E + 0.786 * S
    return Signal(
        pair=PAIR,
        timeframe=TIMEFRAME,
        direction=direction,
        t=t,
        c=c,
        o_idx=o_idx,
        E=E,
        S=S,
        origin_price=origin_price,
        p0786=p0786,
        atr=1.0,
        confirm_ts=start_ts + (c + 1) * tf_ms,
        valid=valid,
        reject_reason=reject_reason,
    )


def empty_pivots(n: int) -> PivotSet:
    z = np.zeros(n, dtype=bool)
    last = np.full(n, -1, dtype=np.int64)
    return PivotSet(z, z, z, last, last, z, z)


def make_context(
    bars: Bars,
    signals: List[Signal],
    meta: Optional[ContractMeta] = None,
    funding: Optional[FundingSeries] = None,
    pivots: Optional[PivotSet] = None,
    atr: Optional[np.ndarray] = None,
):
    from fibo_sim import build_context

    if meta is None:
        meta = make_meta()
    if funding is None:
        funding = zero_funding(bars.n, bars.tf_ms)
    if pivots is None:
        pivots = empty_pivots(bars.n)
    if atr is None:
        atr = np.zeros(bars.n)
    return build_context(bars, meta, funding, signals, atr, pivots)
