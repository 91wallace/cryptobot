"""Kaggle <=90-Day Multi-Pair Backtest: Shadow H V1.00 vs Shadow H V1.10 (Fixed & DynCap8).

Downloads real KuCoin Futures contract specs, funding rates, 15m OHLCV (<=90 days),
and 4h OHLCV (145 days: prior 55d causal EMA200 warmup + <=90d evaluation window)
directly inside Kaggle CPU runtime. Evaluates strictly <= 90 calendar days per pair.

Compares:
- V1_00_BASE: Exact live Shadow H v1.0.0 behavior (L10 Fixed_8, SMA ATR14, unconstrained risk,
  raw skip counting on crossed BBO levels).
- V1_10_FIXED: Shadow H V1.10 fork (Wilder ATR14, Phase-15 risk parity, strict_post_only,
  skip transition deduplication, passive BBO exit TP repricing, real contractSize/lotSize).
- V1_10_DYNCAP8: Shadow H V1.10 Dynamic Cap 8 (same V1.10 fixes + dynamic_cap_levels=8,
  10% margin reserve, fixed_l10_fallback=True).
- BUY_HOLD_1X: Unleveraged 1x buy-and-hold reference over identical evaluation window.
"""
from __future__ import annotations

import json
import math
import time
import traceback
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests

KUCOIN_FUTURES_BASE = "https://api-futures.kucoin.com"

PAIRS_UNIVERSE: List[str] = [
    "SOLUSDTM",
    "ETHUSDTM",
    "XBTUSDTM",
    "XRPUSDTM",
    "BNBUSDTM",
    "LTCUSDTM",
    "SUIUSDTM",
    "LINKUSDTM",
    "ADAUSDTM",
    "NEARUSDTM",
    "AVAXUSDTM",
    "DOGEUSDTM",
]

CAPITAL_TIERS: List[float] = [33.07, 100.0]

D0_SPEC: Dict[str, Any] = {
    "period": 200,
    "min_dist_pct": 0.003,
    "min_slope_pct": 0.0005,
    "slope_lookback": 3,
    "confirm_bars": 2,
    "tf_minutes": 240,
}


@dataclass(frozen=True)
class SimConfig:
    capital_usdt: float = 100.0
    leverage: float = 3.0
    range_atr_mult: float = 6.0
    step_atr_mult: float = 1.0
    min_step_pct: float = 0.35
    max_levels: int = 10
    maker_fee: float = 0.0002
    taker_fee: float = 0.0006
    slippage: float = 0.0001
    contract_size: float = 0.1
    min_contracts: float = 1.0
    min_order_notional_usdt: float = 5.0
    maintenance_margin_rate: float = 0.005
    stop_mode: str = "atr_2.0"
    cooldown_bars: int = 8
    dynamic_levels: bool = False
    dynamic_cap_levels: Optional[int] = None
    fixed_l10_fallback: bool = False
    margin_reserve_pct: float = 0.0
    min_econ_notional_usdt: float = 15.0
    enforce_risk_limits: bool = False
    max_exposure_mult: float = 3.0
    max_margin_util_pct: float = 0.85
    min_liq_dist_pct: float = 0.15
    dd_circuit_breaker_pct: float = 0.25
    post_only_init: str = "original"  # "original" | "strict_post_only"
    atr_mode: str = "wilder"  # "wilder" | "sma"
    reprice_crossed_tp: bool = True
    seed: int = 42


def _ema_numpy(values: np.ndarray, timeperiod: int) -> np.ndarray:
    n = len(values)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < timeperiod or timeperiod <= 0:
        return out
    k = 2.0 / (timeperiod + 1.0)
    seed = float(np.mean(values[:timeperiod]))
    out[timeperiod - 1] = seed
    prev = seed
    for i in range(timeperiod, n):
        prev = values[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def calc_atr_wilder(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, timeperiod: int = 14) -> np.ndarray:
    """Exact TA-Lib / engine._atr_numpy Wilder ATR."""
    n = len(closes)
    out = np.full(n, np.nan, dtype=np.float64)
    if n <= timeperiod or timeperiod <= 0:
        return out
    tr = np.empty(n, dtype=np.float64)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    prev = float(np.mean(tr[1 : timeperiod + 1]))
    out[timeperiod] = prev
    for i in range(timeperiod + 1, n):
        prev = (prev * (timeperiod - 1) + tr[i]) / timeperiod
        out[i] = prev
    return out


def calc_atr_sma(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, timeperiod: int = 14) -> np.ndarray:
    """SMA ATR matching Shadow H v1.0.0 live _calc_atr14."""
    n = len(closes)
    tr = np.empty(n, dtype=np.float64)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    return pd.Series(tr).rolling(timeperiod).mean().to_numpy(dtype=np.float64)


def compute_ema_direction_v2(
    htf_df: pd.DataFrame,
    period: int = 200,
    min_dist_pct: float = 0.003,
    min_slope_pct: float = 0.0005,
    slope_lookback: int = 3,
    confirm_bars: int = 2,
    tf_minutes: int = 240,
) -> pd.Series:
    closes = htf_df["close"].to_numpy(dtype=np.float64)
    ema = _ema_numpy(closes, period)
    confirmed: List[str] = []
    current_state = "STANDBY"
    streak_signal = "STANDBY"
    streak_count = 0

    for i in range(len(closes)):
        if i < period + slope_lookback or np.isnan(ema[i]) or np.isnan(ema[i - slope_lookback]) or ema[i] <= 0:
            raw = "STANDBY"
        else:
            dist_pct = (closes[i] - ema[i]) / ema[i]
            slope_pct = (ema[i] - ema[i - slope_lookback]) / ema[i - slope_lookback]
            if dist_pct >= min_dist_pct and slope_pct >= min_slope_pct:
                raw = "LONG"
            elif dist_pct <= -min_dist_pct and slope_pct <= -min_slope_pct:
                raw = "SHORT"
            else:
                raw = "STANDBY"
        if raw == streak_signal:
            streak_count += 1
        else:
            streak_signal = raw
            streak_count = 1
        if streak_count >= confirm_bars:
            current_state = streak_signal
        confirmed.append(current_state)

    close_times = pd.to_datetime(htf_df["timestamp"], utc=True) + pd.Timedelta(minutes=tf_minutes)
    return pd.Series(confirmed, index=pd.DatetimeIndex(close_times), name="dir_v2")


def align_htf_signal_to_ltf(ltf_df: pd.DataFrame, htf_signal: pd.Series) -> List[str]:
    ltf_ts = pd.DataFrame({"ts": pd.to_datetime(ltf_df["timestamp"], utc=True)}).sort_values("ts")
    htf_df_sig = pd.DataFrame({"ts": htf_signal.index, "sig": htf_signal.values}).sort_values("ts")
    merged = pd.merge_asof(ltf_ts, htf_df_sig, on="ts", direction="backward")
    return [str(x) if pd.notna(x) else "STANDBY" for x in merged["sig"]]


def _quantize_qty(
    notional: float,
    price: float,
    contract_size: float,
    min_contracts: float,
    min_order_notional_usdt: float,
) -> float:
    if price <= 0 or contract_size <= 0 or notional < min_order_notional_usdt:
        return 0.0
    contracts = math.floor((notional / price) / contract_size)
    if contracts < min_contracts:
        return 0.0
    return contracts * contract_size


def _build_fast_grid_plan(mid: float, atr: float, curr_eq: float, config: SimConfig) -> Optional[Dict[str, Any]]:
    if atr <= 0:
        atr = mid * 0.005
    half_range = max(atr * config.range_atr_mult, mid * 0.015)
    lower = max(mid * 0.2, mid - half_range)
    upper = mid + half_range
    total_span_pct = ((upper - lower) / lower) * 100.0

    grid_type = "arithmetic" if total_span_pct < 20.0 else "geometric"
    round_trip_cost = (2.0 * config.maker_fee) + config.slippage
    min_step_pct = max((round_trip_cost * 100.0) * 1.5, 0.12, config.min_step_pct)
    target_step_pct = max((atr * config.step_atr_mult / mid) * 100.0, min_step_pct)

    usable_eq = curr_eq * (1.0 - config.margin_reserve_pct)
    notional_budget = usable_eq * config.leverage

    if config.dynamic_levels:
        min_slot_notional = max(
            config.min_order_notional_usdt,
            config.min_contracts * config.contract_size * mid,
            config.min_econ_notional_usdt,
        )
        cap_lvl = config.dynamic_cap_levels if config.dynamic_cap_levels is not None else config.max_levels
        max_slots_cap = int(notional_budget // min_slot_notional)
        max_slots_geo = max(1, int(total_span_pct // min_step_pct))
        eff_slots = min(cap_lvl - 1, max_slots_cap, max_slots_geo)
        if eff_slots < 3:
            if config.fixed_l10_fallback:
                raw_intervals = int(round(total_span_pct / target_step_pct))
                num_intervals = max(3, min(10 - 1, raw_intervals))
                num_levels = num_intervals + 1
            else:
                return None
        else:
            num_levels = eff_slots + 1
    else:
        raw_intervals = int(round(total_span_pct / target_step_pct))
        num_intervals = max(3, min(config.max_levels - 1, raw_intervals))
        num_levels = num_intervals + 1
        if config.min_step_pct > 0:
            est_step = total_span_pct / max(1, num_levels - 1)
            if est_step < config.min_step_pct:
                num_levels = max(4, min(config.max_levels, int(total_span_pct / config.min_step_pct) + 1))

    if grid_type == "arithmetic":
        levels = [round(float(x), 8) for x in np.linspace(lower, upper, num_levels)]
    else:
        ratio = (upper / lower) ** (1.0 / (num_levels - 1))
        levels = [round(float(lower * (ratio ** i)), 8) for i in range(num_levels)]

    step_pct = ((levels[1] / levels[0]) - 1.0) * 100.0
    net_profit_pct = step_pct - (2.0 * config.maker_fee * 100.0) - (config.slippage * 100.0)
    while net_profit_pct <= 0.02 and num_levels > 4:
        num_levels -= 1
        if grid_type == "arithmetic":
            levels = [round(float(x), 8) for x in np.linspace(lower, upper, num_levels)]
        else:
            ratio = (upper / lower) ** (1.0 / (num_levels - 1))
            levels = [round(float(lower * (ratio ** i)), 8) for i in range(num_levels)]
        step_pct = ((levels[1] / levels[0]) - 1.0) * 100.0
        net_profit_pct = step_pct - (2.0 * config.maker_fee * 100.0) - (config.slippage * 100.0)

    stop_low = round(lower - 2.0 * atr, 8)
    stop_high = round(upper + 2.0 * atr, 8)
    slots = num_levels - 1
    notional_per_slot = notional_budget / slots

    return {
        "grid_type": grid_type,
        "lower_price": round(lower, 8),
        "upper_price": round(upper, 8),
        "num_levels": num_levels,
        "levels": levels,
        "target_step_pct": round(target_step_pct, 6),
        "effective_step_pct": round(step_pct, 6),
        "atr_14": round(atr, 8),
        "notional_per_grid_usdt": round(notional_per_slot, 4),
        "hard_stop_low": stop_low,
        "hard_stop_high": stop_high,
    }


def make_variant_config(
    variant: str,
    capital_usdt: float,
    contract_size: float,
    min_contracts: float,
) -> SimConfig:
    base = SimConfig(
        capital_usdt=capital_usdt,
        contract_size=contract_size,
        min_contracts=min_contracts,
        min_order_notional_usdt=max(5.0, min_contracts * contract_size * 0.0),
    )
    if variant == "V1_00_BASE":
        return replace(
            base,
            enforce_risk_limits=False,
            post_only_init="original",
            atr_mode="sma",
            reprice_crossed_tp=False,
        )
    if variant == "V1_10_FIXED":
        return replace(
            base,
            enforce_risk_limits=True,
            post_only_init="strict_post_only",
            atr_mode="wilder",
            reprice_crossed_tp=True,
        )
    if variant == "V1_10_DYNCAP8":
        return replace(
            base,
            max_levels=20,
            dynamic_levels=True,
            dynamic_cap_levels=8,
            fixed_l10_fallback=False,
            margin_reserve_pct=0.10,
            min_econ_notional_usdt=15.0,
            enforce_risk_limits=True,
            post_only_init="strict_post_only",
            atr_mode="wilder",
            reprice_crossed_tp=True,
        )
    raise ValueError(f"Unknown variant: {variant}")


def simulate_grid_variant(
    symbol: str,
    df_15m: pd.DataFrame,
    df_4h: pd.DataFrame,
    funding_map: Dict[pd.Timestamp, float],
    contract_size: float,
    min_contracts: float,
    capital_usdt: float,
    variant: str = "V1_10_FIXED",
    eval_days: int = 90,
) -> Dict[str, Any]:
    """Causal <=90d simulation comparing V1.00 baseline vs V1.10 fixes."""
    if eval_days > 90:
        raise ValueError("eval_days must not exceed 90 days")
    cfg = make_variant_config(variant, capital_usdt, contract_size, min_contracts)

    df_15 = df_15m.copy()
    df_15["timestamp"] = pd.to_datetime(df_15["timestamp"], utc=True)
    df_15 = df_15.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)

    df_4 = df_4h.copy()
    df_4["timestamp"] = pd.to_datetime(df_4["timestamp"], utc=True)
    df_4 = df_4.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)

    # Strictly bound evaluation window to latest <= eval_days
    end_ts = pd.Timestamp(df_15["timestamp"].iloc[-1])
    cutoff_ts = end_ts - pd.Timedelta(days=eval_days)
    eval_mask = df_15["timestamp"] >= cutoff_ts
    first_eval_idx = int(np.argmax(eval_mask.to_numpy())) if eval_mask.any() else 20
    start_idx = max(20, first_eval_idx)
    if len(df_15) <= start_idx + 10:
        raise RuntimeError(f"Insufficient 15m rows for {symbol}: {len(df_15)}")

    htf_sig = compute_ema_direction_v2(df_4, **D0_SPEC)
    sig_series = align_htf_signal_to_ltf(df_15, htf_sig)

    highs = df_15["high"].to_numpy(dtype=np.float64)
    lows = df_15["low"].to_numpy(dtype=np.float64)
    closes = df_15["close"].to_numpy(dtype=np.float64)
    ts_index = pd.DatetimeIndex(df_15["timestamp"])
    atr_arr = (
        calc_atr_wilder(highs, lows, closes, 14)
        if cfg.atr_mode == "wilder"
        else calc_atr_sma(highs, lows, closes, 14)
    )

    eval_span_days = round((ts_index[-1] - ts_index[start_idx]).total_seconds() / 86400.0, 2)
    ref_price = float(closes[start_idx])
    min_order_notional = max(cfg.min_order_notional_usdt, cfg.min_contracts * cfg.contract_size * ref_price)

    if cfg.dynamic_levels and not cfg.fixed_l10_fallback:
        min_slot_need = max(min_order_notional, cfg.min_econ_notional_usdt)
        est_slot = (cfg.capital_usdt * (1.0 - cfg.margin_reserve_pct) * cfg.leverage) / 3.0
        infeasible = est_slot < min_slot_need
    else:
        approx_slots = max(3, min(cfg.max_levels - 1, 9))
        est_slot = (cfg.capital_usdt * cfg.leverage) / approx_slots
        infeasible = est_slot < min_order_notional

    if infeasible:
        return {
            "symbol": symbol,
            "variant": variant,
            "feasibility_status": "INFEASIBLE_MIN_NOTIONAL",
            "min_lot_notional_usdt": round(cfg.min_contracts * cfg.contract_size * ref_price, 2),
            "capital_initial": round(capital_usdt, 2),
            "capital_final": round(capital_usdt, 2),
            "net_pnl_usdt": 0.0,
            "net_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "profit_factor": 0.0,
            "cycles_total": 0,
            "hard_stops": 0,
            "total_fees_usdt": 0.0,
            "net_funding_usdt": 0.0,
            "quantization_loss_pct": 0.0,
            "cb_tripped": False,
            "post_only_skips_raw": 0,
            "post_only_skips_transitions": 0,
            "tp_reprice_exits": 0,
            "eval_span_days": eval_span_days,
        }

    gross_cycles = 0.0
    gross_stops = 0.0
    maker_fees = 0.0
    taker_fees = 0.0
    slippage_cost = 0.0
    net_funding = 0.0
    cycles_total = 0
    hard_stops = 0
    cb_tripped = False
    bankrupt = False
    cooldown = 0
    skips_raw = 0
    skips_transitions = 0
    tp_reprice_exits = 0
    peak_eq = cfg.capital_usdt

    active_plan: Optional[Dict[str, Any]] = None
    active_dir: Optional[str] = None
    draining = False
    session_open_bar = start_idx
    holdings_qty: List[float] = []
    entry_prices: List[float] = []
    entry_bars: List[int] = []
    crossed_flags: List[bool] = []
    notional_per_slot = 0.0

    cycle_pnls: List[float] = []
    stop_pnls: List[float] = []
    theo_notionals: List[float] = []
    quant_notionals: List[float] = []
    eq_vals = np.empty(len(df_15) - start_idx, dtype=np.float64)
    prev_close = float(closes[start_idx - 1])

    def _realized() -> float:
        return gross_cycles + gross_stops + net_funding - maker_fees - taker_fees - slippage_cost

    def _liquidate(exit_px: float, is_stop: bool) -> None:
        nonlocal gross_stops, hard_stops, taker_fees, slippage_cost, active_plan, active_dir, draining, cooldown, bankrupt
        net_delta = 0.0
        for i, q in enumerate(holdings_qty):
            if q <= 0.0:
                continue
            g = q * (exit_px - entry_prices[i]) if active_dir == "LONG" else q * (entry_prices[i] - exit_px)
            s = q * exit_px * cfg.slippage
            f = q * exit_px * cfg.taker_fee
            gross_stops += g
            taker_fees += f
            slippage_cost += s
            net_delta += g - f - s
            holdings_qty[i] = 0.0
            entry_prices[i] = 0.0
            entry_bars[i] = -1
        if is_stop:
            hard_stops += 1
            stop_pnls.append(net_delta)
        if cfg.capital_usdt + _realized() <= 0.0:
            gross_stops += -(cfg.capital_usdt + _realized())
            bankrupt = True
        cooldown = cfg.cooldown_bars
        active_plan = None
        active_dir = None
        draining = False

    for idx in range(start_idx, len(df_15)):
        ts = pd.Timestamp(ts_index[idx])
        low = float(lows[idx])
        high = float(highs[idx])
        close = float(closes[idx])
        desired_dir = sig_series[idx]

        if bankrupt:
            eq_vals[idx - start_idx] = 0.0
            prev_close = close
            continue

        if active_plan is not None and active_dir is not None and ts in funding_map:
            rate = funding_map[ts]
            signed_notional = sum(holdings_qty) * close * (1.0 if active_dir == "LONG" else -1.0)
            net_funding += -signed_notional * rate

        if active_plan is not None and desired_dir != active_dir:
            draining = True

        if active_plan is None:
            if cfg.enforce_risk_limits and cb_tripped:
                pass
            elif cooldown > 0:
                cooldown -= 1
            else:
                curr_eq = cfg.capital_usdt + _realized()
                if curr_eq <= cfg.min_order_notional_usdt / max(1e-6, cfg.leverage):
                    bankrupt = True
                elif desired_dir in ("LONG", "SHORT"):
                    atr_v = float(atr_arr[idx - 1]) if np.isfinite(atr_arr[idx - 1]) else close * 0.005
                    plan = _build_fast_grid_plan(prev_close, atr_v, curr_eq, cfg)
                    if plan is not None:
                        active_plan = plan
                        active_dir = desired_dir
                        draining = False
                        session_open_bar = idx
                        slots = plan["num_levels"] - 1
                        holdings_qty = [0.0] * slots
                        entry_prices = [0.0] * slots
                        entry_bars = [-1] * slots
                        crossed_flags = [False] * slots
                        notional_per_slot = plan["notional_per_grid_usdt"]

        if active_plan is not None and active_dir is not None:
            levels = active_plan["levels"]
            slots = len(levels) - 1
            worst_px = low if active_dir == "LONG" else high
            unr_worst = sum(
                holdings_qty[i] * (worst_px - entry_prices[i]) if active_dir == "LONG" else holdings_qty[i] * (entry_prices[i] - worst_px)
                for i in range(slots) if holdings_qty[i] > 0.0
            )
            open_not_worst = sum(holdings_qty) * worst_px
            if open_not_worst > 0 and (cfg.capital_usdt + _realized() + unr_worst) <= open_not_worst * cfg.maintenance_margin_rate:
                _liquidate(worst_px, is_stop=True)
                bankrupt = True
            elif active_dir == "LONG" and low <= active_plan["hard_stop_low"]:
                _liquidate(active_plan["hard_stop_low"], is_stop=True)
            elif active_dir == "SHORT" and high >= active_plan["hard_stop_high"]:
                _liquidate(active_plan["hard_stop_high"], is_stop=True)
            else:
                # Exit checks
                for i in range(slots):
                    if holdings_qty[i] <= 0.0 or entry_bars[i] >= idx:
                        continue
                    lvl_low, lvl_high = levels[i], levels[i + 1]
                    tgt_px = lvl_high if active_dir == "LONG" else lvl_low

                    # Passive BBO recovery when open gaps beyond TP in profit
                    gap_beyond = (
                        (active_dir == "LONG" and prev_close > tgt_px and high >= prev_close)
                        or (active_dir == "SHORT" and prev_close < tgt_px and low <= prev_close)
                    )
                    if gap_beyond and cfg.reprice_crossed_tp:
                        exit_px = prev_close
                        tp_reprice_exits += 1
                        hit_exit = True
                    elif gap_beyond and not cfg.reprice_crossed_tp:
                        # v1.00 skips crossed exit until price retraces into level
                        hit_exit = (high > tgt_px) if active_dir == "LONG" else (low < tgt_px)
                        exit_px = tgt_px
                    else:
                        hit_exit = (high > tgt_px) if active_dir == "LONG" else (low < tgt_px)
                        exit_px = tgt_px

                    if hit_exit:
                        q = holdings_qty[i]
                        g = q * (exit_px - entry_prices[i]) if active_dir == "LONG" else q * (entry_prices[i] - exit_px)
                        f = q * exit_px * cfg.maker_fee
                        gross_cycles += g
                        maker_fees += f
                        cycle_pnls.append(g - f)
                        cycles_total += 1
                        holdings_qty[i] = 0.0
                        entry_prices[i] = 0.0
                        entry_bars[i] = -1

                # Entry checks
                if not draining and not (cfg.enforce_risk_limits and cb_tripped):
                    for i in range(slots):
                        if holdings_qty[i] > 0.0:
                            crossed_flags[i] = False
                            continue
                        in_px = levels[i] if active_dir == "LONG" else levels[i + 1]
                        is_crossed = (in_px >= prev_close * 0.9998) if active_dir == "LONG" else (in_px <= prev_close * 1.0002)
                        if is_crossed:
                            skips_raw += 1
                            if not crossed_flags[i]:
                                skips_transitions += 1
                                crossed_flags[i] = True
                            if idx == session_open_bar and cfg.post_only_init == "strict_post_only":
                                continue
                            if idx > session_open_bar:
                                continue
                        else:
                            crossed_flags[i] = False

                        hit_in = (
                            (low < in_px and in_px <= max(prev_close, high))
                            if active_dir == "LONG"
                            else (high > in_px and min(prev_close, low) <= in_px)
                        )
                        if not hit_in:
                            continue

                        qty = _quantize_qty(notional_per_slot, in_px, cfg.contract_size, cfg.min_contracts, min_order_notional)
                        if qty <= 0.0:
                            continue

                        if cfg.enforce_risk_limits:
                            cur_open_not = sum(holdings_qty) * close
                            cur_unr = sum(
                                holdings_qty[j] * (close - entry_prices[j]) if active_dir == "LONG" else holdings_qty[j] * (entry_prices[j] - close)
                                for j in range(slots) if holdings_qty[j] > 0.0
                            )
                            cur_eq_mtm = max(1e-9, cfg.capital_usdt + _realized() + cur_unr)
                            new_tot = cur_open_not + qty * in_px
                            margin_req = new_tot / max(1e-9, cfg.leverage)
                            liq_dist = (cur_eq_mtm - new_tot * cfg.maintenance_margin_rate) / max(1e-9, new_tot)
                            if (
                                new_tot > cur_eq_mtm * cfg.max_exposure_mult
                                or margin_req > cur_eq_mtm * cfg.max_margin_util_pct
                                or liq_dist < cfg.min_liq_dist_pct
                            ):
                                continue

                        theo_notionals.append(notional_per_slot)
                        quant_notionals.append(qty * in_px)
                        maker_fees += qty * in_px * cfg.maker_fee
                        holdings_qty[i] = qty
                        entry_prices[i] = in_px
                        entry_bars[i] = idx

                if draining and all(q == 0.0 for q in holdings_qty):
                    active_plan = None
                    active_dir = None
                    draining = False
                    cooldown = 0

        unr = 0.0
        if active_plan is not None and active_dir is not None:
            for i, q in enumerate(holdings_qty):
                if q > 0.0:
                    unr += q * (close - entry_prices[i]) if active_dir == "LONG" else q * (entry_prices[i] - close)
        eq_now = max(0.0, cfg.capital_usdt + _realized() + unr)
        peak_eq = max(peak_eq, eq_now)
        if cfg.enforce_risk_limits and peak_eq > 0.0 and ((peak_eq - eq_now) / peak_eq) >= cfg.dd_circuit_breaker_pct:
            cb_tripped = True
        eq_vals[idx - start_idx] = eq_now
        prev_close = close

    eq_series = pd.Series(eq_vals, index=ts_index[start_idx:])
    daily_eq = eq_series.resample("1D").last().dropna()
    daily_rets = daily_eq.pct_change().dropna()
    sharpe = 0.0
    sortino = 0.0
    if len(daily_rets) >= 2 and float(daily_rets.std(ddof=1)) > 1e-12:
        mr = float(daily_rets.mean())
        sd = float(daily_rets.std(ddof=1))
        down = daily_rets[daily_rets < 0]
        dsd = float(np.sqrt(np.mean(down ** 2))) if len(down) > 0 else sd
        sharpe = (mr / sd) * math.sqrt(365.0)
        sortino = (mr / dsd) * math.sqrt(365.0) if dsd > 1e-12 else 0.0

    peaks = eq_series.cummax().replace(0, np.nan)
    max_dd = float(((eq_series - peaks) / peaks).min() * 100.0) if not eq_series.empty else 0.0
    final_eq = float(eq_vals[-1])
    net_pnl = final_eq - capital_usdt
    net_ret = (net_pnl / capital_usdt) * 100.0
    outcomes = cycle_pnls + stop_pnls
    wins = sum(x for x in outcomes if x > 0)
    losses = sum(abs(x) for x in outcomes if x < 0)
    pf = (wins / losses) if losses > 1e-12 else (99.9 if wins > 0 else 0.0)
    q_loss_pct = (
        max(0.0, (1.0 - float(np.mean(quant_notionals)) / float(np.mean(theo_notionals))) * 100.0)
        if theo_notionals and float(np.mean(theo_notionals)) > 0
        else 0.0
    )

    return {
        "symbol": symbol,
        "variant": variant,
        "feasibility_status": "OK",
        "capital_initial": round(capital_usdt, 2),
        "capital_final": round(final_eq, 4),
        "net_pnl_usdt": round(net_pnl, 4),
        "net_return_pct": round(net_ret, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "sharpe": round(sharpe, 2),
        "sortino": round(sortino, 2),
        "profit_factor": round(pf, 3),
        "cycles_total": int(cycles_total),
        "hard_stops": int(hard_stops),
        "total_fees_usdt": round(maker_fees + taker_fees + slippage_cost, 4),
        "net_funding_usdt": round(net_funding, 4),
        "quantization_loss_pct": round(q_loss_pct, 2),
        "cb_tripped": bool(cb_tripped),
        "post_only_skips_raw": int(skips_raw),
        "post_only_skips_transitions": int(skips_transitions),
        "tp_reprice_exits": int(tp_reprice_exits),
        "eval_span_days": eval_span_days,
    }


def _fetch_kucoin_contracts(sess: requests.Session, symbols: List[str]) -> Dict[str, Dict[str, Any]]:
    resp = sess.get(f"{KUCOIN_FUTURES_BASE}/api/v1/contracts/active", timeout=15)
    resp.raise_for_status()
    payload = resp.json().get("data") or []
    wanted = set(symbols)
    out: Dict[str, Dict[str, Any]] = {}
    for row in payload:
        sym = row.get("symbol")
        if sym in wanted:
            out[sym] = {
                "symbol": sym,
                "multiplier": float(row.get("multiplier") or 1.0),
                "lotSize": float(row.get("lotSize") or 1.0),
                "markPrice": float(row.get("markPrice") or row.get("lastTradePrice") or 0.0),
                "turnoverOf24h": float(row.get("turnoverOf24h") or 0.0),
            }
    return out


def _fetch_kucoin_klines(sess: requests.Session, symbol: str, granularity_min: int, days: int, now_ms: int) -> pd.DataFrame:
    tf_ms = granularity_min * 60 * 1000
    since_ms = now_ms - int(days) * 86400 * 1000
    chunk_span = 180 * tf_ms
    rows: List[list] = []
    cur = since_ms
    while cur < now_ms:
        nxt = min(now_ms, cur + chunk_span)
        for attempt in range(3):
            try:
                r = sess.get(
                    f"{KUCOIN_FUTURES_BASE}/api/v1/kline/query",
                    params={"symbol": symbol, "granularity": granularity_min, "from": cur, "to": nxt},
                    timeout=12,
                )
                r.raise_for_status()
                data = r.json().get("data") or []
                if data:
                    rows.extend(data)
                break
            except Exception:
                if attempt == 2:
                    raise
                time.sleep(0.5 * (attempt + 1))
        cur = nxt + tf_ms
        time.sleep(0.04)

    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    parsed = [[int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])] for x in rows]
    df = pd.DataFrame(parsed, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    return df


def _fetch_kucoin_funding(sess: requests.Session, symbol: str, days: int, now_ms: int) -> Dict[pd.Timestamp, float]:
    since_ms = now_ms - int(days) * 86400 * 1000
    r = sess.get(
        f"{KUCOIN_FUTURES_BASE}/api/v1/contract/funding-rates",
        params={"symbol": symbol, "from": since_ms, "to": now_ms},
        timeout=12,
    )
    r.raise_for_status()
    data = r.json().get("data") or []
    out: Dict[pd.Timestamp, float] = {}
    for row in data:
        tp = int(row.get("timepoint") or 0)
        fr = float(row.get("fundingRate") or 0.0)
        if tp > 0:
            ts = pd.to_datetime(tp, unit="ms", utc=True).floor("h")
            out[ts] = fr
    return out


def _buy_hold_benchmark(df_15m: pd.DataFrame, eval_days: int = 90) -> Dict[str, Any]:
    df = df_15m.copy()
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    end_ts = pd.Timestamp(df["timestamp"].iloc[-1])
    cutoff_ts = end_ts - pd.Timedelta(days=eval_days)
    idx0 = max(20, int(np.argmax((df["timestamp"] >= cutoff_ts).to_numpy())))
    closes = df["close"].to_numpy(dtype=np.float64)[idx0:]
    ts = pd.DatetimeIndex(df["timestamp"].iloc[idx0:])
    eq = pd.Series(closes / max(1e-12, closes[0]), index=ts)
    dd = float(((eq / eq.cummax()) - 1.0).min() * 100.0)
    ret = (float(eq.iloc[-1]) - 1.0) * 100.0
    return {"bh_return_pct": round(ret, 2), "bh_max_dd_pct": round(dd, 2)}


def run_multipair_study() -> Dict[str, Any]:
    t0 = time.perf_counter()
    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0"})
    now_ms = int(time.time() * 1000)

    print("1/3 Downloading KuCoin Futures specs + <=90d 15m + 145d 4h + 90d funding...", flush=True)
    specs = _fetch_kucoin_contracts(sess, PAIRS_UNIVERSE)
    results_rows: List[Dict[str, Any]] = []
    bh_map: Dict[str, Dict[str, Any]] = {}

    for sym in PAIRS_UNIVERSE:
        sp = specs.get(sym)
        if not sp:
            print(f"  Skipping {sym}: not found in active contracts", flush=True)
            continue
        df_15m = _fetch_kucoin_klines(sess, sym, 15, days=90, now_ms=now_ms)
        df_4h = _fetch_kucoin_klines(sess, sym, 240, days=145, now_ms=now_ms)
        fmap = _fetch_kucoin_funding(sess, sym, days=90, now_ms=now_ms)
        bh_map[sym] = {
            **_buy_hold_benchmark(df_15m, eval_days=90),
            "mark_px": sp["markPrice"],
            "vol24h_usd": round(sp["turnoverOf24h"], 0),
            "min_lot_usd": round(sp["markPrice"] * sp["multiplier"] * sp["lotSize"], 2),
        }
        print(
            f"  {sym}: 15m={len(df_15m)} rows ({df_15m['timestamp'].iloc[0].strftime('%m-%d')}->{df_15m['timestamp'].iloc[-1].strftime('%m-%d')}) "
            f"| 4h={len(df_4h)} | fund={len(fmap)} | minLot=${bh_map[sym]['min_lot_usd']}",
            flush=True,
        )

        for cap in CAPITAL_TIERS:
            for variant in ("V1_00_BASE", "V1_10_FIXED", "V1_10_DYNCAP8"):
                res = simulate_grid_variant(
                    symbol=sym,
                    df_15m=df_15m,
                    df_4h=df_4h,
                    funding_map=fmap,
                    contract_size=sp["multiplier"],
                    min_contracts=sp["lotSize"],
                    capital_usdt=cap,
                    variant=variant,
                    eval_days=90,
                )
                results_rows.append(res)

    print("2/3 Aggregating summary metrics...", flush=True)
    elapsed = round(time.perf_counter() - t0, 2)
    summary_by_cap_var: Dict[str, Dict[str, Any]] = {}
    for cap in CAPITAL_TIERS:
        for variant in ("V1_00_BASE", "V1_10_FIXED", "V1_10_DYNCAP8"):
            sub = [r for r in results_rows if abs(r["capital_initial"] - round(cap, 2)) < 0.05 and r["variant"] == variant]
            feas = [r for r in sub if r["feasibility_status"] == "OK"]
            prof = [r for r in feas if r["net_return_pct"] > 0]
            key = f"cap{int(round(cap))}_{variant}"
            summary_by_cap_var[key] = {
                "pairs_tested": len(sub),
                "pairs_feasible": len(feas),
                "pairs_profitable": len(prof),
                "mean_return_pct": round(float(np.mean([r["net_return_pct"] for r in feas])), 2) if feas else 0.0,
                "median_return_pct": round(float(np.median([r["net_return_pct"] for r in feas])), 2) if feas else 0.0,
                "mean_dd_pct": round(float(np.mean([r["max_drawdown_pct"] for r in feas])), 2) if feas else 0.0,
                "mean_sharpe": round(float(np.mean([r["sharpe"] for r in feas])), 2) if feas else 0.0,
                "cb_trips": sum(1 for r in feas if r["cb_tripped"]),
                "total_skips_raw": sum(r["post_only_skips_raw"] for r in feas),
                "total_skips_transitions": sum(r["post_only_skips_transitions"] for r in feas),
                "total_tp_reprice_exits": sum(r["tp_reprice_exits"] for r in feas),
            }

    out = {
        "study_id": "SHADOW-H-V1-10-MULTIPAIR-90D",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_seconds": elapsed,
        "eval_max_days": 90,
        "benchmarks": bh_map,
        "summary": summary_by_cap_var,
        "results": results_rows,
    }
    Path("metrics.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    md: List[str] = [
        "# Shadow H V1.00 vs V1.10 Multi-Pair Backtest (<= 90 Dias, KuCoin Futures)",
        "",
        f"- **Generated (UTC):** {out['generated_utc']} | **Elapsed:** {elapsed}s | **Max Eval Days:** 90d",
        "",
        "## 1. Aggregate Comparison ($33.07 Live Capital vs $100.00)",
        "| Bucket | Feasible | Profitable | Mean Ret% | Median Ret% | Mean DD% | Mean Sharpe | CB Trips | Skips Raw | Skips Dedup | TP Reprices |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for k, s in summary_by_cap_var.items():
        md.append(
            f"| {k} | {s['pairs_feasible']}/{s['pairs_tested']} | {s['pairs_profitable']}/{s['pairs_feasible']} | "
            f"{s['mean_return_pct']:+.2f}% | {s['median_return_pct']:+.2f}% | {s['mean_dd_pct']:.2f}% | "
            f"{s['mean_sharpe']:.2f} | {s['cb_trips']} | {s['total_skips_raw']} | {s['total_skips_transitions']} | {s['total_tp_reprice_exits']} |"
        )

    for cap in CAPITAL_TIERS:
        md.extend([
            "",
            f"## 2. Per-Pair Breakdown (${cap:.2f} USDT @ 3x Leverage, <= 90d)",
            "| Pair | MinLot$ | B&H 1x% | V1.00 Ret% (DD%) | V1.10 Fixed Ret% (DD%, Sh) | V1.10 DynCap8 Ret% (DD%, Sh) | Skips Raw->Dedup | Cycles (V1.10F/Dyn) |",
            "|---|---:|---:|---:|---|---|---|---|",
        ])
        for sym in PAIRS_UNIVERSE:
            if sym not in bh_map:
                continue
            bm = bh_map[sym]
            by_v = {
                r["variant"]: r
                for r in results_rows
                if r["symbol"] == sym and abs(r["capital_initial"] - round(cap, 2)) < 0.05
            }
            r0 = by_v.get("V1_00_BASE", {})
            r1 = by_v.get("V1_10_FIXED", {})
            r2 = by_v.get("V1_10_DYNCAP8", {})

            def _fmt(r: Dict[str, Any], with_sh: bool = False) -> str:
                if not r:
                    return "-"
                if r.get("feasibility_status") != "OK":
                    return f"INFEAS (min ${r.get('min_lot_notional_usdt', 0):.0f})"
                if with_sh:
                    cb = " CB!" if r.get("cb_tripped") else ""
                    return f"{r['net_return_pct']:+.2f}% ({r['max_drawdown_pct']:.2f}%, Sh {r['sharpe']:.2f}{cb})"
                return f"{r['net_return_pct']:+.2f}% ({r['max_drawdown_pct']:.2f}%)"

            sk = f"{r1.get('post_only_skips_raw', 0)}->{r1.get('post_only_skips_transitions', 0)}"
            cyc = f"{r1.get('cycles_total', 0)} / {r2.get('cycles_total', 0)}"
            md.append(
                f"| {sym} | ${bm['min_lot_usd']:.2f} | {bm['bh_return_pct']:+.2f}% | "
                f"{_fmt(r0)} | {_fmt(r1, True)} | {_fmt(r2, True)} | {sk} | {cyc} |"
            )

    Path("report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("3/3 Done:", json.dumps({"status": "OK", "elapsed": elapsed, "summary": summary_by_cap_var}))
    return out


if __name__ == "__main__":
    try:
        run_multipair_study()
    except Exception:
        traceback.print_exc()
        Path("error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
