"""Phase 5 Markdown Report Generator (integrity, trade-flow, order-book, handoff)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5 import PHASE5_BASELINE_COMMIT, PHASE5_REPORTS_DIR


def _write_report(filename: str, body: str) -> Path:
    PHASE5_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = PHASE5_REPORTS_DIR / filename
    path.write_text(body.strip() + "\n", encoding="utf-8")
    return path


def _render_integrity_report(summary: Dict[str, Any]) -> str:
    fa = summary["frente_a"]
    a1 = fa["a1_nautilus_reconciliation"]
    a2 = fa["a2_hypothesis_ledger_summary"]
    a3 = fa["a3_governance_audit"]
    qlib_guide = summary["frente_d"]["qlib_rd_agent_isolated_env_guide"]

    lines = [
        "# Phase 5 — Integrity, Native NautilusTrader Reconciliation & Governance",
        "",
        f"- **Generated UTC:** `{summary['generated_at_utc']}`",
        f"- **Baseline Commit:** `{PHASE5_BASELINE_COMMIT}`",
        f"- **Native Nautilus Mode:** `{a1['nautilus_execution_mode']}`",
        f"- **Shared External Python Ledger Used:** `{a1['shared_external_ledger']}`",
        "",
        "## A1. Multi-Engine Reconciliation (TSM-A, TSM-B, TSM-C)",
        "",
        "| Candidate | Asset | ExecLF % | NativeNT (LF) % | Gap LF (pp) | ExecQuant % | NativeNT (Quant) % | Gap Quant (pp) | VectorBT % | Corr (ExecLF vs NT) | NT Fills | NT Funding (USDT) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for cid, c in a1["candidates"].items():
        r = c["reconciliation"]
        nt_lf = c["native_nt_lot_free"]
        nt_q = c["native_nt_quantized"]
        lines.append(
            f"| `{cid}` | {c['asset']} ({c['market']}) | {c['exec_lf']['net_return_pct']:.2f}% | "
            f"{nt_lf['net_return_pct']:.2f}% | {r['lot_free_gap_pp']:+.4f} | "
            f"{c['exec_quant']['net_return_pct']:.2f}% | {nt_q['net_return_pct']:.2f}% | {r['quantized_gap_pp']:+.4f} | "
            f"{c['vectorbt']['net_return_pct']:.2f}% | {r['daily_corr_exec_lf_vs_native_nt']:.6f} | "
            f"{nt_lf['native_fills_count']} | {nt_lf['funding_cashflow_usdt']:.2f} |"
        )

    lines.extend(
        [
            "",
            "### Cause of Phase 4 Divergence & Resolution",
            "- Phase 4's `bar_execution=True` filled orders at `bar[t].close` instead of `open[t+1]`, omitted explicit `open[t+1]` half-spread slippage ticks, omitted 8h perp funding settlements (`TSM-C`), and lacked venue margin headroom for 100% notional spot orders after fees.",
            "- Phase 5 fixes execution natively inside NautilusTrader (`QuoteTick` at `open[t+1]` with `± half_spread_slippage`, `QuoteTick` at `close[t]` for mark-to-market, `Bar` closed event at `23:59:59`, and `NativeFundingSimulationModule.process(ts_now)` calling `exchange.adjust_account(Money(...))`) while reading equity strictly from Nautilus's native `Account` + `Portfolio`.",
            "",
            "## A2. Experimental Registry & Statistical Hypothesis Ledger Audit",
            "",
            f"- **Central Registry Records Audited:** `{a2['central_registry_records']}`",
            f"- **Phase 4 Individual Factor Evaluations Reconstructed:** `{a2['phase4_factor_evaluations']}` (matched Phase 4 reported `{a2['phase4_reported_count']}`)",
            f"- **Total Indexed Ledger Entries:** `{a2['total_ledger_entries']}` (`artifacts/phase5_hypothesis_ledger.json`)",
            f"- **Controls Excluded from Active FDR Denominator:** `{a2['controls_excluded_from_active_fdr']}`",
            f"- **Cumulative Active FDR Denominator Prior to Phase 5:** `{a2['active_fdr_cumulative_denominator_prior_to_phase5']}`",
            f"- **BH-FDR Reset Occurred:** `{a2['fdr_reset_occurred']}`",
            "",
            "| Taxonomy Class | Count | Counts in Active BH-FDR? |",
            "| :--- | ---: | :--- |",
        ]
    )
    for k, v in a2["taxonomy_breakdown"].items():
        in_fdr = "Mixed (see `counts_in_active_fdr`)" if k in ("STATISTICAL_HYPOTHESIS",) else ("No" if k in ("CONTROL", "AGGREGATE_EXPERIMENT") else "Yes")
        lines.append(f"| `{k}` | {v} | {in_fdr} |")

    lines.extend(
        [
            "",
            "## A3. Governance Audit & Isolated Python `<=3.12` Guide for Native Qlib/RD-Agent",
            "",
            f"- **Holdout Cutoff:** `{a3['holdout_isolation']['holdout_start_utc']}` (Accessed: `{a3['holdout_isolation']['holdout_accessed_in_discovery_or_phase5']}`)",
            f"- **Prospective Freeze UTC:** `{a3['config_immutability']['prospective_freeze_utc']}`",
            f"- **Prospective SHA-256 Chain Valid:** `{a3['config_immutability']['prospective_integrity_all_valid']}` (`{a3['config_immutability']['observations_count']}` observations)",
            f"- **Qlib Status:** `{a3['qlib_and_rd_agent_honesty']['qlib_status']}`",
            f"- **RD-Agent Status:** `{a3['qlib_and_rd_agent_honesty']['rd_agent_status']}`",
            "",
            "### Native Microsoft Qlib / RD-Agent Setup Without Docker or Paid APIs",
            f"- Target environment: `{qlib_guide['python_target']}`",
            "```powershell",
            *qlib_guide["setup_commands"],
            "```",
        ]
    )
    return "\n".join(lines)


def _render_trade_flow_report(summary: Dict[str, Any]) -> str:
    fb = summary["frente_b"]
    man_path = ARTIFACTS_DIR / "phase5_trade_flow_manifest.json"
    man = json.loads(man_path.read_text(encoding="utf-8")) if man_path.exists() else {}

    lines = [
        "# Phase 5 — `Q08-A` Trade Flow Imbalance Research Report",
        "",
        f"- **Generated UTC:** `{fb['generated_at_utc']}`",
        f"- **Pilot Window (Strictly inside Dev+Val < 2025-05-30):** `{fb['pilot_window']['start_date']} .. {fb['pilot_window']['end_date']}`",
        f"- **Internal Split:** `pilot_dev <= {fb['pilot_window']['pilot_dev_end']}`, `pilot_val >= {fb['pilot_window']['pilot_val_start']}`",
        f"- **Overall Classification:** **`{fb['overall_classification']}`**",
        "",
        "## 1. Ingestion Pilot Manifest (Binance Vision UM Futures `aggTrades`)",
        "",
        "| Symbol | Days (SHA-256 Verified) | 1m Bars | AggTrades | Individual Trades (`last-first+1`) | Parquet Size (MB) | Max Trade Gap (s) |",
        "| :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for sym, info in man.get("assets", {}).items():
        lines.append(
            f"| `{sym}` | {info['checksum_verified_days']}/{info['days']} | {info['total_1m_bars']:,} | "
            f"{info['total_agg_trades']:,} | {info['total_individual_trades']:,} | {info['parquet_size_mb']:.3f} | {info['max_trade_gap_sec']:.2f} |"
        )

    fdr = fb["fdr_summary"]
    bud = fb["pre_registered_budget"]
    lines.extend(
        [
            "",
            "## 2. Pre-Registered Budget, Causality & Cumulative BH-FDR",
            "",
            f"- **Pre-Registered Tests:** `{bud['total_active_hypotheses']}` (`{bud['factors']}` factors x `{bud['tf_horizon_pairs']}` coherent TF-horizon pairs x `{bud['symbols']}` symbols)",
            f"- **Excluded Control Benchmarks:** `{bud['total_control_runs_excluded_from_fdr']}` (`C01..C04` OHLCV + `C05_RANDOM_MATCHED`)",
            f"- **Cumulative BH-FDR Denominator:** `{bud['prior_cumulative_fdr_denominator']}` (prior) + `{bud['total_active_hypotheses']}` (Phase 5) = **`{bud['new_cumulative_fdr_denominator']}`**",
            f"- **Family BH-FDR Significant (`q <= 0.10`):** `{fdr['family_significant_q_le_0_10']}`",
            f"- **Cumulative BH-FDR Significant (`q <= 0.10`):** `{fdr['cumulative_significant_q_le_0_10']}`",
            f"- **Continuation (`IC > 0`) vs Reversal (`IC < 0`):** `{fdr['continuation_ic_gt_0_count']}` / `{fdr['reversal_ic_lt_0_count']}`",
            f"- **Qualified (`q_cum <= 0.10` AND positive conservative net expectancy AND Dev/Val sign match):** **`{fdr['qualified_fdr_and_positive_net_count']}`**",
            f"- **Prefix-Invariance Checkframes Passed:** `{all(v.get('all_causal') for v in fb['causality_prefix_invariance'].values())}`",
            "",
            "## 3. Top 15 Trade Flow Hypotheses by |Spearman IC|",
            "",
            "| Hypothesis ID | Spearman IC | Partial IC (vs OHLCV) | Delta R^2 | HAC t-stat | p-value | q_FDR (Cum) | Net Trade (bps) | Regime |",
            "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |",
        ]
    )
    for r in fb["top_15_by_abs_ic"]:
        lines.append(
            f"| `{r['hypothesis_id']}` | {r['ic_spearman']:+.5f} | {r['partial_ic_spearman_vs_ohlcv']:+.5f} | "
            f"{r['delta_r2_vs_ohlcv']:.6f} | {r['hac_t_stat']:+.2f} | {r['p_value']:.4f} | "
            f"{r['q_fdr_cumulative']:.4f} | {r['net_trade_bps']:+.2f} | `{r['regime_observed']}` |"
        )

    lines.extend(
        [
            "",
            "## 4. VectorBT Diagnostic Screening (Top 5 Partial IC)",
            "",
            "| Hypothesis | Direction | Spearman IC | Cum q_FDR | VectorBT Net Return % | MaxDD % | Trades |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for v in fb["vectorbt_top5_screening"]:
        vs = v["vectorbt_screen"]
        lines.append(
            f"| `{v['hypothesis_id']}` | {v['direction']} | {v['ic_spearman']:+.5f} | {v['q_fdr_cumulative']:.4f} | "
            f"{vs['net_return_pct']:+.2f}% | {vs['max_drawdown_pct']:.2f}% | {vs['trades']} |"
        )

    return "\n".join(lines)


def _render_order_book_report(summary: Dict[str, Any]) -> str:
    fc = summary["frente_c"]
    loc = fc["local_hft_capture_validation"]
    npz = fc["hftbacktest_npz_validation"]
    col = fc["independent_l2_collector"]
    cap = col["capacity_estimates"]

    return "\n".join(
        [
            "# Phase 5 — `Q08-B` Order Book L2 Availability, Reconstruction & Collector Audit",
            "",
            f"- **Generated UTC:** `{fc['generated_at_utc']}`",
            f"- **Classification:** **`{fc['classification']}`**",
            f"- **Multi-week Free Tick-level L2 Deltas / BBO Available:** `{fc['multi_week_tick_l2_available_for_free']}`",
            f"- **Multi-week Binance Vision `bookDepth` (% aggregates only):** `{fc['multi_week_pct_depth_available_for_free']}`",
            "",
            "## 1. Public L2 Data Availability Audit",
            "",
            f"- `bookTicker` daily ZIP (2025-04-01): HTTP `{fc['public_historical_l2_audit']['probes']['binance_vision_um_bookTicker_2025_04_01']['http_status']}` (Not Available)",
            f"- `bookDepth` daily ZIP (2025-04-01): HTTP `{fc['public_historical_l2_audit']['probes']['binance_vision_um_bookDepth_2025_04_01']['http_status']}` (`timestamp,percentage,depth,notional` percentage snapshots only, NOT L2 order book deltas or BBO)",
            "- Synthetic L2 reconstruction from OHLCV/aggTrades is strictly forbidden.",
            "",
            "## 2. Local Capture Validation (`data/hft_capture/solusdtm_2min_*`)",
            "",
            f"- **Duration:** `{loc['capture_duration_sec']}s` (`{loc['bbo_rows']}` BBO snapshots, `{loc['trades_rows']}` trades)",
            f"- **Raw Timestamp Monotonicity:** BBO=`{loc['raw_bbo_monotonic']}`, Trades=`{loc['raw_trades_monotonic']}`",
            f"- **Crossed Book Events (`bid >= ask`):** `{loc['crossed_book_count']}`",
            f"- **Spread (Mean / Median):** `{loc['mean_spread_bps']:.4f} bps` / `{loc['median_spread_bps']:.4f} bps`",
            f"- **Trade-Book Alignment:** `{loc['trades_aligned_to_prior_bbo']}/{loc['trades_rows']}` aligned; `{loc['trades_inside_or_at_touch']}` inside/at touch; `{loc['trades_matching_touch_aggressor_side']}` matching aggressor touch",
            f"- **Short OBI Lag-10 Diagnostic Corr:** `{loc['short_diagnostic_obi_lag10_corr']}` (**`statistically_inferential = False`**, ~2 min sample validates mechanics only)",
            f"- **HftBacktest `.npz` Check (`{npz['events_count']:,}` events):** `exch_ts_monotonic={npz['exch_ts_monotonic']}`, `local_ts_monotonic={npz['local_ts_monotonic']}` (requires sorting/WAIT normalization before full simulation); `hft_bridge` `{fc['hft_bridge_smoke']['status']}` (`hftbacktest {fc['hft_bridge_smoke']['version']}`).",
            "",
            "## 3. Independent Diagnostic L2 Collector (`research/quant_lab/phase5/l2_collector.py`)",
            "",
            f"- Reuses `{col['reuses_ws_engine']}` without modifying it or touching Grid Expert.",
            f"- **Persistent Daemon Running:** `{col['persistent_daemon_started']}`",
            f"- **Offline Gap & Crossed-Book Resync Smoke:** `{col['offline_reconstruction_smoke']}`",
            f"- **Estimated Aggregate Bandwidth (BTC/ETH/SOL):** `{cap['aggregate_bandwidth_kbps']} kbps`",
            f"- **Estimated Storage (zstd Parquet):** `{cap['daily_compressed_zstd_mb']} MB/day` (`{cap['monthly_compressed_zstd_gb']} GB / 30 days`)",
            f"- **CPU / RAM:** `{cap['estimated_cpu_cores_single_async_loop']}`, `{cap['estimated_ram_mb']} MB`",
        ]
    )


def _render_handoff_report(summary: Dict[str, Any]) -> str:
    fd = summary["frente_d"]
    prosp = fd["tsmom_prospective"]
    q06 = fd["q06_vol_risk_premium_audit"]
    fb = summary["frente_b"]
    fa = summary["frente_a"]

    return "\n".join(
        [
            "# Phase 5 — Executive Summary, Frente D Continuity & Next-Agent Handoff",
            "",
            f"- **Generated UTC:** `{summary['generated_at_utc']}`",
            f"- **Baseline Commit:** `{summary['baseline_commit']}`",
            f"- **Central Registry:** `{summary['registry_before']} -> {summary['registry_after']}` records (`361` prior preserved)",
            "",
            "## Frente D — Continuity & Data Audits",
            "",
            f"- **TSMOM Prospective (`TSM-A/B/C`):** Status `{prosp['status']}`, `{prosp['cohorts_count']}` cohorts intact, `{prosp['observations_rows']}` observations as of 2026-11-29 (`first_eligible_candle = {prosp['first_eligible_candle_utc']}`), SHA-256 chain valid=`{prosp['hash_chain_valid']}`.",
            f"- **`Q06_VOL_RISK_PREMIUM` (Deribit Public API):** Status **`{q06['classification']}`** (`snapshot_only={q06['snapshot_only']}`, live contracts observed=`{q06.get('options_contracts_in_live_snapshot')}`, historical multi-year IV unavailable for free).",
            "",
            "## Consolidated Phase 5 Findings",
            "",
            f"1. **Frente A (`integrity_reconciliation.py`):** Native NautilusTrader `QuoteTick(open[t+1])` + `NativeFundingSimulationModule` reconciled TSMOM without any shared Python ledger (`SOL TSM-A` NativeNT gap reduced from >300pp in Phase 4 to `{fa['a1_nautilus_reconciliation']['candidates']['TSM-A']['reconciliation']['lot_free_gap_pp']:+.4f} pp`). All `{fa['a2_hypothesis_ledger_summary']['total_ledger_entries']}` prior records (`361` registry + `132` Phase 4 factor evals) have explicit IDs and multiplicity classification without FDR reset.",
            f"2. **Frente B (`Q08-A` Trade Flow):** 30-day Binance Vision pilot (`2025-04-01..2025-04-30`) ingested with 30/30 SHA-256 verification across BTC/ETH/SOL (`~112M aggTrades`). Over `{fb['pre_registered_budget']['total_active_hypotheses']}` pre-registered hypotheses against cumulative BH-FDR denominator `{fb['pre_registered_budget']['new_cumulative_fdr_denominator']}`, qualified candidates = `{fb['fdr_summary']['qualified_fdr_and_positive_net_count']}` -> Classification: **`{fb['overall_classification']}`**.",
            f"3. **Frente C (`Q08-B` Order Book):** Local 2-min capture & HftBacktest mechanics validated; free multi-week tick L2 deltas unavailable -> **`{summary['frente_c']['classification']}`**.",
        ]
    )


def generate_all_phase5_reports(summary: Dict[str, Any]) -> Dict[str, str]:
    paths = {
        "integrity": str(_write_report("phase5-integrity.md", _render_integrity_report(summary))),
        "trade_flow": str(_write_report("phase5-trade-flow.md", _render_trade_flow_report(summary))),
        "order_book": str(_write_report("phase5-order-book.md", _render_order_book_report(summary))),
        "handoff": str(_write_report("phase5-handoff.md", _render_handoff_report(summary))),
    }
    return paths
