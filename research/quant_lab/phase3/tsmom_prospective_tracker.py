"""Frente A: Strictly Observational, Append-Only, Idempotent TSMOM Prospective Tracker."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import ccxt
import numpy as np
import pandas as pd

from research.quant_lab import CAPITAL_INITIAL_USDT, LAB_ROOT
from research.quant_lab.costs import SLIPPAGE_BY_ASSET
from research.quant_lab.data_manager import load_dataset, load_funding
from research.quant_lab.engines import compute_ema
from research.quant_lab.families.q01_tsmom import (
    compute_causal_ewma_vol,
    compute_log_momentum,
    direction_from_momentum,
)
from research.quant_lab.phase3 import FROZEN_TSMOM_CANDIDATES, PROSPECTIVE_FREEZE_UTC

PROSPECTIVE_DIR = LAB_ROOT / "prospective"
MANIFEST_PATH = PROSPECTIVE_DIR / "cohorts_manifest.json"
OBS_LOG_PATH = PROSPECTIVE_DIR / "observations.jsonl"
CHECKPOINT_PATH = PROSPECTIVE_DIR / "checkpoint.json"
GENESIS_HASH = "0" * 64


def _sha256_json(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_cohorts_spec() -> Dict[str, Any]:
    """Build deterministic pre-registered cohorts & controls manifest before observation."""
    cohorts: Dict[str, Any] = {}
    for cid, cfg in FROZEN_TSMOM_CANDIDATES.items():
        for mult, role in ((1.0, "PRIMARY_HYPOTHESIS"), (0.50, "SECONDARY_RISK_CHARACTERIZATION"), (0.25, "SECONDARY_RISK_CHARACTERIZATION")):
            cohort_id = f"{cid}_E{mult:.2f}".replace(".", "_")
            cohorts[cohort_id] = {
                "cohort_id": cohort_id,
                "kind": "STRATEGY",
                "candidate_id": cid,
                "role": role,
                "exposure_mult": mult,
                "init_capital_usdt": CAPITAL_INITIAL_USDT,
                "config": {**cfg, "exposure_mult": mult},
                "config_hash": _sha256_json({**cfg, "exposure_mult": mult})[:16],
            }

    controls = {
        "CTRL_BH_SOL": {"kind": "CONTROL", "asset": "SOL", "market": "spot", "symbol": "SOL/USDT", "exchange": "binance", "rule": "always_long_1x"},
        "CTRL_BH_BTC": {"kind": "CONTROL", "asset": "BTC", "market": "spot", "symbol": "BTC/USDT", "exchange": "binance", "rule": "always_long_1x"},
        "CTRL_CASH": {"kind": "CONTROL", "asset": "USDT", "market": "cash", "symbol": "USDT", "exchange": "none", "rule": "flat_0pct"},
        "CTRL_EXP_MATCHED_BH_SOL": {"kind": "CONTROL", "asset": "SOL", "market": "spot", "symbol": "SOL/USDT", "exchange": "binance", "rule": "constant_0.4648x"},
        "CTRL_EMA50_SOL": {"kind": "CONTROL", "asset": "SOL", "market": "spot", "symbol": "SOL/USDT", "exchange": "binance", "rule": "long_above_ema50"},
        "CTRL_EMA200_BTC": {"kind": "CONTROL", "asset": "BTC", "market": "spot", "symbol": "BTC/USDT", "exchange": "binance", "rule": "long_above_ema200"},
    }
    for ctrl_id, ccfg in controls.items():
        cohorts[ctrl_id] = {
            "cohort_id": ctrl_id,
            "kind": "CONTROL",
            "role": "PROSPECTIVE_CONTROL",
            "init_capital_usdt": CAPITAL_INITIAL_USDT,
            "config": ccfg,
            "config_hash": _sha256_json(ccfg)[:16],
        }

    protocol = {
        "primary_metric": "Annualized Sharpe (365d calendar) & Timing Alpha vs Exposure-Matched B&H",
        "confirmation_horizons_days": {"TSM-A": 180, "TSM-B": 365, "TSM-C": 180},
        "min_effective_sample_n_eff": {"TSM-A": 120, "TSM-B": 250, "TSM-C": 120},
        "evaluation_frequency": "Daily UTC close check; formal interim looks strictly at O'Brien-Fleming milestones",
        "sequential_obrien_fleming_milestones": {
            "TSM-A_and_TSM-C": [
                {"day": 60, "alpha_spend": 0.001, "purpose": "Futility / catastrophic drawdown check only"},
                {"day": 120, "alpha_spend": 0.015, "purpose": "Interim stability check"},
                {"day": 180, "alpha_spend": 0.045, "purpose": "Primary confirmation decision"},
            ],
            "TSM-B": [
                {"day": 180, "alpha_spend": 0.005, "purpose": "Interim regime/signal check (low flip frequency L=365)"},
                {"day": 365, "alpha_spend": 0.048, "purpose": "Primary confirmation decision"},
            ],
        },
        "multiplicity_control": "Cumulative BH-FDR across Phase 1/2 (352 prior trials) + prospective evaluations; no FDR reset.",
        "anti_peeking_rule": "Do NOT terminate early on favorable interim Sharpe before milestone; only catastrophic failure or futility stops allowed.",
        "pass_criteria": [
            "Primary hypothesis (1.0x) prospective Sharpe > 0.50 over full confirmation horizon",
            "Beats exposure-matched B&H and cash controls net of fees/funding",
            "Cumulative BH-FDR q <= 0.10",
        ],
        "fail_criteria": [
            "Prospective net return <= 0 at confirmation horizon",
            "Drawdown > 1.5x Dev+Val MaxDD or structural execution divergence",
        ],
    }

    manifest = {
        "prospective_freeze_utc": PROSPECTIVE_FREEZE_UTC,
        "first_eligible_1d_candle_open_utc": "2026-11-30T00:00:00+00:00",
        "first_eligible_1d_candle_close_utc": "2026-12-01T00:00:00+00:00",
        "no_portfolio_pooling_rule": "Each cohort tracks an independent 1,000 USDT simulated ledger; never sum as a combined executable portfolio.",
        "cohorts": cohorts,
        "statistical_protocol": protocol,
    }
    manifest["manifest_lock_hash"] = _sha256_json(manifest)
    return manifest


def init_cohorts(force: bool = False) -> Dict[str, Any]:
    """Initialize immutable cohorts_manifest.json and empty checkpoint if missing."""
    PROSPECTIVE_DIR.mkdir(parents=True, exist_ok=True)
    spec = build_cohorts_spec()
    if MANIFEST_PATH.exists() and not force:
        existing = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if existing.get("manifest_lock_hash") != spec["manifest_lock_hash"]:
            raise RuntimeError("Immutable prospective cohorts_manifest.json lock hash mismatch!")
        return existing
    MANIFEST_PATH.write_text(json.dumps(spec, indent=2, ensure_ascii=False), encoding="utf-8")
    if not CHECKPOINT_PATH.exists():
        cp = {
            "last_processed_candle_close_utc": None,
            "last_row_hash": GENESIS_HASH,
            "seen_keys": [],
            "cohort_states": {
                cid: {
                    "equity_usdt": CAPITAL_INITIAL_USDT,
                    "peak_equity_usdt": CAPITAL_INITIAL_USDT,
                    "position_qty": 0.0,
                    "entry_price": 0.0,
                    "current_signal": 0.0,
                    "observations_count": 0,
                    "missing_candles": [],
                }
                for cid in spec["cohorts"]
            },
        }
        CHECKPOINT_PATH.write_text(json.dumps(cp, indent=2), encoding="utf-8")
    if not OBS_LOG_PATH.exists():
        OBS_LOG_PATH.write_text("", encoding="utf-8")
    return spec


def _verify_hash_chain() -> Dict[str, Any]:
    """Verify tamper-evident SHA-256 chain on observations.jsonl."""
    if not OBS_LOG_PATH.exists():
        return {"valid": True, "rows": 0, "last_hash": GENESIS_HASH, "duplicates": 0}
    prev = GENESIS_HASH
    rows = 0
    seen = set()
    dups = 0
    for idx, line in enumerate(OBS_LOG_PATH.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("prev_hash") != prev:
            return {"valid": False, "broken_at_line": idx, "reason": "prev_hash mismatch"}
        recorded_hash = rec.get("row_hash")
        payload = {k: v for k, v in rec.items() if k != "row_hash"}
        expected_hash = _sha256_json(payload)
        if recorded_hash != expected_hash:
            return {"valid": False, "broken_at_line": idx, "reason": "row_hash tampered"}
        key = f"{rec['cohort_id']}|{rec['candle_close_utc']}"
        if key in seen:
            dups += 1
        seen.add(key)
        prev = recorded_hash
        rows += 1
    return {"valid": True, "rows": rows, "last_hash": prev, "duplicates": dups}


def _append_observation(record: Dict[str, Any], prev_hash: str) -> str:
    payload = {**record, "prev_hash": prev_hash}
    row_hash = _sha256_json(payload)
    full = {**payload, "row_hash": row_hash}
    with OBS_LOG_PATH.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(full, ensure_ascii=False) + "\n")
    return row_hash


def _fetch_closed_daily_series(
    symbol: str,
    exchange_id: str,
    now_utc: datetime,
    warmup_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """Fetch public 1d candles, keep strictly closed bars (close_utc <= now_utc), merge with local warmup."""
    ex = getattr(ccxt, exchange_id)({"enableRateLimit": True})
    bars = ex.fetch_ohlcv(symbol, timeframe="1d", limit=30)
    live_df = pd.DataFrame(bars, columns=["timestamp", "open", "high", "low", "close", "volume"])
    live_df["timestamp"] = pd.to_datetime(live_df["timestamp"], unit="ms", utc=True)
    for col in ("open", "high", "low", "close", "volume"):
        live_df[col] = pd.to_numeric(live_df[col], errors="coerce").astype("float64")
    live_df["provenance"] = f"ccxt_public:{exchange_id}"

    if warmup_df is not None and not warmup_df.empty:
        w = warmup_df[["timestamp", "open", "high", "low", "close", "volume"]].copy()
        w["timestamp"] = pd.to_datetime(w["timestamp"], utc=True)
        w["provenance"] = f"cached_parquet:{exchange_id}"
        combined = pd.concat([w, live_df], ignore_index=True)
        combined = combined.drop_duplicates(subset=["timestamp"], keep="last").sort_values("timestamp")
    else:
        combined = live_df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")

    # 1D candle opening at T closes at T + 24h; reject incomplete candles!
    combined["candle_close_utc"] = combined["timestamp"] + pd.Timedelta(days=1)
    closed = combined[combined["candle_close_utc"] <= pd.Timestamp(now_utc)].reset_index(drop=True)
    closed = closed.set_index("timestamp", drop=False)
    return closed


def update_prospective(
    *,
    now_utc: Optional[datetime] = None,
    override_market_frames: Optional[Dict[str, pd.DataFrame]] = None,
) -> Dict[str, Any]:
    """Update prospective observations idempotently for all closed 1d candles strictly > freeze UTC."""
    manifest = init_cohorts(force=False)
    integrity = _verify_hash_chain()
    if not integrity["valid"]:
        raise RuntimeError(f"Prospective log integrity failure: {integrity}")

    cp = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
    seen_keys = set(cp.get("seen_keys", []))
    prev_hash = integrity["last_hash"]
    now_dt = now_utc or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    freeze_ts = pd.Timestamp(PROSPECTIVE_FREEZE_UTC)

    # Load market series (warmup + public closed candles)
    if override_market_frames is not None:
        frames = {k: v.copy() for k, v in override_market_frames.items()}
    else:
        sol_spot_w = load_dataset("binance", "spot", "SOL", "1d")
        btc_spot_w = load_dataset("binance", "spot", "BTC", "1d")
        sol_perp_w = load_dataset("binanceusdm", "perp", "SOL", "1d")
        frames = {
            "SOL_spot": _fetch_closed_daily_series("SOL/USDT", "binance", now_dt, sol_spot_w),
            "BTC_spot": _fetch_closed_daily_series("BTC/USDT", "binance", now_dt, btc_spot_w),
            "SOL_perp": _fetch_closed_daily_series("SOL/USDT:USDT", "binanceusdm", now_dt, sol_perp_w),
        }
    # Always reject incomplete candles (close_utc > now_dt) regardless of source
    for k, fdf in list(frames.items()):
        if "candle_close_utc" not in fdf.columns:
            fdf = fdf.copy()
            fdf["candle_close_utc"] = pd.to_datetime(fdf["timestamp"], utc=True) + pd.Timedelta(days=1)
        frames[k] = fdf[fdf["candle_close_utc"] <= pd.Timestamp(now_dt)].copy()

    # Precompute causal indicator signals on closed series
    sol_spot_df = frames["SOL_spot"]
    btc_spot_df = frames["BTC_spot"]
    sol_perp_df = frames["SOL_perp"]

    sig_tsma = direction_from_momentum(compute_log_momentum(sol_spot_df["close"], 30)).clip(lower=0.0)
    sig_tsmb = direction_from_momentum(compute_log_momentum(btc_spot_df["close"], 365)).clip(lower=0.0)
    vol_sol = compute_causal_ewma_vol(sol_perp_df["close"], "1d", span=30).clip(lower=0.10)
    sig_tsmc = direction_from_momentum(compute_log_momentum(sol_perp_df["close"], 30)) * (0.10 / vol_sol).clip(upper=1.5)
    ema50_sol = compute_ema(sol_spot_df["close"], 50)
    sig_ema50 = pd.Series(np.where(sol_spot_df["close"] > ema50_sol, 1.0, 0.0), index=sol_spot_df.index).where(ema50_sol.notna(), 0.0)
    ema200_btc = compute_ema(btc_spot_df["close"], 200)
    sig_ema200 = pd.Series(np.where(btc_spot_df["close"] > ema200_btc, 1.0, 0.0), index=btc_spot_df.index).where(ema200_btc.notna(), 0.0)

    new_obs = 0
    reconstructions = 0
    for cohort_id, cmeta in manifest["cohorts"].items():
        state = cp["cohort_states"][cohort_id]
        cfg = cmeta["config"]
        kind = cmeta["kind"]

        if kind == "STRATEGY":
            cid = cmeta["candidate_id"]
            df_m = sol_spot_df if cid == "TSM-A" else (btc_spot_df if cid == "TSM-B" else sol_perp_df)
            raw_sig = sig_tsma if cid == "TSM-A" else (sig_tsmb if cid == "TSM-B" else sig_tsmc)
            target_series = raw_sig * float(cmeta["exposure_mult"])
            fee_rate = (0.0010 if cfg["market"] == "spot" else 0.0006) + SLIPPAGE_BY_ASSET[cfg["asset"]]
        else:
            rule = cfg["rule"]
            if rule == "flat_0pct":
                df_m = sol_spot_df
                target_series = pd.Series(0.0, index=df_m.index)
                fee_rate = 0.0
            elif "BTC" in cohort_id:
                df_m = btc_spot_df
                target_series = sig_ema200 if rule == "long_above_ema200" else pd.Series(1.0, index=df_m.index)
                fee_rate = 0.0010 + SLIPPAGE_BY_ASSET["BTC"]
            else:
                df_m = sol_spot_df
                if rule == "long_above_ema50":
                    target_series = sig_ema50
                elif rule == "constant_0.4648x":
                    target_series = pd.Series(0.4648, index=df_m.index)
                else:
                    target_series = pd.Series(1.0, index=df_m.index)
                fee_rate = 0.0010 + SLIPPAGE_BY_ASSET["SOL"]

        # Require entire candle (open > freeze_ts) to be strictly post-freeze
        eligible = df_m[pd.to_datetime(df_m["timestamp"], utc=True) > freeze_ts]
        if eligible.empty:
            continue

        for ts, row in eligible.iterrows():
            close_utc_str = pd.Timestamp(row["candle_close_utc"]).isoformat()
            obs_key = f"{cohort_id}|{close_utc_str}"
            if obs_key in seen_keys:
                continue  # Idempotent skip

            # Mark whether recorded on time (<= 48h after candle close) vs later reconstruction
            delay_h = (pd.Timestamp(now_dt) - pd.Timestamp(row["candle_close_utc"])).total_seconds() / 3600.0
            rec_type = "PROSPECTIVE_OBSERVATION" if delay_h <= 48.0 else "HISTORICAL_RECONSTRUCTION"
            if rec_type == "HISTORICAL_RECONSTRUCTION":
                reconstructions += 1

            px_close = float(row["close"])
            px_open = float(row["open"])
            # Prior signal executes at current bar's open; new signal stored for next bar's open
            exec_lev = float(state.get("current_signal", 0.0))
            prev_eq = float(state["equity_usdt"])
            cur_qty = float(state["position_qty"])
            entry_px = float(state["entry_price"])

            # Mark open pnl to bar open, adjust position to exec_lev, then mark to bar close
            eq_at_open = prev_eq + cur_qty * (px_open - entry_px) if cur_qty != 0 else prev_eq
            target_qty = (exec_lev * eq_at_open / px_open) if (px_open > 0 and eq_at_open > 0) else 0.0
            delta_qty = target_qty - cur_qty
            cost_usdt = abs(delta_qty) * px_open * fee_rate
            eq_after_open = eq_at_open - cost_usdt
            new_qty = target_qty
            new_entry = px_open if new_qty != 0.0 else 0.0
            eq_close = max(eq_after_open + new_qty * (px_close - new_entry), 0.0)
            peak_eq = max(float(state["peak_equity_usdt"]), eq_close)
            dd_pct = ((eq_close - peak_eq) / peak_eq * 100.0) if peak_eq > 0 else 0.0

            next_sig = float(target_series.loc[ts]) if ts in target_series.index and pd.notna(target_series.loc[ts]) else 0.0
            obs_record = {
                "recorded_at_utc": now_dt.isoformat(),
                "record_type": rec_type,
                "cohort_id": cohort_id,
                "candle_open_utc": pd.Timestamp(ts).isoformat(),
                "candle_close_utc": close_utc_str,
                "signal": round(next_sig, 6),
                "theoretical_exposure": round(exec_lev, 6),
                "reference_close_price": px_close,
                "hypothetical_exec_open_price": px_open,
                "estimated_cost_usdt": round(cost_usdt, 6),
                "observed_funding_usdt": 0.0,
                "simulated_equity_usdt": round(eq_close, 4),
                "drawdown_pct": round(dd_pct, 4),
                "state": "ACTIVE" if new_qty != 0.0 else "CASH",
                "config_hash": cmeta["config_hash"],
                "data_provenance": str(row.get("provenance", "unknown")),
            }
            prev_hash = _append_observation(obs_record, prev_hash)
            seen_keys.add(obs_key)
            state["equity_usdt"] = eq_close
            state["peak_equity_usdt"] = peak_eq
            state["position_qty"] = new_qty
            state["entry_price"] = new_entry
            state["current_signal"] = next_sig
            state["observations_count"] = int(state["observations_count"]) + 1
            cp["last_processed_candle_close_utc"] = close_utc_str
            new_obs += 1

    cp["last_row_hash"] = prev_hash
    cp["seen_keys"] = sorted(seen_keys)
    CHECKPOINT_PATH.write_text(json.dumps(cp, indent=2), encoding="utf-8")

    return {
        "now_utc": now_dt.isoformat(),
        "prospective_freeze_utc": PROSPECTIVE_FREEZE_UTC,
        "new_observations_recorded": new_obs,
        "historical_reconstructions": reconstructions,
        "total_logged_rows": len(seen_keys),
        "integrity_valid": _verify_hash_chain()["valid"],
    }


def get_progress() -> Dict[str, Any]:
    """Return current prospective tracker state & milestone progress."""
    manifest = init_cohorts(force=False)
    cp = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
    integrity = _verify_hash_chain()
    prosp_count = 0
    recon_count = 0
    if OBS_LOG_PATH.exists():
        for line in OBS_LOG_PATH.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("record_type") == "PROSPECTIVE_OBSERVATION":
                prosp_count += 1
            else:
                recon_count += 1
    return {
        "prospective_freeze_utc": PROSPECTIVE_FREEZE_UTC,
        "first_eligible_1d_candle_close_utc": manifest["first_eligible_1d_candle_close_utc"],
        "cohorts_registered": len(manifest["cohorts"]),
        "prospective_observations": prosp_count,
        "historical_reconstructions": recon_count,
        "last_processed_candle_close_utc": cp.get("last_processed_candle_close_utc"),
        "audit_chain_integrity": integrity,
    }


def compare_cohorts() -> List[Dict[str, Any]]:
    """Compare independent 1,000 USDT cohorts & controls."""
    manifest = init_cohorts(force=False)
    cp = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8"))
    rows = []
    for cid, meta in manifest["cohorts"].items():
        st = cp["cohort_states"][cid]
        eq = float(st["equity_usdt"])
        rows.append(
            {
                "cohort_id": cid,
                "role": meta["role"],
                "config_hash": meta["config_hash"],
                "observations": st["observations_count"],
                "equity_usdt": round(eq, 4),
                "net_return_pct": round((eq / CAPITAL_INITIAL_USDT - 1.0) * 100.0, 4),
                "current_signal": st["current_signal"],
            }
        )
    return rows


def audit_integrity() -> Dict[str, Any]:
    """Verify manifest immutability lock + append-only log SHA-256 chain."""
    spec = build_cohorts_spec()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}
    lock_ok = manifest.get("manifest_lock_hash") == spec["manifest_lock_hash"]
    chain = _verify_hash_chain()
    return {
        "manifest_exists": MANIFEST_PATH.exists(),
        "manifest_lock_intact": lock_ok,
        "hash_chain": chain,
        "prospective_freeze_utc": PROSPECTIVE_FREEZE_UTC,
    }
