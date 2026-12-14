"""Phase 5 Frente C: L2 Order Book Availability Audit, Reconstruction Validation & HftBacktest Readiness (Q08-B)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT
from tools.hft_bridge import run_hft_smoke


def validate_bbo_trade_reconstruction(bbo_df: pd.DataFrame, trades_df: pd.DataFrame) -> Dict[str, Any]:
    """Validate L2/BBO reconstruction invariants: monotonic ts, crossed book, spread, trade-book alignment & short diagnostic."""
    bbo = bbo_df.sort_values("ts_ns").reset_index(drop=True) if "ts_ns" in bbo_df.columns else bbo_df.copy()
    trades = trades_df.sort_values("ts_ns").reset_index(drop=True) if "ts_ns" in trades_df.columns else trades_df.copy()

    # Check raw ordering BEFORE sorting on original input
    raw_bbo_monotonic = bool(bbo_df["ts_ns"].is_monotonic_increasing) if len(bbo_df) > 1 else True
    raw_trades_monotonic = bool(trades_df["ts_ns"].is_monotonic_increasing) if len(trades_df) > 1 else True

    crossed_mask = bbo["bid_px"] >= bbo["ask_px"]
    crossed_count = int(crossed_mask.sum())
    zero_or_neg_qty = int(((bbo["bid_qty"] <= 0) | (bbo["ask_qty"] <= 0)).sum())

    spread = bbo["ask_px"] - bbo["bid_px"]
    mid = 0.5 * (bbo["bid_px"] + bbo["ask_px"])
    spread_bps = (spread / mid.replace(0.0, np.nan)) * 10_000.0

    # Microprice & Level-1 Order Book Imbalance (OBI)
    tot_l1_qty = (bbo["bid_qty"] + bbo["ask_qty"]).replace(0.0, np.nan)
    obi_l1 = (bbo["bid_qty"] - bbo["ask_qty"]) / tot_l1_qty
    microprice = (bbo["bid_px"] * bbo["ask_qty"] + bbo["ask_px"] * bbo["bid_qty"]) / tot_l1_qty

    # Trade-vs-Book alignment (last known BBO strictly <= trade ts_ns)
    aligned_trades = 0
    inside_or_at_touch = 0
    aggressor_match = 0
    if not bbo.empty and not trades.empty:
        merged = pd.merge_asof(trades, bbo, on="ts_ns", direction="backward")
        valid = merged.dropna(subset=["bid_px", "ask_px"])
        aligned_trades = int(len(valid))
        for row in valid.itertuples():
            px = float(row.px)
            bid = float(row.bid_px)
            ask = float(row.ask_px)
            side = str(row.side).lower()
            if (bid - 1e-9) <= px <= (ask + 1e-9):
                inside_or_at_touch += 1
            if (side == "buy" and px >= ask - 1e-9) or (side == "sell" and px <= bid + 1e-9):
                aggressor_match += 1

    # Short OBI predictive diagnostic (strictly labeled non-inferential due to ~2m window)
    duration_sec = float((bbo["ts_ns"].iloc[-1] - bbo["ts_ns"].iloc[0]) / 1e9) if len(bbo) >= 2 else 0.0
    fwd_mid_ret = np.log(mid.shift(-10) / mid).dropna()
    obi_aligned = obi_l1.loc[fwd_mid_ret.index]
    obi_short_corr = float(obi_aligned.corr(fwd_mid_ret)) if len(fwd_mid_ret) >= 20 and obi_aligned.std() > 1e-12 else 0.0

    bbo_gaps_gt_2s = int((bbo["ts_ns"].diff().dropna() > 2_000_000_000).sum()) if len(bbo) > 1 else 0

    return {
        "bbo_rows": int(len(bbo)),
        "trades_rows": int(len(trades)),
        "capture_duration_sec": round(duration_sec, 2),
        "raw_bbo_monotonic": raw_bbo_monotonic,
        "raw_trades_monotonic": raw_trades_monotonic,
        "crossed_book_count": crossed_count,
        "zero_or_neg_qty_count": zero_or_neg_qty,
        "bbo_gaps_gt_2s": bbo_gaps_gt_2s,
        "mean_spread_bps": round(float(spread_bps.mean()), 4) if not spread_bps.empty else 0.0,
        "median_spread_bps": round(float(spread_bps.median()), 4) if not spread_bps.empty else 0.0,
        "mean_abs_obi_l1": round(float(obi_l1.abs().mean()), 4) if not obi_l1.empty else 0.0,
        "microprice_minus_mid_abs_mean": round(float((microprice - mid).abs().mean()), 6) if not mid.empty else 0.0,
        "trades_aligned_to_prior_bbo": aligned_trades,
        "trades_inside_or_at_touch": inside_or_at_touch,
        "trades_matching_touch_aggressor_side": aggressor_match,
        "short_diagnostic_obi_lag10_corr": round(obi_short_corr, 4),
        "statistically_inferential": False,
        "diagnostic_caveat": "Sample spans ~2 minutes only; validates mechanics and alignment, NOT alpha/strategy viability.",
    }


def _probe_public_url_status(url: str, method: str = "HEAD", timeout: float = 8.0) -> Dict[str, Any]:
    try:
        req = urllib.request.Request(url, method=method, headers={"User-Agent": "CryptoBot-QuantLab/Phase5"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return {"url": url, "http_status": int(resp.status), "available": int(resp.status) == 200}
    except urllib.error.HTTPError as exc:
        return {"url": url, "http_status": int(exc.code), "available": False}
    except Exception as exc:
        return {"url": url, "http_status": None, "available": False, "error": str(exc)}


def audit_l2_order_book() -> Dict[str, Any]:
    """Audit public L2 availability, validate local HFT capture + HftBacktest, and specify Q08-B collector."""
    hft_dir = PROJECT_ROOT / "data" / "hft_capture"
    bbo_path = hft_dir / "solusdtm_2min_bbo.parquet"
    trades_path = hft_dir / "solusdtm_2min_trades.parquet"
    npz_path = hft_dir / "solusdtm_2min.npz"

    local_capture_validation: Dict[str, Any] = {}
    if bbo_path.exists() and trades_path.exists():
        bbo_df = pd.read_parquet(bbo_path)
        trades_df = pd.read_parquet(trades_path)
        local_capture_validation = validate_bbo_trade_reconstruction(bbo_df, trades_df)

    npz_validation: Dict[str, Any] = {"present": npz_path.exists()}
    if npz_path.exists():
        z = np.load(npz_path)
        arr = z["data"]
        npz_validation.update(
            {
                "events_count": int(len(arr)),
                "dtype_fields": list(arr.dtype.names or ()),
                "exch_ts_monotonic": bool(np.all(np.diff(arr["exch_ts"]) >= 0)) if len(arr) > 1 else True,
                "local_ts_monotonic": bool(np.all(np.diff(arr["local_ts"]) >= 0)) if len(arr) > 1 else True,
                "min_exch_ts": int(arr["exch_ts"][0]) if len(arr) else 0,
                "max_exch_ts": int(arr["exch_ts"][-1]) if len(arr) else 0,
            }
        )

    hft_engine_status = run_hft_smoke()

    # Live availability probes (zero paid data)
    public_probes = {
        "binance_vision_um_bookTicker_2025_04_01": _probe_public_url_status(
            "https://data.binance.vision/data/futures/um/daily/bookTicker/SOLUSDT/SOLUSDT-bookTicker-2025-04-01.zip"
        ),
        "binance_vision_um_bookDepth_2025_04_01": _probe_public_url_status(
            "https://data.binance.vision/data/futures/um/daily/bookDepth/SOLUSDT/SOLUSDT-bookDepth-2025-04-01.zip"
        ),
    }

    # Import collector capacity specification & run offline smoke
    from research.quant_lab.phase5.l2_collector import IndependentL2DiagnosticCollector, estimate_collector_resources

    collector_spec = estimate_collector_resources(("BTCUSDT", "ETHUSDT", "SOLUSDT"))
    collector_smoke = IndependentL2DiagnosticCollector().run_offline_reconstruction_smoke()

    # Clarify bookDepth is %-bucket aggregated snapshots (not tick-by-tick L2 deltas / BBO)
    public_probes["binance_vision_um_bookDepth_2025_04_01"]["schema_type"] = (
        "percentage_depth_snapshots_only (-5%..+5%, columns: timestamp,percentage,depth,notional; NOT tick L2 deltas)"
    )

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "family": "Q08_B_ORDER_BOOK_IMBALANCE",
        "classification": "DATA_INSUFFICIENT",
        "multi_week_tick_l2_available_for_free": False,
        "multi_week_pct_depth_available_for_free": bool(
            public_probes["binance_vision_um_bookDepth_2025_04_01"].get("available")
        ),
        "public_historical_l2_audit": {
            "probes": public_probes,
            "kucoin_public_rest_depth": "Live snapshot only (depth20/depth100); no multi-week historical L2 delta archive",
            "bybit_public_orderbook": "Historical L2 archives require institutional/commercial portal or live WebSocket capture",
            "synthetic_l2_from_ohlcv_forbidden": True,
        },
        "local_hft_capture_validation": local_capture_validation,
        "hftbacktest_npz_validation": npz_validation,
        "hft_bridge_smoke": hft_engine_status,
        "independent_l2_collector": {
            "module": "research/quant_lab/phase5/l2_collector.py",
            "reuses_ws_engine": "tools/kucoin_ws_engine.py",
            "persistent_daemon_started": False,
            "touches_grid_expert": False,
            "offline_reconstruction_smoke": collector_smoke,
            "capacity_estimates": collector_spec,
        },
    }
    (ARTIFACTS_DIR / "phase5_order_book.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = audit_l2_order_book()
    print(json.dumps({k: v for k, v in res.items() if k != "independent_l2_collector"}, indent=2))
