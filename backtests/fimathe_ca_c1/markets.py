"""Instrument specifications, DST-aware IANA session calendars, and rollover utilities for Forex & Metals."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Sequence, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd


TZ_UTC = ZoneInfo("UTC")
TZ_TOKYO = ZoneInfo("Asia/Tokyo")
TZ_LONDON = ZoneInfo("Europe/London")
TZ_NY = ZoneInfo("America/New_York")


@dataclass(frozen=True)
class InstrumentSpec:
    """Reference broker contract & cost specification for Forex / Metals / Crypto."""

    symbol: str
    asset_class: str  # FOREX | METAL | CRYPTO
    broker_reference: str
    contract_size: float  # units per 1.0 lot (XAUUSD=100 oz, EURUSD=100,000 EUR)
    tick_size: float
    tick_value: float  # USD value of 1 tick per 1.0 lot (when quote_to_account_fx=1.0)
    pip_size: float
    lot_size: float  # 1.0 standard lot
    min_lot: float
    lot_step: float
    quote_currency: str
    account_currency: str
    quote_to_account_fx: float
    max_leverage: float
    stop_out_level_pct: float
    commission_per_lot_rt_usd: float
    min_stop_distance_ticks: int
    swap_long_usd_per_lot_day: float
    swap_short_usd_per_lot_day: float
    chart_price_series: str = "BID"  # BID | MID
    daily_rollover_tz: str = "America/New_York"
    daily_open_hour_ny: int = 17  # 17:00 NY for FX, 18:00 NY for XAUUSD metals open
    fallback_spread_price: float = 0.0  # reference spread only when tick spread unavailable


FX_METAL_SPECS: Dict[str, InstrumentSpec] = {
    "XAUUSD": InstrumentSpec(
        symbol="XAUUSD",
        asset_class="METAL",
        broker_reference="IC_MARKETS_RAW_ECN_REF",
        contract_size=100.0,  # 100 troy oz per 1.0 lot
        tick_size=0.01,
        tick_value=1.0,  # 0.01 * 100 = $1.00 per tick per lot
        pip_size=0.10,
        lot_size=1.0,
        min_lot=0.01,
        lot_step=0.01,
        quote_currency="USD",
        account_currency="USD",
        quote_to_account_fx=1.0,
        max_leverage=20.0,
        stop_out_level_pct=50.0,
        commission_per_lot_rt_usd=7.0,
        min_stop_distance_ticks=0,
        swap_long_usd_per_lot_day=-18.0,
        swap_short_usd_per_lot_day=6.0,
        chart_price_series="BID",
        daily_rollover_tz="America/New_York",
        daily_open_hour_ny=18,  # Metals reopen at 18:00 NY after 17:00-18:00 daily break
        fallback_spread_price=0.20,
    ),
    "EURUSD": InstrumentSpec(
        symbol="EURUSD",
        asset_class="FOREX",
        broker_reference="IC_MARKETS_RAW_ECN_REF",
        contract_size=100000.0,
        tick_size=0.00001,
        tick_value=1.0,  # 0.00001 * 100,000 = $1.00 per pipette per lot
        pip_size=0.0001,
        lot_size=1.0,
        min_lot=0.01,
        lot_step=0.01,
        quote_currency="USD",
        account_currency="USD",
        quote_to_account_fx=1.0,
        max_leverage=30.0,
        stop_out_level_pct=50.0,
        commission_per_lot_rt_usd=7.0,
        min_stop_distance_ticks=0,
        swap_long_usd_per_lot_day=-7.5,
        swap_short_usd_per_lot_day=2.5,
        chart_price_series="BID",
        daily_rollover_tz="America/New_York",
        daily_open_hour_ny=17,
        fallback_spread_price=0.00003,
    ),
    "GBPUSD": InstrumentSpec(
        symbol="GBPUSD",
        asset_class="FOREX",
        broker_reference="IC_MARKETS_RAW_ECN_REF",
        contract_size=100000.0,
        tick_size=0.00001,
        tick_value=1.0,
        pip_size=0.0001,
        lot_size=1.0,
        min_lot=0.01,
        lot_step=0.01,
        quote_currency="USD",
        account_currency="USD",
        quote_to_account_fx=1.0,
        max_leverage=30.0,
        stop_out_level_pct=50.0,
        commission_per_lot_rt_usd=7.0,
        min_stop_distance_ticks=0,
        swap_long_usd_per_lot_day=-5.5,
        swap_short_usd_per_lot_day=1.5,
        chart_price_series="BID",
        daily_rollover_tz="America/New_York",
        daily_open_hour_ny=17,
        fallback_spread_price=0.00005,
    ),
}


def lot_value_per_price_unit(spec: InstrumentSpec, quote_to_account_fx: float | None = None) -> float:
    """Account-currency PnL per 1.0 price-unit move per 1.0 lot."""
    fx = spec.quote_to_account_fx if quote_to_account_fx is None else quote_to_account_fx
    return spec.contract_size * fx


def detect_non_trading_gaps(timestamps_utc: Sequence[pd.Timestamp], tf_minutes: int) -> np.ndarray:
    """Flag bar indices immediately following a non-trading gap (> 2x timeframe step)."""
    n = len(timestamps_utc)
    gaps = np.zeros(n, dtype=bool)
    if n < 2:
        return gaps
    ts_ns = pd.DatetimeIndex(timestamps_utc).asi8
    diffs_sec = np.diff(ts_ns) / 1e9
    thresh = 2.0 * tf_minutes * 60.0
    gaps[1:] = diffs_sec > thresh
    return gaps


def _crossing_triggers_for_tz(
    ts_index_utc: pd.DatetimeIndex,
    tz: ZoneInfo,
    anchor_hour: int,
    anchor_minute: int = 0,
) -> np.ndarray:
    """Detect the first bar on each local calendar day whose local time >= anchor_hour:anchor_minute."""
    n = len(ts_index_utc)
    out = np.zeros(n, dtype=bool)
    if n == 0:
        return out
    local_idx = ts_index_utc.tz_convert(tz)
    dates = local_idx.date
    mins = local_idx.hour * 60 + local_idx.minute
    target_min = anchor_hour * 60 + anchor_minute

    last_triggered_date = None
    for i in range(n):
        d = dates[i]
        m = int(mins[i])
        if d != last_triggered_date and m >= target_min:
            # Avoid triggering near end-of-day if market already jumped hours past anchor?
            # Allow up to +60 min tolerance after anchor (handles 5m/15m bars or minor open delay)
            if m <= target_min + 60:
                out[i] = True
            last_triggered_date = d
    return out


def precompute_session_triggers(
    timestamps_utc: Sequence[pd.Timestamp],
    spec: InstrumentSpec,
    mode: str,
    use_fixed_utc_anchors: bool = False,
) -> Dict[str, np.ndarray]:
    """Compute DST-aware IANA session trigger masks (or fixed-UTC control masks) per session."""
    idx_utc = pd.DatetimeIndex(timestamps_utc)
    if idx_utc.tz is None:
        idx_utc = idx_utc.tz_localize(TZ_UTC)

    if mode == "ABERTURA_DIA":
        if use_fixed_utc_anchors:
            # Arbitrary fixed 00:00 UTC control
            return {"DIA": _crossing_triggers_for_tz(idx_utc, TZ_UTC, 0, 0)}
        tz_roll = ZoneInfo(spec.daily_rollover_tz)
        return {"DIA": _crossing_triggers_for_tz(idx_utc, tz_roll, spec.daily_open_hour_ny, 0)}

    if mode == "TRES_SESSOES":
        if use_fixed_utc_anchors:
            return {
                "ASIA": _crossing_triggers_for_tz(idx_utc, TZ_UTC, 0, 0),
                "LONDRES": _crossing_triggers_for_tz(idx_utc, TZ_UTC, 8, 0),
                "NOVA_YORK": _crossing_triggers_for_tz(idx_utc, TZ_UTC, 13, 0),
            }
        return {
            "ASIA": _crossing_triggers_for_tz(idx_utc, TZ_TOKYO, 9, 0),
            "LONDRES": _crossing_triggers_for_tz(idx_utc, TZ_LONDON, 8, 0),
            "NOVA_YORK": _crossing_triggers_for_tz(idx_utc, TZ_NY, 8, 0),
        }

    return {}


def precompute_rollover_flags(
    timestamps_utc: Sequence[pd.Timestamp],
    spec: InstrumentSpec,
) -> Tuple[np.ndarray, np.ndarray]:
    """Return (is_rollover, is_triple_wednesday) arrays at 17:00 America/New_York rollover."""
    idx_utc = pd.DatetimeIndex(timestamps_utc)
    if idx_utc.tz is None:
        idx_utc = idx_utc.tz_localize(TZ_UTC)
    tz_roll = ZoneInfo(spec.daily_rollover_tz)
    local_idx = idx_utc.tz_convert(tz_roll)

    n = len(local_idx)
    is_roll = np.zeros(n, dtype=bool)
    is_triple = np.zeros(n, dtype=bool)
    if n < 2:
        return is_roll, is_triple

    # Rollover day shifts at 17:00 NY: shift timestamps by +7h so rollover crosses midnight of shifted date!
    shifted = local_idx + pd.Timedelta(hours=7)
    shifted_dates = shifted.date
    shifted_weekdays = shifted.weekday  # Wednesday rollover crosses into Thursday shifted date (weekday==3)

    prev_d = shifted_dates[0]
    for i in range(1, n):
        cur_d = shifted_dates[i]
        if cur_d != prev_d:
            is_roll[i] = True
            # Wednesday 17:00 NY -> shifted weekday becomes 3 (Thursday) when crossing from Wednesday
            if shifted_weekdays[i] == 3:
                is_triple[i] = True
            prev_d = cur_d
    return is_roll, is_triple
