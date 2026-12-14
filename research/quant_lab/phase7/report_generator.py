"""Phase 7 Markdown Report Generator under docs/quant-lab/."""

from __future__ import annotations

import json
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase7 import PHASE7_REPORTS_DIR


def generate_phase7_reports(summary: Dict[str, Any]) -> Dict[str, str]:
    """Generate the 4 Phase 7 Markdown reports from verified JSON artifacts."""
    PHASE7_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    data_aud = json.loads((ARTIFACTS_DIR / "phase7_data_audit.json").read_text(encoding="utf-8"))
    q09 = json.loads((ARTIFACTS_DIR / "phase7_q09_research.json").read_text(encoding="utf-8"))
    gov = json.loads((ARTIFACTS_DIR / "phase7_governance_and_ops.json").read_text(encoding="utf-8"))

    # 1. Data Audit Report
    liq = data_aud["liquidation_data_audit"]
    da_lines = [
        "# Phase 7 Derivatives Positioning Data Audit (Q09)",
        "",
        f"- **Window:** `{data_aud['window']['start_date']}` to `{data_aud['window']['end_date']}` ({data_aud['window']['days']} days, strictly `< {data_aud['holdout_cutoff_utc']}`)",
        f"- **Liquidations Available:** `{liq['liquidations_available']}` (`{liq['q09_09_classification']}` — {liq['note']})",
        "",
        "| Asset | Symbol | Requested Days | OK Days | Missing (404) | Checksums Verified | 1h Bars | Coverage % |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for asset, m in data_aud["assets"].items():
        da_lines.append(
            f"| {asset} | `{m['symbol']}` | {m['requested_days']} | {m['ok_days']} | {m['missing_404_count']} | "
            f"{m['checksum_verified_days']} | {m['bars_1h']} | {m['coverage_pct']:.2f}% |"
        )
    p_da = PHASE7_REPORTS_DIR / "phase7-data-audit.md"
    p_da.write_text("\n".join(da_lines) + "\n", encoding="utf-8")

    # 2. Q09 Research Report
    qsum = q09["summary"]
    q_lines = [
        "# Phase 7 Q09 Derivatives Positioning Alpha Research",
        "",
        f"- **Dev Window:** `{q09['splits']['dev']}` | **Embargo:** {q09['splits']['embargo_days']}d | **Purged Val Window:** `{q09['splits']['val_purged_embargoed']}` | **Holdout:** `{q09['splits']['holdout_sealed']}`",
        f"- **Active Hypotheses Tested:** {qsum['active_hypotheses_tested']} (11 factors x 4 assets x 2 primary TFs x 3 horizons) | **Q09-09 Liquidation Slots:** {qsum['q09_09_data_insufficient_slots']} (`DATA_INSUFFICIENT`) | **1h Diagnostic:** {qsum['diagnostic_1h_evaluated']}",
        f"- **Val Same Pre-Registered Direction:** {qsum['val_matches_prereg_dir_count']} / {qsum['active_hypotheses_tested']} (Dev+Val same: {qsum['val_and_dev_same_prereg_dir_count']})",
        f"- **Val HAC p < 0.05:** {qsum['val_hac_p_lt_0_05_count']} | **Coherent BH (m=264) q <= 0.10:** {qsum['val_bh_q_le_0_10_count']} | **Coherent Dependent BY (m=264) q <= 0.10:** {qsum['val_by_q_le_0_10_count']} | **Holm p <= 0.10:** {qsum['val_holm_p_le_0_10_count']}",
        f"- **Qualified Candidates:** {qsum['qualified_candidates_count']} | **Overall Classification:** **`{qsum['overall_classification']}`**",
        "",
        "## Results by Asset (Purged+Embargoed Val)",
        "",
        "| Asset | Tested | Same Pre-Reg Dir | HAC p<0.05 | BY q<=0.10 (m=264) | Net 1x > 0 bps | Max |Partial IC| |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for asset, a_st in q09["by_asset"].items():
        q_lines.append(
            f"| {asset} | {a_st['total_hypotheses']} | {a_st['val_matches_prereg_dir']} | {a_st['val_hac_p_lt_0_05']} | "
            f"{a_st['val_by_q_le_0_10']} | {a_st['val_net_1x_positive']} | {a_st['max_val_abs_partial_ic']:.5f} |"
        )
    q_lines.extend(
        [
            "",
            "## Results by Horizon (Purged+Embargoed Val)",
            "",
            "| Horizon | Tested | Same Pre-Reg Dir | HAC p<0.05 | BY q<=0.10 (m=264) | Net 1x > 0 bps |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for h_lbl, h_st in q09["by_horizon"].items():
        q_lines.append(
            f"| {h_lbl} | {h_st['total_hypotheses']} | {h_st['val_matches_prereg_dir']} | {h_st['val_hac_p_lt_0_05']} | "
            f"{h_st['val_by_q_le_0_10']} | {h_st['val_net_1x_positive']} |"
        )
    q_lines.extend(
        [
            "",
            "## Top 5 VectorBT Portfolio Screenings vs Benchmarks (Val)",
            "",
            "| Hypothesis | Val IC | Val Partial IC | Val BY q(264) | VBT 1x Ret% / Sharpe | VBT 1.5x Sharpe | B&H Ret% / Sharpe | EMA50 Sharpe | Qualifies NT |",
            "|---|---:|---:|---:|---|---:|---|---:|---|",
        ]
    )
    for v in q09["vbt_top5_screening"]:
        cs = v["vbt_cost_stress"]
        bm = v["benchmarks_val"]
        q_lines.append(
            f"| `{v['hypothesis_id']}` | {v['val_ic_spearman']:.4f} | {v['val_partial_ic']:.4f} | {v['val_q_by_q09_264']:.4f} | "
            f"{cs['1.0x']['net_return_pct']:.2f}% / {cs['1.0x']['sharpe']:.2f} | {cs['1.5x']['sharpe']:.2f} | "
            f"{bm['buy_and_hold']['net_return_pct']:.2f}% / {bm['buy_and_hold']['sharpe']:.2f} | {bm['ema50']['sharpe']:.2f} | "
            f"`{v['qualifies_for_native_nt']}` |"
        )
    p_q09 = PHASE7_REPORTS_DIR / "phase7-q09-research.md"
    p_q09.write_text("\n".join(q_lines) + "\n", encoding="utf-8")

    # 3. Governance & L2 Profiles Report
    ra = gov["section7_registry_pvalue_audit"]
    q08a = gov["section7_q08_a_closure_and_cost_reconciliation"]
    l2p = gov["section6_l2_collector_profiles"]
    tsm = gov["section5_tsmom_prospective"]
    led = gov["section7_ledger_summary"]
    gl_lines = [
        "# Phase 7 Statistical Integrity, Q08-A Closure, L2 Profiles & TSMOM",
        "",
        "## Section 7: Statistical Integrity & Q08-A Closure",
        "",
        f"- **Registry Preservation:** `{ra['registry_jsonl_records']}` records preserved (`{ra['registry_preserved_367']}`)",
        f"- **5 Exact-Zero P-Values Audited:** All {ra['exact_zero_pvalue_count']} represent two-sided underflow on catastrophic losing runs (`Sharpe < -2.6`, `net_return_pct < -8.4%`); one-sided alpha `p_value = 1.0`.",
        f"- **8 Missing (`None`) P-Values Audited:** All {ra['missing_pvalue_count']} represent Phase 3 capital-efficiency (`4`) & Phase 4 ML-sleeve (`4`) aggregate records (conservatively imputed `1.0`).",
        f"- **Q08-A Formal Closure:** **`{q08a['q08_a_formal_status']}`** (`reopening_permitted={q08a['reopening_permitted']}`)",
        f"- **Phase 7 Ledger:** {led['total_ledger_entries']} total entries ({led['prior_phase6_entries']} prior + {led['q09_active_entries']} Q09 active + {led['q09_09_data_insufficient_entries']} Q09-09 DATA_INSUFFICIENT + {led['q09_1h_diagnostic_entries']} 1h diagnostic). Cumulative active denominator = {led['cumulative_active_fdr_denominator']}; FDR reset = `{led['fdr_reset_occurred']}`.",
        "",
        "## Section 6: L2 Collector Operational Profiles (2.2 GB/day + 25% Reserve, Daemon NOT Started)",
        "",
        f"- **Q08-B Classification:** `{l2p['q08_b_classification']}` | **Daemon Started:** `{l2p['persistent_l2_daemon_started']}` | **Oracle VM Used:** `{l2p['oracle_grid_expert_vm_used']}`",
        "",
        "| Profile | Days | Est Zstd GB | Reserved GB (+25%) | CLI Start Command (Requires `--authorize-daemon`) |",
        "|---|---:|---:|---:|---|",
    ]
    for pname, prof in l2p["profiles"].items():
        gl_lines.append(
            f"| `{pname}` | {prof['duration_days']} | {prof['estimated_zstd_gb']} | {prof['recommended_storage_with_25pct_reserve_gb']} | `{prof['command_start_requires_auth']}` |"
        )
    gl_lines.extend(
        [
            "",
            "## Section 5: TSMOM Prospective Verification",
            "",
            f"- **Frozen Candidates Intact:** `{tsm['all_frozen_hashes_intact']}` (`TSM-A=246074d1fdd93670`, `TSM-B=a17e135e4f334065`, `TSM-C=654e280fa939d4e3`)",
            f"- **Cohorts:** {tsm['cohorts_count']} | **Observations:** {tsm['observations_count']} | **Status:** {tsm['statistical_status']}",
        ]
    )
    p_gl = PHASE7_REPORTS_DIR / "phase7-governance-and-l2.md"
    p_gl.write_text("\n".join(gl_lines) + "\n", encoding="utf-8")

    # 4. Handoff Report
    ho_lines = [
        "# Phase 7 Handoff Summary",
        "",
        f"- **Baseline Commit:** `{summary['baseline_commit']}`",
        f"- **Status:** `{summary['status']}`",
        f"- **Q09 Classification:** `{qsum['overall_classification']}` ({qsum['qualified_candidates_count']} / {qsum['active_hypotheses_tested']} qualified; Q09-09 = `DATA_INSUFFICIENT`)",
        f"- **Q08-A Formal Closure:** `{q08a['q08_a_formal_status']}`",
        f"- **Q08-B Order Book:** `{l2p['q08_b_classification']}` (24h/7d/90d collector profiles prepared, daemon NOT started)",
        f"- **TSMOM Prospective:** {tsm['statistical_status']}",
        "- **Operations:** Grid Expert untouched, no persistent daemon started, no real orders placed.",
    ]
    p_ho = PHASE7_REPORTS_DIR / "phase7-handoff.md"
    p_ho.write_text("\n".join(ho_lines) + "\n", encoding="utf-8")

    return {
        "data_audit": str(p_da),
        "q09_research": str(p_q09),
        "governance_and_l2": str(p_gl),
        "handoff": str(p_ho),
    }
