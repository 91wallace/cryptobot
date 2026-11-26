"""Technical indicators and candlestick patterns powered by TA-Lib."""

from __future__ import annotations

from typing import Any, Dict

import numpy as np
import pandas as pd
import talib


def compute_indicators(df: pd.DataFrame) -> Dict[str, Any]:
    """Compute core TA-Lib indicators and candlestick pattern signals from an OHLCV DataFrame."""
    required = {"open", "high", "low", "close", "volume"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"DataFrame sem colunas obrigatorias: {sorted(missing)}")
    if len(df) < 35:
        raise ValueError("Necessario pelo menos 35 candles para calcular indicadores TA-Lib.")

    o = df["open"].to_numpy(dtype=np.float64)
    h = df["high"].to_numpy(dtype=np.float64)
    l = df["low"].to_numpy(dtype=np.float64)
    c = df["close"].to_numpy(dtype=np.float64)

    ema9 = talib.EMA(c, timeperiod=9)
    ema21 = talib.EMA(c, timeperiod=21)
    ema50 = talib.EMA(c, timeperiod=50) if len(c) >= 50 else np.full_like(c, np.nan)
    rsi14 = talib.RSI(c, timeperiod=14)
    macd, macd_signal, macd_hist = talib.MACD(c, fastperiod=12, slowperiod=26, signalperiod=9)
    bb_upper, bb_middle, bb_lower = talib.BBANDS(c, timeperiod=20, nbdevup=2, nbdevdn=2, matype=0)
    atr14 = talib.ATR(h, l, c, timeperiod=14)
    adx14 = talib.ADX(h, l, c, timeperiod=14)

    patterns = {
        "doji": int(talib.CDLDOJI(o, h, l, c)[-1]),
        "engulfing": int(talib.CDLENGULFING(o, h, l, c)[-1]),
        "hammer": int(talib.CDLHAMMER(o, h, l, c)[-1]),
        "shooting_star": int(talib.CDLSHOOTINGSTAR(o, h, l, c)[-1]),
    }
    active_patterns = [name for name, val in patterns.items() if val != 0]

    def _clean(arr: np.ndarray) -> float | None:
        val = float(arr[-1])
        return None if np.isnan(val) else round(val, 6)

    return {
        "candles": len(df),
        "last_close": round(float(c[-1]), 6),
        "ema_9": _clean(ema9),
        "ema_21": _clean(ema21),
        "ema_50": _clean(ema50),
        "rsi_14": _clean(rsi14),
        "macd": _clean(macd),
        "macd_signal": _clean(macd_signal),
        "macd_hist": _clean(macd_hist),
        "bb_upper": _clean(bb_upper),
        "bb_middle": _clean(bb_middle),
        "bb_lower": _clean(bb_lower),
        "atr_14": _clean(atr14),
        "adx_14": _clean(adx14),
        "patterns": patterns,
        "active_patterns": active_patterns,
    }
