"""Independent OHLCV (5m) and funding rate loader + integrity auditor for Apex Dinamics."""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Dict, Tuple

import ccxt
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
APEX_DATASETS_DIR = Path(__file__).resolve().parent / "datasets"
GRID_FUNDING_CACHE = (
    ROOT_DIR / "backtests" / "grid_expert" / "datasets" / "binanceusdm_SOL_USDT_USDT_funding_775d.csv"
)

TF_MINUTES = {"1m": 1, "5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}


def audit_ohlcv_integrity(
    df: pd.DataFrame,
    timeframe: str = "5m",
    funding_map: Dict[pd.Timestamp, float] | None = None,
    source: str = "binanceusdm",
    symbol: str = "SOL/USDT:USDT",
) -> Dict[str, Any]:
    """Audit candle count, UTC timezone, monotonicity, duplicates, gaps, NaNs, and funding coverage."""
    if df.empty:
        return {
            "source": source,
            "symbol": symbol,
            "timeframe": timeframe,
            "rows": 0,
            "valid": False,
            "duplicates": 0,
            "gap_events": 0,
            "missing_bars": 0,
            "nan_ohlcv": 0,
            "funding_points": 0,
            "funding_coverage_pct": 0.0,
        }

    ts = pd.to_datetime(df["timestamp"], utc=True)
    tf_sec = TF_MINUTES[timeframe] * 60
    diffs = ts.diff().dropna().dt.total_seconds()
    gaps = diffs[diffs > tf_sec * 1.1]
    missing_bars = int(sum(round(g / tf_sec) - 1 for g in gaps))

    start_ts = ts.iloc[0]
    end_ts = ts.iloc[-1]
    expected_8h_events = max(1, int((end_ts - start_ts).total_seconds() // (8 * 3600)))
    in_range_funding = 0
    if funding_map:
        in_range_funding = sum(1 for k in funding_map if start_ts <= k <= end_ts)
    funding_cov_pct = round(min(100.0, (in_range_funding / expected_8h_events) * 100.0), 2)

    return {
        "source": source,
        "symbol": symbol,
        "contract_type": "linear_usdt_perpetual",
        "timeframe": timeframe,
        "timezone": "UTC",
        "rows": int(len(df)),
        "start_utc": str(start_ts),
        "end_utc": str(end_ts),
        "span_days": round((end_ts - start_ts).total_seconds() / 86400.0, 2),
        "is_monotonic": bool(ts.is_monotonic_increasing),
        "duplicates": int(ts.duplicated().sum()),
        "gap_events": int(len(gaps)),
        "missing_bars": missing_bars,
        "nan_ohlcv": int(df[["open", "high", "low", "close", "volume"]].isna().sum().sum()),
        "funding_points_in_window": int(in_range_funding),
        "expected_8h_funding_events": int(expected_8h_events),
        "funding_coverage_pct": funding_cov_pct,
        "gaps_filled_artificially": False,
        "valid": bool(ts.is_monotonic_increasing and df[["open", "high", "low", "close"]].isna().sum().sum() == 0),
    }


def _atomic_write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)


def fetch_sol_5m_and_funding(
    days: int = 730,
    exchange_id: str = "binanceusdm",
    symbol: str = "SOL/USDT:USDT",
    end_ms: int | None = None,
) -> Tuple[pd.DataFrame, Dict[pd.Timestamp, float], Dict[str, Any]]:
    """Fetch paginated 5m OHLCV and 8h funding rates for SOL/USDT:USDT without filling gaps."""
    APEX_DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    safe_sym = symbol.replace("/", "_").replace(":", "_")
    ohlcv_path = APEX_DATASETS_DIR / f"{exchange_id}_{safe_sym}_5m_{days}d.csv"
    funding_path = APEX_DATASETS_DIR / f"{exchange_id}_{safe_sym}_funding_{days}d.csv"

    tf_ms = 5 * 60 * 1000
    expected_bars = (days * 1440) // 5

    df: pd.DataFrame | None = None
    if ohlcv_path.exists():
        cached = pd.read_csv(ohlcv_path)
        if not cached.empty:
            cached["timestamp"] = pd.to_datetime(cached["timestamp"], utc=True)
            cached = cached.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
            cached = cached.set_index("timestamp", drop=False)
            if len(cached) >= expected_bars * 0.85:
                df = cached

    if df is None:
        ex_cls = getattr(ccxt, exchange_id)
        ex = ex_cls({"enableRateLimit": True, "timeout": 30000})
        now_ms = end_ms if end_ms is not None else int(time.time() * 1000)
        since = now_ms - int(days) * 86400 * 1000
        limit = 1500 if exchange_id == "binanceusdm" else 200

        rows = []
        partial_last_save = 0
        while since < now_ms:
            batch = ex.fetch_ohlcv(symbol, timeframe="5m", since=since, limit=limit)
            if not batch:
                break
            rows.extend(batch)
            next_since = int(batch[-1][0]) + tf_ms
            if next_since <= since:
                break
            since = next_since
            if len(rows) - partial_last_save >= 45000:
                partial_df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
                partial_df["timestamp"] = pd.to_datetime(partial_df["timestamp"], unit="ms", utc=True)
                _atomic_write_csv(partial_df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp"), ohlcv_path)
                partial_last_save = len(rows)
            if len(batch) < limit and next_since >= now_ms - tf_ms:
                break

        df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        df = df[df["timestamp"] <= pd.to_datetime(now_ms, unit="ms", utc=True)]
        df = df.set_index("timestamp", drop=False)
        _atomic_write_csv(df, ohlcv_path)

    funding_map: Dict[pd.Timestamp, float] = {}
    if funding_path.exists():
        fdf = pd.read_csv(funding_path)
        if not fdf.empty:
            ts = pd.to_datetime(fdf["timestamp"], utc=True)
            funding_map = dict(zip(ts, fdf["funding_rate"].astype(float)))
    elif GRID_FUNDING_CACHE.exists():
        # Reuse read-only verified Grid Expert historical funding cache and copy locally to isolate datasets
        fdf = pd.read_csv(GRID_FUNDING_CACHE)
        if not fdf.empty:
            _atomic_write_csv(fdf, funding_path)
            ts = pd.to_datetime(fdf["timestamp"], utc=True)
            funding_map = dict(zip(ts, fdf["funding_rate"].astype(float)))
    else:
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
                    records.append((int(ts_val), float(rate_val)))
            next_since = int(batch[-1]["timestamp"]) + 1
            if next_since <= since or len(batch) < 1000:
                break
            since = next_since
        if records:
            fdf = pd.DataFrame(records, columns=["timestamp", "funding_rate"]).drop_duplicates(subset=["timestamp"])
            fdf["timestamp"] = pd.to_datetime(fdf["timestamp"], unit="ms", utc=True)
            fdf = fdf.sort_values("timestamp")
            _atomic_write_csv(fdf, funding_path)
            funding_map = dict(zip(fdf["timestamp"], fdf["funding_rate"].astype(float)))

    report = audit_ohlcv_integrity(
        df,
        timeframe="5m",
        funding_map=funding_map,
        source=f"{exchange_id}_historical_proxy_for_kucoinfutures",
        symbol=symbol,
    )
    report["ohlcv_cache_path"] = str(ohlcv_path.relative_to(ROOT_DIR)).replace("\\", "/")
    report["funding_cache_path"] = str(funding_path.relative_to(ROOT_DIR)).replace("\\", "/")
    return df, funding_map, report
