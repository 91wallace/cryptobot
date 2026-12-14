"""Immutable point-in-time dataset acquisition, integrity verification, manifest & holdout governance."""

from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ccxt
import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, DATASETS_DIR, SPLIT_RATIOS, UNIVERSE_ASSETS
from tools.market import fetch_contract_info

# Prior-exposure windows from archived / active research in this repository
PRIOR_EXPOSURE_WINDOWS = {
    "grid_expert": {"start": "2024-06-11T00:00:00+00:00", "end": "2026-11-28T23:59:59+00:00", "assets": ["SOL", "BTC", "ETH", "BNB"]},
    "apex_dinamics": {"start": "2024-11-29T00:00:00+00:00", "end": "2026-11-28T23:59:59+00:00", "assets": ["SOL", "BTC", "ETH", "BNB"]},
    "fimathe_ca_c1": {"start": "2024-11-29T00:00:00+00:00", "end": "2026-11-28T23:59:59+00:00", "assets": ["BTC", "ETH", "BNB"]},
}

SYMBOL_MAP: Dict[str, Dict[str, str]] = {
    "spot": {asset: f"{asset}/USDT" for asset in UNIVERSE_ASSETS},
    "perp": {asset: f"{asset}/USDT:USDT" for asset in UNIVERSE_ASSETS},
}

TF_MS = {"1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch_and_save_kucoin_specs(path: Path | None = None) -> Dict[str, Dict[str, Any]]:
    """Fetch operational KuCoin Futures contract specifications for all universe assets."""
    out = path or (ARTIFACTS_DIR / "kucoin_contract_specs.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        try:
            cached = json.loads(out.read_text(encoding="utf-8"))
            if all(a in cached for a in UNIVERSE_ASSETS):
                return cached
        except Exception:
            pass

    specs: Dict[str, Dict[str, Any]] = {}
    for asset in UNIVERSE_ASSETS:
        sym = f"{asset}/USDT:USDT"
        info = fetch_contract_info(sym)
        specs[asset] = {
            **info,
            "taker_fee_rate": 0.0006,
            "maker_fee_rate": 0.0002,
            "init_margin_1x": 1.0,
            "maint_margin_rate": 0.005,
        }
    out.write_text(json.dumps(specs, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return specs


def _paginate_ohlcv(
    exchange: ccxt.Exchange,
    symbol: str,
    timeframe: str,
    days: int = 1825,
    max_requests: int = 120,
) -> pd.DataFrame:
    tf_ms = TF_MS[timeframe]
    now_ms = int(time.time() * 1000)
    # Exclude the currently open candle
    last_closed_ms = (now_ms // tf_ms) * tf_ms - tf_ms
    since = last_closed_ms - int(days) * 86_400_000
    batch_limit = 200 if "kucoin" in exchange.id.lower() else 1000

    rows: List[list] = []
    reqs = 0
    while since <= last_closed_ms and reqs < max_requests:
        batch = exchange.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=batch_limit)
        reqs += 1
        if not batch:
            break
        rows.extend(batch)
        last_ts = int(batch[-1][0])
        next_since = last_ts + tf_ms
        if next_since <= since:
            break
        since = next_since
        if len(batch) < batch_limit and last_ts >= last_closed_ms - tf_ms:
            break

    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df = df[df["timestamp"] <= last_closed_ms]
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df = df.dropna(subset=["timestamp", "open", "high", "low", "close"]).reset_index(drop=True)
    df = df.set_index("timestamp", drop=False)
    return df


def _paginate_funding(
    exchange: ccxt.Exchange,
    symbol: str,
    days: int = 1825,
    max_requests: int = 40,
) -> pd.DataFrame:
    now_ms = int(time.time() * 1000)
    since = now_ms - int(days) * 86_400_000
    rows: List[Dict[str, Any]] = []
    reqs = 0
    while since < now_ms and reqs < max_requests:
        batch = exchange.fetch_funding_rate_history(symbol, since=since, limit=1000)
        reqs += 1
        if not batch:
            break
        for item in batch:
            ts = item.get("timestamp")
            rate = item.get("fundingRate")
            if ts is not None and rate is not None:
                rows.append({"timestamp": int(ts), "funding_rate": float(rate)})
        last_ts = int(batch[-1]["timestamp"])
        next_since = last_ts + 1
        if next_since <= since:
            break
        since = next_since
        if len(batch) < 1000 and last_ts >= now_ms - 8 * 3_600_000:
            break

    if not rows:
        return pd.DataFrame(columns=["timestamp", "funding_rate"])

    df = pd.DataFrame(rows).drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df["funding_rate"] = df["funding_rate"].astype("float64")
    df = df.set_index("timestamp", drop=False)
    return df


def compute_split_bounds(df: pd.DataFrame) -> Dict[str, Any]:
    """Compute chronological Dev (50%), Val (20%), Holdout (30%) boundaries & prior exposure flags."""
    n = len(df)
    if n < 20:
        return {"n": n, "dev_end_idx": n, "val_end_idx": n}
    dev_end = int(n * SPLIT_RATIOS[0])
    val_end = int(n * (SPLIT_RATIOS[0] + SPLIT_RATIOS[1]))
    ts = pd.to_datetime(df["timestamp"], utc=True)
    start_ts = ts.iloc[0]
    end_ts = ts.iloc[-1]
    dev_end_ts = ts.iloc[dev_end - 1]
    val_end_ts = ts.iloc[val_end - 1]
    holdout_start_ts = ts.iloc[val_end]

    # Flag overlap with prior research
    overlapping_projects: List[str] = []
    for proj, win in PRIOR_EXPOSURE_WINDOWS.items():
        w_start = pd.Timestamp(win["start"])
        w_end = pd.Timestamp(win["end"])
        if start_ts <= w_end and end_ts >= w_start:
            overlapping_projects.append(proj)

    holdout_overlaps_prior = any(
        holdout_start_ts <= pd.Timestamp(win["end"]) and end_ts >= pd.Timestamp(win["start"])
        for win in PRIOR_EXPOSURE_WINDOWS.values()
    )

    return {
        "n": int(n),
        "dev_end_idx": int(dev_end),
        "val_end_idx": int(val_end),
        "start_utc": start_ts.isoformat(),
        "dev_end_utc": dev_end_ts.isoformat(),
        "val_end_utc": val_end_ts.isoformat(),
        "holdout_start_utc": holdout_start_ts.isoformat(),
        "end_utc": end_ts.isoformat(),
        "prior_exposed_projects": overlapping_projects,
        "holdout_overlaps_prior_research": bool(holdout_overlaps_prior),
        "prospective_holdout_note": (
            "Holdout overlaps 2024-2026 period examined in Grid Expert/Apex/Fimathe; "
            "reserve dates > 2026-11-29 as strictly untouched prospective validation."
            if holdout_overlaps_prior
            else "Holdout outside prior research window."
        ),
    }


def verify_ohlcv_integrity(df: pd.DataFrame, timeframe: str) -> Dict[str, Any]:
    if df.empty:
        return {"rows": 0, "duplicates": 0, "nan_count": 0, "gap_count": 0, "monotonic": True}
    ts = pd.to_datetime(df["timestamp"], utc=True)
    diffs = ts.diff().dropna()
    expected = pd.Timedelta(milliseconds=TF_MS[timeframe])
    gaps = int((diffs > expected).sum())
    return {
        "rows": int(len(df)),
        "duplicates": int(ts.duplicated().sum()),
        "nan_count": int(df[["open", "high", "low", "close", "volume"]].isna().sum().sum()),
        "gap_count": gaps,
        "monotonic": bool(ts.is_monotonic_increasing),
    }


def split_dataframe(df: pd.DataFrame, split: str = "dev_val") -> pd.DataFrame:
    """Slice DataFrame strictly according to chronological split ('dev', 'val', 'dev_val', 'holdout', 'full')."""
    n = len(df)
    dev_end = int(n * SPLIT_RATIOS[0])
    val_end = int(n * (SPLIT_RATIOS[0] + SPLIT_RATIOS[1]))
    if split == "dev":
        return df.iloc[:dev_end].copy()
    if split == "val":
        return df.iloc[dev_end:val_end].copy()
    if split == "dev_val":
        return df.iloc[:val_end].copy()
    if split == "holdout":
        return df.iloc[val_end:].copy()
    if split == "full":
        return df.copy()
    raise ValueError(f"Unknown split '{split}'")


def dataset_key(source: str, market: str, asset: str, timeframe: str) -> str:
    return f"{source}_{market}_{asset}_{timeframe}"


def build_all_datasets(
    days_daily_4h: int = 1825,
    days_1h: int = 1825,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Fetch/load all immutable Parquet datasets and write SHA-256 data_manifest.json."""
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    manifest_path = ARTIFACTS_DIR / "data_manifest.json"

    kucoin_specs = fetch_and_save_kucoin_specs()
    ex_spot = ccxt.binance({"enableRateLimit": True})
    ex_perp = ccxt.binanceusdm({"enableRateLimit": True})
    ex_kucoin = ccxt.kucoinfutures({"enableRateLimit": True})

    entries: Dict[str, Any] = {}

    # 1. Spot (binance proxy) & Perpetual (binanceusdm proxy) OHLCV
    targets: List[Tuple[str, str, ccxt.Exchange, str, str, int]] = []
    for asset in UNIVERSE_ASSETS:
        for tf in ("1d", "4h", "1h"):
            d = days_daily_4h if tf in ("1d", "4h") else days_1h
            targets.append(("binance", "spot", ex_spot, asset, tf, d))
            targets.append(("binanceusdm", "perp", ex_perp, asset, tf, d))
        # KuCoin Futures operational parity sample (1d & 4h)
        for tf in ("1d", "4h"):
            targets.append(("kucoinfutures", "perp", ex_kucoin, asset, tf, 730))

    for source, market, ex, asset, tf, d in targets:
        key = dataset_key(source, market, asset, tf)
        pq_path = DATASETS_DIR / f"{key}.parquet"
        sym = SYMBOL_MAP[market][asset]
        if pq_path.exists() and not force_refresh:
            df = pd.read_parquet(pq_path)
            if "timestamp" in df.columns:
                df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
                df = df.set_index("timestamp", drop=False)
        else:
            max_req = 12 if source == "kucoinfutures" else 90
            df = _paginate_ohlcv(ex, sym, tf, days=d, max_requests=max_req)
            if not df.empty:
                df.to_parquet(pq_path, index=False)

        if pq_path.exists() and not df.empty:
            integrity = verify_ohlcv_integrity(df, tf)
            splits = compute_split_bounds(df)
            entries[key] = {
                "key": key,
                "source": source,
                "proxy_note": (
                    "Primary operational reference"
                    if source == "kucoinfutures"
                    else f"Explicit proxy ({source}) for deep multi-year point-in-time history"
                ),
                "market": market,
                "asset": asset,
                "symbol": sym,
                "timeframe": tf,
                "path": str(pq_path.relative_to(DATASETS_DIR.parent.parent.parent)).replace("\\", "/"),
                "sha256": sha256_file(pq_path),
                "integrity": integrity,
                "splits": splits,
            }

    # 2. Perpetual Futures Historical Funding Rates (8h, binanceusdm)
    for asset in UNIVERSE_ASSETS:
        key = f"binanceusdm_funding_{asset}_8h"
        pq_path = DATASETS_DIR / f"{key}.parquet"
        sym = SYMBOL_MAP["perp"][asset]
        if pq_path.exists() and not force_refresh:
            fdf = pd.read_parquet(pq_path)
            if "timestamp" in fdf.columns:
                fdf["timestamp"] = pd.to_datetime(fdf["timestamp"], utc=True)
                fdf = fdf.set_index("timestamp", drop=False)
        else:
            fdf = _paginate_funding(ex_perp, sym, days=days_daily_4h, max_requests=20)
            if not fdf.empty:
                fdf.to_parquet(pq_path, index=False)

        if pq_path.exists() and not fdf.empty:
            entries[key] = {
                "key": key,
                "source": "binanceusdm",
                "proxy_note": "Historical 8h funding rate series from Binance USDM (proxy for multi-year perp carry/funding)",
                "market": "perp_funding",
                "asset": asset,
                "symbol": sym,
                "timeframe": "8h",
                "path": str(pq_path.relative_to(DATASETS_DIR.parent.parent.parent)).replace("\\", "/"),
                "sha256": sha256_file(pq_path),
                "rows": int(len(fdf)),
                "start_utc": pd.to_datetime(fdf["timestamp"], utc=True).iloc[0].isoformat(),
                "end_utc": pd.to_datetime(fdf["timestamp"], utc=True).iloc[-1].isoformat(),
            }

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "universe": UNIVERSE_ASSETS,
        "split_ratios": {"dev": SPLIT_RATIOS[0], "val": SPLIT_RATIOS[1], "holdout": SPLIT_RATIOS[2]},
        "kucoin_specs_assets": list(kucoin_specs.keys()),
        "datasets": entries,
    }
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def load_dataset(source: str, market: str, asset: str, timeframe: str) -> pd.DataFrame:
    pq_path = DATASETS_DIR / f"{dataset_key(source, market, asset, timeframe)}.parquet"
    if not pq_path.exists():
        raise FileNotFoundError(f"Dataset nao encontrado: {pq_path}")
    df = pd.read_parquet(pq_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").set_index("timestamp", drop=False)
    return df


def load_funding(asset: str) -> pd.DataFrame:
    pq_path = DATASETS_DIR / f"binanceusdm_funding_{asset}_8h.parquet"
    if not pq_path.exists():
        return pd.DataFrame(columns=["timestamp", "funding_rate"])
    df = pd.read_parquet(pq_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.sort_values("timestamp").set_index("timestamp", drop=False)
    return df
