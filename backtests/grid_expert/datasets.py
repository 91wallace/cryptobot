"""Dataset loader, multi-month paginator, funding history, and integrity validator."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, Tuple

import ccxt
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
LEGACY_CACHE_DIR = ROOT_DIR / "data" / "backtest_cache"

TF_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}


def validate_ohlcv_integrity(df: pd.DataFrame, timeframe: str) -> Dict[str, Any]:
    """Audit candle count, UTC timezone, monotonicity, duplicates, and missing bars."""
    if df.empty:
        return {"rows": 0, "valid": False, "duplicates": 0, "missing_bars": 0}

    ts = pd.to_datetime(df["timestamp"], utc=True)
    tf_sec = TF_MINUTES[timeframe] * 60
    diffs = ts.diff().dropna().dt.total_seconds()
    gaps = diffs[diffs > tf_sec * 1.1]
    missing_bars = int(sum(round(g / tf_sec) - 1 for g in gaps))

    return {
        "rows": int(len(df)),
        "start_utc": str(ts.iloc[0]),
        "end_utc": str(ts.iloc[-1]),
        "timezone": "UTC",
        "is_monotonic": bool(ts.is_monotonic_increasing),
        "duplicates": int(ts.duplicated().sum()),
        "gap_events": int(len(gaps)),
        "missing_bars": missing_bars,
        "nan_ohlcv": int(df[["open", "high", "low", "close", "volume"]].isna().sum().sum()),
    }


def fetch_and_cache_ohlcv(
    symbol: str,
    timeframe: str,
    days: int,
    exchange_id: str = "binanceusdm",
    end_ms: int | None = None,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Fetch paginated OHLCV from exchange or local cache and return (df, integrity_report)."""
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    safe_sym = symbol.replace("/", "_").replace(":", "_")
    cache_path = DATASETS_DIR / f"{exchange_id}_{safe_sym}_{timeframe}_{days}d.csv"
    tf_ms = TF_MINUTES[timeframe] * 60 * 1000
    expected_bars = (days * 1440) // TF_MINUTES[timeframe]

    if cache_path.exists():
        df = pd.read_csv(cache_path)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
        df = df.set_index("timestamp", drop=False)
        if len(df) >= expected_bars * 0.90:
            return df, validate_ohlcv_integrity(df, timeframe)

    ex_cls = getattr(ccxt, exchange_id)
    ex = ex_cls({"enableRateLimit": True, "timeout": 30000})
    now_ms = end_ms if end_ms is not None else int(time.time() * 1000)
    since = now_ms - int(days) * 86400 * 1000
    limit = 1500 if exchange_id == "binanceusdm" else 200

    rows = []
    while since < now_ms:
        batch = ex.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=limit)
        if not batch:
            break
        rows.extend(batch)
        next_since = int(batch[-1][0]) + tf_ms
        if next_since <= since:
            break
        since = next_since
        if len(batch) < limit and next_since >= now_ms - tf_ms:
            break

    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df[df["timestamp"] <= pd.to_datetime(now_ms, unit="ms", utc=True)]
    df = df.set_index("timestamp", drop=False)
    df.to_csv(cache_path, index=False)
    return df, validate_ohlcv_integrity(df, timeframe)


def fetch_and_cache_funding(
    symbol: str,
    days: int,
    exchange_id: str = "binanceusdm",
    end_ms: int | None = None,
) -> Dict[pd.Timestamp, float]:
    """Fetch paginated funding rate history and return {utc_timestamp: funding_rate}."""
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    safe_sym = symbol.replace("/", "_").replace(":", "_")
    cache_path = DATASETS_DIR / f"{exchange_id}_{safe_sym}_funding_{days}d.csv"

    if cache_path.exists():
        df = pd.read_csv(cache_path)
        if len(df) >= days * 2.5:
            ts = pd.to_datetime(df["timestamp"], utc=True)
            return dict(zip(ts, df["funding_rate"].astype(float)))

    ex_cls = getattr(ccxt, exchange_id)
    ex = ex_cls({"enableRateLimit": True, "timeout": 30000})
    now_ms = end_ms if end_ms is not None else int(time.time() * 1000)
    since = now_ms - int(days) * 86400 * 1000

    records = []
    while since < now_ms:
        try:
            batch = ex.fetch_funding_rate_history(symbol, since=since, limit=1000)
        except Exception:
            break
        if not batch:
            break
        for item in batch:
            ts_val = item.get("timestamp")
            rate_val = item.get("fundingRate")
            if ts_val is not None and rate_val is not None:
                records.append({"timestamp": int(ts_val), "funding_rate": float(rate_val)})
        last_ts = int(batch[-1]["timestamp"])
        if last_ts <= since or len(batch) < 1000:
            break
        since = last_ts + 1

    if not records:
        return {}

    df = pd.DataFrame(records).drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True).dt.floor("15min")
    df = df.drop_duplicates(subset=["timestamp"])
    df.to_csv(cache_path, index=False)
    return dict(zip(df["timestamp"], df["funding_rate"].astype(float)))


def load_legacy_60d_kucoin() -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load exact 60-day KuCoin Futures cache used in prior comparison."""
    def _read(name: str) -> pd.DataFrame:
        p = LEGACY_CACHE_DIR / name
        df = pd.read_csv(p)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        return df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").set_index("timestamp", drop=False)

    return (
        _read("SOLUSDT_15m_60d.csv"),
        _read("SOLUSDT_1h_105d.csv"),
        _read("SOLUSDT_4h_105d.csv"),
    )
