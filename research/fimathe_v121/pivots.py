"""FIMATHE v1.2.1 - RAIZ pivots and structure (spec 8.2), pure functions.

RAIZ is an experimental algorithmic reconstruction [ENG]; fidelity to the
original methodology is pending. No I/O, no state.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence


@dataclass(frozen=True)
class Pivot:
    bar_index: int
    price: float
    kind: str  # "HIGH" | "LOW"
    confirmation_index: int


@dataclass(frozen=True)
class RaizChannel:
    trend: str  # "ALTA" | "BAIXA" | "NEUTRA"
    car: float
    cas: float
    h: float
    box_low: float
    box_high: float
    pivot_indices: tuple[int, int, int, int]


def is_pivot_high(highs: Sequence[float], i: int, lookback: int = 4) -> bool:
    """H_i > max(H_{i-L..i-1}) and H_i >= max(H_{i+1..i+L}); needs both sides."""
    if i - lookback < 0 or i + lookback >= len(highs):
        return False
    left = max(highs[i - lookback:i])
    right = max(highs[i + 1:i + lookback + 1])
    return highs[i] > left and highs[i] >= right


def is_pivot_low(lows: Sequence[float], i: int, lookback: int = 4) -> bool:
    if i - lookback < 0 or i + lookback >= len(lows):
        return False
    left = min(lows[i - lookback:i])
    right = min(lows[i + 1:i + lookback + 1])
    return lows[i] < left and lows[i] <= right


def confirmed_pivot_at(
    highs: Sequence[float], lows: Sequence[float], i: int, lookback: int = 4
) -> Optional[Pivot]:
    """Pivot known only at bar i+lookback. A bar that is both high and low is discarded."""
    is_high = is_pivot_high(highs, i, lookback)
    is_low = is_pivot_low(lows, i, lookback)
    if is_high == is_low:  # neither, or both (discarded per 8.2)
        return None
    kind = "HIGH" if is_high else "LOW"
    price = highs[i] if is_high else lows[i]
    return Pivot(bar_index=i, price=price, kind=kind, confirmation_index=i + lookback)


def raiz_channel(pivots: Sequence[Pivot]) -> Optional[RaizChannel]:
    """Channel from the last four alternating confirmed pivots (spec 8.2).

    Expects chronological order of confirmed pivots. Returns None when the last
    four are not alternating or the trend is neutral.
    """
    if len(pivots) < 4:
        return None
    last4 = list(pivots[-4:])
    kinds = [p.kind for p in last4]
    if kinds not in (["LOW", "HIGH", "LOW", "HIGH"], ["HIGH", "LOW", "HIGH", "LOW"]):
        return None
    if last4[0].kind == "LOW":
        f1, t1, f2, t2 = (p.price for p in last4)
    else:
        t1, f1, t2, f2 = (p.price for p in last4)

    if t2 > t1 and f2 > f1:
        trend = "ALTA"
    elif t2 < t1 and f2 < f1:
        trend = "BAIXA"
    else:
        trend = "NEUTRA"

    car = max(t2, f2)
    cas = min(t2, f2)
    h = car - cas
    if trend == "ALTA":
        box_low, box_high = cas - h, car
    elif trend == "BAIXA":
        box_low, box_high = cas, car + h
    else:
        box_low, box_high = cas, car

    return RaizChannel(
        trend=trend, car=car, cas=cas, h=h, box_low=box_low, box_high=box_high,
        pivot_indices=tuple(p.bar_index for p in last4),
    )
