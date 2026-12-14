"""High-fidelity Grid Expert v2.4.0 backtest engine: Dynamic Levels, Adverse-Selection Stress & Drain Tail Telemetry."""

from __future__ import annotations

import hashlib
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

try:
    import talib
except ImportError:
    talib = None  # type: ignore[assignment]


def _ema_numpy(values: np.ndarray, timeperiod: int) -> np.ndarray:
    """Exact TA-Lib EMA parity (SMA seed at index timeperiod-1, alpha=2/(n+1))."""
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


def _atr_numpy(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, timeperiod: int) -> np.ndarray:
    """Exact TA-Lib ATR parity (Wilder smoothing seeded at index timeperiod)."""
    n = len(closes)
    out = np.full(n, np.nan, dtype=np.float64)
    if n <= timeperiod or timeperiod <= 0:
        return out
    tr = np.empty(n, dtype=np.float64)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        hl = highs[i] - lows[i]
        hc = abs(highs[i] - closes[i - 1])
        lc = abs(lows[i] - closes[i - 1])
        tr[i] = max(hl, hc, lc)
    prev = float(np.mean(tr[1 : timeperiod + 1]))
    out[timeperiod] = prev
    for i in range(timeperiod + 1, n):
        prev = (prev * (timeperiod - 1) + tr[i]) / timeperiod
        out[i] = prev
    return out


def _adx_numpy(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, timeperiod: int) -> np.ndarray:
    """Exact TA-Lib ADX parity (Wilder DM/TR smoothing + DX SMA seed)."""
    n = len(closes)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < 2 * timeperiod or timeperiod <= 0:
        return out
    tr = np.zeros(n, dtype=np.float64)
    pdm = np.zeros(n, dtype=np.float64)
    mdm = np.zeros(n, dtype=np.float64)
    for i in range(1, n):
        up = highs[i] - highs[i - 1]
        dn = lows[i - 1] - lows[i]
        pdm[i] = up if (up > dn and up > 0.0) else 0.0
        mdm[i] = dn if (dn > up and dn > 0.0) else 0.0
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))

    tr_s = float(np.sum(tr[1:timeperiod]))
    p_s = float(np.sum(pdm[1:timeperiod]))
    m_s = float(np.sum(mdm[1:timeperiod]))
    dx = np.full(n, np.nan, dtype=np.float64)
    for i in range(timeperiod, n):
        tr_s = tr_s - (tr_s / timeperiod) + tr[i]
        p_s = p_s - (p_s / timeperiod) + pdm[i]
        m_s = m_s - (m_s / timeperiod) + mdm[i]
        pdi = 100.0 * (p_s / tr_s) if tr_s > 0.0 else 0.0
        mdi = 100.0 * (m_s / tr_s) if tr_s > 0.0 else 0.0
        denom = pdi + mdi
        dx[i] = 100.0 * abs(pdi - mdi) / denom if denom > 0.0 else 0.0

    start_adx = 2 * timeperiod - 1
    prev_adx = float(np.mean(dx[timeperiod : start_adx + 1]))
    out[start_adx] = prev_adx
    for i in range(start_adx + 1, n):
        prev_adx = (prev_adx * (timeperiod - 1) + dx[i]) / timeperiod
        out[i] = prev_adx
    return out


def _calc_ema(values: np.ndarray, timeperiod: int) -> np.ndarray:
    if talib is not None:
        return talib.EMA(values, timeperiod=timeperiod)
    return _ema_numpy(values, timeperiod)


def _calc_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, timeperiod: int) -> np.ndarray:
    if talib is not None:
        return talib.ATR(highs, lows, closes, timeperiod=timeperiod)
    return _atr_numpy(highs, lows, closes, timeperiod)


def _calc_adx(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, timeperiod: int) -> np.ndarray:
    if talib is not None:
        return talib.ADX(highs, lows, closes, timeperiod=timeperiod)
    return _adx_numpy(highs, lows, closes, timeperiod)

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


@dataclass(frozen=True)
class GridBacktestConfig:
    capital_usdt: float = 100.0
    leverage: float = 3.0
    range_atr_mult: float = 4.0
    step_atr_mult: float = 0.6
    min_step_pct: float = 0.0
    max_levels: int = 20
    maker_fee: float = 0.0002
    taker_fee: float = 0.0006
    slippage: float = 0.0001
    maker_to_taker_prob: float = 0.0
    fill_prob: float = 1.0
    intrabar_mode: str = "conservative"  # "conservative" | "optimistic"
    strict_fill: bool = True
    use_funding: bool = True
    funding_mult: float = 1.0
    contract_size: float = 0.1
    min_contracts: float = 1.0
    min_order_notional_usdt: float = 5.0
    maintenance_margin_rate: float = 0.005
    stop_mode: str = "original"  # "original" | "atr_1.5" | "atr_2.0" | "grid_loss_5pct" | "inv_block"
    cooldown_bars: int = 4
    progressive_cooldown: bool = False
    recenter_mode: str = "original"  # "original" | "static" | "trend_only"
    drain_timeout_bars: Optional[int] = None
    drain_mode: str = "natural"  # "natural" | "timeout" | "progressive" | "adaptive_tp" | "risk_based" | "hybrid"
    drain_risk_stop_pct: float = 0.03
    use_glft_skew: bool = False
    dynamic_levels: bool = False
    dynamic_cap_levels: Optional[int] = None
    fixed_l10_fallback: bool = False
    margin_reserve_pct: float = 0.0
    min_econ_notional_usdt: float = 15.0
    economic_filter: bool = False
    econ_safety_mult: float = 1.5
    warmup: int = 200
    seed: int = 42
    adverse_fill_corr: float = 0.0
    enforce_risk_limits: bool = False
    max_exposure_mult: float = 3.0
    max_margin_util_pct: float = 0.85
    min_liq_dist_pct: float = 0.15
    dd_circuit_breaker_pct: float = 0.25
    post_only_init: str = "original"  # "original" | "strict_post_only" | "passive_reprice" | "no_init_inv"
    adverse_guard_mode: str = "none"  # "none" | "inventory_guard" | "fill_imbalance_guard" | "adverse_markout_guard" | "adaptive_spacing"

    def config_hash(self) -> str:
        d = asdict(self)
        _optional_defaults = {
            "adverse_fill_corr": 0.0,
            "enforce_risk_limits": False,
            "max_exposure_mult": 3.0,
            "max_margin_util_pct": 0.85,
            "min_liq_dist_pct": 0.15,
            "dd_circuit_breaker_pct": 0.25,
            "post_only_init": "original",
            "adverse_guard_mode": "none",
        }
        for k, def_v in _optional_defaults.items():
            if d.get(k) == def_v:
                d.pop(k, None)
        payload = json.dumps(d, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def align_htf_signal_to_ltf(ltf_df: pd.DataFrame, htf_signal: pd.Series) -> List[str]:
    """Align closed HTF EMA direction series to 15m timestamps strictly without look-ahead."""
    ltf_ts = pd.DataFrame({"ts": pd.to_datetime(ltf_df["timestamp"], utc=True)}).sort_values("ts")
    htf_df_sig = pd.DataFrame({"ts": htf_signal.index, "sig": htf_signal.values}).sort_values("ts")
    merged = pd.merge_asof(ltf_ts, htf_df_sig, on="ts", direction="backward")
    return [str(x) if pd.notna(x) else "STANDBY" for x in merged["sig"]]


def compute_ema_direction_v2(
    htf_df: pd.DataFrame,
    period: int = 200,
    min_dist_pct: float = 0.003,
    min_slope_pct: float = 0.0005,
    slope_lookback: int = 3,
    confirm_bars: int = 2,
    hysteresis_exit_dist_pct: Optional[float] = None,
    tf_minutes: int = 240,
) -> pd.Series:
    """EMA directional selector supporting deadband, slope, confirmation & hysteresis."""
    closes = htf_df["close"].to_numpy(dtype=np.float64)
    ema = _calc_ema(closes, period)
    exit_dist = hysteresis_exit_dist_pct if hysteresis_exit_dist_pct is not None else min_dist_pct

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

            if hysteresis_exit_dist_pct is None:
                if dist_pct >= min_dist_pct and slope_pct >= min_slope_pct:
                    raw = "LONG"
                elif dist_pct <= -min_dist_pct and slope_pct <= -min_slope_pct:
                    raw = "SHORT"
                else:
                    raw = "STANDBY"
            elif current_state == "LONG":
                if dist_pct <= -min_dist_pct and slope_pct <= -min_slope_pct:
                    raw = "SHORT"
                elif dist_pct >= exit_dist and slope_pct >= 0.0:
                    raw = "LONG"
                else:
                    raw = "STANDBY"
            elif current_state == "SHORT":
                if dist_pct >= min_dist_pct and slope_pct >= min_slope_pct:
                    raw = "LONG"
                elif dist_pct <= -exit_dist and slope_pct <= 0.0:
                    raw = "SHORT"
                else:
                    raw = "STANDBY"
            else:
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
    return pd.Series(confirmed, index=pd.DatetimeIndex(close_times), name=f"ema_{period}_{tf_minutes}m")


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


def _build_fast_grid_plan(
    mid: float,
    atr: float,
    curr_eq: float,
    config: GridBacktestConfig,
) -> Optional[Dict[str, Any]]:
    """Fast causal grid planner supporting Fixed Levels & Dynamic Grid Levels."""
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
        levels = [round(float(x), 6) for x in np.linspace(lower, upper, num_levels)]
    else:
        ratio = (upper / lower) ** (1.0 / (num_levels - 1))
        levels = [round(float(lower * (ratio ** i)), 6) for i in range(num_levels)]

    step_pct = ((levels[1] / levels[0]) - 1.0) * 100.0
    net_profit_pct = step_pct - (2.0 * config.maker_fee * 100.0) - (config.slippage * 100.0)
    while net_profit_pct <= 0.02 and num_levels > 4:
        num_levels -= 1
        if grid_type == "arithmetic":
            levels = [round(float(x), 6) for x in np.linspace(lower, upper, num_levels)]
        else:
            ratio = (upper / lower) ** (1.0 / (num_levels - 1))
            levels = [round(float(lower * (ratio ** i)), 6) for i in range(num_levels)]
        step_pct = ((levels[1] / levels[0]) - 1.0) * 100.0
        net_profit_pct = step_pct - (2.0 * config.maker_fee * 100.0) - (config.slippage * 100.0)

    atr_pct = (atr / mid) if mid > 0 else 0.015
    if config.stop_mode == "atr_1.5":
        stop_low = round(lower - 1.5 * atr, 6)
        stop_high = round(upper + 1.5 * atr, 6)
    elif config.stop_mode == "atr_2.0":
        stop_low = round(lower - 2.0 * atr, 6)
        stop_high = round(upper + 2.0 * atr, 6)
    else:
        stop_low = round(lower * (1.0 - max(0.015, atr_pct)), 6)
        stop_high = round(upper * (1.0 + max(0.015, atr_pct)), 6)

    slots = num_levels - 1
    notional_per_slot = notional_budget / slots

    return {
        "grid_type": grid_type,
        "lower_price": round(lower, 6),
        "upper_price": round(upper, 6),
        "num_levels": num_levels,
        "levels": levels,
        "target_step_pct": round(target_step_pct, 8),
        "effective_step_pct": round(step_pct, 8),
        "min_step_pct_applied": round(min_step_pct, 8),
        "step_limited_by_dynamic_cap": bool(config.dynamic_levels),
        "atr_14": round(atr, 6),
        "notional_per_grid_usdt": round(notional_per_slot, 4),
        "hard_stop_low": stop_low,
        "hard_stop_high": stop_high,
    }


def _compute_metrics_from_equity(
    eq_series: pd.Series,
    capital_usdt: float,
    cycle_pnls: List[float],
    extras: Dict[str, Any],
) -> Dict[str, Any]:
    """Compute standardized financial metrics (365d/yr annualization, rf=0.0, mark-to-market DD)."""
    daily_eq = eq_series.resample("1D").last().dropna()
    daily_rets = daily_eq.pct_change().dropna()

    if len(daily_rets) >= 2 and float(daily_rets.std()) > 0:
        mean_r = float(daily_rets.mean())
        std_r = float(daily_rets.std(ddof=1))
        downside = daily_rets[daily_rets < 0]
        down_std = float(np.sqrt(np.mean(downside ** 2))) if len(downside) > 0 else std_r
        sharpe = (mean_r / std_r) * math.sqrt(365.0)
        sortino = (mean_r / down_std) * math.sqrt(365.0) if down_std > 0 else 0.0
    else:
        sharpe = 0.0
        sortino = 0.0

    peaks = eq_series.cummax()
    dd_series = (eq_series - peaks) / peaks.replace(0, np.nan)
    max_dd_pct = float(dd_series.min() * 100.0) if not dd_series.empty else 0.0

    final_eq = max(0.0, float(eq_series.iloc[-1]))
    net_pnl = final_eq - capital_usdt
    net_return_pct = (net_pnl / capital_usdt) * 100.0
    days_span = max(1.0, (eq_series.index[-1] - eq_series.index[0]).total_seconds() / 86400.0)
    cagr_pct = ((max(1e-6, final_eq / capital_usdt) ** (365.0 / days_span)) - 1.0) * 100.0
    calmar = cagr_pct / abs(max_dd_pct) if max_dd_pct < -1e-6 else 0.0

    trade_outcomes = cycle_pnls + extras.get("stop_pnls", [])
    wins = [x for x in trade_outcomes if x > 0]
    losses = [abs(x) for x in trade_outcomes if x < 0]
    profit_factor = (sum(wins) / sum(losses)) if losses and sum(losses) > 0 else (99.9 if wins else 0.0)
    expectancy = float(np.mean(trade_outcomes)) if trade_outcomes else 0.0

    return {
        "capital_initial": round(capital_usdt, 2),
        "capital_final": round(final_eq, 2),
        "net_pnl_usdt": round(net_pnl, 4),
        "net_return_pct": round(net_return_pct, 2),
        "gross_pnl_usdt": round(extras["gross_pnl_usdt"], 4),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "sharpe": round(sharpe, 2),
        "sortino": round(sortino, 2),
        "calmar": round(calmar, 2),
        "profit_factor": round(profit_factor, 3),
        "expectancy_usdt": round(expectancy, 4),
        **{k: v for k, v in extras.items() if k != "stop_pnls"},
    }


def replay_experimental_ledger(
    ledger: List[Dict[str, Any]],
    initial_capital: float,
    cost_multiplier: float = 1.0,
) -> Dict[str, Any]:
    """Replay frozen decisions from bar marks, scaling booked fees/slippage only.

    Prices, fills, quantities, funding and decisions remain fixed. The ledger's
    slippage is a separately booked cash cost; executed prices already contain
    the engine's price convention, so this replay does not reprice fills.
    Exact baseline tolerance is 1e-8 USDT per mark.
    """
    if cost_multiplier < 0:
        raise ValueError("cost_multiplier must be non-negative")
    bars = [row for row in ledger if row.get("record_type") == "bar"]
    if not bars:
        raise ValueError("ledger has no bar equity marks")
    base_eq = np.asarray([float(row["equity"]) for row in bars])
    fees = np.asarray([float(row.get("fees_this_bar", 0.0)) for row in bars])
    slips = np.asarray([float(row.get("slippage_this_bar", 0.0)) for row in bars])
    cumulative_extra = np.cumsum((cost_multiplier - 1.0) * (fees + slips))
    equity = np.maximum(0.0, base_eq - cumulative_extra)
    # Ledger captures baseline MTM snapshots. The first is the starting equity mark.
    timestamps = pd.to_datetime([row["timestamp"] for row in bars], utc=True)
    series = pd.Series(equity, index=timestamps)
    daily = series.resample("1D").last().dropna()
    return {"cost_multiplier": float(cost_multiplier), "equity": series, "daily_equity": daily,
            "final_equity": float(equity[-1]), "net_return_pct": float((equity[-1] / initial_capital - 1.0) * 100.0),
            "max_drawdown_pct": float((series / series.cummax() - 1.0).min() * 100.0),
            "total_extra_cost": float(cumulative_extra[-1]), "mark_count": len(bars)}


def run_grid_v2(
    df_15m: pd.DataFrame,
    signal_series: Optional[List[str]] = None,
    funding_map: Optional[Dict[pd.Timestamp, float]] = None,
    config: GridBacktestConfig = GridBacktestConfig(),
    eval_start_idx: Optional[int] = None,
    name: str = "Grid Expert v2.2",
    mtf_allow_series: Optional[List[bool]] = None,
    experimental_ledger: Optional[List[Dict[str, Any]]] = None,
    exposure_scale_series: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Run high-fidelity Grid Expert v2.2.0 backtest with fast NumPy arrays & capital diagnostics."""
    rng = np.random.default_rng(config.seed)
    funding_map = funding_map or {}
    start_idx = eval_start_idx if eval_start_idx is not None else config.warmup
    n_rows = len(df_15m)
    if exposure_scale_series is not None and len(exposure_scale_series) != n_rows:
        raise ValueError("exposure_scale_series length must match df_15m")
    if n_rows <= start_idx + 5:
        raise ValueError("Serie insuficiente para avaliacao.")

    # Pre-extrai arrays NumPy e ATR(14) causal uma unica vez
    highs = df_15m["high"].to_numpy(dtype=np.float64)
    lows = df_15m["low"].to_numpy(dtype=np.float64)
    closes = df_15m["close"].to_numpy(dtype=np.float64)
    ts_index = pd.DatetimeIndex(pd.to_datetime(df_15m["timestamp"], utc=True))
    atr_arr = _calc_atr(highs, lows, closes, 14)

    # Pre-computa regime original apenas se signal_series is None (modo Original)
    orig_adx = _calc_adx(highs, lows, closes, 14) if signal_series is None else None

    ref_price = float(closes[start_idx])
    min_order_notional = max(config.min_order_notional_usdt, config.min_contracts * config.contract_size * ref_price)
    if config.dynamic_levels and not config.fixed_l10_fallback:
        min_slot_need = max(min_order_notional, config.min_econ_notional_usdt)
        min_required_capital = round((min_slot_need * 3) / (config.leverage * (1.0 - config.margin_reserve_pct)), 2)
        est_slot_notional = (config.capital_usdt * (1.0 - config.margin_reserve_pct) * config.leverage) / 3.0
        infeasible_start = est_slot_notional < min_slot_need
    else:
        approx_slots = max(3, min(config.max_levels - 1, 9))
        est_slot_notional = (config.capital_usdt * config.leverage) / approx_slots
        min_required_capital = round((min_order_notional * approx_slots) / config.leverage, 2)
        infeasible_start = est_slot_notional < min_order_notional

    if infeasible_start:
        return {
            "scenario": name,
            "feasibility_status": "INFEASIBLE_MIN_NOTIONAL",
            "min_required_capital_usdt": min_required_capital,
            "capital_initial": round(config.capital_usdt, 2),
            "capital_final": round(config.capital_usdt, 2),
            "net_pnl_usdt": 0.0,
            "net_return_pct": 0.0,
            "gross_pnl_usdt": 0.0,
            "max_drawdown_pct": 0.0,
            "sharpe": 0.0,
            "sortino": 0.0,
            "calmar": 0.0,
            "profit_factor": 0.0,
            "expectancy_usdt": 0.0,
            "orders_attempted": 0,
            "orders_filled": 0,
            "orders_rejected_min_lot": 0,
            "orders_rejected_econ_filter": 0,
            "infeasible_open_skips": 0,
            "bankrupt": False,
            "cycles_total": 0,
            "long_cycles": 0,
            "short_cycles": 0,
            "hard_stops": 0,
            "stops_pnl_usdt": 0.0,
            "inversions": 0,
            "recenterings": 0,
            "exposure_time_pct": 0.0,
            "avg_notional_usdt": 0.0,
            "max_notional_usdt": 0.0,
            "avg_effective_levels": 0.0,
            "avg_effective_slots": 0.0,
            "avg_theoretical_slot_notional": 0.0,
            "avg_quantized_slot_notional": 0.0,
            "quantization_loss_pct": 0.0,
            "avg_idle_capital_pct": 100.0,
            "effective_leverage_avg": 0.0,
            "effective_leverage_max": 0.0,
            "avg_cycle_net_pnl": 0.0,
            "avg_stop_net_loss": 0.0,
            "avg_holding_bars": 0.0,
            "maker_fees_usdt": 0.0,
            "taker_fees_usdt": 0.0,
            "slippage_usdt": 0.0,
            "total_fees_usdt": 0.0,
            "net_funding_usdt": 0.0,
            "turnover_usdt": 0.0,
            "liquidations": 0,
            "time_long_pct": 0.0,
            "time_short_pct": 0.0,
            "time_standby_pct": 100.0,
            "avg_drain_bars": 0.0,
            "max_drain_bars": 0,
            "drain_sessions": 0,
            "drain_forced_exits": 0,
            "drain_forced_net_pnl_usdt": 0.0,
            "drain_tp_exits_net_pnl_usdt": 0.0,
            "drain_total_net_pnl_usdt": 0.0,
            "drain_duration_stats": {"mean": 0.0, "median": 0.0, "p90": 0.0, "p95": 0.0, "p99": 0.0, "max": 0},
            "drain_funding_usdt": 0.0,
            "drain_stops_net_pnl_usdt": 0.0,
            "drain_total_fees_usdt": 0.0,
            "drain_mtm_pnl_usdt": 0.0,
            "drain_max_adverse_exposure_usdt": 0.0,
            "drain_max_committed_capital_usdt": 0.0,
            "drain_min_dist_to_liq_pct": None,
            "start_utc": str(ts_index[start_idx]),
            "end_utc": str(ts_index[-1]),
            "bars": n_rows - start_idx,
            "stop_logs": [],
            "equity_daily": {},
        }

    gross_cycles_pnl = 0.0
    gross_stops_pnl = 0.0
    gross_drain_pnl = 0.0
    maker_fees = 0.0
    taker_fees = 0.0
    slippage_cost = 0.0
    net_funding = 0.0
    turnover_usdt = 0.0

    long_cycles = 0
    short_cycles = 0
    stop_outs = 0
    recenter_count = 0
    direction_flips = 0
    liquidations = 0
    bankrupt = False
    active_bars = 0
    bars_long = 0
    bars_short = 0
    bars_standby = 0
    cooldown = 0
    consec_stops = 0
    drain_bars = 0
    drain_sessions = 0
    drain_forced_exits = 0
    drain_fees = 0.0
    drain_slip = 0.0
    drain_tp_exits_net = 0.0
    drain_funding_usdt = 0.0
    drain_stops_net_usdt = 0.0
    drain_tp_fees_usdt = 0.0
    drain_max_adverse_exposure_usdt = 0.0
    drain_max_committed_capital_usdt = 0.0
    drain_min_dist_to_liq_pct: Optional[float] = None
    orders_attempted = 0
    orders_filled = 0
    orders_rejected_min_lot = 0
    orders_rejected_econ_filter = 0
    infeasible_open_skips = 0
    entries_blocked_risk = 0
    entries_blocked_guard = 0
    entries_blocked_postonly = 0
    peak_eq = config.capital_usdt
    cb_tripped = False
    guard_pause_until_bar = -1
    fill_history_io: List[str] = []
    pending_markouts: List[Tuple[int, str, float]] = []
    elapsed_markouts: List[float] = []

    active_plan: Optional[Dict[str, Any]] = None
    active_dir: Optional[str] = None
    last_grid_dir: Optional[str] = None
    draining = False
    static_locked = False
    session_cycle_pnl = 0.0
    session_open_bar = start_idx
    session_open_price = float(closes[start_idx - 1])

    holdings_qty: List[float] = []
    entry_prices: List[float] = []
    entry_bars: List[int] = []
    notional_per_slot = 0.0

    cycle_pnls: List[float] = []
    holding_bars_list: List[int] = []
    stop_pnls: List[float] = []
    stop_logs: List[Dict[str, Any]] = []
    drain_durations: List[int] = []
    eff_levels_list: List[int] = []
    theo_slot_notionals: List[float] = []
    quant_slot_notionals: List[float] = []
    notional_series: List[float] = []
    idle_cap_pct_series: List[float] = []
    eff_lev_series: List[float] = []
    equity_vals = np.empty(n_rows - start_idx, dtype=np.float64)

    prev_close = float(closes[start_idx - 1])
    ledger_seq = 0

    def _ledger_event(ts_val: pd.Timestamp, event: str, reason: str, **fields: Any) -> None:
        nonlocal ledger_seq
        if experimental_ledger is None:
            return
        ledger_seq += 1
        experimental_ledger.append({"record_type": "event", "event_id": f"{ts_val.value}:{ledger_seq}", "timestamp": ts_val.isoformat(), "event": event, "reason": reason, **fields})

    def _current_realized() -> float:
        return gross_cycles_pnl + gross_stops_pnl + gross_drain_pnl + net_funding - maker_fees - taker_fees - slippage_cost

    def _close_slot_market(slot_idx: int, exit_px: float, is_stop: bool) -> Tuple[float, float, float]:
        nonlocal turnover_usdt, gross_stops_pnl, gross_drain_pnl, taker_fees, slippage_cost, drain_fees, drain_slip
        q = holdings_qty[slot_idx]
        if q <= 0.0:
            return 0.0, 0.0, 0.0
        gross_i = q * (exit_px - entry_prices[slot_idx]) if active_dir == "LONG" else q * (entry_prices[slot_idx] - exit_px)
        slip_i = q * exit_px * config.slippage
        fee_i = q * exit_px * (1.0 - config.slippage if active_dir == "LONG" else 1.0 + config.slippage) * config.taker_fee
        turnover_usdt += q * exit_px
        holdings_qty[slot_idx] = 0.0
        entry_prices[slot_idx] = 0.0
        entry_bars[slot_idx] = -1
        if is_stop:
            gross_stops_pnl += gross_i
        else:
            gross_drain_pnl += gross_i
            drain_fees += fee_i
            drain_slip += slip_i
        taker_fees += fee_i
        slippage_cost += slip_i
        return gross_i, fee_i, slip_i

    def _liquidate_slots(exit_px: float, reason: str, is_stop: bool, bar_idx: int, ts_val: pd.Timestamp) -> None:
        nonlocal gross_stops_pnl, stop_outs, active_plan, active_dir, draining, cooldown, consec_stops, drain_bars, bankrupt
        nonlocal drain_stops_net_usdt, drain_tp_fees_usdt

        inv_qty = sum(holdings_qty)
        notional_open = inv_qty * exit_px
        gross_delta = 0.0
        slip_delta = 0.0
        fee_delta = 0.0

        for i in range(len(holdings_qty)):
            g_i, f_i, s_i = _close_slot_market(i, exit_px, is_stop=is_stop)
            gross_delta += g_i
            fee_delta += f_i
            slip_delta += s_i

        if is_stop:
            net_stop_impact = gross_delta - fee_delta - slip_delta
            if draining:
                drain_stops_net_usdt += net_stop_impact
                drain_tp_fees_usdt += fee_delta
            stop_pnls.append(net_stop_impact)
            stop_outs += 1
            consec_stops += 1
            post_4h_px = float(closes[min(n_rows - 1, bar_idx + 16)])
            post_4h_pct = ((post_4h_px / exit_px) - 1.0) * 100.0
            stop_logs.append({
                "timestamp": str(ts_val),
                "direction": active_dir,
                "open_price": round(session_open_price, 4),
                "close_price": round(exit_px, 4),
                "lower_price": active_plan["lower_price"] if active_plan else None,
                "upper_price": active_plan["upper_price"] if active_plan else None,
                "atr_14": active_plan["atr_14"] if active_plan else None,
                "inv_qty": round(inv_qty, 4),
                "notional_usdt": round(notional_open, 2),
                "bars_active": bar_idx - session_open_bar,
                "session_cycles_pnl": round(session_cycle_pnl, 4),
                "stop_net_loss": round(net_stop_impact, 4),
                "reason": reason,
                "post_4h_move_pct": round(post_4h_pct, 2),
            })
            _ledger_event(ts_val, "stop", reason, side=active_dir, price=float(exit_px), quantity=float(inv_qty), gross_pnl=float(gross_delta), commission=float(fee_delta), slippage=float(slip_delta), position_after=0.0)
            cooldown = config.cooldown_bars * min(4, consec_stops) if config.progressive_cooldown else config.cooldown_bars
        else:
            cooldown = config.cooldown_bars

        if config.capital_usdt + _current_realized() <= 0.0:
            excess = -(config.capital_usdt + _current_realized())
            gross_stops_pnl += excess
            bankrupt = True

        if draining:
            drain_durations.append(drain_bars)
        active_plan = None
        active_dir = None
        draining = False
        drain_bars = 0

    for idx in range(start_idx, n_rows):
        _ledger_fills_before = orders_filled
        _ledger_fees_before = maker_fees + taker_fees
        _ledger_slip_before = slippage_cost
        _ledger_funding_before = net_funding
        ts = pd.Timestamp(ts_index[idx])
        low = float(lows[idx])
        high = float(highs[idx])
        close = float(closes[idx])

        desired_dir = signal_series[idx] if signal_series is not None else "ORIGINAL"
        if desired_dir == "LONG":
            bars_long += 1
        elif desired_dir == "SHORT":
            bars_short += 1
        elif desired_dir == "STANDBY":
            bars_standby += 1

        if bankrupt:
            notional_series.append(0.0)
            idle_cap_pct_series.append(100.0)
            eff_lev_series.append(0.0)
            equity_vals[idx - start_idx] = 0.0
            prev_close = close
            continue

        if config.use_funding and active_plan is not None and active_dir is not None and ts in funding_map:
            rate = funding_map[ts] * config.funding_mult
            signed_notional = sum(holdings_qty) * close * (1.0 if active_dir == "LONG" else -1.0)
            f_cash = -signed_notional * rate
            net_funding += f_cash
            _ledger_event(ts, "funding", "funding_settlement", side=active_dir, price=close, quantity=float(sum(holdings_qty)), funding=float(f_cash), position_before=float(sum(holdings_qty)), position_after=float(sum(holdings_qty)))
            if draining:
                drain_funding_usdt += f_cash

        if active_plan is not None and signal_series is not None:
            if desired_dir != active_dir:
                if not draining and any(q > 0.0 for q in holdings_qty):
                    drain_sessions += 1
                draining = True
            if draining:
                drain_bars += 1
                eff_timeout = (
                    config.drain_timeout_bars
                    if config.drain_timeout_bars is not None
                    else (32 if config.drain_mode == "timeout" else (96 if config.drain_mode == "hybrid" else None))
                )
                has_inv = any(q > 0.0 for q in holdings_qty)
                if has_inv and config.drain_mode in ("risk_based", "hybrid"):
                    curr_eq_d = max(1e-9, config.capital_usdt + _current_realized())
                    unr_d = sum(
                        holdings_qty[i] * (close - entry_prices[i]) if active_dir == "LONG" else holdings_qty[i] * (entry_prices[i] - close)
                        for i in range(len(holdings_qty))
                        if holdings_qty[i] > 0.0
                    )
                    if unr_d <= -(curr_eq_d * config.drain_risk_stop_pct):
                        _liquidate_slots(close, f"drain_{config.drain_mode}_risk", is_stop=False, bar_idx=idx, ts_val=ts)
                        drain_forced_exits += 1
                if draining and eff_timeout is not None and drain_bars >= eff_timeout:
                    _liquidate_slots(close, f"drain_{config.drain_mode}_timeout", is_stop=False, bar_idx=idx, ts_val=ts)
                    drain_forced_exits += 1
                elif draining and config.drain_mode == "progressive" and drain_bars > 0 and drain_bars % 16 == 0:
                    open_idxs = [i for i, q in enumerate(holdings_qty) if q > 0.0]
                    if open_idxs:
                        open_idxs.sort(
                            key=lambda s_i: (
                                holdings_qty[s_i] * (close - entry_prices[s_i])
                                if active_dir == "LONG"
                                else holdings_qty[s_i] * (entry_prices[s_i] - close)
                            ),
                            reverse=True,
                        )
                        n_trim = max(1, math.ceil(len(open_idxs) * 0.25))
                        for s_i in open_idxs[:n_trim]:
                            _ledger_event(ts, "drain_close", "progressive_drain", side=active_dir, price=float(close), quantity=float(holdings_qty[s_i]), position_before=float(sum(holdings_qty)))
                            _close_slot_market(s_i, close, is_stop=False)
                        drain_forced_exits += 1
                        if all(q == 0.0 for q in holdings_qty):
                            drain_durations.append(drain_bars)
                            active_plan = None
                            active_dir = None
                            draining = False
                            drain_bars = 0
                            cooldown = config.cooldown_bars

        mtf_ok = mtf_allow_series[idx] if mtf_allow_series is not None else True

        if active_plan is None and not static_locked and not bankrupt:
            if config.enforce_risk_limits and cb_tripped:
                entries_blocked_risk += 1
            elif cooldown > 0:
                cooldown -= 1
            else:
                curr_eq = config.capital_usdt + _current_realized()
                if curr_eq <= config.min_order_notional_usdt / max(1e-6, config.leverage):
                    bankrupt = True
                elif mtf_ok:
                    open_dir: Optional[str] = None
                    if signal_series is None:
                        adx_val = float(orig_adx[idx - 1]) if orig_adx is not None and not np.isnan(orig_adx[idx - 1]) else 25.0
                        if adx_val < 20.0:
                            open_dir = "LONG"
                    elif desired_dir in ("LONG", "SHORT"):
                        open_dir = desired_dir

                    if open_dir is not None:
                        atr_val = float(atr_arr[idx - 1]) if not np.isnan(atr_arr[idx - 1]) else close * 0.005
                        exposure_scale = float(exposure_scale_series[idx]) if exposure_scale_series is not None else 1.0
                        if not np.isfinite(exposure_scale) or not 0.0 <= exposure_scale <= 1.0:
                            raise ValueError("exposure scale values must be finite and in [0, 1]")
                        plan = _build_fast_grid_plan(float(closes[idx - 1]), atr_val, curr_eq * exposure_scale, config)
                        if plan is None:
                            infeasible_open_skips += 1
                        else:
                            if last_grid_dir is not None and last_grid_dir != open_dir:
                                direction_flips += 1
                            elif last_grid_dir == open_dir:
                                recenter_count += 1

                            active_plan = plan
                            active_dir = open_dir
                            _ledger_event(ts, "open_grid", "signal_open", side=open_dir, price=float(close), spacing_target_pct=plan["target_step_pct"], spacing_effective_pct=plan["effective_step_pct"], levels=plan["levels"], num_levels=plan["num_levels"])
                            last_grid_dir = open_dir
                            draining = False
                            drain_bars = 0
                            session_cycle_pnl = 0.0
                            session_open_bar = idx
                            session_open_price = close
                            eff_levels_list.append(plan["num_levels"])
                            slots = plan["num_levels"] - 1
                            holdings_qty = [0.0] * slots
                            entry_prices = [0.0] * slots
                            entry_bars = [-1] * slots
                            notional_per_slot = plan["notional_per_grid_usdt"]
                            if config.recenter_mode == "static":
                                static_locked = True

        while pending_markouts and pending_markouts[0][0] + 4 <= idx:
            _, m_dir, m_px = pending_markouts.pop(0)
            if m_px > 0:
                m_ret = (close - m_px) / m_px if m_dir == "LONG" else (m_px - close) / m_px
                elapsed_markouts.append(m_ret)

        if active_plan is not None and active_dir is not None and not bankrupt:
            active_bars += 1
            levels = active_plan["levels"]
            slots = len(levels) - 1
            stop_low = active_plan["hard_stop_low"]
            stop_high = active_plan["hard_stop_high"]

            worst_px = low if active_dir == "LONG" else high
            unr_worst = sum(
                holdings_qty[i] * (worst_px - entry_prices[i]) if active_dir == "LONG" else holdings_qty[i] * (entry_prices[i] - worst_px)
                for i in range(slots)
                if holdings_qty[i] > 0.0
            )
            open_notional_worst = sum(holdings_qty) * worst_px
            eq_worst = config.capital_usdt + _current_realized() + unr_worst
            if open_notional_worst > 0 and eq_worst <= open_notional_worst * config.maintenance_margin_rate:
                liquidations += 1
                _liquidate_slots(worst_px, "liquidation", is_stop=True, bar_idx=idx, ts_val=ts)
                bankrupt = True
            elif active_dir == "LONG" and low <= stop_low:
                _liquidate_slots(stop_low, "hard_stop_low", is_stop=True, bar_idx=idx, ts_val=ts)
            elif active_dir == "SHORT" and high >= stop_high:
                _liquidate_slots(stop_high, "hard_stop_high", is_stop=True, bar_idx=idx, ts_val=ts)
            elif config.stop_mode == "original" and (low <= stop_low or high >= stop_high):
                px = stop_low if low <= stop_low else stop_high
                _liquidate_slots(px, "hard_stop_band", is_stop=True, bar_idx=idx, ts_val=ts)
            elif config.stop_mode == "grid_loss_5pct":
                unr_now = sum(
                    holdings_qty[i] * (close - entry_prices[i]) if active_dir == "LONG" else holdings_qty[i] * (entry_prices[i] - close)
                    for i in range(slots)
                    if holdings_qty[i] > 0.0
                )
                if unr_now <= -(config.capital_usdt * 0.05):
                    _liquidate_slots(close, "grid_loss_5pct", is_stop=True, bar_idx=idx, ts_val=ts)
            else:
                for i in range(slots):
                    if holdings_qty[i] <= 0.0:
                        continue
                    if config.intrabar_mode == "conservative" and entry_bars[i] >= idx:
                        continue
                    lvl_low = levels[i]
                    lvl_high = levels[i + 1]
                    if draining and config.drain_mode in ("adaptive_tp", "hybrid"):
                        if active_dir == "LONG":
                            target_px = min(lvl_high, entry_prices[i] * (1.0 + 2.0 * config.maker_fee))
                        else:
                            target_px = max(lvl_low, entry_prices[i] * (1.0 - 2.0 * config.maker_fee))
                    else:
                        target_px = lvl_high if active_dir == "LONG" else lvl_low

                    hit_exit = (
                        (high > target_px if config.strict_fill else high >= target_px)
                        if active_dir == "LONG"
                        else (low < target_px if config.strict_fill else low <= target_px)
                    )
                    if hit_exit:
                        eff_exit_prob = (
                            max(0.05, config.fill_prob * (1.0 - config.adverse_fill_corr))
                            if config.adverse_fill_corr > 0.0
                            else config.fill_prob
                        )
                        if eff_exit_prob < 1.0 and rng.random() > eff_exit_prob:
                            continue
                        exit_px = target_px
                        gross_i = holdings_qty[i] * (exit_px - entry_prices[i]) if active_dir == "LONG" else holdings_qty[i] * (entry_prices[i] - exit_px)
                        is_taker_conv = config.maker_to_taker_prob > 0 and rng.random() < config.maker_to_taker_prob
                        fee_rate = config.taker_fee if is_taker_conv else config.maker_fee
                        fee_i = (holdings_qty[i] * exit_px) * fee_rate
                        if is_taker_conv:
                            taker_fees += fee_i
                        else:
                            maker_fees += fee_i
                        gross_cycles_pnl += gross_i
                        turnover_usdt += holdings_qty[i] * exit_px
                        net_c = gross_i - fee_i
                        if experimental_ledger is not None:
                            experimental_ledger.append({"timestamp": ts.isoformat(), "event": "close_fill", "reason": "take_profit", "side": active_dir, "quantity": float(holdings_qty[i]), "price": float(exit_px), "gross_pnl": float(gross_i), "commission": float(fee_i), "slippage": 0.0, "funding": 0.0})
                        if draining:
                            drain_tp_exits_net += net_c
                            drain_tp_fees_usdt += fee_i
                        session_cycle_pnl += net_c
                        cycle_pnls.append(net_c)
                        fill_history_io.append("out")
                        holding_bars_list.append(idx - entry_bars[i])
                        holdings_qty[i] = 0.0
                        entry_prices[i] = 0.0
                        entry_bars[i] = -1
                        consec_stops = 0
                        if active_dir == "LONG":
                            long_cycles += 1
                        else:
                            short_cycles += 1

                inv_ratio = sum(1 for q in holdings_qty if q > 0.0) / max(1, slots)
                block_new_inv = config.stop_mode == "inv_block" and inv_ratio >= 0.70
                block_cb = config.enforce_risk_limits and cb_tripped
                block_postonly_noinv = idx == session_open_bar and config.post_only_init == "no_init_inv"
                block_guard = False
                if guard_pause_until_bar > idx:
                    block_guard = True
                elif config.adverse_guard_mode == "inventory_guard" and inv_ratio >= 0.60:
                    block_guard = True
                elif config.adverse_guard_mode == "fill_imbalance_guard":
                    recent_io = fill_history_io[-12:]
                    if len(recent_io) >= 6 and (recent_io.count("in") / len(recent_io)) >= 0.80:
                        guard_pause_until_bar = idx + 8
                        block_guard = True
                elif config.adverse_guard_mode == "adverse_markout_guard":
                    if len(elapsed_markouts) >= 4 and float(np.mean(elapsed_markouts[-4:])) < -0.003:
                        guard_pause_until_bar = idx + 8
                        block_guard = True

                if block_cb:
                    entries_blocked_risk += 1
                elif block_postonly_noinv:
                    entries_blocked_postonly += 1
                elif block_guard:
                    entries_blocked_guard += 1
                elif not draining and not block_new_inv:
                    for i in range(slots):
                        if holdings_qty[i] > 0.0:
                            continue
                        if config.adverse_guard_mode == "adaptive_spacing" and inv_ratio >= 0.40:
                            if (i > 0 and holdings_qty[i - 1] > 0.0) or (i + 1 < slots and holdings_qty[i + 1] > 0.0):
                                entries_blocked_guard += 1
                                continue
                        lvl_low = levels[i]
                        lvl_high = levels[i + 1]
                        if active_dir == "LONG":
                            in_px = lvl_low
                            exit_ref_px = lvl_high
                        else:
                            in_px = lvl_high
                            exit_ref_px = lvl_low

                        if idx == session_open_bar and config.post_only_init in ("strict_post_only", "passive_reprice"):
                            crosses = (
                                (in_px >= prev_close * 0.9998)
                                if active_dir == "LONG"
                                else (in_px <= prev_close * 1.0002)
                            )
                            if crosses:
                                if config.post_only_init == "strict_post_only":
                                    entries_blocked_postonly += 1
                                    continue
                                new_px = (
                                    round(prev_close * 0.9995, 6)
                                    if active_dir == "LONG"
                                    else round(prev_close * 1.0005, 6)
                                )
                                step_edge = (
                                    (exit_ref_px - new_px) / new_px
                                    if active_dir == "LONG"
                                    else (new_px - exit_ref_px) / new_px
                                )
                                if step_edge <= (2.0 * config.maker_fee + config.slippage + 0.0005):
                                    entries_blocked_postonly += 1
                                    continue
                                in_px = new_px

                        if active_dir == "LONG":
                            hit_in = (low < in_px if config.strict_fill else low <= in_px) and in_px <= max(prev_close, high)
                        else:
                            hit_in = (high > in_px if config.strict_fill else high >= in_px) and min(prev_close, low) <= in_px

                        if hit_in:
                            orders_attempted += 1
                            if config.adverse_fill_corr > 0.0:
                                is_adverse_close = (close < in_px) if active_dir == "LONG" else (close > in_px)
                                eff_in_prob = (
                                    min(1.0, config.fill_prob + config.adverse_fill_corr * (1.0 - config.fill_prob))
                                    if is_adverse_close
                                    else max(0.05, config.fill_prob * (1.0 - 0.5 * config.adverse_fill_corr))
                                )
                            else:
                                eff_in_prob = config.fill_prob
                            if eff_in_prob < 1.0 and rng.random() > eff_in_prob:
                                continue
                            qty = _quantize_qty(
                                notional_per_slot,
                                in_px,
                                config.contract_size,
                                config.min_contracts,
                                config.min_order_notional_usdt,
                            )
                            if qty <= 0.0:
                                orders_rejected_min_lot += 1
                                continue

                            # Filtro Economico por Ordem
                            if config.economic_filter:
                                exp_gross = qty * (lvl_high - lvl_low)
                                exp_costs = qty * (lvl_low + lvl_high) * config.maker_fee + qty * in_px * config.slippage
                                if exp_gross <= exp_costs * config.econ_safety_mult:
                                    orders_rejected_econ_filter += 1
                                    continue

                            if config.enforce_risk_limits:
                                cur_open_not = sum(holdings_qty) * close
                                cur_unr = sum(
                                    holdings_qty[j] * (close - entry_prices[j])
                                    if active_dir == "LONG"
                                    else holdings_qty[j] * (entry_prices[j] - close)
                                    for j in range(slots)
                                    if holdings_qty[j] > 0.0
                                )
                                cur_eq_mtm = max(1e-9, config.capital_usdt + _current_realized() + cur_unr)
                                new_total_not = cur_open_not + qty * in_px
                                margin_req = new_total_not / max(1e-9, config.leverage)
                                liq_dist = (cur_eq_mtm - new_total_not * config.maintenance_margin_rate) / max(1e-9, new_total_not)
                                if (
                                    new_total_not > cur_eq_mtm * config.max_exposure_mult
                                    or margin_req > cur_eq_mtm * config.max_margin_util_pct
                                    or liq_dist < config.min_liq_dist_pct
                                ):
                                    entries_blocked_risk += 1
                                    continue

                            theo_slot_notionals.append(notional_per_slot)
                            quant_slot_notionals.append(qty * in_px)
                            orders_filled += 1
                            is_taker_conv = config.maker_to_taker_prob > 0 and rng.random() < config.maker_to_taker_prob
                            fee_rate = config.taker_fee if is_taker_conv else config.maker_fee
                            fee_i = (qty * in_px) * fee_rate
                            if experimental_ledger is not None:
                                experimental_ledger.append({"timestamp": ts.isoformat(), "event": "open_fill", "reason": "grid_level_touched", "side": active_dir, "quantity": float(qty), "price": float(in_px), "gross_pnl": 0.0, "commission": float(fee_i), "slippage": 0.0, "funding": 0.0})
                            if is_taker_conv:
                                taker_fees += fee_i
                            else:
                                maker_fees += fee_i
                            turnover_usdt += qty * in_px
                            holdings_qty[i] = qty
                            entry_prices[i] = in_px
                            entry_bars[i] = idx
                            fill_history_io.append("in")
                            pending_markouts.append((idx, active_dir, in_px))
                            session_cycle_pnl -= fee_i

                if draining and all(q == 0.0 for q in holdings_qty):
                    drain_durations.append(drain_bars)
                    active_plan = None
                    active_dir = None
                    draining = False
                    drain_bars = 0
                    cooldown = 0

        unrealized = 0.0
        open_notional = 0.0
        while pending_markouts and pending_markouts[0][0] + 4 <= idx:
            _, m_dir, m_px = pending_markouts.pop(0)
            if m_px > 0:
                m_ret = (close - m_px) / m_px if m_dir == "LONG" else (m_px - close) / m_px
                elapsed_markouts.append(m_ret)

        if active_plan is not None and active_dir is not None and not bankrupt:
            for i, q in enumerate(holdings_qty):
                if q > 0.0:
                    open_notional += q * close
                    unrealized += q * (close - entry_prices[i]) if active_dir == "LONG" else q * (entry_prices[i] - close)

        eq_now = 0.0 if bankrupt else max(0.0, config.capital_usdt + _current_realized() + unrealized)
        peak_eq = max(peak_eq, eq_now)
        if config.enforce_risk_limits and peak_eq > 0 and ((peak_eq - eq_now) / peak_eq) >= config.dd_circuit_breaker_pct:
            cb_tripped = True
        if draining and open_notional > 0.0 and not bankrupt:
            drain_max_adverse_exposure_usdt = max(drain_max_adverse_exposure_usdt, open_notional)
            drain_max_committed_capital_usdt = max(
                drain_max_committed_capital_usdt, open_notional / max(1e-9, config.leverage)
            )
            dist_liq_pct = max(
                0.0,
                (eq_now - open_notional * config.maintenance_margin_rate) / open_notional * 100.0,
            )
            drain_min_dist_to_liq_pct = (
                dist_liq_pct
                if drain_min_dist_to_liq_pct is None
                else min(drain_min_dist_to_liq_pct, dist_liq_pct)
            )
        notional_series.append(open_notional)
        margin_used = open_notional / config.leverage if eq_now > 0 else 0.0
        idle_pct = max(0.0, min(100.0, ((eq_now - margin_used) / eq_now) * 100.0)) if eq_now > 0 else 100.0
        idle_cap_pct_series.append(idle_pct)
        eff_lev_series.append(open_notional / eq_now if eq_now > 0 else 0.0)
        equity_vals[idx - start_idx] = eq_now
        if experimental_ledger is not None:
            experimental_ledger.append({
                "timestamp": ts.isoformat(), "close": close,
                "fills_cumulative": orders_filled,
                "fills_this_bar": orders_filled - _ledger_fills_before,
                "fees_this_bar": round(maker_fees + taker_fees - _ledger_fees_before, 10),
                "slippage_this_bar": round(slippage_cost - _ledger_slip_before, 10),
                "funding_this_bar": round(net_funding - _ledger_funding_before, 10),
                "realized_pnl": round(_current_realized(), 10),
                "unrealized_pnl": round(unrealized, 10), "equity": round(eq_now, 10),
                "inventory_qty": round(sum(holdings_qty), 10), "direction": active_dir,
                "draining": draining,
                "spacing_pct": active_plan.get("effective_step_pct") if active_plan else None,
                "target_step_pct": active_plan.get("target_step_pct") if active_plan else None,
                "min_step_pct_applied": active_plan.get("min_step_pct_applied") if active_plan else None,
                "levels": active_plan.get("levels") if active_plan else None,
                "record_type": "bar",
                "event_id": f"bar:{ts.value}",
                "event": "fill" if orders_filled > _ledger_fills_before else ("flat" if active_plan is None else "mark"),
            })
        prev_close = close

    eq_series = pd.Series(equity_vals, index=pd.DatetimeIndex(ts_index[start_idx:]))
    total_bars = n_rows - start_idx
    reconciled_net = (0.0 - config.capital_usdt) if bankrupt else (_current_realized() + unrealized)

    avg_theo = float(np.mean(theo_slot_notionals)) if theo_slot_notionals else 0.0
    avg_quant = float(np.mean(quant_slot_notionals)) if quant_slot_notionals else 0.0
    quant_loss_pct = ((avg_theo - avg_quant) / avg_theo * 100.0) if avg_theo > 0 else 0.0

    if drain_durations:
        dd_arr = np.asarray(drain_durations, dtype=np.float64)
        drain_dur_stats = {
            "mean": round(float(np.mean(dd_arr)), 1),
            "median": round(float(np.median(dd_arr)), 1),
            "p90": round(float(np.percentile(dd_arr, 90)), 1),
            "p95": round(float(np.percentile(dd_arr, 95)), 1),
            "p99": round(float(np.percentile(dd_arr, 99)), 1),
            "max": int(np.max(dd_arr)),
        }
    else:
        drain_dur_stats = {"mean": 0.0, "median": 0.0, "p90": 0.0, "p95": 0.0, "p99": 0.0, "max": 0}

    drain_forced_net = gross_drain_pnl - drain_fees - drain_slip
    drain_total_fees_all = drain_fees + drain_tp_fees_usdt
    drain_mtm_pnl = drain_forced_net + drain_tp_exits_net + drain_stops_net_usdt + drain_funding_usdt

    extras = {
        "feasibility_status": "FEASIBLE",
        "min_required_capital_usdt": min_required_capital,
        "orders_attempted": orders_attempted,
        "orders_filled": orders_filled,
        "orders_rejected_min_lot": orders_rejected_min_lot,
        "orders_rejected_econ_filter": orders_rejected_econ_filter,
        "infeasible_open_skips": infeasible_open_skips,
        "entries_blocked_risk": entries_blocked_risk,
        "entries_blocked_guard": entries_blocked_guard,
        "entries_blocked_postonly": entries_blocked_postonly,
        "cb_tripped": cb_tripped,
        "avg_elapsed_markout_60m_pct": round(float(np.mean(elapsed_markouts)) * 100.0, 4) if elapsed_markouts else 0.0,
        "bankrupt": bankrupt,
        "gross_pnl_usdt": gross_cycles_pnl + gross_stops_pnl + gross_drain_pnl + unrealized,
        "cycles_total": long_cycles + short_cycles,
        "long_cycles": long_cycles,
        "short_cycles": short_cycles,
        "hard_stops": stop_outs,
        "stops_pnl_usdt": round(gross_stops_pnl, 4),
        "inversions": direction_flips,
        "recenterings": recenter_count,
        "exposure_time_pct": round((active_bars / total_bars) * 100.0, 2),
        "avg_notional_usdt": round(float(np.mean(notional_series)) if notional_series else 0.0, 2),
        "max_notional_usdt": round(float(np.max(notional_series)) if notional_series else 0.0, 2),
        "avg_effective_levels": round(float(np.mean(eff_levels_list)) if eff_levels_list else 0.0, 2),
        "avg_effective_slots": round((float(np.mean(eff_levels_list)) - 1.0) if eff_levels_list else 0.0, 2),
        "avg_theoretical_slot_notional": round(avg_theo, 2),
        "avg_quantized_slot_notional": round(avg_quant, 2),
        "quantization_loss_pct": round(quant_loss_pct, 2),
        "avg_idle_capital_pct": round(float(np.mean(idle_cap_pct_series)) if idle_cap_pct_series else 100.0, 2),
        "effective_leverage_avg": round(float(np.mean(eff_lev_series)) if eff_lev_series else 0.0, 3),
        "effective_leverage_max": round(float(np.max(eff_lev_series)) if eff_lev_series else 0.0, 3),
        "avg_cycle_net_pnl": round(float(np.mean(cycle_pnls)) if cycle_pnls else 0.0, 4),
        "avg_stop_net_loss": round(float(np.mean(stop_pnls)) if stop_pnls else 0.0, 4),
        "avg_holding_bars": round(float(np.mean(holding_bars_list)) if holding_bars_list else 0.0, 1),
        "maker_fees_usdt": round(maker_fees, 4),
        "taker_fees_usdt": round(taker_fees, 4),
        "slippage_usdt": round(slippage_cost, 4),
        "total_fees_usdt": round(maker_fees + taker_fees, 4),
        "net_funding_usdt": round(net_funding, 4),
        "turnover_usdt": round(turnover_usdt, 2),
        "liquidations": liquidations,
        "time_long_pct": round((bars_long / total_bars) * 100.0, 1),
        "time_short_pct": round((bars_short / total_bars) * 100.0, 1),
        "time_standby_pct": round((bars_standby / total_bars) * 100.0, 1),
        "avg_drain_bars": round(float(np.mean(drain_durations)) if drain_durations else 0.0, 1),
        "max_drain_bars": int(max(drain_durations)) if drain_durations else 0,
        "drain_sessions": drain_sessions,
        "drain_forced_exits": drain_forced_exits,
        "drain_forced_net_pnl_usdt": round(drain_forced_net, 4),
        "drain_tp_exits_net_pnl_usdt": round(drain_tp_exits_net, 4),
        "drain_total_net_pnl_usdt": round(drain_forced_net + drain_tp_exits_net, 4),
        "drain_duration_stats": drain_dur_stats,
        "drain_funding_usdt": round(drain_funding_usdt, 4),
        "drain_stops_net_pnl_usdt": round(drain_stops_net_usdt, 4),
        "drain_total_fees_usdt": round(drain_total_fees_all, 4),
        "drain_mtm_pnl_usdt": round(drain_mtm_pnl, 4),
        "drain_max_adverse_exposure_usdt": round(drain_max_adverse_exposure_usdt, 2),
        "drain_max_committed_capital_usdt": round(drain_max_committed_capital_usdt, 2),
        "drain_min_dist_to_liq_pct": round(drain_min_dist_to_liq_pct, 2) if drain_min_dist_to_liq_pct is not None else None,
        "pnl_attribution": {
            "gross_cycles_pnl": round(gross_cycles_pnl, 4),
            "gross_stops_pnl": round(gross_stops_pnl, 4),
            "gross_drain_pnl": round(gross_drain_pnl, 4),
            "unrealized_pnl": round(unrealized, 4),
            "net_funding": round(net_funding, 4),
            "maker_fees": round(-maker_fees, 4),
            "taker_fees": round(-taker_fees, 4),
            "slippage_cost": round(-slippage_cost, 4),
            "reconciled_total": round(reconciled_net, 4),
        },
        "stop_pnls": stop_pnls,
    }

    metrics = _compute_metrics_from_equity(eq_series, config.capital_usdt, cycle_pnls, extras)
    metrics["scenario"] = name
    metrics["start_utc"] = str(ts_index[start_idx])
    metrics["end_utc"] = str(ts_index[-1])
    metrics["bars"] = total_bars
    metrics["final_equity_unrounded"] = float(eq_series.iloc[-1]) if len(eq_series) else float(config.capital_usdt)
    metrics["stop_logs"] = stop_logs
    metrics["equity_daily"] = {str(k.date()): round(float(v), 4) for k, v in eq_series.resample("1D").last().dropna().items()}
    return metrics


def run_benchmark_directional(
    df_15m: pd.DataFrame,
    mode: str,
    signal_series: Optional[List[str]] = None,
    funding_map: Optional[Dict[pd.Timestamp, float]] = None,
    capital_usdt: float = 100.0,
    leverage: float = 3.0,
    taker_fee: float = 0.0006,
    slippage: float = 0.0001,
    target_notional_usdt: Optional[float] = None,
    target_ann_vol: Optional[float] = None,
    eval_start_idx: int = 200,
    maintenance_margin_rate: float = 0.005,
) -> Dict[str, Any]:
    """Run directional benchmark with strict solvency & bankruptcy lock after liquidation."""
    funding_map = funding_map or {}
    realized = 0.0
    fees = 0.0
    slip_cost = 0.0
    funding_net = 0.0
    turnover = 0.0
    inversions = 0
    liquidations = 0
    bankrupt = False
    pos_qty = 0.0
    pos_dir: Optional[str] = None
    entry_px = 0.0
    notional_series: List[float] = []
    active_bars = 0
    bars_long = 0
    bars_short = 0
    bars_standby = 0
    trade_pnls: List[float] = []

    highs = df_15m["high"].to_numpy(dtype=np.float64)
    lows = df_15m["low"].to_numpy(dtype=np.float64)
    closes_all = df_15m["close"].to_numpy(dtype=np.float64)
    ts_index = pd.DatetimeIndex(pd.to_datetime(df_15m["timestamp"], utc=True))
    n_rows = len(df_15m)
    equity_vals = np.empty(n_rows - eval_start_idx, dtype=np.float64)

    for idx in range(eval_start_idx, n_rows):
        ts = pd.Timestamp(ts_index[idx])
        low = float(lows[idx])
        high = float(highs[idx])
        close = float(closes_all[idx])

        if mode == "B01_BH_1X":
            target = "LONG"
            eff_lev = 1.0
        elif mode == "B02_LONG_3X":
            target = "LONG"
            eff_lev = leverage
        elif mode == "B03_SHORT_3X":
            target = "SHORT"
            eff_lev = leverage
        else:
            target = signal_series[idx] if signal_series else "STANDBY"
            eff_lev = leverage

        if target == "LONG":
            bars_long += 1
        elif target == "SHORT":
            bars_short += 1
        else:
            bars_standby += 1

        if bankrupt:
            notional_series.append(0.0)
            equity_vals[idx - eval_start_idx] = 0.0
            continue

        if pos_qty > 0.0 and pos_dir is not None and ts in funding_map:
            rate = funding_map[ts]
            signed_notional = pos_qty * close * (1.0 if pos_dir == "LONG" else -1.0)
            funding_net += -signed_notional * rate

        if pos_qty > 0.0 and pos_dir is not None:
            worst_px = low if pos_dir == "LONG" else high
            unr_w = pos_qty * (worst_px - entry_px) if pos_dir == "LONG" else pos_qty * (entry_px - worst_px)
            eq_worst = capital_usdt + realized + funding_net + unr_w
            if eq_worst <= pos_qty * worst_px * maintenance_margin_rate or eq_worst <= 0.0:
                liquidations += 1
                bankrupt = True
                pos_qty = 0.0
                pos_dir = None
                realized = -capital_usdt - funding_net
                notional_series.append(0.0)
                equity_vals[idx - eval_start_idx] = 0.0
                continue

        if not bankrupt and pos_dir != target and not (mode in ("B01_BH_1X", "B02_LONG_3X", "B03_SHORT_3X") and pos_dir is not None):
            if pos_qty > 0.0 and pos_dir is not None:
                exit_px = close * (1.0 - slippage) if pos_dir == "LONG" else close * (1.0 + slippage)
                gross = pos_qty * (exit_px - entry_px) if pos_dir == "LONG" else pos_qty * (entry_px - exit_px)
                f = pos_qty * close * taker_fee
                s = pos_qty * close * slippage
                realized += (pos_qty * (close - entry_px) if pos_dir == "LONG" else pos_qty * (entry_px - close)) - f - s
                fees += f
                slip_cost += s
                turnover += pos_qty * close
                trade_pnls.append(gross - f)
                pos_qty = 0.0
                if target in ("LONG", "SHORT") and pos_dir in ("LONG", "SHORT"):
                    inversions += 1
                pos_dir = None

            curr_eq = capital_usdt + realized + funding_net
            if curr_eq <= 0.0:
                bankrupt = True
                realized = -capital_usdt - funding_net
            elif target in ("LONG", "SHORT"):
                if target_ann_vol is not None:
                    win_c = closes_all[max(0, idx - 2880) : idx]
                    if len(win_c) >= 20:
                        rets_w = np.diff(np.log(win_c))
                        ann_vol = max(0.10, float(np.std(rets_w)) * math.sqrt(365.0 * 96.0))
                        vol_lev = min(leverage, target_ann_vol / ann_vol)
                    else:
                        vol_lev = 1.0
                    notional = curr_eq * vol_lev
                elif target_notional_usdt is not None:
                    notional = min(target_notional_usdt, curr_eq * leverage)
                else:
                    notional = curr_eq * eff_lev

                in_px = close * (1.0 + slippage) if target == "LONG" else close * (1.0 - slippage)
                pos_qty = notional / close
                pos_dir = target
                entry_px = in_px
                f = notional * taker_fee
                s = notional * slippage
                fees += f
                slip_cost += s
                realized -= (f + s)
                turnover += notional

        unr = 0.0
        if not bankrupt and pos_qty > 0.0 and pos_dir is not None:
            active_bars += 1
            unr = pos_qty * (close - entry_px) if pos_dir == "LONG" else pos_qty * (entry_px - close)
            notional_series.append(pos_qty * close)
        else:
            notional_series.append(0.0)

        eq_now = 0.0 if bankrupt else max(0.0, capital_usdt + realized + funding_net + unr)
        equity_vals[idx - eval_start_idx] = eq_now

    eq_series = pd.Series(equity_vals, index=pd.DatetimeIndex(ts_index[eval_start_idx:]))
    total_bars = n_rows - eval_start_idx
    extras = {
        "bankrupt": bankrupt,
        "gross_pnl_usdt": realized + fees + slip_cost + unr,
        "cycles_total": len(trade_pnls),
        "long_cycles": 0,
        "short_cycles": 0,
        "hard_stops": 0,
        "stops_pnl_usdt": 0.0,
        "inversions": inversions,
        "recenterings": 0,
        "exposure_time_pct": round((active_bars / total_bars) * 100.0, 2),
        "avg_notional_usdt": round(float(np.mean(notional_series)), 2),
        "max_notional_usdt": round(float(np.max(notional_series)), 2),
        "maker_fees_usdt": 0.0,
        "taker_fees_usdt": round(fees, 4),
        "slippage_usdt": round(slip_cost, 4),
        "total_fees_usdt": round(fees, 4),
        "net_funding_usdt": round(funding_net, 4),
        "turnover_usdt": round(turnover, 2),
        "liquidations": liquidations,
        "time_long_pct": round((bars_long / total_bars) * 100.0, 1),
        "time_short_pct": round((bars_short / total_bars) * 100.0, 1),
        "time_standby_pct": round((bars_standby / total_bars) * 100.0, 1),
        "stop_pnls": [],
    }
    res = _compute_metrics_from_equity(eq_series, capital_usdt, trade_pnls, extras)
    res["scenario"] = mode
    return res
