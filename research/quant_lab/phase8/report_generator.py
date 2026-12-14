"""Phase 8 Markdown Report Generator under docs/quant-lab/."""

from __future__ import annotations

import json
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase8 import PHASE8_REPORTS_DIR


def generate_phase8_reports(summary: Dict[str, Any]) -> Dict[str, str]:
    """Generate Phase 8 Markdown reports from verified JSON artifacts."""
    PHASE8_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    da = json.loads((ARTIFACTS_DIR / "phase8_data_audit.json").read_text(encoding="utf-8"))
    q10 = json.loads((ARTIFACTS_DIR / "phase8_q10_research.json").read_text(encoding="utf-8"))
    gov = json.loads((ARTIFACTS_DIR / "phase8_governance_and_ops.json").read_text(encoding="utf-8"))

    # 1. Data Audit
    da_lines = [
        "# Phase 8 Broad-Universe Spot 1D Data Audit (Q10)",
        "",
        f"- **Window:** `{da['window']['start_date']}` to `{da['window']['end_date']}` (strictly `< {da['holdout_cutoff_utc']}`)",
        f"- **Total Valid Symbols:** {da['total_valid_symbols']} (Active: {da['active_symbols_count']}, Delisted/Migrated Controls: {da['delisted_or_migrated_count']})",
        f"- **Universe Sizes Supported:** `{da['universe_sizes_supported']}`",
        f"- **Survivorship Bias Disclosure:** {da['survivorship_bias_disclosure']}",
        "",
        "## Point-in-Time Eligible Asset Counts by Date",
        "",
        "| Date | Eligible Symbols (>= 60d history) |",
        "|---|---:|",
    ]
    for dt_s, cnt in da["pit_eligible_symbols_by_date"].items():
        da_lines.append(f"| `{dt_s}` | {cnt} |")
    p_da = PHASE8_REPORTS_DIR / "phase8-data-audit.md"
    p_da.write_text("\n".join(da_lines) + "\n", encoding="utf-8")

    # 2. Q10 Research Report
    qs = q10["summary"]
    q_lines = [
        "# Phase 8 Q10 Broad-Universe Momentum & Market Breadth Research",
        "",
        f"- **Dev:** `{q10['splits']['dev']}` | **Embargo:** {q10['splits']['embargo_days']}d | **Purged Val:** `{q10['splits']['val_purged_embargoed']}` | **Holdout:** `{q10['splits']['holdout_sealed']}`",
        f"- **Active Hypotheses Tested:** {qs['active_hypotheses_tested']} (`11` strategies x `3` PIT universe sizes `15/30/50` x `2` cadences `W/M`)",
        f"- **Prefix-Invariance Causality:** `all_causal = {q10['causality_prefix_invariance']['all_causal']}`",
        f"- **Val Beat EW-PIT Sharpe:** {qs['val_beat_ew_pit_sharpe_count']} / {qs['active_hypotheses_tested']} | **Val Beat BTC B&H Sharpe:** {qs['val_beat_btc_bh_sharpe_count']} / {qs['active_hypotheses_tested']}",
        f"- **Val Excess BY-FDR (m=66) <= 0.10:** {qs['val_excess_by_q_le_0_10_count']} | **Qualified Candidates:** {qs['qualified_candidates_count']}",
        f"- **Overall Classification:** **`{qs['overall_classification']}`**",
        "",
        "## Subfamily Summary (Purged+Embargoed Val)",
        "",
        "| Subfamily | Best Hypothesis | Dev 1x Sharpe | Val 1.5x Sharpe | Val 1x CAGR% | Val 1x MaxDD% | Beat EW-PIT | Beat BTC B&H | BY Excess<=0.10 |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for fam, fst in q10["by_subfamily"].items():
        q_lines.append(
            f"| `{fam}` | `{fst['best_hypothesis_id']}` | {fst['best_dev_1x_sharpe']:.3f} | "
            f"{fst['best_val_1_5x_sharpe']:.3f} | {fst['best_val_1x_cagr_pct']:.2f}% | "
            f"{fst['best_val_1x_max_dd_pct']:.2f}% | {fst['beat_ew_pit_count']}/{fst['count']} | "
            f"{fst['beat_btc_bh_count']}/{fst['count']} | {fst['by_excess_q_le_0_10_count']} |"
        )
    q_lines.extend(
        [
            "",
            "## Top 10 Hypotheses by Val 1.5x Cost-Stressed Sharpe",
            "",
            "| Hypothesis | Dev 1x Sh | Val 1x Sh | Val 1.5x Sh | Val 2x Sh | Val CAGR% | Val MaxDD% | Turn/yr | BY Excess q(66) | Qualifies |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for r in q10["top_10_val_by_1_5x_sharpe"]:
        q_lines.append(
            f"| `{r['hypothesis_id']}` | {r['dev_1x']['sharpe']:.3f} | {r['val_1x']['sharpe']:.3f} | "
            f"{r['val_1_5x']['sharpe']:.3f} | {r['val_2x']['sharpe']:.3f} | {r['val_1x']['cagr_pct']:.2f}% | "
            f"{r['val_1x']['max_drawdown_pct']:.2f}% | {r['val_1x']['annualized_turnover']:.2f} | "
            f"{r['val_1x']['q_by_excess_66']:.4f} | `{r['qualifies']}` |"
        )
    p_q10 = PHASE8_REPORTS_DIR / "phase8-q10-research.md"
    p_q10.write_text("\n".join(q_lines) + "\n", encoding="utf-8")

    # 3. Handoff
    led = gov["ledger_summary"]
    tsm = gov["tsmom_prospective"]
    ho_lines = [
        "# Phase 8 Handoff Summary",
        "",
        f"- **Baseline Commit:** `{summary['baseline_commit']}`",
        f"- **Status:** `{summary['status']}`",
        f"- **Broad Universe:** {da['total_valid_symbols']} symbols ({da['active_symbols_count']} active + {da['delisted_or_migrated_count']} delisted/migrated controls)",
        f"- **Q10 Classification:** `{qs['overall_classification']}` ({qs['qualified_candidates_count']} / {qs['active_hypotheses_tested']} qualified)",
        f"- **Ledger:** {led['total_ledger_entries']} entries ({led['prior_phase7_entries']} prior + {led['q10_active_entries']} Q10 active + {led['q10_control_entries']} Q10 controls; cumulative active = {led['cumulative_active_fdr_denominator']}; FDR reset = `{led['fdr_reset_occurred']}`)",
        f"- **TSMOM Prospective:** {tsm['statistical_status']} (frozen hashes intact: `{tsm['all_frozen_hashes_intact']}`, cohorts={tsm['cohorts_count']})",
        "- **Operations:** Grid Expert untouched, no persistent L2 daemon started, no real orders placed.",
    ]
    p_ho = PHASE8_REPORTS_DIR / "phase8-handoff.md"
    p_ho.write_text("\n".join(ho_lines) + "\n", encoding="utf-8")

    return {"data_audit": str(p_da), "q10_research": str(p_q10), "handoff": str(p_ho)}
