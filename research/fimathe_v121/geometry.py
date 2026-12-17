"""FIMATHE v1.2.1 - pure geometry (spec section 6).

No I/O, no state, no pandas dependency: dataclasses and plain floats only.
The ATR is always supplied by the caller (it is frozen per operational day).

Spec references:
  6.1 Canal de Abertura (CA)
  6.2 Filtro e fatiamento
  6.3 Formacao de C1
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Sequence


class PriceMode(str, Enum):
    WICK = "WICK"
    BODY = "BODY"


class ChannelStatus(str, Enum):
    ACCEPTED = "ACCEPTED"
    INVALID = "INVALID"


@dataclass(frozen=True)
class Candle:
    """One complete OHLC candle. bar_index is the position in the session series."""

    bar_index: int
    open: float
    high: float
    low: float
    close: float


@dataclass(frozen=True)
class OpeningRange:
    """CA after the section 6.2 validation (and optional single slicing)."""

    car0: float
    cas0: float
    h0: float
    h: float
    atr_d1: float
    price_mode: PriceMode
    sliced: bool
    midpoint: Optional[float]
    ca_last_index: int
    status: ChannelStatus
    invalid_reason: Optional[str] = None


@dataclass(frozen=True)
class C1:
    """First close outside the original CA, with the section 6.3 box."""

    direction: str  # "ALTA" | "BAIXA"
    c1_ext: float
    box_low: float
    box_high: float
    stretched: bool
    car_effective: float
    cas_effective: float


def _validate_candles(candles: Sequence[Candle]) -> None:
    if len(candles) != 4:
        raise ValueError("CA formation requires exactly 4 complete candles")
    idx = [c.bar_index for c in candles]
    if idx != sorted(idx) or len(set(idx)) != 4:
        raise ValueError("CA candles must have strictly increasing bar_index")
    for c in candles:
        if c.high < c.low:
            raise ValueError("candle high < low")
        if not (c.low <= c.open <= c.high and c.low <= c.close <= c.high):
            raise ValueError("candle OHLC inconsistent")


def build_opening_range(
    candles: Sequence[Candle],
    atr_d1: float,
    alpha_min: float = 0.05,
    alpha_max: float = 0.15,
    price_mode: PriceMode = PriceMode.WICK,
    slice_oversized: bool = False,
) -> OpeningRange:
    """Build and validate the CA exactly as spec 6.1-6.2 (no second slicing)."""
    _validate_candles(candles)
    ca_last = candles[-1].bar_index

    if atr_d1 <= 0.0:
        return OpeningRange(
            car0=float("nan"), cas0=float("nan"), h0=float("nan"), h=float("nan"),
            atr_d1=atr_d1, price_mode=price_mode, sliced=False, midpoint=None,
            ca_last_index=ca_last, status=ChannelStatus.INVALID,
            invalid_reason="ATR_INVALID",
        )

    if price_mode == PriceMode.WICK:
        car0 = max(c.high for c in candles)
        cas0 = min(c.low for c in candles)
    elif price_mode == PriceMode.BODY:
        car0 = max(max(c.open, c.close) for c in candles)
        cas0 = min(min(c.open, c.close) for c in candles)
    else:  # pragma: no cover - enum guards this
        raise ValueError(f"unsupported price_mode: {price_mode}")

    h0 = car0 - cas0
    h_min = alpha_min * atr_d1
    h_max = alpha_max * atr_d1

    def _invalid(reason: str, h: float = float("nan"), sliced: bool = False,
                 mid: Optional[float] = None) -> OpeningRange:
        return OpeningRange(
            car0=car0, cas0=cas0, h0=h0, h=h, atr_d1=atr_d1, price_mode=price_mode,
            sliced=sliced, midpoint=mid, ca_last_index=ca_last,
            status=ChannelStatus.INVALID, invalid_reason=reason,
        )

    if h0 <= 0.0:
        return _invalid("H0_NON_POSITIVE")
    if h0 < h_min:
        return _invalid("H0_BELOW_MIN")
    if h0 <= h_max:
        return OpeningRange(
            car0=car0, cas0=cas0, h0=h0, h=h0, atr_d1=atr_d1, price_mode=price_mode,
            sliced=False, midpoint=None, ca_last_index=ca_last,
            status=ChannelStatus.ACCEPTED,
        )
    # h0 > h_max
    if not slice_oversized:
        return _invalid("H0_ABOVE_MAX")
    mid = (car0 + cas0) / 2.0
    h = h0 / 2.0
    if not (h_min <= h <= h_max):
        return _invalid("SLICED_H_OUT_OF_RANGE", h=h, sliced=True, mid=mid)
    return OpeningRange(
        car0=car0, cas0=cas0, h0=h0, h=h, atr_d1=atr_d1, price_mode=price_mode,
        sliced=True, midpoint=mid, ca_last_index=ca_last,
        status=ChannelStatus.ACCEPTED,
    )


def form_c1(opening_range: OpeningRange, candle: Candle) -> Optional[C1]:
    """Form C1 on the first close outside the ORIGINAL CA (spec 6.3).

    Returns None when the candle closes inside the original channel (nothing to form)
    or when the opening range is invalid.
    """
    if opening_range.status != ChannelStatus.ACCEPTED:
        return None
    if candle.bar_index <= opening_range.ca_last_index:
        raise ValueError("C1 can only form after the CA candles")

    car0, cas0, h = opening_range.car0, opening_range.cas0, opening_range.h

    if candle.close > car0:
        direction = "ALTA"
        cas_eff = opening_range.midpoint if opening_range.sliced else cas0
        car_eff = car0
        c1_ext = car_eff + h
        box_low, box_high = cas_eff, c1_ext
        stretched = candle.close > box_high
    elif candle.close < cas0:
        direction = "BAIXA"
        car_eff = opening_range.midpoint if opening_range.sliced else car0
        cas_eff = cas0
        c1_ext = cas_eff - h
        box_low, box_high = c1_ext, car_eff
        stretched = candle.close < box_low
    else:
        return None

    return C1(
        direction=direction,
        c1_ext=c1_ext,
        box_low=box_low,
        box_high=box_high,
        stretched=stretched,
        car_effective=car_eff,
        cas_effective=cas_eff,
    )


def breakout_trigger(prev_close: float, close: float, box_low: float, box_high: float) -> Optional[str]:
    """Spec 7.1 trigger on candle close. Returns "BUY", "SELL" or None."""
    if prev_close <= box_high and close > box_high:
        return "BUY"
    if prev_close >= box_low and close < box_low:
        return "SELL"
    return None
