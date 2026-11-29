"""Phase 6 Frente A: Trade Flow Confirmatory Research (17 Frozen Hypotheses, 6M Pre-Holdout Expansion & Stability)."""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats as scipy_stats

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5 import (
    HOLDOUT_START_UTC,
    MICROSTRUCTURE_CONSERVATIVE_COSTS,
    MICROSTRUCTURE_DATASETS_DIR,
    PILOT_END_DATE,
    PILOT_START_DATE,
    PILOT_SYMBOLS,
)
from research.quant_lab.phase5.trade_flow_pipeline import (
    _process_single_day,
    assert_authorized_date_range,
)
from research.quant_lab.phase5.trade_flow_research import (
    compute_trade_flow_factors,
    resample_1m_trade_flow,
    verify_trade_flow_prefix_invariance,
)
from research.quant_lab.phase6 import (
    EXPANDED_END_DATE,
    EXPANDED_START_DATE,
    PILOT_RANGE,
    POST_PILOT_RANGE,
    PRE_PILOT_RANGE,
    PRE_REGISTERED_CONFIRMATORY_CRITERIA,
    REFERENCE_HYPOTHESIS_ID,
)
from research.quant_lab.phase6.governance_audit import benjamini_yekutieli
from research.quant_lab.stats import benjamini_hochberg, effective_sample_size


def extract_frozen_17_hypotheses() -> List[Dict[str, Any]]:
    """Recover the 17 Trade Flow hypotheses surviving Phase 5 cumulative BH-FDR (<= 0.10) with frozen configs."""
    p5_tf_path = ARTIFACTS_DIR / "phase5_trade_flow.json"
    p5_tf = json.loads(p5_tf_path.read_text(encoding="utf-8"))
    survivors = [h for h in p5_tf.get("all_hypotheses", []) if float(h.get("q_fdr_cumulative", 1.0)) <= 0.10]
    survivors.sort(key=lambda x: float(x.get("p_value", 1.0)))
    if len(survivors) != 17:
        raise AssertionError(f"Expected 17 surviving hypotheses in Phase 5, found {len(survivors)}")

    frozen: List[Dict[str, Any]] = []
    for h in survivors:
        # Direction frozen strictly from Pilot Dev sign (never flipped retrospectively)
        ic_dev = float(h.get("ic_pilot_dev", 0.0))
        frozen_dir_sign = 1.0 if ic_dev >= 0.0 else -1.0
        frozen_dir_label = "CONTINUATION" if frozen_dir_sign > 0 else "REVERSAL"
        frozen.append(
            {
                "hypothesis_id": h["hypothesis_id"],
                "is_primary_reference": h["hypothesis_id"] == REFERENCE_HYPOTHESIS_ID,
                "symbol": h["symbol"],
                "factor_id": h["factor_id"],
                "timeframe": h["timeframe"],
                "horizon_bars": int(h["horizon_bars"]),
                "frozen_direction_sign": frozen_dir_sign,
                "frozen_direction_label": frozen_dir_label,
                "pilot_n_obs": int(h["n_obs"]),
                "pilot_ic_pearson": h["ic_pearson"],
                "pilot_ic_spearman": h["ic_spearman"],
                "pilot_partial_ic_vs_ohlcv": h["partial_ic_spearman_vs_ohlcv"],
                "pilot_hac_t_stat": h["hac_t_stat"],
                "pilot_p_value": h["p_value"],
                "pilot_q_fdr_family": h["q_fdr_family"],
                "pilot_q_fdr_cumulative": h["q_fdr_cumulative"],
                "pilot_gross_trade_bps": h["gross_trade_bps"],
                "pilot_conservative_cost_bps": h["conservative_cost_bps"],
                "pilot_net_trade_bps": h["net_trade_bps"],
                "pilot_turnover_rate": h["turnover_rate"],
                "pilot_ic_dev": h["ic_pilot_dev"],
                "pilot_ic_val": h["ic_pilot_val"],
                "pilot_sign_consistent": h["sign_consistent_dev_val"],
            }
        )
    return frozen


def expand_trade_flow_sample(
    symbols: Tuple[str, ...] = PILOT_SYMBOLS,
    start_date: str = EXPANDED_START_DATE,
    end_date: str = EXPANDED_END_DATE,
    max_workers: int = 2,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Expand Trade Flow 1m dataset cleanly to 6M pre-holdout (2024-12-01..2025-05-29), reusing cached daily files."""
    assert_authorized_date_range(start_date, end_date)
    dates = [d.strftime("%Y-%m-%d") for d in pd.date_range(start_date, end_date, freq="1D")]
    MICROSTRUCTURE_DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    daily_dir = MICROSTRUCTURE_DATASETS_DIR / "daily"

    all_day_metas: Dict[str, List[Dict[str, Any]]] = {sym: [] for sym in symbols}
    jobs = [(sym, d) for sym in symbols for d in dates]
    failed_jobs: List[Dict[str, str]] = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        fut_map = {pool.submit(_process_single_day, sym, d, daily_dir, force_refresh): (sym, d) for sym, d in jobs}
        for fut in as_completed(fut_map):
            sym, d = fut_map[fut]
            try:
                meta = fut.result()
                all_day_metas[sym].append(meta)
            except Exception as exc:
                failed_jobs.append({"symbol": sym, "date": d, "error": str(exc)})

    if failed_jobs:
        raise RuntimeError(f"Failed {len(failed_jobs)} daily downloads: {failed_jobs[:5]}")

    assets_summary: Dict[str, Any] = {}
    tag = f"{start_date.replace('-', '')}_{end_date.replace('-', '')}"
    for sym in symbols:
        day_metas = sorted(all_day_metas[sym], key=lambda m: m["date"])
        frames = [pd.read_parquet(daily_dir / sym / f"{sym}_1m_{m['date']}.parquet") for m in day_metas]
        merged = pd.concat(frames, ignore_index=True).sort_values("timestamp").reset_index(drop=True)
        merged["timestamp"] = pd.to_datetime(merged["timestamp"], utc=True)
        assert merged["timestamp"].max() < pd.Timestamp(HOLDOUT_START_UTC)

        out_path = MICROSTRUCTURE_DATASETS_DIR / f"{sym}_1m_{tag}.parquet"
        merged.to_parquet(out_path, index=False, compression="zstd")
        merged_sha = hashlib.sha256(out_path.read_bytes()).hexdigest()

        assets_summary[sym] = {
            "symbol": sym,
            "days": len(day_metas),
            "parquet_path": str(out_path.relative_to(MICROSTRUCTURE_DATASETS_DIR.parent.parent.parent)),
            "parquet_sha256": merged_sha,
            "parquet_size_mb": round(out_path.stat().st_size / (1024 * 1024), 3),
            "total_1m_bars": int(len(merged)),
            "start_utc": str(merged["timestamp"].iloc[0]),
            "end_utc": str(merged["timestamp"].iloc[-1]),
            "total_agg_trades": int(sum(m["agg_trades"] for m in day_metas)),
            "total_individual_trades": int(sum(m["individual_trades"] for m in day_metas)),
            "checksum_verified_days": int(sum(1 for m in day_metas if m["checksum_verified"])),
            "resumed_from_cache_days": int(sum(1 for m in day_metas if m["resumed_from_cache"])),
            "newly_downloaded_days": int(sum(1 for m in day_metas if not m["resumed_from_cache"])),
            "zero_trade_minutes": int(sum(m["zero_trade_minutes"] for m in day_metas)),
        }

    manifest = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "Binance Vision UM Futures daily aggTrades (https://data.binance.vision)",
        "holdout_cutoff_utc": HOLDOUT_START_UTC,
        "expanded_window": {"start_date": start_date, "end_date": end_date, "days": len(dates)},
        "window_partitioning": {
            "pre_pilot_new": {"start": PRE_PILOT_RANGE[0], "end": PRE_PILOT_RANGE[1], "days": 121},
            "pilot_previously_exposed": {"start": PILOT_RANGE[0], "end": PILOT_RANGE[1], "days": 30},
            "post_pilot_new_pre_holdout": {"start": POST_PILOT_RANGE[0], "end": POST_PILOT_RANGE[1], "days": 29},
            "non_pilot_independent_days": 150,
        },
        "prior_laboratory_exposure_audit": {
            "ohlcv_dev_val_window": "2021-11-29 to 2025-05-29 (exposed in Grid Expert, Apex Dinamics, Fimathe, TSMOM OHLCV discovery)",
            "trade_flow_pilot_window": "2025-04-01 to 2025-04-30 (exposed in Phase 5 Q08-A discovery of 210 hypotheses)",
            "clean_non_pilot_trade_flow_window": "2024-12-01..2025-03-31 + 2025-05-01..2025-05-29 (150 days never inspected at tick/trade-flow resolution)",
            "pilot_separated_from_confirmatory": True,
        },
        "pre_registered_confirmatory_criteria": PRE_REGISTERED_CONFIRMATORY_CRITERIA,
        "assets": assets_summary,
    }
    (ARTIFACTS_DIR / "phase6_trade_flow_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def load_expanded_1m(symbol: str, start_date: str = EXPANDED_START_DATE, end_date: str = EXPANDED_END_DATE) -> pd.DataFrame:
    """Load expanded 6-month 1m Parquet dataset enforcing holdout boundary."""
    assert_authorized_date_range(start_date, end_date)
    tag = f"{start_date.replace('-', '')}_{end_date.replace('-', '')}"
    path = MICROSTRUCTURE_DATASETS_DIR / f"{symbol}_1m_{tag}.parquet"
    if not path.exists():
        raise FileNotFoundError(f"Missing expanded 1m parquet: {path}")
    df = pd.read_parquet(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    assert df["timestamp"].max() < pd.Timestamp(HOLDOUT_START_UTC)
    return df


def _eval_slice(
    sub: pd.DataFrame,
    horizon_bars: int,
    frozen_dir_sign: float,
    roundtrip_cost_frac: float,
    *,
    compute_partial: bool = False,
) -> Dict[str, Any]:
    """Compute Spearman IC, HAC t/p, effective N, directional gross/net bps on a slice without flipping direction."""
    if len(sub) < 60 or sub["f"].std() <= 1e-12:
        return {"n_obs": int(len(sub)), "n_eff": float(len(sub)), "ic_spearman": 0.0, "hac_t_stat": 0.0, "p_value": 1.0}

    f = sub["f"].to_numpy(dtype=np.float64)
    y = sub["y"].to_numpy(dtype=np.float64)
    ic_s = float(scipy_stats.spearmanr(f, y).statistic)
    ic_p = float(scipy_stats.pearsonr(f, y).statistic)
    f_std = (f - np.mean(f)) / max(float(np.std(f)), 1e-12)
    X = sm.add_constant(f_std)
    ols = sm.OLS(y, X).fit(cov_type="HAC", cov_kwds={"maxlags": max(horizon_bars, 4)})
    hac_t = float(ols.tvalues[1]) if len(ols.tvalues) > 1 else 0.0
    p_val = float(ols.pvalues[1]) if len(ols.pvalues) > 1 else 1.0
    if not np.isfinite(p_val):
        p_val = 1.0

    # Non-overlapping step sampling with FROZEN direction sign
    step = max(1, horizon_bars)
    non_ov = sub.iloc[::step]
    n_eff_y = effective_sample_size(y, max_lag=max(horizon_bars * 2, 8))
    med_f = float(sub["f"].median())
    sig_bin = np.where(non_ov["f"].to_numpy() > med_f, frozen_dir_sign, -frozen_dir_sign)
    turnover = float(np.mean(np.abs(np.diff(sig_bin, prepend=0.0)) > 0))
    gross_bps = float(np.mean(sig_bin * non_ov["y"].to_numpy(dtype=np.float64)) * 10_000.0)
    net_bps = gross_bps - (turnover * roundtrip_cost_frac * 10_000.0)
    matches_frozen_dir = (ic_s * frozen_dir_sign) > 0.0

    out: Dict[str, Any] = {
        "n_obs": int(len(sub)),
        "n_eff": round(float(n_eff_y), 1),
        "ic_pearson": round(ic_p, 5),
        "ic_spearman": round(ic_s, 5),
        "hac_t_stat": round(hac_t, 4),
        "p_value": round(p_val, 6),
        "matches_frozen_direction": bool(matches_frozen_dir),
        "observed_regime": "CONTINUATION" if ic_s > 0 else ("REVERSAL" if ic_s < 0 else "NEUTRAL"),
        "gross_trade_bps": round(gross_bps, 3),
        "net_trade_bps": round(net_bps, 3),
        "turnover_rate": round(turnover, 4),
    }

    if compute_partial:
        ctrl_cols = ["C01_PAST_RET", "C02_VOL_Z", "C03_REALIZED_VOL", "C04_MOMENTUM"]
        Xc = sm.add_constant(sub[ctrl_cols].to_numpy(dtype=np.float64))
        y_res = sm.OLS(y, Xc).fit().resid
        f_res = sm.OLS(f_std, Xc).fit().resid
        partial_ic_s = (
            float(scipy_stats.spearmanr(f_res, y_res).statistic)
            if np.std(f_res) > 1e-12 and np.std(y_res) > 1e-12
            else 0.0
        )
        r2_ctrl = float(sm.OLS(y, Xc).fit().rsquared)
        r2_both = float(sm.OLS(y, np.column_stack([Xc, f_std])).fit().rsquared)
        out["partial_ic_spearman_vs_ohlcv"] = round(partial_ic_s, 5)
        out["delta_r2_vs_ohlcv"] = round(max(0.0, r2_both - r2_ctrl), 6)
    return out


def run_trade_flow_confirmatory(ensure_expanded_data: bool = True) -> Dict[str, Any]:
    """Execute Frente A confirmatory research on the 17 frozen Trade Flow hypotheses across 6M pre-holdout data."""
    frozen_17 = extract_frozen_17_hypotheses()
    manifest = None
    if ensure_expanded_data:
        manifest = expand_trade_flow_sample()
    else:
        m_path = ARTIFACTS_DIR / "phase6_trade_flow_manifest.json"
        if m_path.exists():
            manifest = json.loads(m_path.read_text(encoding="utf-8"))

    # Pre-load & compute causal factors for all (symbol, timeframe) across 6 months
    required_tfs = sorted({h["timeframe"] for h in frozen_17})
    cache: Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]] = {}
    causality_checks: Dict[str, Any] = {}

    for sym in PILOT_SYMBOLS:
        df_1m = load_expanded_1m(sym)
        for tf in required_tfs:
            df_tf = resample_1m_trade_flow(df_1m, tf)
            if tf == "5m":
                causality_checks[f"{sym}_{tf}_6m"] = verify_trade_flow_prefix_invariance(df_tf, cutoff_idx=500)
            factors_df, controls_df = compute_trade_flow_factors(df_tf, seed=42)
            cache[(sym, tf)] = (df_tf, factors_df, controls_df)

    pilot_start_ts = pd.Timestamp(f"{PILOT_START_DATE}T00:00:00Z")
    pilot_end_ts = pd.Timestamp(f"{PILOT_END_DATE}T23:59:59Z")

    confirmatory_results: List[Dict[str, Any]] = []
    non_pilot_pvals: List[float] = []

    for hspec in frozen_17:
        sym = hspec["symbol"]
        tf = hspec["timeframe"]
        fid = hspec["factor_id"]
        horizon = int(hspec["horizon_bars"])
        dir_sign = float(hspec["frozen_direction_sign"])

        df_tf, factors_df, controls_df = cache[(sym, tf)]
        costs = MICROSTRUCTURE_CONSERVATIVE_COSTS[sym]
        one_way_cost = costs["taker_fee"] + costs["half_spread"] + costs["slippage"]
        bars_per_8h = {"1m": 480.0, "5m": 96.0, "15m": 32.0, "1h": 8.0}[tf]
        rt_cost = 2.0 * one_way_cost + costs["funding_per_8h"] * (float(horizon) / bars_per_8h)

        fwd_ret = np.log(df_tf["close"].shift(-horizon) / df_tf["open"].shift(-1))
        ts = pd.to_datetime(df_tf["timestamp"], utc=True)
        large_share = (df_tf["large_buy_vol"] + df_tf["large_sell_vol"]) / df_tf["volume"].replace(0.0, np.nan)

        joined = pd.concat(
            [
                ts.rename("ts"),
                factors_df[fid].rename("f"),
                fwd_ret.rename("y"),
                large_share.fillna(0.0).rename("large_share"),
                controls_df[["C01_PAST_RET", "C02_VOL_Z", "C03_REALIZED_VOL", "C04_MOMENTUM"]],
            ],
            axis=1,
        ).dropna()

        is_pilot = (joined["ts"] >= pilot_start_ts) & (joined["ts"] <= pilot_end_ts)
        sub_pre_pilot = joined[joined["ts"] < pilot_start_ts]
        sub_pilot = joined[is_pilot]
        sub_post_pilot = joined[joined["ts"] > pilot_end_ts]
        sub_non_pilot = joined[~is_pilot]

        res_pre = _eval_slice(sub_pre_pilot, horizon, dir_sign, rt_cost, compute_partial=False)
        res_pilot = _eval_slice(sub_pilot, horizon, dir_sign, rt_cost, compute_partial=True)
        res_post = _eval_slice(sub_post_pilot, horizon, dir_sign, rt_cost, compute_partial=False)
        res_non_pilot = _eval_slice(sub_non_pilot, horizon, dir_sign, rt_cost, compute_partial=True)
        res_full = _eval_slice(joined, horizon, dir_sign, rt_cost, compute_partial=True)

        non_pilot_pvals.append(float(res_non_pilot["p_value"]))

        # Monthly IC stability across 6 months
        joined["month"] = joined["ts"].dt.strftime("%Y-%m")
        monthly_breakdown: Dict[str, Any] = {}
        months_matching = 0
        for m_str, m_df in joined.groupby("month", sort=True):
            m_eval = _eval_slice(m_df, horizon, dir_sign, rt_cost, compute_partial=False)
            m_eval["is_pilot_month"] = m_str == "2025-04"
            if m_eval["matches_frozen_direction"]:
                months_matching += 1
            monthly_breakdown[m_str] = m_eval

        # Cross-asset stability on BTC/ETH/SOL with frozen direction
        cross_asset: Dict[str, Any] = {}
        for other_sym in PILOT_SYMBOLS:
            o_df, o_f, o_c = cache[(other_sym, tf)]
            o_fwd = np.log(o_df["close"].shift(-horizon) / o_df["open"].shift(-1))
            o_ts = pd.to_datetime(o_df["timestamp"], utc=True)
            o_joined = pd.concat(
                [o_ts.rename("ts"), o_f[fid].rename("f"), o_fwd.rename("y"), o_c[["C01_PAST_RET", "C02_VOL_Z", "C03_REALIZED_VOL", "C04_MOMENTUM"]]],
                axis=1,
            ).dropna()
            o_non_pilot = o_joined[(o_joined["ts"] < pilot_start_ts) | (o_joined["ts"] > pilot_end_ts)]
            o_costs = MICROSTRUCTURE_CONSERVATIVE_COSTS[other_sym]
            o_rt = 2.0 * (o_costs["taker_fee"] + o_costs["half_spread"] + o_costs["slippage"]) + o_costs["funding_per_8h"] * (float(horizon) / bars_per_8h)
            cross_asset[other_sym] = _eval_slice(o_non_pilot, horizon, dir_sign, o_rt, compute_partial=False)

        # Volatility regimes (causal rolling 24-bar realized vol terciles on Non-Pilot)
        vol_q = sub_non_pilot["C03_REALIZED_VOL"].rolling(288, min_periods=48).rank(pct=True)
        vol_regimes: Dict[str, Any] = {}
        for r_name, mask in [
            ("LOW_VOL", vol_q <= 0.333),
            ("MID_VOL", (vol_q > 0.333) & (vol_q <= 0.667)),
            ("HIGH_VOL", vol_q > 0.667),
        ]:
            vol_regimes[r_name] = _eval_slice(sub_non_pilot[mask.fillna(False)], horizon, dir_sign, rt_cost, compute_partial=False)

        # Time-of-day UTC sessions on Non-Pilot
        hrs = sub_non_pilot["ts"].dt.hour
        tod_regimes: Dict[str, Any] = {}
        for s_name, mask in [
            ("ASIA_00_08", (hrs >= 0) & (hrs < 8)),
            ("EUROPE_08_16", (hrs >= 8) & (hrs < 16)),
            ("US_16_24", (hrs >= 16) & (hrs < 24)),
        ]:
            tod_regimes[s_name] = _eval_slice(sub_non_pilot[mask], horizon, dir_sign, rt_cost, compute_partial=False)

        # Trade size sensitivity (large >= 10k USDT share vs causal rolling median)
        ls_med = sub_non_pilot["large_share"].rolling(288, min_periods=48).median()
        size_regimes = {
            "HIGH_LARGE_TRADE_SHARE": _eval_slice(sub_non_pilot[(sub_non_pilot["large_share"] >= ls_med).fillna(False)], horizon, dir_sign, rt_cost, compute_partial=False),
            "LOW_LARGE_TRADE_SHARE": _eval_slice(sub_non_pilot[(sub_non_pilot["large_share"] < ls_med).fillna(False)], horizon, dir_sign, rt_cost, compute_partial=False),
        }

        # Signal decay profile on Non-Pilot: h/2, h, 2h, 4h
        decay_profile: Dict[str, float] = {}
        for d_label, h_step in [("h_half", max(1, horizon // 2)), ("h_target", horizon), ("h_2x", horizon * 2), ("h_4x", horizon * 4)]:
            fy = np.log(df_tf["close"].shift(-h_step) / df_tf["open"].shift(-1))
            d_sub = pd.concat([ts.rename("ts"), factors_df[fid].rename("f"), fy.rename("y")], axis=1).dropna()
            d_sub = d_sub[(d_sub["ts"] < pilot_start_ts) | (d_sub["ts"] > pilot_end_ts)]
            decay_profile[d_label] = round(float(scipy_stats.spearmanr(d_sub["f"], d_sub["y"]).statistic), 5) if len(d_sub) >= 60 else 0.0

        confirmatory_results.append(
            {
                **hspec,
                "conservative_rt_cost_bps": round(rt_cost * 10_000.0, 2),
                "windows": {
                    "pre_pilot_121d": res_pre,
                    "pilot_30d": res_pilot,
                    "post_pilot_29d": res_post,
                    "non_pilot_150d": res_non_pilot,
                    "full_6m_180d": res_full,
                },
                "stability": {
                    "monthly_ic": monthly_breakdown,
                    "months_matching_frozen_direction": months_matching,
                    "total_months": len(monthly_breakdown),
                    "cross_asset_non_pilot": cross_asset,
                    "volatility_regimes_non_pilot": vol_regimes,
                    "time_of_day_utc_non_pilot": tod_regimes,
                    "trade_size_sensitivity_non_pilot": size_regimes,
                    "decay_profile_non_pilot": decay_profile,
                },
            }
        )

    # Apply confirmatory BH-FDR and BY-FDR across the 17 frozen hypotheses on Non-Pilot 150d
    q_bh_np = benjamini_hochberg(non_pilot_pvals)
    q_by_np = benjamini_yekutieli(non_pilot_pvals)
    stat_confirmed_count = 0
    econ_viable_taker_count = 0

    for item, qb, qy in zip(confirmatory_results, q_bh_np, q_by_np):
        np_w = item["windows"]["non_pilot_150d"]
        np_w["q_bh_confirmatory_17"] = round(float(qb), 6)
        np_w["q_by_confirmatory_17"] = round(float(qy), 6)
        stat_ok = (
            bool(np_w.get("matches_frozen_direction"))
            and float(np_w.get("p_value", 1.0)) < 0.05
            and float(qy) <= 0.10
            and abs(float(np_w.get("partial_ic_spearman_vs_ohlcv", 0.0))) >= 0.015
        )
        econ_ok = float(np_w.get("net_trade_bps", -999.0)) > 0.0
        item["non_pilot_statistical_confirmed"] = bool(stat_ok)
        item["non_pilot_taker_economically_viable"] = bool(econ_ok)
        if stat_ok:
            stat_confirmed_count += 1
        if econ_ok:
            econ_viable_taker_count += 1

    ref_item = next((x for x in confirmatory_results if x["is_primary_reference"]), confirmatory_results[0])

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "e5493f7",
        "frozen_hypotheses_count": len(confirmatory_results),
        "primary_reference_id": REFERENCE_HYPOTHESIS_ID,
        "expanded_window": {"start": EXPANDED_START_DATE, "end": EXPANDED_END_DATE, "days": 180},
        "causality_prefix_invariance_6m": causality_checks,
        "confirmatory_summary_non_pilot_150d": {
            "matching_frozen_direction_count": sum(1 for x in confirmatory_results if x["windows"]["non_pilot_150d"]["matches_frozen_direction"]),
            "hac_p_lt_0_05_count": sum(1 for x in confirmatory_results if x["windows"]["non_pilot_150d"]["p_value"] < 0.05),
            "bh_fdr_q_le_0_10_count": sum(1 for x in confirmatory_results if x["windows"]["non_pilot_150d"]["q_bh_confirmatory_17"] <= 0.10),
            "by_fdr_q_le_0_10_count": sum(1 for x in confirmatory_results if x["windows"]["non_pilot_150d"]["q_by_confirmatory_17"] <= 0.10),
            "statistical_confirmed_count": stat_confirmed_count,
            "taker_net_positive_count": econ_viable_taker_count,
        },
        "primary_reference_summary": {
            "hypothesis_id": ref_item["hypothesis_id"],
            "pilot_ic_spearman": ref_item["pilot_ic_spearman"],
            "non_pilot_150d": ref_item["windows"]["non_pilot_150d"],
            "full_6m_180d": ref_item["windows"]["full_6m_180d"],
        },
        "manifest_summary": {
            "assets": {k: {kk: vv for kk, vv in v.items() if kk != "daily_records"} for k, v in (manifest or {}).get("assets", {}).items()}
        } if manifest else {},
        "hypotheses": confirmatory_results,
    }
    (ARTIFACTS_DIR / "phase6_trade_flow_confirmatory.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = run_trade_flow_confirmatory(ensure_expanded_data=True)
    print("Confirmatory Non-Pilot 150d summary:", json.dumps(res["confirmatory_summary_non_pilot_150d"], indent=2))
    print("Primary Reference:", json.dumps(res["primary_reference_summary"], indent=2))
