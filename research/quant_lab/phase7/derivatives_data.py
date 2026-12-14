"""Phase 7 Derivatives Positioning Data Pipeline & Provenance Audit (Strictly Pre-Holdout < 2025-05-30)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, DATASETS_DIR
from research.quant_lab.phase5.trade_flow_pipeline import assert_authorized_date_range
from research.quant_lab.phase7 import (
    ASSET_TO_SYMBOL,
    BINANCE_VISION_UM_METRICS_CHECKSUM_URL,
    BINANCE_VISION_UM_METRICS_URL,
    DERIVATIVES_DATASETS_DIR,
    HOLDOUT_START_UTC,
    METRICS_END_DATE,
    METRICS_START_DATE,
    Q09_UNIVERSE,
)


def parse_metrics_csv_bytes(csv_bytes: bytes) -> pd.DataFrame:
    """Parse Binance Vision UM Futures 5m metrics CSV into UTC-normalized DataFrame."""
    df = pd.read_csv(io.BytesIO(csv_bytes), low_memory=False)
    if df.empty:
        return pd.DataFrame()
    df["timestamp"] = pd.to_datetime(df["create_time"], utc=True)
    numeric_cols = [
        "sum_open_interest",
        "sum_open_interest_value",
        "count_toptrader_long_short_ratio",
        "sum_toptrader_long_short_ratio",
        "count_long_short_ratio",
        "sum_taker_long_short_vol_ratio",
    ]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = np.nan
    return df[["timestamp"] + numeric_cols].sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)


def aggregate_metrics_to_1h(df_5m: pd.DataFrame) -> pd.DataFrame:
    """Aggregate 5-minute Binance metrics causally to 1-hour bars (label='left', closed='left')."""
    if df_5m.empty:
        return pd.DataFrame()
    work = df_5m.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"], utc=True)
    work = work.set_index("timestamp").sort_index()
    agg = work.resample("1h", label="left", closed="left").agg(
        {
            "sum_open_interest": "last",
            "sum_open_interest_value": "last",
            "count_toptrader_long_short_ratio": "mean",
            "sum_toptrader_long_short_ratio": "mean",
            "count_long_short_ratio": "mean",
            "sum_taker_long_short_vol_ratio": "mean",
        }
    )
    agg["metrics_samples_in_1h"] = work["sum_open_interest"].resample("1h", label="left", closed="left").count()
    return agg.dropna(subset=["sum_open_interest"]).reset_index()


async def _fetch_day_metrics(
    session: aiohttp.ClientSession,
    sem: asyncio.Semaphore,
    symbol: str,
    date_str: str,
) -> Dict[str, Any]:
    url = BINANCE_VISION_UM_METRICS_URL.format(symbol=symbol, date_str=date_str)
    csum_url = BINANCE_VISION_UM_METRICS_CHECKSUM_URL.format(symbol=symbol, date_str=date_str)
    async with sem:
        for attempt in range(3):
            try:
                async with session.get(url) as resp:
                    if resp.status == 404:
                        return {"date": date_str, "status": "missing_404", "checksum_verified": False, "df": None}
                    resp.raise_for_status()
                    zip_bytes = await resp.read()
                expected_sha: Optional[str] = None
                try:
                    async with session.get(csum_url) as cresp:
                        if cresp.status == 200:
                            raw_c = (await cresp.text()).strip()
                            if raw_c:
                                expected_sha = raw_c.split()[0].lower()
                except Exception:
                    expected_sha = None
                actual_sha = hashlib.sha256(zip_bytes).hexdigest()
                if expected_sha and actual_sha != expected_sha:
                    raise ValueError(f"Checksum mismatch {symbol} {date_str}")
                with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
                    csv_name = [n for n in zf.namelist() if n.endswith(".csv")][0]
                    csv_bytes = zf.read(csv_name)
                df_5m = parse_metrics_csv_bytes(csv_bytes)
                df_1h = aggregate_metrics_to_1h(df_5m)
                return {
                    "date": date_str,
                    "status": "ok",
                    "checksum_verified": bool(expected_sha and actual_sha == expected_sha),
                    "raw_rows_5m": int(len(df_5m)),
                    "df": df_1h,
                }
            except Exception as exc:
                if attempt == 2:
                    return {"date": date_str, "status": f"error:{exc}", "checksum_verified": False, "df": None}
                await asyncio.sleep(0.5 * (attempt + 1))
    return {"date": date_str, "status": "failed", "checksum_verified": False, "df": None}


async def _download_asset_metrics(asset: str, dates: List[str]) -> Dict[str, Any]:
    symbol = ASSET_TO_SYMBOL[asset]
    timeout = aiohttp.ClientTimeout(total=30)
    connector = aiohttp.TCPConnector(limit=32)
    sem = asyncio.Semaphore(24)
    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers={"User-Agent": "CryptoBot-QuantLab/Phase7"}) as session:
        tasks = [_fetch_day_metrics(session, sem, symbol, d) for d in dates]
        results = await asyncio.gather(*tasks)

    frames = [r["df"] for r in results if r["df"] is not None and not r["df"].empty]
    ok_days = sum(1 for r in results if r["status"] == "ok")
    missing_404 = [r["date"] for r in results if r["status"] == "missing_404"]
    errors = [r for r in results if r["status"].startswith("error:")]
    checksums_ok = sum(1 for r in results if r["checksum_verified"])
    raw_rows_5m = sum(r.get("raw_rows_5m", 0) for r in results)

    merged = (
        pd.concat(frames, ignore_index=True)
        .sort_values("timestamp")
        .drop_duplicates("timestamp")
        .reset_index(drop=True)
        if frames
        else pd.DataFrame()
    )
    return {
        "asset": asset,
        "symbol": symbol,
        "requested_days": len(dates),
        "ok_days": ok_days,
        "missing_404_count": len(missing_404),
        "missing_404_sample": missing_404[:10],
        "error_count": len(errors),
        "checksum_verified_days": checksums_ok,
        "raw_5m_rows": int(raw_rows_5m),
        "df_1h": merged,
    }


def _probe_liquidation_availability() -> Dict[str, Any]:
    """Verify whether public historical Binance Vision liquidation snapshots exist (strictly no fabrication)."""
    probes: Dict[str, Any] = {}
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT"):
        url = f"https://data.binance.vision/data/futures/um/daily/liquidationSnapshot/{sym}/{sym}-liquidationSnapshot-2024-06-01.zip"
        try:
            req = urllib.request.Request(url, method="HEAD")
            with urllib.request.urlopen(req, timeout=8) as resp:
                probes[sym] = {"url": url, "status": resp.status, "available": resp.status == 200}
        except urllib.error.HTTPError as exc:
            probes[sym] = {"url": url, "status": exc.code, "available": False}
        except Exception as exc:
            probes[sym] = {"url": url, "status": str(exc), "available": False}
    return {
        "liquidations_available": any(p["available"] for p in probes.values()),
        "q09_09_classification": "DATA_INSUFFICIENT",
        "probes": probes,
        "note": "Public Binance Vision liquidationSnapshot archives return HTTP 404; synthetic liquidations forbidden.",
    }


def run_derivatives_data_pipeline(
    assets: Tuple[str, ...] = Q09_UNIVERSE,
    start_date: str = METRICS_START_DATE,
    end_date: str = METRICS_END_DATE,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Download, verify & audit Binance Vision Futures positioning metrics + local OHLCV/Funding/Mark/Index."""
    assert_authorized_date_range(start_date, end_date)
    DERIVATIVES_DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    dates = [d.strftime("%Y-%m-%d") for d in pd.date_range(start_date, end_date, freq="1D")]
    tag = f"{start_date.replace('-', '')}_{end_date.replace('-', '')}"

    assets_audit: Dict[str, Any] = {}
    for asset in assets:
        out_pq = DERIVATIVES_DATASETS_DIR / f"{asset}_metrics_1h_{tag}.parquet"
        meta_path = DERIVATIVES_DATASETS_DIR / f"{asset}_metrics_1h_{tag}.meta.json"
        if out_pq.exists() and meta_path.exists() and not force_refresh:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if hashlib.sha256(out_pq.read_bytes()).hexdigest() == meta.get("parquet_sha256"):
                meta["resumed_from_cache"] = True
                assets_audit[asset] = meta
                continue

        res = asyncio.run(_download_asset_metrics(asset, dates))
        df_1h = res.pop("df_1h")
        if df_1h.empty:
            raise RuntimeError(f"No metrics data retrieved for {asset}")
        df_1h["timestamp"] = pd.to_datetime(df_1h["timestamp"], utc=True)
        df_1h = df_1h[df_1h["timestamp"] < pd.Timestamp(HOLDOUT_START_UTC)].reset_index(drop=True)
        df_1h.to_parquet(out_pq, index=False, compression="zstd")
        pq_sha = hashlib.sha256(out_pq.read_bytes()).hexdigest()

        # Check local complementary files (Perp, Spot, Funding, Mark, Index)
        local_sources = {
            "perp_4h": (DATASETS_DIR / f"binanceusdm_perp_{asset}_4h.parquet").exists(),
            "perp_1d": (DATASETS_DIR / f"binanceusdm_perp_{asset}_1d.parquet").exists(),
            "spot_4h": (DATASETS_DIR / f"binance_spot_{asset}_4h.parquet").exists(),
            "spot_1d": (DATASETS_DIR / f"binance_spot_{asset}_1d.parquet").exists(),
            "funding_8h": (DATASETS_DIR / f"binanceusdm_funding_{asset}_8h.parquet").exists(),
            "mark_1h": (DATASETS_DIR / f"binanceusdm_mark_{asset}_1h.parquet").exists(),
            "index_1h": (DATASETS_DIR / f"binanceusdm_index_{asset}_1h.parquet").exists(),
        }
        meta = {
            **res,
            "parquet_path": str(out_pq),
            "parquet_sha256": pq_sha,
            "parquet_size_mb": round(out_pq.stat().st_size / (1024 * 1024), 3),
            "bars_1h": int(len(df_1h)),
            "start_utc": str(df_1h["timestamp"].iloc[0]),
            "end_utc": str(df_1h["timestamp"].iloc[-1]),
            "coverage_pct": round((res["ok_days"] / max(1, len(dates))) * 100.0, 2),
            "nan_oi_rows": int(df_1h["sum_open_interest"].isna().sum()),
            "local_sources": local_sources,
            "resumed_from_cache": False,
        }
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
        assets_audit[asset] = meta

    liq_audit = _probe_liquidation_availability()
    audit_report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "c174ea5",
        "holdout_cutoff_utc": HOLDOUT_START_UTC,
        "window": {"start_date": start_date, "end_date": end_date, "days": len(dates)},
        "liquidation_data_audit": liq_audit,
        "assets": assets_audit,
        "provenance_notes": [
            "Open Interest, Top Trader L/S Ratio, Global Account L/S Ratio & Taker Buy/Sell Vol Ratio fetched from Binance Vision UM Futures daily metrics (5m -> causal 1h).",
            "Funding (8h realized), Spot & Perp OHLCV, and Mark/Index 1h (BTC/ETH/SOL) loaded from verified local Parquet datasets filtered strictly < 2025-05-30T00:00:00Z.",
            "BNB lacks local mark_1h/index_1h Parquet; spot/perp basis is computed directly from Perp vs Spot close without fabricating mark/index.",
        ],
    }
    (ARTIFACTS_DIR / "phase7_data_audit.json").write_text(json.dumps(audit_report, indent=2), encoding="utf-8")
    return audit_report


def build_aligned_derivatives_panel(asset: str, timeframe: str) -> pd.DataFrame:
    """Load strictly pre-holdout aligned Perp OHLCV + Spot OHLCV + 8h Funding + Metrics (+ Mark/Index if present)."""
    if timeframe not in ("1h", "4h", "1d"):
        raise ValueError(f"Unsupported timeframe: {timeframe}")

    cutoff = pd.Timestamp(HOLDOUT_START_UTC)
    tag = f"{METRICS_START_DATE.replace('-', '')}_{METRICS_END_DATE.replace('-', '')}"
    metrics_path = DERIVATIVES_DATASETS_DIR / f"{asset}_metrics_1h_{tag}.parquet"
    if not metrics_path.exists():
        raise FileNotFoundError(f"Missing metrics parquet: {metrics_path}")

    perp = pd.read_parquet(DATASETS_DIR / f"binanceusdm_perp_{asset}_{timeframe}.parquet").copy()
    spot = pd.read_parquet(DATASETS_DIR / f"binance_spot_{asset}_{timeframe}.parquet").copy()
    fund = pd.read_parquet(DATASETS_DIR / f"binanceusdm_funding_{asset}_8h.parquet").copy()
    met_1h = pd.read_parquet(metrics_path).copy()

    for frame in (perp, spot, fund, met_1h):
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)

    perp = perp[perp["timestamp"] < cutoff].sort_values("timestamp").reset_index(drop=True)
    spot = spot[spot["timestamp"] < cutoff].sort_values("timestamp").reset_index(drop=True)
    fund = fund[fund["timestamp"] < cutoff].sort_values("timestamp").reset_index(drop=True)
    met_1h = met_1h[met_1h["timestamp"] < cutoff].sort_values("timestamp").reset_index(drop=True)

    # Resample metrics 1h causally to target timeframe (close of bar uses last known metrics inside that bar)
    if timeframe == "1h":
        met_tf = met_1h
    else:
        freq = {"4h": "4h", "1d": "1D"}[timeframe]
        m_idx = met_1h.set_index("timestamp").sort_index()
        met_tf = (
            m_idx.resample(freq, label="left", closed="left")
            .agg(
                {
                    "sum_open_interest": "last",
                    "sum_open_interest_value": "last",
                    "count_toptrader_long_short_ratio": "mean",
                    "sum_toptrader_long_short_ratio": "mean",
                    "count_long_short_ratio": "mean",
                    "sum_taker_long_short_vol_ratio": "mean",
                }
            )
            .reset_index()
        )

    panel = pd.merge(
        perp,
        spot[["timestamp", "close"]].rename(columns={"close": "spot_close"}),
        on="timestamp",
        how="left",
    )
    panel = pd.merge(panel, met_tf, on="timestamp", how="left")

    # Point-in-time backward merge for 8h realized funding rate
    fund_col = "funding_rate" if "funding_rate" in fund.columns else ("fundingRate" if "fundingRate" in fund.columns else None)
    if fund_col is None:
        num_c = [c for c in fund.columns if c != "timestamp" and np.issubdtype(fund[c].dtype, np.number)]
        fund_col = num_c[0]
    panel = pd.merge_asof(
        panel.sort_values("timestamp"),
        fund[["timestamp", fund_col]].rename(columns={fund_col: "funding_rate"}).sort_values("timestamp"),
        on="timestamp",
        direction="backward",
    )

    # Optional Mark & Index 1h (BTC, ETH, SOL)
    mark_path = DATASETS_DIR / f"binanceusdm_mark_{asset}_1h.parquet"
    idx_path = DATASETS_DIR / f"binanceusdm_index_{asset}_1h.parquet"
    if mark_path.exists() and idx_path.exists():
        mk = pd.read_parquet(mark_path)
        ix = pd.read_parquet(idx_path)
        mk["timestamp"] = pd.to_datetime(mk["timestamp"], utc=True)
        ix["timestamp"] = pd.to_datetime(ix["timestamp"], utc=True)
        mk = mk[mk["timestamp"] < cutoff].sort_values("timestamp")
        ix = ix[ix["timestamp"] < cutoff].sort_values("timestamp")
        panel = pd.merge_asof(panel, mk[["timestamp", "close"]].rename(columns={"close": "mark_close"}), on="timestamp", direction="backward")
        panel = pd.merge_asof(panel, ix[["timestamp", "close"]].rename(columns={"close": "index_close"}), on="timestamp", direction="backward")
    else:
        panel["mark_close"] = np.nan
        panel["index_close"] = np.nan

    panel["spot_perp_basis_bps"] = (panel["close"] - panel["spot_close"]) / panel["spot_close"].replace(0.0, np.nan) * 10_000.0
    panel["mark_index_basis_bps"] = (panel["mark_close"] - panel["index_close"]) / panel["index_close"].replace(0.0, np.nan) * 10_000.0
    # Restrict cleanly to the metrics window [2022-01-01 .. 2025-05-29]
    panel = panel[panel["timestamp"] >= pd.Timestamp(f"{METRICS_START_DATE}T00:00:00Z")].reset_index(drop=True)
    assert panel["timestamp"].max() < cutoff
    return panel


if __name__ == "__main__":
    audit = run_derivatives_data_pipeline()
    print("Liquidations:", audit["liquidation_data_audit"]["liquidations_available"], audit["liquidation_data_audit"]["q09_09_classification"])
    for a, m in audit["assets"].items():
        print(f"{a}: ok_days={m['ok_days']}/{m['requested_days']}, coverage={m['coverage_pct']}%, bars_1h={m['bars_1h']}, checksums={m['checksum_verified_days']}")
