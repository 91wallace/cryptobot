"""Phase 5 Frente B1: Resumable, Checksum-Verified Trade Flow Pipeline (Binance Vision Futures aggTrades)."""

from __future__ import annotations

import hashlib
import io
import json
import time
import urllib.error
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5 import (
    BINANCE_VISION_UM_AGGTRADES_URL,
    BINANCE_VISION_UM_CHECKSUM_URL,
    HOLDOUT_START_UTC,
    MICROSTRUCTURE_DATASETS_DIR,
    PILOT_END_DATE,
    PILOT_START_DATE,
    PILOT_SYMBOLS,
)

LARGE_TRADE_NOTIONAL_USDT = 10_000.0
AGGTRADES_COLS = [
    "agg_trade_id",
    "price",
    "quantity",
    "first_trade_id",
    "last_trade_id",
    "transact_time",
    "is_buyer_maker",
]


def assert_authorized_date_range(start_date: str, end_date: str) -> None:
    """Strictly forbid touching the sealed Holdout (30%) starting 2025-05-30."""
    cutoff = pd.Timestamp(HOLDOUT_START_UTC)
    s_ts = pd.Timestamp(start_date, tz="UTC")
    e_ts = pd.Timestamp(end_date, tz="UTC") + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
    if s_ts >= cutoff or e_ts >= cutoff:
        raise PermissionError(f"Holdout boundary violation: requested {start_date}..{end_date} >= {HOLDOUT_START_UTC}")
    if e_ts < s_ts:
        raise ValueError(f"Invalid date range: {start_date} > {end_date}")


def _http_get_bytes(url: str, timeout: float = 45.0, retries: int = 3) -> bytes:
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "CryptoBot-QuantLab/Phase5"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
            time.sleep(1.0 * (attempt + 1))
    raise RuntimeError(f"Failed downloading {url}: {last_err}")


def _fetch_expected_checksum(symbol: str, date_str: str) -> Optional[str]:
    url = BINANCE_VISION_UM_CHECKSUM_URL.format(symbol=symbol, date_str=date_str)
    try:
        raw = _http_get_bytes(url, timeout=15.0, retries=2).decode("utf-8").strip()
        if raw:
            return raw.split()[0].lower()
    except Exception:
        return None
    return None


def _normalize_timestamp_to_ms(raw_ts: pd.Series) -> Tuple[pd.Series, str]:
    """Detect s/ms/us/ns unit and normalize strictly to UTC epoch milliseconds."""
    vals = raw_ts.astype("int64")
    if vals.empty:
        return vals, "ms"
    med = int(abs(vals.iloc[0]))
    digits = len(str(med))
    if digits <= 10:
        return vals * 1_000, "s"
    if digits <= 13:
        return vals, "ms"
    if digits <= 16:
        return vals // 1_000, "us"
    return vals // 1_000_000, "ns"


def parse_aggtrades_csv_bytes(csv_bytes: bytes) -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Parse Binance Futures aggTrades CSV bytes, enforce UTC ms & exact aggressor side semantics."""
    # Peek first line to detect optional header
    first_nl = csv_bytes.find(b"\n")
    first_line = (csv_bytes[:first_nl] if first_nl != -1 else csv_bytes).decode("utf-8", errors="ignore").strip().lower()
    has_header = ("agg_trade_id" in first_line) or ("transact_time" in first_line) or ("price" in first_line)

    buf = io.BytesIO(csv_bytes)
    df = pd.read_csv(
        buf,
        header=0 if has_header else None,
        names=None if has_header else AGGTRADES_COLS,
        dtype={
            "agg_trade_id": "int64",
            "price": "float64",
            "quantity": "float64",
            "first_trade_id": "int64",
            "last_trade_id": "int64",
            "transact_time": "int64",
        },
        low_memory=False,
    )
    if has_header:
        # Normalize column names cleanly
        col_map = {}
        for c in df.columns:
            cl = str(c).strip().lower()
            if cl in ("agg_trade_id", "aggtradeid", "id"):
                col_map[c] = "agg_trade_id"
            elif cl == "price":
                col_map[c] = "price"
            elif cl in ("quantity", "qty"):
                col_map[c] = "quantity"
            elif cl in ("first_trade_id", "firsttradeid"):
                col_map[c] = "first_trade_id"
            elif cl in ("last_trade_id", "lasttradeid"):
                col_map[c] = "last_trade_id"
            elif cl in ("transact_time", "time", "timestamp"):
                col_map[c] = "transact_time"
            elif cl in ("is_buyer_maker", "isbuyermaker"):
                col_map[c] = "is_buyer_maker"
        df = df.rename(columns=col_map)

    raw_rows = len(df)
    # Parse boolean is_buyer_maker robustly
    ibm = df["is_buyer_maker"]
    if ibm.dtype != bool:
        ibm = ibm.astype(str).str.strip().str.lower().isin(["true", "1", "yes"])
    df["is_buyer_maker"] = ibm.astype(bool)

    # Deduplicate by agg_trade_id
    df = df.drop_duplicates(subset=["agg_trade_id"], keep="first").sort_values(["transact_time", "agg_trade_id"]).reset_index(drop=True)
    dedup_removed = raw_rows - len(df)

    ts_ms, detected_unit = _normalize_timestamp_to_ms(df["transact_time"])
    df["timestamp_ms"] = ts_ms

    # Exact Binance aggressor semantics:
    # is_buyer_maker == True  => maker is buyer, so TAKER/AGGRESSOR is SELLER.
    # is_buyer_maker == False => maker is seller, so TAKER/AGGRESSOR is BUYER.
    df["buyer_initiated"] = ~df["is_buyer_maker"]
    df["indiv_count"] = (df["last_trade_id"] - df["first_trade_id"] + 1).clip(lower=1).astype("int64")
    df["quote_qty"] = df["price"] * df["quantity"]

    # Gap detection across trade timestamps (> 60s silence)
    diffs_ms = df["timestamp_ms"].diff().dropna()
    max_gap_s = float(diffs_ms.max() / 1000.0) if not diffs_ms.empty else 0.0
    gaps_gt_60s = int((diffs_ms > 60_000).sum()) if not diffs_ms.empty else 0

    stats = {
        "raw_rows": int(raw_rows),
        "dedup_removed": int(dedup_removed),
        "agg_trades": int(len(df)),
        "individual_trades": int(df["indiv_count"].sum()),
        "detected_ts_unit": detected_unit,
        "max_trade_gap_sec": round(max_gap_s, 3),
        "gaps_gt_60s": gaps_gt_60s,
    }
    return df, stats


def aggregate_aggtrades_to_1m(df: pd.DataFrame, date_str: str) -> pd.DataFrame:
    """Aggregate deduplicated aggTrades DataFrame into causal 1-minute UTC OHLCV + Trade Flow bars."""
    day_start = pd.Timestamp(f"{date_str}T00:00:00Z")
    full_idx = pd.date_range(day_start, periods=1440, freq="1min", tz="UTC")

    if df.empty:
        return pd.DataFrame({"timestamp": full_idx, "has_trades": False})

    work = df.copy()
    work["bar_ts"] = pd.to_datetime((work["timestamp_ms"] // 60_000) * 60_000, unit="ms", utc=True)

    is_buy = work["buyer_initiated"].to_numpy(dtype=bool)
    qty = work["quantity"].to_numpy(dtype=np.float64)
    qqty = work["quote_qty"].to_numpy(dtype=np.float64)
    is_large = qqty >= LARGE_TRADE_NOTIONAL_USDT

    work["buy_vol"] = np.where(is_buy, qty, 0.0)
    work["sell_vol"] = np.where(~is_buy, qty, 0.0)
    work["buy_quote_vol"] = np.where(is_buy, qqty, 0.0)
    work["sell_quote_vol"] = np.where(~is_buy, qqty, 0.0)
    work["large_buy_vol"] = np.where(is_buy & is_large, qty, 0.0)
    work["large_sell_vol"] = np.where((~is_buy) & is_large, qty, 0.0)
    work["small_buy_vol"] = np.where(is_buy & (~is_large), qty, 0.0)
    work["small_sell_vol"] = np.where((~is_buy) & (~is_large), qty, 0.0)

    grp = work.groupby("bar_ts", sort=True)
    bars = pd.DataFrame(
        {
            "open": grp["price"].first(),
            "high": grp["price"].max(),
            "low": grp["price"].min(),
            "close": grp["price"].last(),
            "volume": grp["quantity"].sum(),
            "quote_volume": grp["quote_qty"].sum(),
            "buy_vol": grp["buy_vol"].sum(),
            "sell_vol": grp["sell_vol"].sum(),
            "buy_quote_vol": grp["buy_quote_vol"].sum(),
            "sell_quote_vol": grp["sell_quote_vol"].sum(),
            "agg_trade_count": grp["agg_trade_id"].count(),
            "indiv_trade_count": grp["indiv_count"].sum(),
            "large_buy_vol": grp["large_buy_vol"].sum(),
            "large_sell_vol": grp["large_sell_vol"].sum(),
            "small_buy_vol": grp["small_buy_vol"].sum(),
            "small_sell_vol": grp["small_sell_vol"].sum(),
        }
    )
    bars["vwap"] = bars["quote_volume"] / bars["volume"].replace(0.0, np.nan)
    bars["has_trades"] = True

    bars = bars.reindex(full_idx)
    bars["has_trades"] = bars["has_trades"].eq(True)
    zero_cols = [
        "volume",
        "quote_volume",
        "buy_vol",
        "sell_vol",
        "buy_quote_vol",
        "sell_quote_vol",
        "agg_trade_count",
        "indiv_trade_count",
        "large_buy_vol",
        "large_sell_vol",
        "small_buy_vol",
        "small_sell_vol",
    ]
    for zc in zero_cols:
        bars[zc] = bars[zc].fillna(0.0)
    for c_int in ("agg_trade_count", "indiv_trade_count"):
        bars[c_int] = bars[c_int].astype("int64")

    # Fill missing prices strictly causally forward (backfill only for leading empty minutes if ever present)
    bars["close"] = bars["close"].ffill().bfill()
    for pcol in ("open", "high", "low", "vwap"):
        bars[pcol] = bars[pcol].fillna(bars["close"])

    bars = bars.reset_index().rename(columns={"index": "timestamp"})
    return bars


def _process_single_day(symbol: str, date_str: str, daily_dir: Path, force_refresh: bool = False) -> Dict[str, Any]:
    """Download, verify SHA-256 checksum, parse & store daily 1m aggregated Parquet (resumable)."""
    out_pq = daily_dir / symbol / f"{symbol}_1m_{date_str}.parquet"
    meta_json = daily_dir / symbol / f"{symbol}_1m_{date_str}.meta.json"
    out_pq.parent.mkdir(parents=True, exist_ok=True)

    if out_pq.exists() and meta_json.exists() and not force_refresh:
        meta = json.loads(meta_json.read_text(encoding="utf-8"))
        # Verify cached parquet sha256 hasn't corrupted
        cur_sha = hashlib.sha256(out_pq.read_bytes()).hexdigest()
        if cur_sha == meta.get("parquet_sha256"):
            meta["resumed_from_cache"] = True
            return meta

    zip_url = BINANCE_VISION_UM_AGGTRADES_URL.format(symbol=symbol, date_str=date_str)
    zip_bytes = _http_get_bytes(zip_url)
    zip_sha256 = hashlib.sha256(zip_bytes).hexdigest()
    expected_sha = _fetch_expected_checksum(symbol, date_str)
    checksum_verified = bool(expected_sha and zip_sha256 == expected_sha)
    if expected_sha and not checksum_verified:
        raise ValueError(f"Checksum mismatch for {symbol} {date_str}: got {zip_sha256}, expected {expected_sha}")

    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = [n for n in zf.namelist() if n.endswith(".csv")]
        if not names:
            raise RuntimeError(f"No CSV found inside {zip_url}")
        csv_bytes = zf.read(names[0])

    trades_df, stats = parse_aggtrades_csv_bytes(csv_bytes)
    bars_1m = aggregate_aggtrades_to_1m(trades_df, date_str)
    bars_1m.to_parquet(out_pq, index=False, compression="zstd")
    pq_sha = hashlib.sha256(out_pq.read_bytes()).hexdigest()

    meta = {
        "symbol": symbol,
        "date": date_str,
        "zip_url": zip_url,
        "zip_bytes": len(zip_bytes),
        "zip_sha256": zip_sha256,
        "expected_sha256": expected_sha,
        "checksum_verified": checksum_verified,
        "parquet_path": str(out_pq.relative_to(MICROSTRUCTURE_DATASETS_DIR.parent.parent.parent)),
        "parquet_sha256": pq_sha,
        "bars_1m": int(len(bars_1m)),
        "zero_trade_minutes": int((~bars_1m["has_trades"]).sum()),
        "resumed_from_cache": False,
        **stats,
    }
    meta_json.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def run_trade_flow_pipeline(
    symbols: Tuple[str, ...] = PILOT_SYMBOLS,
    start_date: str = PILOT_START_DATE,
    end_date: str = PILOT_END_DATE,
    max_workers: int = 4,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Run incremental, resumable Binance Futures aggTrades pipeline for authorized pilot window."""
    assert_authorized_date_range(start_date, end_date)
    dates = [d.strftime("%Y-%m-%d") for d in pd.date_range(start_date, end_date, freq="1D")]
    MICROSTRUCTURE_DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    daily_dir = MICROSTRUCTURE_DATASETS_DIR / "daily"

    all_day_metas: Dict[str, List[Dict[str, Any]]] = {sym: [] for sym in symbols}
    jobs = [(sym, d) for sym in symbols for d in dates]

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        fut_map = {pool.submit(_process_single_day, sym, d, daily_dir, force_refresh): (sym, d) for sym, d in jobs}
        for fut in as_completed(fut_map):
            sym, d = fut_map[fut]
            meta = fut.result()
            all_day_metas[sym].append(meta)

    merged_summary: Dict[str, Any] = {}
    for sym in symbols:
        day_metas = sorted(all_day_metas[sym], key=lambda m: m["date"])
        frames = [pd.read_parquet(daily_dir / sym / f"{sym}_1m_{m['date']}.parquet") for m in day_metas]
        merged = pd.concat(frames, ignore_index=True).sort_values("timestamp").reset_index(drop=True)
        tag = f"{start_date.replace('-', '')}_{end_date.replace('-', '')}"
        out_path = MICROSTRUCTURE_DATASETS_DIR / f"{sym}_1m_{tag}.parquet"
        merged.to_parquet(out_path, index=False, compression="zstd")
        merged_sha = hashlib.sha256(out_path.read_bytes()).hexdigest()

        merged_summary[sym] = {
            "symbol": sym,
            "days": len(day_metas),
            "parquet_path": str(out_path),
            "parquet_sha256": merged_sha,
            "parquet_size_mb": round(out_path.stat().st_size / (1024 * 1024), 3),
            "total_1m_bars": int(len(merged)),
            "start_utc": str(merged["timestamp"].iloc[0]),
            "end_utc": str(merged["timestamp"].iloc[-1]),
            "total_agg_trades": int(sum(m["agg_trades"] for m in day_metas)),
            "total_individual_trades": int(sum(m["individual_trades"] for m in day_metas)),
            "total_dedup_removed": int(sum(m["dedup_removed"] for m in day_metas)),
            "checksum_verified_days": int(sum(1 for m in day_metas if m["checksum_verified"])),
            "resumed_days": int(sum(1 for m in day_metas if m["resumed_from_cache"])),
            "max_trade_gap_sec": max((m["max_trade_gap_sec"] for m in day_metas), default=0.0),
            "gaps_gt_60s": int(sum(m["gaps_gt_60s"] for m in day_metas)),
            "zero_trade_minutes": int(sum(m["zero_trade_minutes"] for m in day_metas)),
            "detected_ts_units": sorted({m["detected_ts_unit"] for m in day_metas}),
            "daily_records": day_metas,
        }

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "Binance Vision UM Futures daily aggTrades (https://data.binance.vision)",
        "authorized_split": "dev_val_strictly_below_holdout",
        "holdout_cutoff_utc": HOLDOUT_START_UTC,
        "pilot_window": {"start_date": start_date, "end_date": end_date, "days": len(dates)},
        "aggressor_semantics": {
            "is_buyer_maker_true": "seller_initiated (taker sell)",
            "is_buyer_maker_false": "buyer_initiated (taker buy)",
            "size_bucket_threshold_usdt": LARGE_TRADE_NOTIONAL_USDT,
            "trade_count_distinction": "agg_trade_count counts aggTrade events; indiv_trade_count sums (last_trade_id - first_trade_id + 1)",
        },
        "raw_storage_policy": "Daily ZIP archives downloaded & parsed in memory; compact 1m Parquet stored outside Git",
        "assets": merged_summary,
    }
    (ARTIFACTS_DIR / "phase5_trade_flow_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def load_pilot_1m(symbol: str, start_date: str = PILOT_START_DATE, end_date: str = PILOT_END_DATE) -> pd.DataFrame:
    """Load materialized 1m microstructure dataset cleanly with holdout assertion."""
    assert_authorized_date_range(start_date, end_date)
    tag = f"{start_date.replace('-', '')}_{end_date.replace('-', '')}"
    path = MICROSTRUCTURE_DATASETS_DIR / f"{symbol}_1m_{tag}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"Missing pilot parquet: {path}")
    df = pd.read_parquet(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    assert df["timestamp"].max() < pd.Timestamp(HOLDOUT_START_UTC)
    return df


if __name__ == "__main__":
    res = run_trade_flow_pipeline()
    for sym, info in res["assets"].items():
        print(
            f"{sym}: bars={info['total_1m_bars']}, aggTrades={info['total_agg_trades']:,}, "
            f"indivTrades={info['total_individual_trades']:,}, checksums={info['checksum_verified_days']}/{info['days']}, "
            f"size={info['parquet_size_mb']} MB"
        )
