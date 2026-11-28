"""Phase 2 Staged Quantitative Research Runner for Apex Dinamics (Stages A..G).

Strict chronological discipline:
- All selection & mechanism evaluation run ONLY on first 70% (Dev 50% + Val 20%).
- Last 30% (historical frozen confirmation period) is NOT touched during Phase 2 selection.
"""

from __future__ import annotations

import json
import sys
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, List

APEX_DIR = Path(__file__).resolve().parent
if str(APEX_DIR) not in sys.path:
    sys.path.insert(0, str(APEX_DIR))

from datasets import fetch_sol_5m_and_funding  # noqa: E402
from engine import ApexConfig, run_apex_backtest, run_event_study  # noqa: E402

RESULTS_DIR = APEX_DIR / "results"
CONFIGS_DIR = APEX_DIR / "configs"

BASE_A1_KW: Dict[str, Any] = dict(
    capital_usdt=1000.0,
    leverage=5.0,
    use_structure_trend=True,
    ker_filtro_ativo=True,
    ker_minimo=0.25,
    ker_periodo=12,
    tipo_ordem="LIMIT_RETESTE",
    post_only=True,
    enforce_post_only=True,
    fill_model="F1_min_penetration",
    intrabar_mode="conservative",
    risk_mode="A1_RISK_CORRECTED",
    risco_por_trade_pct=1.0,
    perda_diaria_max_pct=3.0,
)


def _compact(res: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "config_hash": res["config_hash"],
        "net_return_pct": res["net_return_pct"],
        "max_drawdown_pct": res["max_drawdown_pct"],
        "sharpe": res["sharpe"],
        "sortino": res["sortino"],
        "calmar": res["calmar"],
        "profit_factor": res["profit_factor"],
        "expectancy_usdt": res["expectancy_usdt"],
        "expectancy_r": res["expectancy_r"],
        "payoff": res["payoff"],
        "win_rate_pct": res["win_rate_pct"],
        "trades_total": res["trades_total"],
        "fees_total_usdt": res["fees_total_usdt"],
        "funding_net_usdt": res["funding_net_usdt"],
        "slippage_total_usdt": res["slippage_total_usdt"],
        "maker_entry_ratio_pct": res["maker_entry_ratio_pct"],
        "turnover_mult": res["turnover_mult"],
        "avg_exposure_pct": res["avg_exposure_pct"],
        "avg_effective_leverage": res["avg_effective_leverage"],
        "max_effective_leverage": res["max_effective_leverage"],
        "time_in_market_pct": res["time_in_market_pct"],
        "avg_mae_pct": res["avg_mae_pct"],
        "avg_mfe_pct": res["avg_mfe_pct"],
        "avg_mfe_capture_pct": res["avg_mfe_capture_pct"],
        "avg_giveback_pct": res["avg_giveback_pct"],
        "avg_post_exit_12b_pct": res["avg_post_exit_12b_pct"],
        "fill_rate_pct": res["fill_rate_pct"],
        "avg_time_to_fill_min": res["avg_time_to_fill_min"],
        "avg_entry_dist_from_breakout_pct": res.get("avg_entry_dist_from_breakout_pct"),
        "markout_mean_pct": res["markout_mean_pct"],
        "exits_by_reason": res["exits_by_reason"],
        "long_stats": res["long_stats"],
        "short_stats": res["short_stats"],
        "equal_origin_signal_analysis": res["equal_origin_signal_analysis"],
        "counters": res["counters"],
        "regime_breakdown": res["regime_breakdown"],
    }


def main() -> None:
    t0 = time.time()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    CONFIGS_DIR.mkdir(parents=True, exist_ok=True)

    df, funding_map, ds_rep = fetch_sol_5m_and_funding(days=730, exchange_id="binanceusdm")
    n = len(df)
    i_dev = int(n * 0.50)
    i_val = int(n * 0.70)

    df_dev = df.iloc[:i_dev].copy()
    df_val = df.iloc[i_dev:i_val].copy()
    df_dev_val = df.iloc[:i_val].copy()

    methodology = {
        "historical_holdout_exposed_in_phase1": True,
        "historical_holdout_note": "Phase 1 benchmarks ran across all 24m; Phase 2 strictly excludes the last 30% from all selection/design decisions.",
        "development_period": f"{df_dev['timestamp'].iloc[0]} .. {df_dev['timestamp'].iloc[-1]} ({len(df_dev)} bars, 50%)",
        "validation_period": f"{df_val['timestamp'].iloc[0]} .. {df_val['timestamp'].iloc[-1]} ({len(df_val)} bars, 20%)",
        "frozen_confirmation_period": f"{df['timestamp'].iloc[i_val]} .. {df['timestamp'].iloc[-1]} ({n - i_val} bars, 30%, UNUSED IN PHASE 2)",
        "independent_future_holdout": "Requires forward out-of-sample data collected strictly after checkpoint.",
    }

    # ---------------- STAGE A: Causal Event Study on first 70% ---------------- #
    print("[Stage A] Running Causal Event Study + Block Bootstrap on Dev+Val (70%)...")
    es_res = run_event_study(df_dev_val, ApexConfig(**BASE_A1_KW), seed=42)
    es_no_ker = run_event_study(df_dev_val, ApexConfig(**{**BASE_A1_KW, "ker_filtro_ativo": False}), seed=43)
    es_payload = {
        "methodology": methodology,
        "fimathe_ker_on": es_res,
        "fimathe_ker_off": es_no_ker,
    }
    (RESULTS_DIR / "phase_2_event_study.json").write_text(
        json.dumps(es_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(f"  Total Fimathe signals (KER on): {es_res['total_signals']} (LONG={es_res['long_signals']}, SHORT={es_res['short_signals']})")

    experiments_count = 0

    # ---------------- STAGE B: Entry Mechanisms E0..E5 on Dev (50%) ---------------- #
    print("[Stage B] Evaluating E0..E5 under X1(P90) and X2(2R) common exits on Dev...")
    entry_specs = [
        ("E0_limit_retest", dict(entry_mode="E0_limit_retest")),
        ("E1_market_breakout", dict(entry_mode="E1_market_breakout")),
        ("E2_confirmed_breakout", dict(entry_mode="E2_confirmed_breakout")),
        ("E3_shallow_25", dict(entry_mode="E3_shallow_retest", shallow_retest_frac=0.25)),
        ("E3_shallow_50", dict(entry_mode="E3_shallow_retest", shallow_retest_frac=0.50)),
        ("E4_reclaim_retest", dict(entry_mode="E4_reclaim_retest")),
        ("E5_hybrid_cont", dict(entry_mode="E5_hybrid_continuation", hybrid_passive_bars=2)),
    ]
    stage_b: Dict[str, Any] = {}
    for ename, ekw in entry_specs:
        for ex_lbl, ex_kw in (("X1_P90_pure", dict(exit_policy="P90_pure")), ("X2_struct_2R", dict(exit_policy="X2_structural_fixed_r", target_r_mult=2.0))):
            experiments_count += 1
            cfg = ApexConfig(**{**BASE_A1_KW, **ekw, **ex_kw})
            res = run_apex_backtest(df_dev, cfg, funding_map)
            stage_b[f"{ename}__{ex_lbl}"] = _compact(res)
            print(f"  {ename:22s} | {ex_lbl:12s} -> ret={res['net_return_pct']:+6.2f}% | PF={res['profit_factor']:5.2f} | expR={res['expectancy_r']:+6.3f} | tr={res['trades_total']}")

    # Rank top 2 entries under common structural 2R exit by expectancy_r
    entry_rank = sorted(
        [(ename, ekw, stage_b[f"{ename}__X2_struct_2R"]["expectancy_r"]) for ename, ekw in entry_specs],
        key=lambda x: x[2],
        reverse=True,
    )
    top2_entries = [(entry_rank[0][0], entry_rank[0][1]), (entry_rank[1][0], entry_rank[1][1])]
    if ("E0_limit_retest", dict(entry_mode="E0_limit_retest")) not in top2_entries:
        pass
    print(f"  Top-2 Entries (by 2R expectancy): {[e[0] for e in top2_entries]}")

    # ---------------- STAGE C: Exit Policies X0..X7 on Dev ---------------- #
    print("[Stage C] Evaluating Exit Policies X0..X7 over top Stage B entry & E0 reference...")
    exit_specs = [
        ("X0_P90_hidden", dict(exit_policy="P90_main_hidden_prot")),
        ("X1_P90_pure", dict(exit_policy="P90_pure")),
        ("X2_struct_1R", dict(exit_policy="X2_structural_fixed_r", target_r_mult=1.0)),
        ("X2_struct_1.5R", dict(exit_policy="X2_structural_fixed_r", target_r_mult=1.5)),
        ("X2_struct_2R", dict(exit_policy="X2_structural_fixed_r", target_r_mult=2.0)),
        ("X2_struct_3R", dict(exit_policy="X2_structural_fixed_r", target_r_mult=3.0)),
        ("X3_atr1.5_2R", dict(exit_policy="X3_atr_fixed_r", atr_stop_mult=1.5, target_r_mult=2.0)),
        ("X3_atr2.0_2R", dict(exit_policy="X3_atr_fixed_r", atr_stop_mult=2.0, target_r_mult=2.0)),
        ("X3_atr3.0_1.5R", dict(exit_policy="X3_atr_fixed_r", atr_stop_mult=3.0, target_r_mult=1.5)),
        ("X4_struct_trail", dict(exit_policy="X4_structural_trailing")),
        ("X5_rtrail_1R", dict(exit_policy="X5_r_multiple_trailing", trail_activate_r=1.0, trail_dist_r=1.0)),
        ("X5_atr2_rtrail_1.5R", dict(exit_policy="X5_r_multiple_trailing", use_atr_stop_base=True, atr_stop_mult=2.0, trail_activate_r=1.5, trail_dist_r=1.0)),
        ("X6_chan_proj_0", dict(exit_policy="X6_channel_projection", channel_target_idx=0)),
        ("X6_chan_proj_1", dict(exit_policy="X6_channel_projection", channel_target_idx=1)),
        ("X6_chan_proj_last", dict(exit_policy="X6_channel_projection", channel_target_idx=-1)),
        ("X7_time_stop_24b", dict(exit_policy="X7_time_stop", target_r_mult=2.0, time_stop_bars=24, time_stop_min_r=0.5)),
    ]
    stage_c: Dict[str, Any] = {}
    lead_e_name, lead_e_kw = top2_entries[0]
    for xname, xkw in exit_specs:
        experiments_count += 1
        cfg = ApexConfig(**{**BASE_A1_KW, **lead_e_kw, **xkw})
        res = run_apex_backtest(df_dev, cfg, funding_map)
        stage_c[f"{lead_e_name}__{xname}"] = _compact(res)
        print(f"  {lead_e_name:22s} | {xname:20s} -> ret={res['net_return_pct']:+6.2f}% | PF={res['profit_factor']:5.2f} | payoff={res['payoff']:5.2f} | expR={res['expectancy_r']:+6.3f} | tr={res['trades_total']}")

    # Top 3 exits by expectancy_r
    exit_rank = sorted(
        [(xname, xkw, stage_c[f"{lead_e_name}__{xname}"]["expectancy_r"]) for xname, xkw in exit_specs],
        key=lambda x: x[2],
        reverse=True,
    )
    top3_exits = [(x[0], x[1]) for x in exit_rank[:3]]
    print(f"  Top-3 Exits: {[x[0] for x in top3_exits]}")

    # ---------------- STAGE D: Interaction Top 2 Entries x Top 3 Exits on Dev ---------------- #
    print("[Stage D] Entry x Exit interactions on Dev...")
    stage_d: Dict[str, Any] = {}
    d_candidates: List[tuple[str, Dict[str, Any], float]] = []
    for ename, ekw in top2_entries:
        for xname, xkw in top3_exits:
            key = f"{ename}__{xname}"
            kw = {**BASE_A1_KW, **ekw, **xkw}
            experiments_count += 1
            res = run_apex_backtest(df_dev, ApexConfig(**kw), funding_map)
            stage_d[key] = _compact(res)
            d_candidates.append((key, kw, res["expectancy_r"]))
    d_candidates.sort(key=lambda z: z[2], reverse=True)
    best_d_name, best_d_kw, _ = d_candidates[0]
    print(f"  Best Stage D interaction: {best_d_name}")

    # ---------------- STAGE E: Macro Regime Filters M0..M4 on Dev ---------------- #
    print("[Stage E] Evaluating Macro Filters M0..M4 on Dev...")
    stage_e: Dict[str, Any] = {}
    macro_specs = [
        ("M0_none", dict(macro_filter="M0_none")),
        ("M1_ema200_1h", dict(macro_filter="M1_ema200_1h")),
        ("M2_ema200_4h", dict(macro_filter="M2_ema200_4h")),
        ("M3_ema200_4h_slope", dict(macro_filter="M3_ema200_4h_slope")),
        ("M4_htf_structure_1h", dict(macro_filter="M4_htf_structure_1h")),
    ]
    e_rank: List[tuple[str, Dict[str, Any], float]] = []
    for mname, mkw in macro_specs:
        experiments_count += 1
        kw = {**best_d_kw, **mkw}
        res = run_apex_backtest(df_dev, ApexConfig(**kw), funding_map)
        stage_e[mname] = _compact(res)
        e_rank.append((mname, kw, res["expectancy_r"]))
        print(f"  {mname:22s} -> ret={res['net_return_pct']:+6.2f}% | PF={res['profit_factor']:5.2f} | expR={res['expectancy_r']:+6.3f} | tr={res['trades_total']}")
    e_rank.sort(key=lambda z: z[2], reverse=True)
    best_e_name, best_e_kw, _ = e_rank[0]

    # ---------------- STAGE F: Signal Quality Filters Q0..Q5 on Dev ---------------- #
    print("[Stage F] Evaluating Signal Quality Filters Q0..Q5 isolated on Dev...")
    stage_f: Dict[str, Any] = {}
    qual_specs = [
        ("Q0_original", dict(quality_filter="Q0_original")),
        ("Q1_close_strength", dict(quality_filter="Q1_close_strength")),
        ("Q2_breakout_disp", dict(quality_filter="Q2_breakout_displacement")),
        ("Q3_relative_volume", dict(quality_filter="Q3_relative_volume")),
        ("Q4_economic_channel", dict(quality_filter="Q4_economic_channel")),
        ("Q5_ker_off", dict(ker_filtro_ativo=False)),
        ("Q5_ker_035", dict(ker_filtro_ativo=True, ker_minimo=0.35)),
    ]
    q_rank: List[tuple[str, Dict[str, Any], float]] = []
    for qname, qkw in qual_specs:
        experiments_count += 1
        kw = {**best_e_kw, **qkw}
        res = run_apex_backtest(df_dev, ApexConfig(**kw), funding_map)
        stage_f[qname] = _compact(res)
        q_rank.append((qname, kw, res["expectancy_r"]))
        print(f"  {qname:22s} -> ret={res['net_return_pct']:+6.2f}% | PF={res['profit_factor']:5.2f} | expR={res['expectancy_r']:+6.3f} | tr={res['trades_total']}")
    q_rank.sort(key=lambda z: z[2], reverse=True)
    best_q_name, best_q_kw, _ = q_rank[0]

    staged_payload = {
        "methodology": methodology,
        "experiments_count": experiments_count,
        "stage_b_entry_models": stage_b,
        "stage_c_exit_models": stage_c,
        "stage_d_interactions": stage_d,
        "stage_e_macro": stage_e,
        "stage_f_quality": stage_f,
        "selected_names": {
            "stage_b_top2_entries": [x[0] for x in top2_entries],
            "stage_c_top3_exits": [x[0] for x in top3_exits],
            "stage_d_best": best_d_name,
            "stage_e_best_macro": best_e_name,
            "stage_f_best_quality": best_q_name,
        },
    }
    (RESULTS_DIR / "phase_2_staged_research.json").write_text(
        json.dumps(staged_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # ---------------- STAGE G: Out-of-Sample Val (20%), Walk-Forward & Stress ---------------- #
    print("[Stage G] Running Validation (20%), 4-Window Walk-Forward & Cost/Adverse Stress...")
    candidates_map = {
        "BASE_A1_LITE38": {**BASE_A1_KW, "exit_policy": "P90_pure"},
        "CAND_STAGE_D_NO_MACRO": best_d_kw,
        "CAND_PRIMARY": best_q_kw,
        "CAND_ALT_E": best_e_kw if best_e_kw != best_q_kw else {**best_d_kw, "macro_filter": e_rank[1][0]},
    }

    val_results: Dict[str, Any] = {}
    dev_results: Dict[str, Any] = {}
    wf_results: Dict[str, List[Dict[str, Any]]] = {}

    # 4 chronological windows inside df_dev_val (with 24-bar embargo boundary)
    w_len = len(df_dev_val) // 4
    embargo = 24

    for cname, ckw in candidates_map.items():
        cfg_c = ApexConfig(**ckw)
        dev_results[cname] = _compact(run_apex_backtest(df_dev, cfg_c, funding_map))
        val_results[cname] = _compact(run_apex_backtest(df_val, cfg_c, funding_map))
        wf_list = []
        for wi in range(4):
            s_idx = max(0, wi * w_len + (embargo if wi > 0 else 0))
            e_idx = min(len(df_dev_val), (wi + 1) * w_len)
            sub_df = df_dev_val.iloc[s_idx:e_idx].copy()
            wres = run_apex_backtest(sub_df, cfg_c, funding_map)
            wf_list.append({
                "window": wi + 1,
                "start_utc": str(sub_df["timestamp"].iloc[0]),
                "end_utc": str(sub_df["timestamp"].iloc[-1]),
                "net_return_pct": wres["net_return_pct"],
                "max_drawdown_pct": wres["max_drawdown_pct"],
                "profit_factor": wres["profit_factor"],
                "expectancy_r": wres["expectancy_r"],
                "trades_total": wres["trades_total"],
            })
        wf_results[cname] = wf_list

    # Cost / Slippage / Fill / Adverse / CB Stress on Val (20%) for Primary Candidate & Base
    stress_scenarios = [
        ("baseline", {}),
        ("fees_1.5x", {"maker_fee": 0.0003, "taker_fee": 0.0009}),
        ("fees_2.0x", {"maker_fee": 0.0004, "taker_fee": 0.0012}),
        ("slip_2.0x", {"slippage": 0.0002}),
        ("slip_3.0x", {"slippage": 0.0003}),
        ("fill_F2_conservative", {"fill_model": "F2_conservative_vol_prob"}),
        ("adverse_sel_stress_0.5", {"adverse_selection_stress_prob": 0.50}),
        ("cb_none_counterfactual", {"cb_mode": "none_counterfactual"}),
        ("cb_daily_limit_only", {"cb_mode": "daily_limit_only"}),
    ]
    stress_out: Dict[str, Any] = {}
    for target_name in ("CAND_PRIMARY", "CAND_STAGE_D_NO_MACRO", "BASE_A1_LITE38"):
        t_kw = candidates_map[target_name]
        stress_out[target_name] = {}
        for s_lbl, skw in stress_scenarios:
            res_s = run_apex_backtest(df_dev_val, ApexConfig(**{**t_kw, **skw}), funding_map)
            stress_out[target_name][s_lbl] = {
                "net_return_pct": res_s["net_return_pct"],
                "max_drawdown_pct": res_s["max_drawdown_pct"],
                "profit_factor": res_s["profit_factor"],
                "expectancy_r": res_s["expectancy_r"],
                "trades_total": res_s["trades_total"],
                "fees_total_usdt": res_s["fees_total_usdt"],
            }

    val_payload = {
        "methodology": methodology,
        "dataset_audit_full": ds_rep,
        "development_50pct": dev_results,
        "validation_20pct": val_results,
        "walk_forward_4w_70pct": wf_results,
        "stress_70pct": stress_out,
        "elapsed_sec": round(time.time() - t0, 2),
    }
    (RESULTS_DIR / "phase_2_validation_and_stress.json").write_text(
        json.dumps(val_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    cand_hashes = {k: {"config_hash": ApexConfig(**v).config_hash(), "config": v} for k, v in candidates_map.items()}
    (CONFIGS_DIR / "phase_2_candidates.json").write_text(
        json.dumps(cand_hashes, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(f"\nPHASE_2_COMPLETE in {time.time() - t0:.1f}s | experiments={experiments_count}")
    for cname in candidates_map:
        dv = dev_results[cname]
        vl = val_results[cname]
        print(
            f"  {cname:22s} | DEV ret={dv['net_return_pct']:+6.2f}% PF={dv['profit_factor']:5.2f} expR={dv['expectancy_r']:+6.3f} tr={dv['trades_total']:4d} | "
            f"VAL ret={vl['net_return_pct']:+6.2f}% PF={vl['profit_factor']:5.2f} expR={vl['expectancy_r']:+6.3f} tr={vl['trades_total']:4d}"
        )


if __name__ == "__main__":
    main()
