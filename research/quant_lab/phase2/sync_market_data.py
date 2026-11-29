"""Section 4.A1 Synchronized 1h Spot, Perpetual, Mark, Index & 8h Funding data manager."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import ccxt
import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, DATASETS_DIR
from research.quant_lab.data_manager import (
    TF_MS,
    compute_split_bounds,
    load_dataset,
    load_funding,
    sha256_file,
    split_dataframe,
)

PHASE2_ASSETS = ["ETH", "SOL", "BTC"]


def _paginate_mark_or_index_1h(
    exchange: ccxt.Exchange,
    symbol: str,
    kind: str,  # "mark" or "index"
    days: int = 1825,
    max_requests: int = 90,
) -> pd.DataFrame:
    """Fetch 1h historical Mark or Index OHLCV from Binance USDM."""
    tf_ms = TF_MS["1h"]
    now_ms = int(time.time() * 1000)
    last_closed_ms = (now_ms // tf_ms) * tf_ms - tf_ms
    since = last_closed_ms - int(days) * 86_400_000
    rows: List[list] = []
    reqs = 0
    fn = exchange.fetch_mark_ohlcv if kind == "mark" else exchange.fetch_index_ohlcv

    while since <= last_closed_ms and reqs < max_requests:
        try:
            batch = fn(symbol, timeframe="1h", since=since, limit=1000)
        except Exception:
            break
        reqs += 1
        if not batch:
            break
        rows.extend(batch)
        last_ts = int(batch[-1][0])
        next_since = last_ts + tf_ms
        if next_since <= since:
            break
        since = next_since
        if len(batch) < 1000 and last_ts >= last_closed_ms - tf_ms:
            break

    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close"])

    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df = df[df["timestamp"] <= last_closed_ms]
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    for col in ("open", "high", "low", "close"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("float64")
    df = df[["timestamp", "open", "high", "low", "close"]].dropna().reset_index(drop=True)
    df = df.set_index("timestamp", drop=False)
    return df


def build_synchronized_carry_datasets(force_refresh: bool = False) -> Dict[str, Any]:
    """Fetch/load Mark & Index 1h OHLCV and build synchronized 1h Dev+Val tables + audit stats."""
    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    ex = ccxt.binanceusdm({"enableRateLimit": True})

    manifest_entries: Dict[str, Any] = {}
    sync_audits: Dict[str, Any] = {}

    for asset in PHASE2_ASSETS:
        sym = f"{asset}/USDT:USDT"
        for kind in ("mark", "index"):
            pq_path = DATASETS_DIR / f"binanceusdm_{kind}_{asset}_1h.parquet"
            if pq_path.exists() and not force_refresh:
                df_k = pd.read_parquet(pq_path)
                df_k["timestamp"] = pd.to_datetime(df_k["timestamp"], utc=True)
                df_k = df_k.sort_values("timestamp").set_index("timestamp", drop=False)
            else:
                df_k = _paginate_mark_or_index_1h(ex, sym, kind=kind, days=1825, max_requests=90)
                if not df_k.empty:
                    df_k.to_parquet(pq_path, index=False)

            if pq_path.exists() and not df_k.empty:
                manifest_entries[f"binanceusdm_{kind}_{asset}_1h"] = {
                    "key": f"binanceusdm_{kind}_{asset}_1h",
                    "source": "binanceusdm",
                    "kind": f"{kind}_price",
                    "asset": asset,
                    "rows": int(len(df_k)),
                    "sha256": sha256_file(pq_path),
                    "splits": compute_split_bounds(df_k),
                }

        # Synchronize Spot 1h (binance), Perp 1h (binanceusdm), Mark 1h, Index 1h & Funding 8h on Dev+Val (70%) ONLY
        spot_dv = split_dataframe(load_dataset("binance", "spot", asset, "1h"), "dev_val")
        perp_dv = split_dataframe(load_dataset("binanceusdm", "perp", asset, "1h"), "dev_val")
        mark_full = pd.read_parquet(DATASETS_DIR / f"binanceusdm_mark_{asset}_1h.parquet") if (DATASETS_DIR / f"binanceusdm_mark_{asset}_1h.parquet").exists() else pd.DataFrame()
        index_full = pd.read_parquet(DATASETS_DIR / f"binanceusdm_index_{asset}_1h.parquet") if (DATASETS_DIR / f"binanceusdm_index_{asset}_1h.parquet").exists() else pd.DataFrame()
        fund_dv = split_dataframe(load_funding(asset), "dev_val")

        # Audit funding schedule & distribution (observed)
        f_ts = pd.to_datetime(fund_dv["timestamp"], utc=True)
        # Round funding timestamps to nearest second/minute for exact 1h bar alignment (Binance settles ~00:00:00.0xx)
        f_ts_round = f_ts.dt.round("1h")
        f_diffs_h = f_ts_round.diff().dropna().dt.total_seconds() / 3600.0
        rates = fund_dv["funding_rate"].to_numpy(dtype=np.float64)
        non_8h = int((f_diffs_h != 8.0).sum())

        # Basis audit on aligned Dev+Val 1h bars
        s_idx = spot_dv.set_index("timestamp")[["open", "close"]].rename(columns={"open": "spot_open", "close": "spot_close"})
        p_idx = perp_dv.set_index("timestamp")[["open", "high", "low", "close"]].rename(
            columns={"open": "perp_open", "high": "perp_high", "low": "perp_low", "close": "perp_close"}
        )
        merged = s_idx.join(p_idx, how="inner")
        if not mark_full.empty:
            mark_full["timestamp"] = pd.to_datetime(mark_full["timestamp"], utc=True)
            m_idx = mark_full.set_index("timestamp")[["high", "low", "close"]].rename(
                columns={"high": "mark_high", "low": "mark_low", "close": "mark_close"}
            )
            merged = merged.join(m_idx, how="left")
        if not index_full.empty:
            index_full["timestamp"] = pd.to_datetime(index_full["timestamp"], utc=True)
            i_idx = index_full.set_index("timestamp")[["close"]].rename(columns={"close": "index_close"})
            merged = merged.join(i_idx, how="left")

        basis_bps = ((merged["perp_close"] - merged["spot_close"]) / merged["spot_close"]) * 10000.0
        sync_audits[asset] = {
            "dev_val_1h_aligned_bars": int(len(merged)),
            "start_utc": merged.index[0].isoformat() if len(merged) else None,
            "end_utc": merged.index[-1].isoformat() if len(merged) else None,
            "mark_coverage_pct": round(float(merged["mark_close"].notna().mean() * 100.0), 2) if "mark_close" in merged else 0.0,
            "index_coverage_pct": round(float(merged["index_close"].notna().mean() * 100.0), 2) if "index_close" in merged else 0.0,
            "funding_settlements_dev_val": int(len(fund_dv)),
            "funding_settlement_hours_utc": sorted(list(set(int(h) for h in f_ts_round.dt.hour.unique()))),
            "non_8h_interval_count": non_8h,
            "negative_funding_pct": round(float(np.mean(rates < 0.0) * 100.0), 2),
            "funding_rate_bps_stats": {
                "p01": round(float(np.percentile(rates, 1) * 10000.0), 3),
                "p05": round(float(np.percentile(rates, 5) * 10000.0), 3),
                "median": round(float(np.median(rates) * 10000.0), 3),
                "mean": round(float(np.mean(rates) * 10000.0), 3),
                "p95": round(float(np.percentile(rates, 95) * 10000.0), 3),
                "p99": round(float(np.percentile(rates, 99) * 10000.0), 3),
            },
            "observed_basis_bps": {
                "p01": round(float(np.percentile(basis_bps.dropna(), 1)), 2),
                "p05": round(float(np.percentile(basis_bps.dropna(), 5)), 2),
                "median": round(float(np.median(basis_bps.dropna())), 2),
                "mean": round(float(np.mean(basis_bps.dropna())), 2),
                "p95": round(float(np.percentile(basis_bps.dropna(), 95)), 2),
                "p99": round(float(np.percentile(basis_bps.dropna(), 99)), 2),
                "min": round(float(np.min(basis_bps.dropna())), 2),
                "max": round(float(np.max(basis_bps.dropna())), 2),
            },
            "observed_vs_estimated": {
                "observed": ["Spot 1h OHLCV (binance)", "Perp 1h OHLCV (binanceusdm)", "Mark 1h OHLCV (binanceusdm)", "Index 1h OHLCV (binanceusdm)", "Realized 8h Funding (binanceusdm)"],
                "modeled_or_unavailable": [
                    "Historical 1h L1 Bid/Ask spread (modeled conservatively as asset slippage bps; live L1 not archived over 5 years)",
                    "Historical announced/predicted funding rate prior to settlement (unavailable historically -> decision strictly uses lagged realized MA21)",
                    "Spot-to-Perp cross-exchange transfer latency (mitigated by modeling same-ecosystem unified account / internal transfer)",
                ],
            },
        }

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "holdout_30pct_status": "SEALED_AND_UNTOUCHED",
        "datasets": manifest_entries,
        "synchronization_audits": sync_audits,
    }
    (ARTIFACTS_DIR / "phase2_data_manifest.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return out


def load_synchronized_1h_dev_val(asset: str) -> pd.DataFrame:
    """Load strictly synchronized 1h Spot+Perp+Mark+Index+Funding Dev+Val (70%) frame for asset."""
    spot_dv = split_dataframe(load_dataset("binance", "spot", asset, "1h"), "dev_val")
    perp_dv = split_dataframe(load_dataset("binanceusdm", "perp", asset, "1h"), "dev_val")
    fund_dv = split_dataframe(load_funding(asset), "dev_val")

    s_idx = spot_dv.set_index("timestamp")[["open", "high", "low", "close"]].rename(
        columns={"open": "spot_open", "high": "spot_high", "low": "spot_low", "close": "spot_close"}
    )
    p_idx = perp_dv.set_index("timestamp")[["open", "high", "low", "close"]].rename(
        columns={"open": "perp_open", "high": "perp_high", "low": "perp_low", "close": "perp_close"}
    )
    df = s_idx.join(p_idx, how="inner").sort_index()

    mark_pq = DATASETS_DIR / f"binanceusdm_mark_{asset}_1h.parquet"
    if mark_pq.exists():
        mk = pd.read_parquet(mark_pq)
        mk["timestamp"] = pd.to_datetime(mk["timestamp"], utc=True)
        mk = mk.set_index("timestamp")[["high", "low", "close"]].rename(
            columns={"high": "mark_high", "low": "mark_low", "close": "mark_close"}
        )
        df = df.join(mk, how="left")
    else:
        df["mark_high"] = df["perp_high"]
        df["mark_low"] = df["perp_low"]
        df["mark_close"] = df["perp_close"]

    df["mark_high"] = df["mark_high"].fillna(df["perp_high"])
    df["mark_low"] = df["mark_low"].fillna(df["perp_low"])
    df["mark_close"] = df["mark_close"].fillna(df["perp_close"])

    # Causal alignment of 8h funding settlements onto exact 1h bar timestamps:
    # A funding settlement at 08:00:00 UTC pays/charges positions open BEFORE 08:00 UTC (at 07:00 bar close / 08:00 open)
    # and only becomes KNOWN for decision-making AFTER 08:00 UTC!
    f_clean = fund_dv.copy()
    f_clean["bar_ts"] = pd.to_datetime(f_clean["timestamp"], utc=True).dt.round("1h")
    f_grouped = f_clean.groupby("bar_ts")["funding_rate"].sum()
    df["funding_rate"] = f_grouped.reindex(df.index).fillna(0.0)
    df["is_funding_bar"] = df.index.isin(f_grouped.index)

    # Strictly causal MA21 of the last 21 realized 8h funding settlements KNOWN PRIOR to current bar t:
    # At funding bar t, funding_rate[t] is settled at open[t], so prior to bar t we only know settlements strictly < t!
    # Forward-fill the causal MA21 computed from settled events, shifted by 1 settlement.
    settled_rates = f_grouped.sort_index()
    ma21_settled = settled_rates.rolling(21, min_periods=21).mean()
    # At bar t (e.g., 08:00), the settlement at 08:00 is NOT yet known prior to 08:00; shift by 1 bar after reindexing
    ma21_at_settlement = ma21_settled.reindex(df.index).ffill()
    df["causal_ma21_funding"] = ma21_at_settlement.shift(1)
    df["basis"] = df["perp_close"] - df["spot_close"]
    df["basis_bps"] = (df["basis"] / df["spot_close"]) * 10000.0
    df["timestamp"] = df.index
    return df


if __name__ == "__main__":
    res = build_synchronized_carry_datasets()
    for a, info in res["synchronization_audits"].items():
        print(a, "bars=", info["dev_val_1h_aligned_bars"], "mark_cov%=", info["mark_coverage_pct"], "basis_bps=", info["observed_basis_bps"])
