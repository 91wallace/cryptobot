"""HistData M1 Bid OHLC and Bid/Ask tick loader, causal aggregator, and integrity auditor for Forex & XAUUSD."""

from __future__ import annotations

import io
import os
import re
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import requests

FX_DATASETS_DIR = Path(__file__).resolve().parent / "datasets" / "forex"
TF_MINUTES_MAP = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60}


def _atomic_write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)


def _download_histdata_zip(page_url: str, max_retries: int = 3) -> bytes:
    """Fetch a HistData ASCII ZIP using its CSRF form token (no CAPTCHA)."""
    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    for attempt in range(max_retries):
        try:
            r = sess.get(page_url, timeout=30)
            r.raise_for_status()
            if "captcha" in r.text.lower():
                raise RuntimeError(f"CAPTCHA encountered at {page_url}")
            fields: Dict[str, str] = {}
            for key in ("tk", "date", "datemonth", "platform", "timeframe", "fxpair"):
                m = re.search(rf'id="{key}" value="([^"]+)"', r.text)
                if not m:
                    raise RuntimeError(f"Missing HistData field '{key}' at {page_url}")
                fields[key] = m.group(1)
            resp = sess.post(
                "https://www.histdata.com/get.php",
                data=fields,
                headers={"Referer": page_url},
                timeout=90,
            )
            resp.raise_for_status()
            if len(resp.content) < 100:
                raise RuntimeError(f"Empty zip payload from HistData for {page_url}")
            return resp.content
        except Exception:
            if attempt == max_retries - 1:
                raise
            time.sleep(1.5 * (attempt + 1))
    return b""


def fetch_histdata_m1(
    pair: str,
    years: Sequence[int] = (2021, 2022, 2023, 2024, 2025),
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Download and cache 1m BID OHLC from HistData (EST fixed UTC-5 -> UTC)."""
    pair_u = pair.upper()
    pair_l = pair.lower()
    FX_DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    yr_tag = f"{min(years)}_{max(years)}"
    cache_path = FX_DATASETS_DIR / f"histdata_{pair_u}_M1_{yr_tag}.csv"

    if cache_path.exists():
        df = pd.read_csv(cache_path)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
        rep = audit_fx_dataset(df, pair_u, "1m", source="histdata_m1_bid_ohlc")
        rep["cache_path"] = str(cache_path)
        return df, rep

    frames: List[pd.DataFrame] = []
    for yr in years:
        url = f"https://www.histdata.com/download-free-forex-historical-data/?/ascii/1-minute-bar-quotes/{pair_l}/{yr}"
        zbytes = _download_histdata_zip(url)
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            csv_names = [n for n in zf.namelist() if n.endswith(".csv")]
            if not csv_names:
                raise RuntimeError(f"No CSV inside HistData zip for {pair_u} {yr}")
            with zf.open(csv_names[0]) as fh:
                part = pd.read_csv(
                    fh,
                    sep=";",
                    header=None,
                    names=["dt_est", "open", "high", "low", "close", "volume"],
                )
        # HistData timestamps are fixed EST (UTC-5 without DST) -> add +5h to convert to UTC!
        ts_est = pd.to_datetime(part["dt_est"], format="%Y%m%d %H%M%S")
        part["timestamp"] = (ts_est + pd.Timedelta(hours=5)).dt.tz_localize("UTC")
        part = part[["timestamp", "open", "high", "low", "close", "volume"]]
        frames.append(part)

    df = pd.concat(frames, ignore_index=True)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = df[col].astype(float)
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    _atomic_write_csv(df, cache_path)
    rep = audit_fx_dataset(df, pair_u, "1m", source="histdata_m1_bid_ohlc")
    rep["cache_path"] = str(cache_path)
    return df, rep


def fetch_histdata_ticks_and_spreads(
    pair: str,
    year_months: Sequence[Tuple[int, int]],
    keep_ticks_csv: bool = False,
) -> Tuple[Optional[Path], Dict[int, float], Dict[str, Any]]:
    """Download real Bid/Ask tick ZIPs from HistData and derive observed hourly spread distributions.

    Never fabricates ticks from OHLC.
    """
    pair_u = pair.upper()
    pair_l = pair.lower()
    FX_DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    ym_tag = f"{year_months[0][0]}{year_months[0][1]:02d}_{year_months[-1][0]}{year_months[-1][1]:02d}"
    spread_json_path = FX_DATASETS_DIR / f"histdata_{pair_u}_spreads_{ym_tag}.json"
    ticks_cache_path = (FX_DATASETS_DIR / f"histdata_{pair_u}_ticks_{ym_tag}.csv.gz") if keep_ticks_csv else None

    if spread_json_path.exists() and (not keep_ticks_csv or (ticks_cache_path is not None and ticks_cache_path.exists())):
        import json
        payload = json.loads(spread_json_path.read_text(encoding="utf-8"))
        sp_hour = {int(k): float(v) for k, v in payload["hourly_median_spread"].items()}
        return ticks_cache_path, sp_hour, payload

    import json
    hour_spreads: Dict[int, List[np.ndarray]] = {h: [] for h in range(24)}
    total_ticks = 0
    neg_or_zero_spread = 0
    tick_chunks: List[pd.DataFrame] = []

    for yr, mo in year_months:
        url = f"https://www.histdata.com/download-free-forex-historical-data/?/ascii/tick-data-quotes/{pair_l}/{yr}/{mo}"
        zbytes = _download_histdata_zip(url)
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            csv_names = [n for n in zf.namelist() if n.endswith(".csv")]
            if not csv_names:
                raise RuntimeError(f"No CSV inside HistData tick zip for {pair_u} {yr}/{mo:02d}")
            with zf.open(csv_names[0]) as fh:
                tdf = pd.read_csv(
                    fh,
                    header=None,
                    names=["dt_est", "bid", "ask", "vol"],
                    dtype={"dt_est": str, "bid": np.float64, "ask": np.float64, "vol": np.float64},
                )
        total_ticks += len(tdf)
        sp = (tdf["ask"] - tdf["bid"]).to_numpy(dtype=np.float64)
        neg_or_zero_spread += int((sp <= 0.0).sum())
        valid_mask = np.isfinite(sp) & (sp > 0.0)
        # Convert fixed EST hour to UTC hour cleanly (+5 mod 24)
        est_hh = tdf["dt_est"].str.slice(9, 11).astype(np.int32).to_numpy()
        utc_hh = (est_hh + 5) % 24
        for h in range(24):
            sub = sp[valid_mask & (utc_hh == h)]
            if len(sub) > 0:
                hour_spreads[h].append(sub)

        if keep_ticks_csv:
            ts_est = pd.to_datetime(tdf["dt_est"], format="%Y%m%d %H%M%S%f")
            ts_utc = (ts_est + pd.Timedelta(hours=5)).dt.tz_localize("UTC")
            out_chunk = pd.DataFrame({
                "timestamp": ts_utc,
                "bid": tdf["bid"].to_numpy(dtype=np.float64),
                "ask": tdf["ask"].to_numpy(dtype=np.float64),
            })
            tick_chunks.append(out_chunk)

    if keep_ticks_csv and ticks_cache_path is not None and tick_chunks:
        all_ticks = pd.concat(tick_chunks, ignore_index=True).sort_values("timestamp")
        tmp_gz = ticks_cache_path.with_suffix(".tmp.gz")
        all_ticks.to_csv(tmp_gz, index=False, compression="gzip")
        os.replace(tmp_gz, ticks_cache_path)

    all_sp_arrays = [arr for lst in hour_spreads.values() for arr in lst]
    global_sp = np.concatenate(all_sp_arrays) if all_sp_arrays else np.array([0.0], dtype=np.float64)
    global_median = float(np.median(global_sp))

    hourly_median: Dict[int, float] = {}
    hourly_mean: Dict[int, float] = {}
    hourly_p90: Dict[int, float] = {}
    for h in range(24):
        if hour_spreads[h]:
            arr_h = np.concatenate(hour_spreads[h])
            hourly_median[h] = round(float(np.median(arr_h)), 6)
            hourly_mean[h] = round(float(np.mean(arr_h)), 6)
            hourly_p90[h] = round(float(np.percentile(arr_h, 90)), 6)
        else:
            hourly_median[h] = round(global_median, 6)
            hourly_mean[h] = round(float(np.mean(global_sp)), 6)
            hourly_p90[h] = round(float(np.percentile(global_sp, 90)), 6)

    summary = {
        "pair": pair_u,
        "source": "histdata_real_bid_ask_ticks",
        "year_months": [f"{y}-{m:02d}" for y, m in year_months],
        "total_ticks": int(total_ticks),
        "non_positive_spread_ticks": int(neg_or_zero_spread),
        "global_median_spread": round(global_median, 6),
        "global_mean_spread": round(float(np.mean(global_sp)), 6),
        "global_p90_spread": round(float(np.percentile(global_sp, 90)), 6),
        "hourly_median_spread": {str(k): v for k, v in hourly_median.items()},
        "hourly_mean_spread": {str(k): v for k, v in hourly_mean.items()},
        "hourly_p90_spread": {str(k): v for k, v in hourly_p90.items()},
    }
    spread_json_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return ticks_cache_path, hourly_median, summary


def aggregate_fx_ohlcv_causal(
    df_m1: pd.DataFrame,
    target_tf: str,
    pair: str,
) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Aggregate M1 BID OHLCV to M5 or M15 strictly from complete UTC bins only."""
    if target_tf == "1m":
        df_c = df_m1.copy()
        df_c["timestamp"] = pd.to_datetime(df_c["timestamp"], utc=True)
        df_c = df_c.sort_values("timestamp").reset_index(drop=True)
        return df_c, audit_fx_dataset(df_c, pair, target_tf, source="histdata_m1_bid_ohlc")

    if target_tf not in ("5m", "15m"):
        raise ValueError(f"Unsupported FX target timeframe: {target_tf}")
    expected_cnt = TF_MINUTES_MAP[target_tf]
    rule = {"5m": "5min", "15m": "15min"}[target_tf]

    tmp = pd.DataFrame({
        "ts": pd.to_datetime(df_m1["timestamp"], utc=True),
        "open": df_m1["open"].astype(float).to_numpy(),
        "high": df_m1["high"].astype(float).to_numpy(),
        "low": df_m1["low"].astype(float).to_numpy(),
        "close": df_m1["close"].astype(float).to_numpy(),
        "volume": df_m1["volume"].astype(float).to_numpy(),
    }).sort_values("ts")
    tmp["bin"] = tmp["ts"].dt.floor(rule)
    agg = tmp.groupby("bin", sort=True).agg(
        open=("open", "first"),
        high=("high", "max"),
        low=("low", "min"),
        close=("close", "last"),
        volume=("volume", "sum"),
        cnt=("close", "count"),
    )
    incomplete_dropped = int((agg["cnt"] < expected_cnt).sum())
    # Note: in FX/Metals M1, occasional quiet 1m bars may be absent on thin ticks (especially rollover).
    # Keep strictly complete bins (cnt == expected_cnt) per causal rule ("rejeite barras incompletas").
    agg = agg[agg["cnt"] == expected_cnt].drop(columns=["cnt"]).reset_index().rename(columns={"bin": "timestamp"})
    rep = audit_fx_dataset(agg, pair, target_tf, source=f"aggregated_causally_from_m1")
    rep["incomplete_bins_dropped"] = incomplete_dropped
    return agg, rep


def audit_fx_dataset(
    df: pd.DataFrame,
    pair: str,
    timeframe: str,
    source: str = "histdata",
) -> Dict[str, Any]:
    """Audit Forex/Metal OHLCV integrity, distinguishing weekend/daily breaks from intraday gaps."""
    if df.empty:
        return {"pair": pair, "timeframe": timeframe, "rows": 0, "valid": False}

    ts = pd.to_datetime(df["timestamp"], utc=True)
    tf_sec = TF_MINUTES_MAP[timeframe] * 60
    diffs = ts.diff().dropna().dt.total_seconds()
    gaps = diffs[diffs > tf_sec * 1.1]

    # Classify gaps: weekend (>= 36h), daily metals/rollover break (45m..2h), holiday/other (> 2h and < 36h), minor intraday
    weekend_breaks = int((gaps >= 36 * 3600).sum())
    daily_breaks = int(((gaps >= 45 * 60) & (gaps <= 2 * 3600)).sum())
    holiday_or_other_breaks = int(((gaps > 2 * 3600) & (gaps < 36 * 3600)).sum())
    minor_intraday_gaps = int((gaps < 45 * 60).sum())

    price_anomalies = int(
        (
            (df["high"] < df["low"])
            | (df["low"] <= 0.0)
            | (df["high"] < df[["open", "close"]].max(axis=1) - 1e-12)
            | (df["low"] > df[["open", "close"]].min(axis=1) + 1e-12)
        ).sum()
    )
    nan_ohlc = int(df[["open", "high", "low", "close"]].isna().sum().sum())

    return {
        "pair": pair,
        "source": source,
        "timeframe": timeframe,
        "timezone": "UTC (converted from HistData fixed EST UTC-5)",
        "rows": int(len(df)),
        "start_utc": str(ts.iloc[0]),
        "end_utc": str(ts.iloc[-1]),
        "calendar_span_days": round((ts.iloc[-1] - ts.iloc[0]).total_seconds() / 86400.0, 2),
        "is_monotonic": bool(ts.is_monotonic_increasing),
        "duplicates": int(ts.duplicated().sum()),
        "nan_ohlc": nan_ohlc,
        "price_anomalies": price_anomalies,
        "total_gap_events": int(len(gaps)),
        "weekend_closures": weekend_breaks,
        "daily_rollover_breaks": daily_breaks,
        "holiday_or_extended_breaks": holiday_or_other_breaks,
        "minor_intraday_gaps": minor_intraday_gaps,
        "gaps_filled_artificially": False,
        "valid": bool(ts.is_monotonic_increasing and nan_ohlc == 0 and price_anomalies == 0),
    }
