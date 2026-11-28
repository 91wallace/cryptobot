"""Quantitative Grid Trading expert engine: regime detection, GLFT skew, planner & backtester."""

from __future__ import annotations

import math
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

try:
    import talib
except ImportError:
    talib = None  # type: ignore[assignment]
    _ge_dir = str(Path(__file__).resolve().parent.parent / "backtests" / "grid_expert")
    if _ge_dir not in sys.path:
        sys.path.insert(0, _ge_dir)
    from engine import _adx_numpy, _atr_numpy, _ema_numpy  # type: ignore[import]


def _validate_ohlcv(df: pd.DataFrame, min_rows: int = 35) -> None:
    required = {"open", "high", "low", "close", "volume"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"DataFrame sem colunas obrigatorias: {sorted(missing)}")
    if len(df) < min_rows:
        raise ValueError(f"Necessario pelo menos {min_rows} candles para analise de Grid.")


def _choppiness_index(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> float:
    """Compute Choppiness Index (0-100): high values indicate sideways/choppy regime."""
    if len(close) <= period:
        return 50.0
    prev_close = np.roll(close, 1)
    prev_close[0] = close[0]
    tr = np.maximum(
        high - low,
        np.maximum(np.abs(high - prev_close), np.abs(low - prev_close)),
    )
    tr_sum = float(np.sum(tr[-period:]))
    hh = float(np.max(high[-period:]))
    ll = float(np.min(low[-period:]))
    span = hh - ll
    if span <= 0.0 or tr_sum <= 0.0:
        return 50.0
    chop = 100.0 * math.log10(tr_sum / span) / math.log10(float(period))
    return float(max(0.0, min(100.0, chop)))


def _kaufman_er(close: np.ndarray, period: int = 14) -> float:
    """Compute Kaufman Efficiency Ratio (0-1): low values indicate noisy/ranging market."""
    if len(close) <= period:
        return 0.5
    window = close[-(period + 1):]
    direction = abs(float(window[-1] - window[0]))
    volatility = float(np.sum(np.abs(np.diff(window))))
    if volatility <= 0.0:
        return 0.0
    return float(max(0.0, min(1.0, direction / volatility)))


def _hurst_exponent(close: np.ndarray) -> float:
    """Estimate Hurst exponent via R/S analysis on log returns (H < 0.5 = mean-reverting)."""
    if len(close) < 40:
        return 0.5
    prices = np.asarray(close, dtype=np.float64)
    prices = prices[prices > 0]
    if len(prices) < 40:
        return 0.5
    returns = np.diff(np.log(prices))
    max_lag = min(20, len(returns) // 3)
    if max_lag < 6:
        return 0.5

    lags: List[int] = []
    tau: List[float] = []
    for lag in range(2, max_lag + 1):
        diffs = prices[lag:] - prices[:-lag]
        std = float(np.std(diffs))
        if std > 0:
            lags.append(lag)
            tau.append(std)

    if len(lags) < 4:
        return 0.5
    poly = np.polyfit(np.log(lags), np.log(tau), 1)
    hurst = float(poly[0])
    return float(max(0.0, min(1.0, hurst)))


def analyze_grid_regime(df: pd.DataFrame) -> Dict[str, Any]:
    """Evaluate whether market conditions favor Grid Trading using ADX, CHOP, KER, Hurst & ATR."""
    _validate_ohlcv(df, min_rows=35)
    h = df["high"].to_numpy(dtype=np.float64)
    l = df["low"].to_numpy(dtype=np.float64)
    c = df["close"].to_numpy(dtype=np.float64)

    adx_arr = talib.ADX(h, l, c, timeperiod=14) if talib is not None else _adx_numpy(h, l, c, 14)
    atr_arr = talib.ATR(h, l, c, timeperiod=14) if talib is not None else _atr_numpy(h, l, c, 14)
    adx = float(adx_arr[-1]) if not np.isnan(adx_arr[-1]) else 25.0
    atr = float(atr_arr[-1]) if not np.isnan(atr_arr[-1]) else float(np.std(c[-14:]))
    last_close = float(c[-1])
    atr_pct = (atr / last_close) * 100.0 if last_close > 0 else 0.0

    chop = _choppiness_index(h, l, c, period=14)
    ker = _kaufman_er(c, period=14)
    hurst = _hurst_exponent(c)

    score = 50
    reasons: List[str] = []

    if adx < 20.0:
        score += 20
        reasons.append(f"ADX={adx:.1f} (<20: tendencia fraca/lateral)")
    elif adx <= 25.0:
        score += 8
        reasons.append(f"ADX={adx:.1f} (20-25: transicao moderada)")
    else:
        score -= 22
        reasons.append(f"ADX={adx:.1f} (>25: tendencia direcional ativa)")

    if chop >= 55.0:
        score += 15
        reasons.append(f"CHOP={chop:.1f} (>=55: consolidacao/oscilacao)")
    elif chop <= 38.2:
        score -= 18
        reasons.append(f"CHOP={chop:.1f} (<=38.2: rompimento direcional)")

    if ker <= 0.25:
        score += 15
        reasons.append(f"KER={ker:.2f} (<=0.25: baixa eficiencia direcional)")
    elif ker >= 0.45:
        score -= 15
        reasons.append(f"KER={ker:.2f} (>=0.45: movimento direcional limpo)")

    if hurst < 0.48:
        score += 12
        reasons.append(f"Hurst={hurst:.2f} (<0.48: reversao a media)")
    elif hurst > 0.56:
        score -= 12
        reasons.append(f"Hurst={hurst:.2f} (>0.56: serie persistente/tendencia)")

    score = int(max(0, min(100, score)))
    if score >= 65:
        decision = "FAVORAVEL"
    elif score >= 45:
        decision = "CAUTELA"
    else:
        decision = "DESFAVORAVEL"

    return {
        "decision": decision,
        "score": score,
        "last_close": round(last_close, 6),
        "atr_14": round(atr, 6),
        "atr_pct": round(atr_pct, 4),
        "adx_14": round(adx, 2),
        "choppiness_14": round(chop, 2),
        "ker_14": round(ker, 4),
        "hurst": round(hurst, 4),
        "reasons": reasons,
    }


def compute_glft_skew(
    mid_price: float,
    inventory_ratio: float,
    volatility: float,
    gamma: float = 0.5,
) -> Dict[str, Any]:
    """Compute stationary GLFT/Avellaneda-Stoikov reservation price skew for inventory control."""
    if mid_price <= 0:
        raise ValueError("mid_price deve ser positivo.")
    q = max(-1.0, min(1.0, float(inventory_ratio)))
    sigma = max(0.0, float(volatility))
    risk_aversion = max(0.0, float(gamma))

    skew_frac = q * risk_aversion * (sigma ** 2)
    # Limita deslocamento extremo a 5% para seguranca pratica
    skew_frac = max(-0.05, min(0.05, skew_frac))
    reservation_price = mid_price * (1.0 - skew_frac)

    return {
        "mid_price": round(mid_price, 6),
        "inventory_ratio": round(q, 4),
        "volatility": round(sigma, 6),
        "gamma": round(risk_aversion, 4),
        "reservation_price": round(reservation_price, 6),
        "skew_pct": round(-skew_frac * 100.0, 4),
        "bid_bias": "PASSIVO" if q > 0.1 else ("AGRESSIVO" if q < -0.1 else "NEUTRO"),
        "ask_bias": "AGRESSIVO" if q > 0.1 else ("PASSIVO" if q < -0.1 else "NEUTRO"),
    }


def _build_grid_levels(lower: float, upper: float, num_levels: int, grid_type: str) -> List[float]:
    if grid_type == "arithmetic":
        return [round(float(x), 6) for x in np.linspace(lower, upper, num_levels)]
    ratio = (upper / lower) ** (1.0 / (num_levels - 1))
    return [round(float(lower * (ratio ** i)), 6) for i in range(num_levels)]


def design_grid_plan(
    df: pd.DataFrame,
    capital_usdt: float = 100.0,
    leverage: float = 3.0,
    mode: str = "auto",
    maker_fee: float = 0.0002,
    taker_fee: float = 0.0006,
    slippage: float = 0.0001,
    range_atr_mult: float = 4.0,
    step_atr_mult: float = 0.6,
    max_levels: int = 20,
) -> Dict[str, Any]:
    """Design a fee-aware, ATR-calibrated futures grid plan with liquidation safety checks."""
    if capital_usdt <= 0 or leverage <= 0:
        raise ValueError("capital_usdt e leverage devem ser positivos.")

    regime = analyze_grid_regime(df)
    mid = regime["last_close"]
    atr = regime["atr_14"]
    if atr <= 0:
        atr = mid * 0.005

    half_range = max(atr * range_atr_mult, mid * 0.015)
    lower = max(mid * 0.2, mid - half_range)
    upper = mid + half_range
    total_span_pct = ((upper - lower) / lower) * 100.0

    mode_clean = mode.strip().lower()
    if mode_clean == "auto":
        grid_type = "arithmetic" if total_span_pct < 20.0 else "geometric"
    elif mode_clean in ("arithmetic", "geometric"):
        grid_type = mode_clean
    else:
        raise ValueError("mode deve ser 'auto', 'arithmetic' ou 'geometric'.")

    round_trip_cost = (2.0 * maker_fee) + slippage
    min_step_pct = max((round_trip_cost * 100.0) * 1.5, 0.12)
    target_step_pct = max((atr * step_atr_mult / mid) * 100.0, min_step_pct)

    raw_intervals = int(round(total_span_pct / target_step_pct))
    num_intervals = max(3, min(max_levels - 1, raw_intervals))
    num_levels = num_intervals + 1

    levels = _build_grid_levels(lower, upper, num_levels, grid_type)
    step_pct = ((levels[1] / levels[0]) - 1.0) * 100.0
    net_profit_per_grid_pct = step_pct - (2.0 * maker_fee * 100.0) - (slippage * 100.0)

    # Garante lucro liquido positivo reduzindo niveis se necessario
    while net_profit_per_grid_pct <= 0.02 and num_levels > 4:
        num_levels -= 1
        levels = _build_grid_levels(lower, upper, num_levels, grid_type)
        step_pct = ((levels[1] / levels[0]) - 1.0) * 100.0
        net_profit_per_grid_pct = step_pct - (2.0 * maker_fee * 100.0) - (slippage * 100.0)

    hard_stop_low = round(lower * (1.0 - max(0.015, regime["atr_pct"] / 100.0)), 6)
    hard_stop_high = round(upper * (1.0 + max(0.015, regime["atr_pct"] / 100.0)), 6)

    total_notional = capital_usdt * leverage
    notional_per_grid = total_notional / max(1, num_levels - 1)
    est_liq_long = mid * (1.0 - (0.85 / leverage))
    liquidation_safe = hard_stop_low > est_liq_long

    return {
        "regime": regime,
        "grid_type": grid_type,
        "lower_price": round(lower, 6),
        "upper_price": round(upper, 6),
        "total_span_pct": round(total_span_pct, 2),
        "num_levels": num_levels,
        "levels": levels,
        "gross_step_pct": round(step_pct, 4),
        "round_trip_fee_pct": round((2.0 * maker_fee + slippage) * 100.0, 4),
        "net_profit_per_grid_pct": round(net_profit_per_grid_pct, 4),
        "capital_usdt": float(capital_usdt),
        "leverage": float(leverage),
        "notional_per_grid_usdt": round(notional_per_grid, 2),
        "hard_stop_low": hard_stop_low,
        "hard_stop_high": hard_stop_high,
        "est_liq_long_price": round(est_liq_long, 6),
        "liquidation_safe": liquidation_safe,
        "taker_fee_pct": round(taker_fee * 100.0, 4),
    }


def simulate_grid_backtest(
    df: pd.DataFrame,
    lower_price: float,
    upper_price: float,
    num_levels: int = 10,
    grid_type: str = "geometric",
    capital_usdt: float = 100.0,
    leverage: float = 3.0,
    maker_fee: float = 0.0002,
    hard_stop_pct: float = 0.02,
) -> Dict[str, Any]:
    """Deterministic candle-by-candle simulation of a futures grid with maker fees & hard stop."""
    _validate_ohlcv(df, min_rows=10)
    if lower_price <= 0 or upper_price <= lower_price or num_levels < 4:
        raise ValueError("Parametros invalidos de faixa/niveis para simulacao de Grid.")

    levels = _build_grid_levels(lower_price, upper_price, num_levels, grid_type)
    slots = num_levels - 1
    notional_per_slot = (capital_usdt * leverage) / slots
    stop_low = lower_price * (1.0 - hard_stop_pct)
    stop_high = upper_price * (1.0 + hard_stop_pct)

    # Cada slot i representa compra no nivel levels[i] com alvo de venda em levels[i+1]
    holdings_qty: List[float] = [0.0] * slots
    entry_prices: List[float] = [0.0] * slots

    first_close = float(df["close"].iloc[0])
    # Inicializa slots abaixo do preco inicial como compras potenciais futuras;
    # slots ja abaixo? Nao — inicia neutro aguardando cruzamentos.
    prev_close = first_close
    realized_pnl = 0.0
    fees_paid = 0.0
    completed_cycles = 0
    buy_fills = 0
    stopped_out = False
    stop_reason = None

    equity_curve: List[float] = [capital_usdt]

    for row in df.itertuples(index=False):
        low = float(row.low)
        high = float(row.high)
        close = float(row.close)

        if low <= stop_low:
            # Liquida inventario aberto no stop_low
            for i in range(slots):
                if holdings_qty[i] > 0.0:
                    gross = holdings_qty[i] * (stop_low - entry_prices[i])
                    fee = holdings_qty[i] * stop_low * maker_fee * 2.0
                    realized_pnl += gross - fee
                    fees_paid += fee
                    holdings_qty[i] = 0.0
                    entry_prices[i] = 0.0
            stopped_out = True
            stop_reason = f"Hard stop inferior atingido ({stop_low:.4f})"
            equity_curve.append(capital_usdt + realized_pnl)
            break

        if high >= stop_high:
            for i in range(slots):
                if holdings_qty[i] > 0.0:
                    gross = holdings_qty[i] * (stop_high - entry_prices[i])
                    fee = holdings_qty[i] * stop_high * maker_fee
                    realized_pnl += gross - fee
                    fees_paid += fee
                    holdings_qty[i] = 0.0
                    entry_prices[i] = 0.0
            stopped_out = True
            stop_reason = f"Rompimento superior acima do limite ({stop_high:.4f})"
            equity_curve.append(capital_usdt + realized_pnl)
            break

        for i in range(slots):
            buy_lvl = levels[i]
            sell_lvl = levels[i + 1]

            # Compra se o candle tocou buy_lvl e slot esta vazio
            if holdings_qty[i] == 0.0 and low <= buy_lvl <= max(prev_close, high):
                qty = notional_per_slot / buy_lvl
                fee = notional_per_slot * maker_fee
                holdings_qty[i] = qty
                entry_prices[i] = buy_lvl
                realized_pnl -= fee
                fees_paid += fee
                buy_fills += 1

            # Vende se slot esta preenchido e candle atingiu sell_lvl
            if holdings_qty[i] > 0.0 and high >= sell_lvl:
                gross = holdings_qty[i] * (sell_lvl - entry_prices[i])
                fee = (holdings_qty[i] * sell_lvl) * maker_fee
                realized_pnl += gross - fee
                fees_paid += fee
                holdings_qty[i] = 0.0
                entry_prices[i] = 0.0
                completed_cycles += 1

        unrealized = sum(
            holdings_qty[i] * (close - entry_prices[i])
            for i in range(slots)
            if holdings_qty[i] > 0.0
        )
        equity_curve.append(capital_usdt + realized_pnl + unrealized)
        prev_close = close

    last_close = float(df["close"].iloc[-1])
    unrealized_pnl = sum(
        holdings_qty[i] * (last_close - entry_prices[i])
        for i in range(slots)
        if holdings_qty[i] > 0.0
    )
    net_pnl = realized_pnl + unrealized_pnl

    eq = np.asarray(equity_curve, dtype=np.float64)
    peaks = np.maximum.accumulate(eq)
    drawdowns = np.where(peaks > 0, (eq - peaks) / peaks, 0.0)
    max_dd_pct = float(np.min(drawdowns) * 100.0)

    return {
        "bars": int(len(df)),
        "grid_type": grid_type,
        "lower_price": round(lower_price, 6),
        "upper_price": round(upper_price, 6),
        "num_levels": int(num_levels),
        "capital_usdt": float(capital_usdt),
        "leverage": float(leverage),
        "buy_fills": int(buy_fills),
        "completed_cycles": int(completed_cycles),
        "open_slots": int(sum(1 for q in holdings_qty if q > 0.0)),
        "fees_paid_usdt": round(fees_paid, 4),
        "realized_pnl_usdt": round(realized_pnl, 4),
        "unrealized_pnl_usdt": round(unrealized_pnl, 4),
        "net_pnl_usdt": round(net_pnl, 4),
        "net_return_pct": round((net_pnl / capital_usdt) * 100.0, 2),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "stopped_out": stopped_out,
        "stop_reason": stop_reason,
    }


def compute_ema_direction_series(
    htf_df: pd.DataFrame,
    period: int = 200,
    min_dist_pct: float = 0.003,
    min_slope_pct: float = 0.0005,
    slope_lookback: int = 3,
    confirm_bars: int = 2,
    tf_minutes: int = 60,
) -> pd.Series:
    """Compute KISS directional state (LONG/SHORT/STANDBY) on closed HTF candles without look-ahead."""
    _validate_ohlcv(htf_df, min_rows=period + slope_lookback + 1)
    closes = htf_df["close"].to_numpy(dtype=np.float64)
    ema = talib.EMA(closes, timeperiod=period) if talib is not None else _ema_numpy(closes, period)

    raw_signals: List[str] = []
    for i in range(len(closes)):
        if i < period + slope_lookback or np.isnan(ema[i]) or np.isnan(ema[i - slope_lookback]) or ema[i] <= 0:
            raw_signals.append("STANDBY")
            continue

        dist_pct = (closes[i] - ema[i]) / ema[i]
        slope_pct = (ema[i] - ema[i - slope_lookback]) / ema[i - slope_lookback]

        if dist_pct >= min_dist_pct and slope_pct >= min_slope_pct:
            raw_signals.append("LONG")
        elif dist_pct <= -min_dist_pct and slope_pct <= -min_slope_pct:
            raw_signals.append("SHORT")
        else:
            raw_signals.append("STANDBY")

    confirmed: List[str] = []
    current_state = "STANDBY"
    streak_signal = "STANDBY"
    streak_count = 0

    for sig in raw_signals:
        if sig == streak_signal:
            streak_count += 1
        else:
            streak_signal = sig
            streak_count = 1
        if streak_count >= confirm_bars:
            current_state = streak_signal
        confirmed.append(current_state)

    close_times = pd.to_datetime(htf_df["timestamp"], utc=True) + pd.Timedelta(minutes=tf_minutes)
    return pd.Series(confirmed, index=pd.DatetimeIndex(close_times), name=f"ema_{period}_{tf_minutes}m")
