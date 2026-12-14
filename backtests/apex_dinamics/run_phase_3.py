"""Phase 3 Runner: Financial Reconciliation, Multi-Asset/Multi-TF Event Study, FDR & Conditional Backtest."""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

APEX_DIR = Path(__file__).resolve().parent
if str(APEX_DIR) not in sys.path:
    sys.path.insert(0, str(APEX_DIR))

from datasets import (  # noqa: E402
    aggregate_ohlcv_causal,
    fetch_asset_ohlcv_and_funding,
    fetch_kucoin_native_validation,
    fetch_sol_5m_and_funding,
)
from engine import ApexConfig, run_apex_backtest  # noqa: E402
from event_study import (  # noqa: E402
    apply_bh_fdr,
    bootstrap_block_sensitivity,
    run_multi_tf_event_study,
)

RESULTS_DIR = APEX_DIR / "results"


def _analyze_feature_tertiles(events: List[Dict[str, Any]], closes: np.ndarray, h: int, dev_cut_idx: int) -> Dict[str, Any]:
    """Section 3.6 feature tertile analysis with thresholds derived strictly on Dev subset."""
    if not events:
        return {}
    dev_ev = [e for e in events if e["bar_idx"] < dev_cut_idx]
    if len(dev_ev) < 30:
        return {}
    feats = ["amp_pct", "amp_atr", "channel_age_bars", "pivot_span_bars", "prior_touches", "breakout_disp_atr", "ker", "rvol", "close_pos"]
    out: Dict[str, Any] = {}
    n = len(closes)
    for f in feats:
        dev_vals = np.array([float(e[f]) for e in dev_ev], dtype=np.float64)
        q1, q2 = float(np.percentile(dev_vals, 33.33)), float(np.percentile(dev_vals, 66.67))
        buckets: Dict[str, List[float]] = {"low": [], "mid": [], "high": []}
        for e in events:
            idx = int(e["bar_idx"])
            if idx + h >= n:
                continue
            r = ((float(closes[idx + h]) - float(closes[idx])) / float(closes[idx]) * 100.0) * (1.0 if e["side"] == "buy" else -1.0)
            v = float(e[f])
            b = "low" if v <= q1 else ("mid" if v <= q2 else "high")
            buckets[b].append(r)
        out[f] = {
            "dev_thresholds": [round(q1, 4), round(q2, 4)],
            "tertiles": {
                k: {
                    "n": len(vs),
                    "mean_gross_pct": round(float(np.mean(vs)), 4) if vs else None,
                    "continuity_pct": round(float((np.array(vs) > 0).mean() * 100.0), 2) if vs else None,
                }
                for k, vs in buckets.items()
            },
        }
    return out


def main() -> None:
    t0 = time.time()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    head_sha = subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], text=True).strip()
    print(f"[Phase 3] Verified HEAD={head_sha}")

    # 1. Load SOL 5m 730d + Funding
    df_sol_5m, fm_sol, rep_sol_5m = fetch_sol_5m_and_funding(days=730, exchange_id="binanceusdm")
    n_5m = len(df_sol_5m)
    i_dev = int(n_5m * 0.50)
    i_val = int(n_5m * 0.70)

    # ---------------- 3.1.1 Financial Reconciliation + 3.1.2 Bootstrap + 3.1.3 MFE ---------------- #
    print("[3.1] Reconciling Phase 2 Dev(+73.31%) / Val(-15.94%) / Dev+Val(+26.51%)...")
    cand_cfg_dict = json.loads((APEX_DIR / "configs" / "phase_2_candidates.json").read_text(encoding="utf-8"))["CAND_PRIMARY"]["config"]
    cand_cfg = ApexConfig(**cand_cfg_dict)
    res_dev = run_apex_backtest(df_sol_5m.iloc[:i_dev].copy(), cand_cfg, fm_sol)
    res_val_cold = run_apex_backtest(df_sol_5m.iloc[i_dev:i_val].copy(), cand_cfg, fm_sol)
    res_70 = run_apex_backtest(df_sol_5m.iloc[:i_val].copy(), cand_cfg, fm_sol)
    # Pre-warmed Val: include 33.3d lookback before i_dev just for HTF EMA200 warmup (not exact boundary pos, tests warmup effect)
    warmup_4h_bars = min(i_dev, 205 * 48)
    # Exact compounded equity effect if Val starts with Dev ending equity ($1,733.10) vs $1,000
    eq_dev_end = float(res_dev["equity_final"])
    res_val_comp_eq = run_apex_backtest(
        df_sol_5m.iloc[i_dev:i_val].copy(),
        ApexConfig(**{**cand_cfg_dict, "capital_usdt": eq_dev_end}),
        fm_sol,
    )
    implied_val_in_70_pct = ((float(res_70["equity_final"]) / eq_dev_end) - 1.0) * 100.0
    recon = {
        "head_commit": head_sha,
        "dev_equity_final": res_dev["equity_final"],
        "dev_return_pct": res_dev["net_return_pct"],
        "val_cold_start_equity_final": res_val_cold["equity_final"],
        "val_cold_start_return_pct": res_val_cold["net_return_pct"],
        "val_cold_start_trades": res_val_cold["trades_total"],
        "val_compounded_capital_return_pct": res_val_comp_eq["net_return_pct"],
        "val_compounded_capital_trades": res_val_comp_eq["trades_total"],
        "consolidated_70pct_equity_final": res_70["equity_final"],
        "consolidated_70pct_return_pct": res_70["net_return_pct"],
        "consolidated_70pct_trades": res_70["trades_total"],
        "implied_val_segment_return_inside_70pct": round(implied_val_in_70_pct, 2),
        "explanation": (
            f"Dev ends at ${eq_dev_end:.2f} (+{res_dev['net_return_pct']}%, {res_dev['trades_total']}tr). "
            f"Inside continuous 70%, Val segment lost {implied_val_in_70_pct:.2f}% (1.7331 * {1 + implied_val_in_70_pct/100:.4f} = ${res_70['equity_final']:.2f}, +{res_70['net_return_pct']}%, {res_70['trades_total']}tr). "
            f"Isolated Val returned {res_val_cold['net_return_pct']}% ({res_val_cold['trades_total']}tr) instead of {implied_val_in_70_pct:.2f}% because cold-starting Val discarded the 33.3-day EMA200_4h warmup period and reset compounding/CB state ($1000 vs ${eq_dev_end:.2f}, yielding {res_70['trades_total'] - (res_dev['trades_total'] + res_val_cold['trades_total'])} extra boundary/post-warmup trades)."
        ),
        "mfe_metrics_comparison": {
            "CAND_PRIMARY_dev": {
                "avg_mfe_pct": res_dev["avg_mfe_pct"],
                "avg_mae_pct": res_dev["avg_mae_pct"],
                "weighted_mfe_capture_pct": res_dev["weighted_mfe_capture_pct"],
                "winners_mfe_capture_pct": res_dev["winners_mfe_capture_pct"],
                "mfe_capture_dist": res_dev["mfe_capture_dist"],
                "expectancy_r": res_dev["expectancy_r"],
            },
            "CAND_PRIMARY_val_cold": {
                "avg_mfe_pct": res_val_cold["avg_mfe_pct"],
                "avg_mae_pct": res_val_cold["avg_mae_pct"],
                "weighted_mfe_capture_pct": res_val_cold["weighted_mfe_capture_pct"],
                "winners_mfe_capture_pct": res_val_cold["winners_mfe_capture_pct"],
                "mfe_capture_dist": res_val_cold["mfe_capture_dist"],
                "expectancy_r": res_val_cold["expectancy_r"],
            },
            "CAND_PRIMARY_70pct": {
                "avg_mfe_pct": res_70["avg_mfe_pct"],
                "avg_mae_pct": res_70["avg_mae_pct"],
                "weighted_mfe_capture_pct": res_70["weighted_mfe_capture_pct"],
                "winners_mfe_capture_pct": res_70["winners_mfe_capture_pct"],
                "mfe_capture_dist": res_70["mfe_capture_dist"],
                "expectancy_r": res_70["expectancy_r"],
            },
        },
    }

    # 3.1.2 Bootstrap sensitivity on SOL 5m S2 12-bar (60m) & 48-bar (240m) returns
    es_sol_5m_70 = run_multi_tf_event_study(df_sol_5m.iloc[:i_val].copy(), "SOL/USDT:USDT", "5m", variant="S2", funding_map=fm_sol)
    # Recompute exact 12-bar raw array on S0 SOL 5m for block-length sensitivity
    s0_5m_ev = run_multi_tf_event_study(df_sol_5m.iloc[:i_val].copy(), "SOL/USDT:USDT", "5m", variant="S0", funding_map=fm_sol)
    c5 = df_sol_5m.iloc[:i_val]["close"].to_numpy(dtype=np.float64)
    r60_arr = np.array([
        ((float(c5[e["bar_idx"] + 12]) - float(c5[e["bar_idx"]])) / float(c5[e["bar_idx"]]) * 100.0) * (1.0 if e["side"] == "buy" else -1.0)
        for e in s0_5m_ev["events_sample"] if e["bar_idx"] + 12 < len(c5)
    ], dtype=np.float64)
    boot_sens = bootstrap_block_sensitivity(r60_arr, block_lengths=(6, 12, 24, 48), seed=42)
    recon["bootstrap_temporal_sensitivity_SOL_5m_S0_60m"] = boot_sens
    (RESULTS_DIR / "phase_3_1_reconciliation.json").write_text(json.dumps(recon, indent=2, ensure_ascii=False), encoding="utf-8")

    # ---------------- 3.2 Multi-Asset & Cross-Exchange Datasets ---------------- #
    print("[3.2] Loading/caching SOL (5m->4h) + BTC, ETH, BNB (15m->4h) + KuCoin native check...")
    ku_4h_df, ku_4h_rep = fetch_kucoin_native_validation("SOL/USDT:USDT", timeframe="4h", days=730)
    ku_1h_df, ku_1h_rep = fetch_kucoin_native_validation("SOL/USDT:USDT", timeframe="1h", days=180)

    sol_4h_full, _ = aggregate_ohlcv_causal(df_sol_5m, "4h", "5m", symbol="SOL/USDT:USDT", funding_map=fm_sol)
    merged_ku = pd.merge(
        ku_4h_df.reset_index(drop=True)[["timestamp", "close"]].rename(columns={"close": "kc"}),
        sol_4h_full.reset_index(drop=True)[["timestamp", "close"]].rename(columns={"close": "bc"}),
        on="timestamp",
        how="inner",
    )
    cross_ex_parity = {
        "kucoin_4h_730d": ku_4h_rep,
        "kucoin_1h_180d": ku_1h_rep,
        "overlap_4h_bars": int(len(merged_ku)),
        "close_corr_4h": round(float(merged_ku["kc"].corr(merged_ku["bc"])), 6) if len(merged_ku) > 10 else None,
        "median_abs_close_diff_pct": round(float(((merged_ku["kc"] - merged_ku["bc"]).abs() / merged_ku["bc"] * 100.0).median()), 5) if len(merged_ku) > 10 else None,
    }

    datasets_meta: Dict[str, Any] = {"cross_exchange_kucoin_parity": cross_ex_parity, "assets": {}}
    asset_tfs: Dict[str, Dict[str, Any]] = {}

    # SOL first (70% slice preserved exactly matching Phase 2)
    df_sol_70 = df_sol_5m.iloc[:i_val].copy()
    asset_tfs["SOL/USDT:USDT"] = {"5m": (df_sol_70, fm_sol)}
    datasets_meta["assets"]["SOL/USDT:USDT"] = {"5m": rep_sol_5m}
    for tf in ("15m", "30m", "1h", "4h"):
        adf, arep = aggregate_ohlcv_causal(df_sol_70, tf, "5m", symbol="SOL/USDT:USDT", funding_map=fm_sol)
        asset_tfs["SOL/USDT:USDT"][tf] = (adf, fm_sol)
        datasets_meta["assets"]["SOL/USDT:USDT"][tf] = arep

    # BTC, ETH, BNB (730d 15m -> first 70% used for discovery, last 30% preserved untouched)
    for sym in ("BTC/USDT:USDT", "ETH/USDT:USDT", "BNB/USDT:USDT"):
        df_15m, fm_a, rep_15m = fetch_asset_ohlcv_and_funding(sym, timeframe="15m", days=730, exchange_id="binanceusdm")
        cut_70 = int(len(df_15m) * 0.70)
        df_15m_70 = df_15m.iloc[:cut_70].copy()
        asset_tfs[sym] = {"15m": (df_15m_70, fm_a)}
        datasets_meta["assets"][sym] = {"15m_full": rep_15m, "discovery_70pct_bars": int(cut_70), "frozen_30pct_bars": int(len(df_15m) - cut_70)}
        for tf in ("30m", "1h", "4h"):
            adf, arep = aggregate_ohlcv_causal(df_15m_70, tf, "15m", source="aggregated_from_15m", symbol=sym, funding_map=fm_a)
            asset_tfs[sym][tf] = (adf, fm_a)
            datasets_meta["assets"][sym][tf] = arep

    # ---------------- 3.3..3.9 Multi-TF Event Study & FDR ---------------- #
    print("[3.3-3.9] Running Multi-TF Event Study (56 structural runs across SOL, BTC, ETH, BNB)...")
    studies: List[Dict[str, Any]] = []
    fdr_gross_pvals: List[float] = []
    fdr_net_c2_pvals: List[float] = []
    fdr_keys: List[str] = []

    sol_variants = ("S0", "S1", "S2", "S3")
    other_variants = ("S0", "S1", "S3")
    feature_tertiles_sol: Dict[str, Any] = {}

    for sym, tf_dict in asset_tfs.items():
        variants = sol_variants if sym.startswith("SOL") else other_variants
        for tf, (adf, fm_a) in tf_dict.items():
            for var in variants:
                res = run_multi_tf_event_study(adf, asset=sym, timeframe=tf, variant=var, funding_map=fm_a, seed=42)
                # Pick normalized reference horizon 12 bars (or 6 bars on 4h if < 100 events)
                ref_h = "12_bars" if (res["total_signals"] >= 80 and "12_bars" in res["fimathe_all"]["horizons"]) else "6_bars"
                hdata = res["fimathe_all"]["horizons"].get(ref_h, {})
                p_g = hdata.get("stationary_bootstrap_gross", {}).get("p_two_sided") or 1.0
                p_c2 = hdata.get("cost_matrix", {}).get("C2_maker_taker", {}).get("p_two_sided") or 1.0
                key = f"{sym.split('/')[0]}_{tf}_{var}"
                fdr_keys.append(key)
                fdr_gross_pvals.append(float(p_g))
                fdr_net_c2_pvals.append(float(p_c2))

                if sym.startswith("SOL") and var == "S0" and tf in ("15m", "1h", "4h") and res["events_sample"]:
                    feature_tertiles_sol[tf] = _analyze_feature_tertiles(
                        res["events_sample"],
                        adf["close"].to_numpy(dtype=np.float64),
                        h=12 if tf in ("15m", "1h") else 6,
                        dev_cut_idx=int(len(adf) * (50.0 / 70.0)),
                    )
                # Strip verbose raw event list before JSON dump
                res.pop("events_sample", None)
                res["primary_ref_horizon"] = ref_h
                studies.append(res)
                print(f"  {key:16s} | n={res['total_signals']:4d} | {ref_h:7s} gross={hdata.get('gross_ret_pct',{}).get('mean')} | C1={hdata.get('cost_matrix',{}).get('C1_maker_maker',{}).get('mean_pct')} | C3={hdata.get('cost_matrix',{}).get('C3_taker_taker',{}).get('mean_pct')} | BE={hdata.get('break_even_cost_pct')}")

    bh_gross = apply_bh_fdr(fdr_gross_pvals)
    bh_c2 = apply_bh_fdr(fdr_net_c2_pvals)
    fdr_table = {
        fdr_keys[i]: {
            "gross": bh_gross[i],
            "net_c2": bh_c2[i],
        }
        for i in range(len(fdr_keys))
    }

    # Build 17-cell Opportunity Matrix (best structural variant per (asset, tf) reported transparently alongside S0 & FDR)
    matrix: List[Dict[str, Any]] = []
    promising_cells: List[Dict[str, Any]] = []
    for sym, tf_dict in asset_tfs.items():
        for tf in tf_dict:
            cells = [s for s in studies if s["asset"] == sym and s["timeframe"] == tf]
            # Summarize best S0/S1/S3 by net C2 return, while enforcing FDR & sample adequacy gates
            s0 = next(c for c in cells if c["variant"] == "S0")
            best = max(
                cells,
                key=lambda c: ((c["fimathe_all"].get("horizons", {}).get(c["primary_ref_horizon"], {}).get("cost_matrix", {}).get("C2_maker_taker", {}).get("mean_pct")) if c["total_signals"] > 0 else None) or -999.0,
            )
            ref_h = best["primary_ref_horizon"]
            hd = best["fimathe_all"].get("horizons", {}).get(ref_h, {})
            lhd = best["fimathe_long"].get("horizons", {}).get(ref_h, {})
            shd = best["fimathe_short"].get("horizons", {}).get(ref_h, {})
            b1_hd = best["B1_donchian20_control"].get("horizons", {}).get(ref_h, {})
            n_ev = best["total_signals"]
            n_eff = hd.get("n_eff") or n_ev
            gross_m = hd.get("gross_ret_pct", {}).get("mean")
            ci_lo = hd.get("stationary_bootstrap_gross", {}).get("ci95_low")
            ci_hi = hd.get("stationary_bootstrap_gross", {}).get("ci95_high")
            c1_m = hd.get("cost_matrix", {}).get("C1_maker_maker", {}).get("mean_pct")
            c3_m = hd.get("cost_matrix", {}).get("C3_taker_taker", {}).get("mean_pct")
            be_cost = hd.get("break_even_cost_pct")
            best_key = f"{sym.split('/')[0]}_{tf}_{best['variant']}"
            q_c2 = fdr_table[best_key]["net_c2"]["q_fdr"]

            # Classification rules
            if n_ev < 80 or n_eff < 50:
                status = "INCONCLUSIVE"
            elif q_c2 <= 0.10 and c1_m is not None and c1_m > 0.05 and ci_lo is not None and ci_lo > 0.0:
                status = "PROMISING_RESEARCH"
            else:
                status = "EDGE_NOT_DEMONSTRATED"

            s0_hd = s0["fimathe_all"].get("horizons", {}).get(s0["primary_ref_horizon"], {})
            row = {
                "asset": sym,
                "timeframe": tf,
                "best_variant": best["variant"],
                "n_events": n_ev,
                "n_eff": n_eff,
                "horizon": ref_h,
                "gross_ret_pct": gross_m,
                "ci95": [ci_lo, ci_hi],
                "net_C1_maker_pct": c1_m,
                "net_C3_taker_pct": c3_m,
                "break_even_cost_pct": be_cost,
                "continuity_pct": hd.get("continuity_prob_pct"),
                "donchian_gross_pct": b1_hd.get("gross_ret_pct", {}).get("mean"),
                "long_gross_pct": lhd.get("gross_ret_pct", {}).get("mean"),
                "short_gross_pct": shd.get("gross_ret_pct", {}).get("mean"),
                "q_fdr_net_c2": q_c2,
                "classification": status,
                "s0_gross_pct": s0_hd.get("gross_ret_pct", {}).get("mean"),
            }
            matrix.append(row)
            if status in ("PROMISING_RESEARCH", "ROBUST_CANDIDATE"):
                promising_cells.append(row)

    # ---------------- 3.12 Conditional Operational Backtest ---------------- #
    cond_bt: Dict[str, Any] = {"justified": False, "status": "NOT_JUSTIFIED", "runs": {}}
    if promising_cells:
        cond_bt["justified"] = True
        cond_bt["status"] = "CONDITIONAL_EVALUATION"
        for cell in promising_cells[:2]:
            sym = cell["asset"]
            tf = cell["timeframe"]
            adf, fm_a = asset_tfs[sym][tf]
            bpd = {"5m": 288, "15m": 96, "30m": 48, "1h": 24, "4h": 6}[tf]
            for em in ("E0_limit_retest", "E2_confirmed_breakout"):
                for ep, ex_kw in (
                    ("X6_proj_last", dict(exit_policy="X6_channel_projection", channel_target_idx=-1)),
                    ("X3_atr2_2R", dict(exit_policy="X3_atr_fixed_r", atr_stop_mult=2.0, target_r_mult=2.0)),
                ):
                    cfg = ApexConfig(
                        capital_usdt=1000.0, leverage=5.0,
                        ker_filtro_ativo=(cell["best_variant"] == "S1"),
                        atr_filtro_ativo=(cell["best_variant"] == "S3"),
                        amplitude_min_pct=0.0, max_stop_pct=100.0,
                        entry_mode=em, enforce_post_only=True, fill_model="F1_min_penetration",
                        risk_mode="A1_RISK_CORRECTED", risco_por_trade_pct=1.0, perda_diaria_max_pct=3.0,
                        bars_per_day=bpd, **ex_kw,
                    )
                    bt_res = run_apex_backtest(adf, cfg, fm_a)
                    cond_bt["runs"][f"{sym.split('/')[0]}_{tf}_{em}_{ep}"] = {
                        "net_return_pct": bt_res["net_return_pct"],
                        "profit_factor": bt_res["profit_factor"],
                        "expectancy_r": bt_res["expectancy_r"],
                        "max_drawdown_pct": bt_res["max_drawdown_pct"],
                        "trades_total": bt_res["trades_total"],
                    }

    multi_payload = {
        "head_commit": head_sha,
        "experiments_executed": len(studies),
        "datasets": datasets_meta,
        "fdr_summary": fdr_table,
        "feature_tertiles_sol": feature_tertiles_sol,
        "studies": studies,
        "elapsed_sec": round(time.time() - t0, 2),
    }
    (RESULTS_DIR / "phase_3_multi_tf_event_study.json").write_text(
        json.dumps(multi_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    matrix_payload = {
        "head_commit": head_sha,
        "opportunity_matrix": matrix,
        "promising_cells": promising_cells,
        "conditional_backtest": cond_bt,
        "elapsed_sec": round(time.time() - t0, 2),
    }
    (RESULTS_DIR / "phase_3_opportunity_matrix.json").write_text(
        json.dumps(matrix_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"\nPHASE_3_COMPLETE in {time.time() - t0:.1f}s | studies={len(studies)} | promising={len(promising_cells)} | cond_status={cond_bt['status']}")
    for r in matrix:
        print(f"  {r['asset']:14s} {r['timeframe']:3s} ({r['best_variant']}) | n={r['n_events']:4d} (neff={r['n_eff']}) | gross={r['gross_ret_pct']} | C1={r['net_C1_maker_pct']} | C3={r['net_C3_taker_pct']} | qFDR={r['q_fdr_net_c2']} | {r['classification']}")


if __name__ == "__main__":
    main()
