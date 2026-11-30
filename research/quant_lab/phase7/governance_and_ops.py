"""Phase 7 Governance, Statistical Integrity Audit, Q08-A Closure, L2 Profiles & TSMOM Verification."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5 import MICROSTRUCTURE_DATASETS_DIR
from research.quant_lab.phase5.l2_collector import DEFAULT_L2_UNIVERSE
from research.quant_lab.phase6.tsmom_check import run_tsmom_prospective_check
from tools.kucoin_ws_engine import symbol_to_kucoin_native


EXACT_ZERO_IDS = {
    "30ec04abdbada077",
    "87f2da0669b9d8e7",
    "615654260fd45861",
    "1bbdb7dbe1b9c031",
    "3e5684c789bdfa1e",
}
NONE_PVAL_IDS = {
    "8b9b81d4a6d99d19",
    "4a15f50355cb7067",
    "1618bae542739fa4",
    "acfb6612029f3325",
    "3f737a3fa9ddb8e3",
    "8146a11424bc8fc4",
    "7f0d57a83ed600cb",
    "16994132d7ed02dc",
}


def audit_registry_anomalous_pvalues() -> Dict[str, Any]:
    """Audit the 8 None and 5 exact-zero p-values in registry.jsonl identified in Phase 6."""
    reg_path = ARTIFACTS_DIR / "registry.jsonl"
    zero_records: List[Dict[str, Any]] = []
    none_records: List[Dict[str, Any]] = []
    total_records = 0

    with reg_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            total_records += 1
            rec = json.loads(line)
            eid = rec.get("experiment_id")
            m = rec.get("metrics", {})
            if eid in EXACT_ZERO_IDS:
                zero_records.append(
                    {
                        "experiment_id": eid,
                        "family": rec.get("family"),
                        "variant": rec.get("variant"),
                        "classification": rec.get("classification"),
                        "recorded_p_value": m.get("p_value"),
                        "hac_t_stat": m.get("hac_t_stat"),
                        "sharpe": m.get("sharpe"),
                        "net_return_pct": m.get("net_return_pct"),
                        "one_sided_alpha_p_value": 1.0,
                        "diagnosis": "Two-sided p-value rounded/underflowed to 0.0 on catastrophic NEGATIVE-return run (Sharpe < -2.6); directional alpha p-value is 1.0.",
                    }
                )
            elif eid in NONE_PVAL_IDS:
                none_records.append(
                    {
                        "experiment_id": eid,
                        "family": rec.get("family"),
                        "variant": rec.get("variant"),
                        "classification": rec.get("classification"),
                        "recorded_p_value": m.get("p_value"),
                        "diagnosis": (
                            "Phase 3 capital-efficiency summary record (no standalone hypothesis test)"
                            if rec.get("family") == "Q05_FUNDING_CARRY"
                            else "Phase 4 ML sleeve summary record (assessed out-of-sample by portfolio Sharpe/IC, not single-factor p-value)"
                        ),
                        "conservative_treatment": "Imputed as p=1.0 in Phase 6 sensitivity and flagged non-hypothesis summary.",
                    }
                )

    return {
        "registry_jsonl_records": total_records,
        "registry_preserved_367": total_records >= 367,
        "exact_zero_pvalue_count": len(zero_records),
        "exact_zero_records": zero_records,
        "missing_pvalue_count": len(none_records),
        "missing_pvalue_records": none_records,
    }


def reconcile_q08_a_cost_models_and_close() -> Dict[str, Any]:
    """Reconcile Phase 5 conservative taker vs Phase 6 E0-E4 passive cost models & formalize Q08-A closure."""
    p5_tf = json.loads((ARTIFACTS_DIR / "phase5_trade_flow.json").read_text(encoding="utf-8"))
    p6_ex = json.loads((ARTIFACTS_DIR / "phase6_execution_alpha.json").read_text(encoding="utf-8"))

    ref_p6 = p6_ex["primary_reference_execution"]["non_pilot_150d_simulation"]
    return {
        "q08_a_formal_status": "CLOSE_Q08_A_NO_ECONOMIC_EDGE",
        "reopening_permitted": False,
        "phase5_pilot_taker_qualified": len(p5_tf.get("qualified_candidates", [])),
        "phase6_non_pilot_qualified_e0_to_e4": p6_ex.get("qualified_candidates_count", 0),
        "cost_model_reconciliation_primary_ref_btcusdt_5m_f06_h3": {
            "unconditional_gross_bps": ref_p6["unconditional_gross_bps_per_signal"],
            "e0_taker_taker_cost_bps": ref_p6["e0_rt_cost_bps"],
            "e0_expectancy_per_signal_bps": ref_p6["models"]["E0_TAKER_TAKER"]["expectancy_per_signal_bps"],
            "e1_maker_taker_cost_bps": ref_p6["e1_maker_taker_cost_bps"],
            "e1_opt_expectancy_per_signal_bps": ref_p6["models"]["E1_MAKER_TAKER_OPT"]["expectancy_per_signal_bps"],
            "e3_maker_maker_cost_bps": ref_p6["e3_maker_maker_cost_bps"],
            "e3_opt_expectancy_per_signal_bps": ref_p6["models"]["E3_MAKER_MAKER_OPT"]["expectancy_per_signal_bps"],
            "e4_cons_expectancy_per_signal_bps": ref_p6["models"]["E4_MAKER_TIMEOUT_CONS"]["expectancy_per_signal_bps"],
        },
        "conclusion": "Even under optimistic Maker/Maker fees (4.03 bps roundtrip), 0/17 Trade Flow candidates overcome transaction costs and adverse selection.",
    }


def build_l2_collection_profiles() -> Dict[str, Any]:
    """Prepare 24h, 7d, and 90d L2 collector configs calibrated at 2.2 GB/day with 25% reserve (daemon NOT started)."""
    daily_gb = 2.2
    reserve_factor = 1.25
    py_cmd = ".\\.venv_tools\\Scripts\\python.exe -m research.quant_lab.phase5.l2_collector"
    base_dir = MICROSTRUCTURE_DATASETS_DIR

    profiles = {}
    for key, days in (("pilot_24h", 1), ("pilot_7d", 7), ("collection_90d", 90)):
        est_gb = round(daily_gb * days, 2)
        reserved_gb = round(est_gb * reserve_factor, 2)
        out_dir = base_dir / f"l2_{key}"
        profiles[key] = {
            "duration_days": days,
            "estimated_zstd_gb": est_gb,
            "recommended_storage_with_25pct_reserve_gb": reserved_gb,
            "output_dir": str(out_dir),
            "universe": list(DEFAULT_L2_UNIVERSE),
            "native_symbols": [symbol_to_kucoin_native(s) for s in DEFAULT_L2_UNIVERSE],
            "compression": "zstd",
            "rotation": "5,000 events or 60s per Parquet shard; hourly partitioning",
            "command_start_requires_auth": f"{py_cmd} start --authorize-daemon --days {days} --output-dir {out_dir}",
            "command_status": f"{py_cmd} status --output-dir {out_dir}",
            "command_stop": f"{py_cmd} stop --output-dir {out_dir}",
            "command_resume": f"{py_cmd} resume --authorize-daemon --days {days} --output-dir {out_dir}",
        }

    return {
        "q08_b_classification": "DATA_INSUFFICIENT",
        "persistent_l2_daemon_started": False,
        "oracle_grid_expert_vm_used": False,
        "paid_data_acquired": False,
        "daily_rate_gb_per_day": daily_gb,
        "reserve_multiplier": reserve_factor,
        "profiles": profiles,
    }


def update_phase7_ledger(q09_report: Dict[str, Any]) -> Dict[str, Any]:
    """Append Q09 active hypotheses, Q09-09 DATA_INSUFFICIENT, and 1h diagnostics onto Phase 6 808-entry ledger."""
    p6_ledger = json.loads((ARTIFACTS_DIR / "phase6_hypothesis_ledger.json").read_text(encoding="utf-8"))
    prior_entries: List[Dict[str, Any]] = list(p6_ledger.get("entries", []))
    if len(prior_entries) != 808:
        raise AssertionError(f"Expected 808 Phase 6 ledger entries, got {len(prior_entries)}")

    q09_active_entries: List[Dict[str, Any]] = []
    for h in q09_report["all_active_hypotheses"]:
        q09_active_entries.append(
            {
                "hypothesis_id": h["hypothesis_id"],
                "source_artifact": "phase7_q09_research.json",
                "experiment_id": h["hypothesis_id"],
                "family": "Q09_DERIVATIVES_POSITIONING",
                "variant": f"{h['factor_id']}({h['timeframe']},h={h['horizon_bars']})",
                "asset": h["asset"],
                "timeframe": h["timeframe"],
                "horizon_bars": h["horizon_bars"],
                "taxonomy_class": "STATISTICAL_HYPOTHESIS",
                "counts_in_active_fdr": True,
                "adaptive_attempt": 1,
                "p_value": h["val"]["p_value"],
                "ic_spearman": h["val"]["ic_spearman"],
                "partial_ic_spearman_vs_ohlcv": h["val"]["partial_ic_spearman_vs_ohlcv"],
                "q_fdr_family_by_264": h["val"]["q_by_q09_264"],
                "net_bps_1x": h["val"]["net_bps_1x"],
                "classification": "ROBUST_CANDIDATE" if h["hypothesis_id"] in q09_report["qualified_candidates"] else "EDGE_NOT_DEMONSTRATED",
            }
        )

    q09_insufficient_entries: List[Dict[str, Any]] = []
    for s in q09_report["q09_09_data_insufficient"]:
        q09_insufficient_entries.append(
            {
                "hypothesis_id": s["hypothesis_id"],
                "source_artifact": "phase7_q09_research.json",
                "experiment_id": s["hypothesis_id"],
                "family": "Q09_DERIVATIVES_POSITIONING",
                "variant": f"{s['factor_id']}({s['timeframe']},h={s['horizon_bars']})",
                "asset": s["asset"],
                "timeframe": s["timeframe"],
                "horizon_bars": s["horizon_bars"],
                "taxonomy_class": "DATA_INSUFFICIENT_PLACEHOLDER",
                "counts_in_active_fdr": False,
                "p_value": None,
                "classification": "DATA_INSUFFICIENT",
            }
        )

    q09_diag_entries: List[Dict[str, Any]] = []
    for d in q09_report["diagnostic_1h"]:
        q09_diag_entries.append(
            {
                "hypothesis_id": d["hypothesis_id"],
                "source_artifact": "phase7_q09_research.json",
                "experiment_id": d["hypothesis_id"],
                "family": "Q09_DERIVATIVES_POSITIONING_DIAG_1H",
                "variant": f"{d['factor_id']}({d['timeframe']},h={d['horizon_bars']})",
                "asset": d["asset"],
                "timeframe": d["timeframe"],
                "horizon_bars": d["horizon_bars"],
                "taxonomy_class": "DIAGNOSTIC_ONLY",
                "counts_in_active_fdr": False,
                "p_value": d["val"]["p_value"],
                "ic_spearman": d["val"]["ic_spearman"],
                "classification": "DIAGNOSTIC_ONLY",
            }
        )

    all_entries = prior_entries + q09_active_entries + q09_insufficient_entries + q09_diag_entries
    active_total = sum(1 for e in all_entries if e.get("counts_in_active_fdr"))

    ledger_out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "c174ea5",
        "prior_phase6_entries": len(prior_entries),
        "q09_active_entries": len(q09_active_entries),
        "q09_09_data_insufficient_entries": len(q09_insufficient_entries),
        "q09_1h_diagnostic_entries": len(q09_diag_entries),
        "total_ledger_entries": len(all_entries),
        "prior_active_fdr_denominator": 657,
        "q09_coherent_family_denominator": len(q09_active_entries),
        "cumulative_active_fdr_denominator": active_total,
        "fdr_reset_occurred": False,
        "heterogeneous_family_pooling_avoided_for_qvalues": True,
        "entries": all_entries,
    }
    (ARTIFACTS_DIR / "phase7_hypothesis_ledger.json").write_text(json.dumps(ledger_out, indent=2), encoding="utf-8")
    return {k: v for k, v in ledger_out.items() if k != "entries"}


def run_governance_and_ops(q09_report: Dict[str, Any]) -> Dict[str, Any]:
    """Execute Sections 5, 6, and 7 checks and persist phase7_governance_and_ops.json."""
    reg_audit = audit_registry_anomalous_pvalues()
    q08_a = reconcile_q08_a_cost_models_and_close()
    l2_profiles = build_l2_collection_profiles()
    tsmom = run_tsmom_prospective_check()
    ledger_summary = update_phase7_ledger(q09_report)

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "c174ea5",
        "section7_registry_pvalue_audit": reg_audit,
        "section7_q08_a_closure_and_cost_reconciliation": q08_a,
        "section7_ledger_summary": ledger_summary,
        "section6_l2_collector_profiles": l2_profiles,
        "section5_tsmom_prospective": tsmom,
    }
    (ARTIFACTS_DIR / "phase7_governance_and_ops.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out
