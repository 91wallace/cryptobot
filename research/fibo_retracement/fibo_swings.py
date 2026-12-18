"""Causal swing detection and Fibonacci setup generation.

A fractal pivot at bar ``t`` only becomes knowable at the close of ``t + 5``.
Every quantity used to validate a swing is therefore computed from bars
``<= t + 5``; the truncation test in the test-suite checks this property.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from fibo_data import Bars
from fibo_spec import (
    ATR_PERIOD,
    CONFIRM_OFFSET,
    FRACTAL_N,
    INVALIDATION_LEVEL,
    MAX_SWING_BARS,
)


# ---------------------------------------------------------------------------
# ATR (Wilder)
# ---------------------------------------------------------------------------
def true_range(bars: Bars) -> np.ndarray:
    n = bars.n
    tr = np.full(n, np.nan, dtype=np.float64)
    if n == 0:
        return tr
    for i in range(n):
        if not bars.present[i]:
            continue
        h, l = bars.high[i], bars.low[i]
        if i == 0 or not bars.present[i - 1]:
            tr[i] = h - l
        else:
            prev_close = bars.close[i - 1]
            tr[i] = max(h - l, abs(h - prev_close), abs(l - prev_close))
    return tr


def wilder_atr(bars: Bars, period: int = ATR_PERIOD) -> np.ndarray:
    """Wilder ATR using only past data (NaN where undefined)."""
    tr = true_range(bars)
    n = bars.n
    atr = np.full(n, np.nan, dtype=np.float64)
    seed: List[float] = []
    prev = np.nan
    for i in range(n):
        x = tr[i]
        if not np.isfinite(x):
            atr[i] = prev  # carry the last estimate across a data gap
            continue
        if not np.isfinite(prev):
            seed.append(float(x))
            if len(seed) == period:
                prev = float(np.mean(seed))
                atr[i] = prev
        else:
            prev = (prev * (period - 1) + x) / period
            atr[i] = prev
    return atr


# ---------------------------------------------------------------------------
# Pivots
# ---------------------------------------------------------------------------
@dataclass
class PivotSet:
    top: np.ndarray            # bool per bar
    bottom: np.ndarray         # bool per bar
    double: np.ndarray         # bool per bar (both -> both discarded)
    last_top_before: np.ndarray
    last_bottom_before: np.ndarray
    top_confirmed_at: np.ndarray   # bool per bar k: a top pivot confirms at close k
    bottom_confirmed_at: np.ndarray


def detect_pivots(bars: Bars, n: int = FRACTAL_N) -> PivotSet:
    size = bars.n
    top = np.zeros(size, dtype=bool)
    bottom = np.zeros(size, dtype=bool)
    double = np.zeros(size, dtype=bool)
    for t in range(n, size - n):
        window = slice(t - n, t + n + 1)
        if not np.all(bars.present[window]):
            continue
        h = bars.high[t]
        l = bars.low[t]
        is_top = bool(h > np.max(bars.high[t - n : t])) and bool(h > np.max(bars.high[t + 1 : t + n + 1]))
        is_bot = bool(l < np.min(bars.low[t - n : t])) and bool(l < np.min(bars.low[t + 1 : t + n + 1]))
        if is_top and is_bot:
            # Double fractal: discard both (also as a future origin).
            double[t] = True
            continue
        top[t] = is_top
        bottom[t] = is_bot

    last_top = np.full(size, -1, dtype=np.int64)
    last_bottom = np.full(size, -1, dtype=np.int64)
    prev_t = prev_b = -1
    for i in range(size):
        last_top[i] = prev_t
        last_bottom[i] = prev_b
        if top[i]:
            prev_t = i
        if bottom[i]:
            prev_b = i

    top_confirmed = np.zeros(size, dtype=bool)
    bottom_confirmed = np.zeros(size, dtype=bool)
    for t in np.flatnonzero(top):
        if t + CONFIRM_OFFSET < size:
            top_confirmed[t + CONFIRM_OFFSET] = True
    for t in np.flatnonzero(bottom):
        if t + CONFIRM_OFFSET < size:
            bottom_confirmed[t + CONFIRM_OFFSET] = True
    return PivotSet(top, bottom, double, last_top, last_bottom, top_confirmed, bottom_confirmed)


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------
@dataclass
class Signal:
    pair: str
    timeframe: str
    direction: int          # +1 long, -1 short
    t: int                  # extreme bar
    c: int                  # confirmation bar (t + 5)
    o_idx: int              # origin bar
    E: float                # swing extreme
    S: float                # swing amplitude
    origin_price: float     # low[O] long / high[O] short
    p0786: float
    atr: float
    confirm_ts: int         # close timestamp of bar c
    valid: bool
    reject_reason: Optional[str] = None

    @property
    def key(self) -> Tuple[int, int]:
        return (self.c, self.direction)


def _validate_long(bars: Bars, t: int, o: int, atr: np.ndarray) -> Tuple[bool, Optional[str], float, float]:
    c = t + CONFIRM_OFFSET
    E = float(bars.high[t])
    S = E - float(bars.low[o])
    if bars.has_gap(o, c):
        return False, "gap_in_formation", E, S
    if S <= 0:
        return False, "degenerate_swing", E, S
    if not (E > float(np.max(bars.high[o:t]))):
        return False, "extreme_not_absolute_max", E, S
    if float(np.min(bars.low[o + 1 : c + 1])) <= float(bars.low[o]):
        return False, "origin_violated", E, S
    if not (float(bars.close[c]) >= E - INVALIDATION_LEVEL * S):
        return False, "close_below_0786", E, S
    if t - o > MAX_SWING_BARS:
        return False, "duration", E, S
    a = float(atr[c])
    if not np.isfinite(a) or S < 2 * a:
        return False, "amplitude_atr", E, S
    return True, None, E, S


def _validate_short(bars: Bars, t: int, o: int, atr: np.ndarray) -> Tuple[bool, Optional[str], float, float]:
    c = t + CONFIRM_OFFSET
    E = float(bars.low[t])
    S = float(bars.high[o]) - E
    if bars.has_gap(o, c):
        return False, "gap_in_formation", E, S
    if S <= 0:
        return False, "degenerate_swing", E, S
    if not (E < float(np.min(bars.low[o:t]))):
        return False, "extreme_not_absolute_min", E, S
    if float(np.max(bars.high[o + 1 : c + 1])) >= float(bars.high[o]):
        return False, "origin_violated", E, S
    if not (float(bars.close[c]) <= E + INVALIDATION_LEVEL * S):
        return False, "close_above_0786", E, S
    if t - o > MAX_SWING_BARS:
        return False, "duration", E, S
    a = float(atr[c])
    if not np.isfinite(a) or S < 2 * a:
        return False, "amplitude_atr", E, S
    return True, None, E, S


def generate_signals(
    bars: Bars, atr: Optional[np.ndarray] = None, pivots: Optional[PivotSet] = None
) -> List[Signal]:
    """All fractal-based setup candidates, confirmed at ``c = t + 5``.

    Invalid candidates are kept (``valid=False`` with a reason) so the signal
    funnel can report why they were discarded; the simulator only consumes the
    valid ones.
    """
    if atr is None:
        atr = wilder_atr(bars)
    piv = pivots if pivots is not None else detect_pivots(bars)
    out: List[Signal] = []
    for t in range(bars.n):
        c = t + CONFIRM_OFFSET
        if c >= bars.n:
            break
        if piv.top[t]:
            o = int(piv.last_bottom_before[t])
            if o >= 0:
                ok, reason, E, S = _validate_long(bars, t, o, atr)
                out.append(
                    Signal(
                        pair=bars.pair,
                        timeframe=bars.timeframe,
                        direction=1,
                        t=t,
                        c=c,
                        o_idx=o,
                        E=E,
                        S=S,
                        origin_price=float(bars.low[o]),
                        p0786=E - INVALIDATION_LEVEL * S,
                        atr=float(atr[c]),
                        confirm_ts=int(bars.ts[c]) + bars.tf_ms,
                        valid=ok,
                        reject_reason=reason,
                    )
                )
        if piv.bottom[t]:
            o = int(piv.last_top_before[t])
            if o >= 0:
                ok, reason, E, S = _validate_short(bars, t, o, atr)
                out.append(
                    Signal(
                        pair=bars.pair,
                        timeframe=bars.timeframe,
                        direction=-1,
                        t=t,
                        c=c,
                        o_idx=o,
                        E=E,
                        S=S,
                        origin_price=float(bars.high[o]),
                        p0786=E + INVALIDATION_LEVEL * S,
                        atr=float(atr[c]),
                        confirm_ts=int(bars.ts[c]) + bars.tf_ms,
                        valid=ok,
                        reject_reason=reason,
                    )
                )
    out.sort(key=lambda s: (s.c, s.t, s.direction))
    return out


def signals_by_confirmation(signals: List[Signal]) -> Dict[int, List[Signal]]:
    out: Dict[int, List[Signal]] = {}
    for sig in signals:
        out.setdefault(sig.c, []).append(sig)
    return out
