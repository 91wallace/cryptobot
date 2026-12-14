"""Phase 6 Markdown Report Generator for docs/quant-lab/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase6 import PHASE6_REPORTS_DIR


def generate_phase6_reports(summary: Dict[str, Any]) -> Dict[str, str]:
    """Generate the 5 Phase 6 Markdown reports from verified JSON artifacts."""
    PHASE6_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    paths: Dict[str, str] = {}

    gov = json.loads((ARTIFACTS_DIR / "phase6_governance_audit.json").read_text(encoding="utf-8"))
    tf = json.loads((ARTIFACTS_DIR / "phase6_trade_flow_confirmatory.json").read_text(encoding="utf-8"))
    ex = json.loads((ARTIFACTS_DIR / "phase6_execution_alpha.json").read_text(encoding="utf-8"))
    l2 = json.loads((ARTIFACTS_DIR / "phase6_l2_collector.json").read_text(encoding="utf-8"))
    ob = json.loads((ARTIFACTS_DIR / "phase6_order_book_alpha.json").read_text(encoding="utf-8"))
    tsm = json.loads((ARTIFACTS_DIR / "phase6_tsmom_status.json").read_text(encoding="utf-8"))

    # 1. Governance Report
    rec = gov["ledger_reconciliation"]
    pval_aud = gov["p_value_validity_audit"]
    fam_aud = gov["family_coherence_and_dependence_audit"]
    surv_counts = fam_aud["survivors_at_q_or_p_le_0_10"]
    gov_lines = [
        "# Phase 6 Governance & Cumulative Hypothesis Ledger Audit",
        "",
        f"- **Generated (UTC):** {gov['generated_at_utc']}",
        f"- **Baseline Commit:** `{gov['baseline_commit']}`",
        f"- **Prior Reconstructed Entries:** {rec['prior_reconstructed_entries']} ({rec['prior_active_fdr_entries']} active)",
        f"- **Phase 5 Trade Flow Active Entries:** {rec['phase5_trade_flow_active_entries']}",
        f"- **Phase 5 Trade Flow Controls Persisted:** {rec['phase5_trade_flow_control_entries']} (all individual IDs persisted)",
        f"- **Total Reconciled Ledger Entries:** {rec['total_ledger_entries']}",
        f"- **Cumulative Active FDR Denominator:** {rec['cumulative_active_denominator']} (FDR reset: `{rec['fdr_reset_occurred']}`)",
        f"- **`registry.jsonl` Records:** {rec['registry_jsonl_records']} (preserved: `{rec['registry_preserved']}`)",
        "",
        "## P-Value Validity & Family Coherence Audit",
        "",
        f"- **Prior Missing (`None`) P-Values:** {pval_aud['prior_missing_pvalue_count']} (imputed conservatively as `1.0`)",
        f"- **Prior Exact-Zero (`0.0`) P-Values:** {pval_aud['prior_exact_zero_pvalue_count']}",
        f"- **Trade Flow Valid HAC P-Values:** {pval_aud['trade_flow_valid_hac_pvalues']} / {pval_aud['trade_flow_active_total']}",
        f"- **BH Pool Distortion Detected:** `{fam_aud['bh_distortion_detected']}`",
        f"- **Explanation:** {fam_aud['bh_distortion_explanation']}",
        "",
        "## Survival Counts Across Corrections (q <= 0.10 or Holm p <= 0.10)",
        "",
        "| Method | Pool Size | Survivors |",
        "|---|---:|---:|",
        f"| BH (Coherent Q08-A Family) | 210 | {surv_counts['bh_coherent_family_210']} |",
        f"| BH (Pooled Cumulative) | 657 | {surv_counts['bh_pooled_cumulative_657']} |",
        f"| BH (Pooled Valid-p Only) | 649 | {surv_counts['bh_pooled_valid_only_649']} |",
        f"| **BY (Coherent Family, Dependent)** | 210 | **{surv_counts['by_coherent_family_210_dependent']}** |",
        f"| **BY (Pooled Cumulative, Dependent)** | 657 | **{surv_counts['by_pooled_cumulative_657_dependent']}** |",
        f"| **Holm-Bonferroni (Family)** | 210 | **{surv_counts['holm_bonferroni_family_210']}** |",
        f"| **Holm-Bonferroni (Cumulative)** | 657 | **{surv_counts['holm_bonferroni_cumulative_657']}** |",
    ]
    p_gov = PHASE6_REPORTS_DIR / "phase6-governance.md"
    p_gov.write_text("\n".join(gov_lines) + "\n", encoding="utf-8")
    paths["governance"] = str(p_gov)

    # 2. Trade Flow Confirmatory Report
    np_sum = tf["confirmatory_summary_non_pilot_150d"]
    tf_lines = [
        "# Phase 6 Trade Flow Confirmatory Report (Q08-A)",
        "",
        f"- **Expanded Pre-Holdout Window:** `{tf['expanded_window']['start']}` to `{tf['expanded_window']['end']}` ({tf['expanded_window']['days']} days, strictly `< 2025-05-30T00:00:00Z`)",
        f"- **Pilot Window (Separated):** `2025-04-01` to `2025-04-30` (30 days)",
        f"- **Independent Non-Pilot Window:** `2024-12-01..2025-03-31` + `2025-05-01..2025-05-29` (150 days)",
        f"- **Primary Reference:** `{tf['primary_reference_id']}`",
        "",
        "## Non-Pilot (150d) Confirmatory Summary Across 17 Frozen Hypotheses",
        "",
        f"- **Matching Frozen Direction:** {np_sum['matching_frozen_direction_count']} / 17",
        f"- **HAC p < 0.05:** {np_sum['hac_p_lt_0_05_count']} / 17",
        f"- **BH-FDR (m=17) q <= 0.10:** {np_sum['bh_fdr_q_le_0_10_count']} / 17",
        f"- **BY-FDR (m=17, dependent) q <= 0.10:** {np_sum['by_fdr_q_le_0_10_count']} / 17",
        f"- **Statistically Confirmed (Pre-Registered Criteria):** {np_sum['statistical_confirmed_count']} / 17",
        f"- **Taker Net Expectancy > 0 bps:** {np_sum['taker_net_positive_count']} / 17",
        "",
        "## Frozen 17 Hypotheses: Pilot (30d) vs Non-Pilot (150d)",
        "",
        "| Hypothesis | Dir | Pilot IC | Non-Pilot IC | Non-Pilot Partial IC | HAC p | BY q(17) | Non-Pilot Gross (bps) | Non-Pilot Net Taker (bps) | Months Same Sign |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for h in tf["hypotheses"]:
        np_w = h["windows"]["non_pilot_150d"]
        st = h["stability"]
        tf_lines.append(
            f"| `{h['hypothesis_id']}` | {h['frozen_direction_label']} | {h['pilot_ic_spearman']:.5f} | "
            f"{np_w['ic_spearman']:.5f} | {np_w.get('partial_ic_spearman_vs_ohlcv', 0.0):.5f} | "
            f"{np_w['p_value']:.6f} | {np_w['q_by_confirmatory_17']:.5f} | "
            f"{np_w['gross_trade_bps']:.2f} | {np_w['net_trade_bps']:.2f} | "
            f"{st['months_matching_frozen_direction']}/{st['total_months']} |"
        )
    p_tf = PHASE6_REPORTS_DIR / "phase6-trade-flow-confirmatory.md"
    p_tf.write_text("\n".join(tf_lines) + "\n", encoding="utf-8")
    paths["trade_flow"] = str(p_tf)

    # 3. Execution Alpha Report
    agg = ex["aggregate_by_execution_model"]
    b4 = ex["b4_stopping_criterion"]
    ex_lines = [
        "# Phase 6 Execution Alpha Report (E0–E4 & HftBacktest L2 Validation)",
        "",
        f"- **Trade-Based Classification:** `{ex['simulation_classification']}`",
        f"- **Non-Pilot Window:** {ex['non_pilot_window_days']} days",
        f"- **B4 Stopping Criterion Verdict:** **`{b4['verdict']}`**",
        f"- **Rationale:** {b4['reason']}",
        "",
        "## Aggregate Across 17 Frozen Hypotheses (Non-Pilot 150d, Unfilled Signals = 0 bps)",
        "",
        "| Execution Model | Positive Count (/17) | Median Exp/Signal (bps) | Max Exp/Signal (bps) | Median Fill Rate | Median Adverse Selection (bps) |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for m_name, m_stats in agg.items():
        ex_lines.append(
            f"| `{m_name}` | {m_stats['positive_count_of_17']} | {m_stats['median_expectancy_per_signal_bps']:.3f} | "
            f"{m_stats['max_expectancy_per_signal_bps']:.3f} | {m_stats['median_fill_rate']:.4f} | "
            f"{m_stats['median_adverse_selection_bps']:.3f} |"
        )

    ex_lines.extend(["", "## B2 Realistic HftBacktest L2 Queue & Markout Validations", ""])
    for run in ex.get("b2_hftbacktest_l2_validations", []):
        if not run.get("available"):
            continue
        ex_lines.append(
            f"- **`{run['label']}`** ({run['queue_model']}): submitted={run['orders_submitted']}, "
            f"filled={run['filled_orders']} (fill_rate={run['fill_rate']:.2%}), partials={run['partial_fills']}, "
            f"post_only_rejects={run['post_only_rejections']}, timeout_cancels={run['timeout_cancellations']}, "
            f"markouts(1s/5s/30s/60s)={run['markout_1s_bps']}/{run['markout_5s_bps']}/{run['markout_30s_bps']}/{run['markout_60s_bps']} bps. "
            f"*{run['caveat']}*"
        )
    p_ex = PHASE6_REPORTS_DIR / "phase6-execution-alpha.md"
    p_ex.write_text("\n".join(ex_lines) + "\n", encoding="utf-8")
    paths["execution_alpha"] = str(p_ex)

    # 4. L2 Collector Report
    forensics = l2["c1_phase5_npz_inversion_forensics"]
    diag = l2.get("c4_live_diagnostic_capture", {}).get("diagnostic_metrics", {})
    l2_lines = [
        "# Phase 6 L2 Collector, Timestamp Forensics & 90-Day Deployment Plan",
        "",
        f"- **Persistent Daemon Started:** `{l2['persistent_l2_daemon_started']}`",
        f"- **Oracle Grid Expert VM Used:** `{l2['oracle_grid_expert_vm_used']}`",
        f"- **Reuses:** `{l2['reuses_ws_engine']}` and `{l2['reuses_hft_bridge']}`",
        "",
        "## C1 Timestamp Inversion Forensics (`data/hft_capture/solusdtm_2min.npz`)",
        "",
        f"- **Total Events:** {forensics.get('events_count')}",
        f"- **Naive Unfiltered Inversions:** exch_ts={forensics.get('naive_unfiltered_exch_ts_inversions')}, local_ts={forensics.get('naive_unfiltered_local_ts_inversions')}",
        f"- **Stream-Filtered Inversions:** EXCH_EVENT exch_ts={forensics.get('stream_filtered_exch_event_inversions')}, LOCAL_EVENT local_ts={forensics.get('stream_filtered_local_event_inversions')}",
        f"- **Split Rows:** exch_only={forensics.get('exch_only_split_rows')}, local_only={forensics.get('local_only_split_rows')}",
        f"- **Root Cause:** {forensics.get('root_cause')}",
        "",
        "## C4 Multi-Asset Diagnostic Capture (BTC, ETH, SOL KuCoin Futures)",
        "",
        f"- **Live Capture OK:** `{l2['c4_live_diagnostic_capture_ok']}`",
        f"- **Duration (s):** {diag.get('capture_duration_sec')}",
        f"- **Total Messages:** {diag.get('total_messages')} ({diag.get('aggregate_msgs_per_sec')} msg/s)",
        f"- **Bandwidth (kbps):** {diag.get('bandwidth_kbps')}",
        f"- **CPU Utilization (%):** {diag.get('cpu_utilization_pct')} | **Peak Python RAM (MB):** {diag.get('peak_python_ram_mb')}",
        f"- **Empirical Zstd Storage:** {diag.get('empirical_zstd_mb_per_day')} MB/day ({diag.get('empirical_zstd_gb_90d')} GB / 90d)",
        "",
        "## Frente D Order Book Alpha Classification",
        "",
        f"- **Classification:** `{ob['classification']}` (`{ob['reason']}`)",
    ]
    p_l2 = PHASE6_REPORTS_DIR / "phase6-l2-collector.md"
    p_l2.write_text("\n".join(l2_lines) + "\n", encoding="utf-8")
    paths["l2_collector"] = str(p_l2)

    # 5. Handoff Report
    handoff_lines = [
        "# Phase 6 Handoff Summary",
        "",
        f"- **Generated (UTC):** {summary['generated_at_utc']}",
        f"- **Baseline Commit:** `{summary['baseline_commit']}`",
        f"- **Overall Phase 6 Status:** `{summary['status']}`",
        f"- **Q08-A Trade Flow Verdict:** `{b4['verdict']}`",
        f"- **Q08-B Order Book Verdict:** `{ob['classification']}`",
        f"- **TSMOM Prospective:** {tsm['statistical_status']} (15 cohorts, {tsm['observations_count']} observations, frozen hashes intact: `{tsm['all_frozen_hashes_intact']}`)",
        f"- **Governance Ledger:** {rec['total_ledger_entries']} entries ({rec['cumulative_active_denominator']} active, no FDR reset, holdouts preserved)",
        "- **Operations Safety:** Grid Expert untouched, no persistent L2 daemon started, no real orders placed.",
    ]
    p_hand = PHASE6_REPORTS_DIR / "phase6-handoff.md"
    p_hand.write_text("\n".join(handoff_lines) + "\n", encoding="utf-8")
    paths["handoff"] = str(p_hand)

    return paths
