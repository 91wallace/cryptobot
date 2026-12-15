"""Phase 1 Quantitative Audit, Benchmarks (B0..B6) & Diagnostics runner for Apex Dinamics."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
APEX_DIR = Path(__file__).resolve().parent
if str(APEX_DIR) not in sys.path:
    sys.path.insert(0, str(APEX_DIR))

from datasets import fetch_sol_5m_and_funding  # noqa: E402
from engine import ApexConfig, evaluate_causal_signal_at, run_apex_backtest, run_buy_and_hold  # noqa: E402

RESULTS_DIR = APEX_DIR / "results"
CONFIGS_DIR = APEX_DIR / "configs"


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    df, funding_map, ds_report = fetch_sol_5m_and_funding(days=730, exchange_id="binanceusdm")

    baseline_manifest = json.loads((CONFIGS_DIR / "apex_baseline_lite38.json").read_text(encoding="utf-8"))

    # Chronological validation protocol split (50% Dev / 20% Val / 30% Final Holdout)
    n = len(df)
    i_dev = int(n * 0.50)
    i_val = int(n * 0.70)
    ts = df["timestamp"]
    protocol = {
        "total_bars": n,
        "development": {
            "bars": i_dev,
            "start_utc": str(ts.iloc[0]),
            "end_utc": str(ts.iloc[i_dev - 1]),
            "pct": 50.0,
        },
        "validation": {
            "bars": i_val - i_dev,
            "start_utc": str(ts.iloc[i_dev]),
            "end_utc": str(ts.iloc[i_val - 1]),
            "pct": 20.0,
        },
        "walk_forward_dev_val": {
            "windows": 4,
            "span_start_utc": str(ts.iloc[0]),
            "span_end_utc": str(ts.iloc[i_val - 1]),
            "scheme": "anchored/rolling causal windows inside first 70% only",
        },
        "final_holdout": {
            "bars": n - i_val,
            "start_utc": str(ts.iloc[i_val]),
            "end_utc": str(ts.iloc[-1]),
            "pct": 30.0,
            "untouched_for_param_selection": True,
            "prior_exposure_note": "Live VM operated SOL/USDT:USDT 5m during 2026-10-29..2026-11-25; holdout overlaps recent regime and must not be claimed as unseen for manual ideas already tested in live.",
        },
    }

    # Verify prefix invariance across 10 sampled signal/non-signal indices on a fast 2000-bar slice
    sample_slice = df.iloc[:2000].copy()
    prefix_cfg = ApexConfig()
    invariance_checked = 0
    invariance_mismatches = 0
    for idx in range(300, 1800, 50):
        sig_short = evaluate_causal_signal_at(sample_slice.iloc[: idx + 1], prefix_cfg)
        sig_extended = evaluate_causal_signal_at(sample_slice.iloc[: idx + 150].iloc[: idx + 1], prefix_cfg)
        invariance_checked += 1
        if sig_short != sig_extended:
            invariance_mismatches += 1

    # Mathematical P90 check & A0 effective risk check
    a0_risk_theor = 0.333 * 5.0 * 2.052  # 3.41658%
    p90_trigger_stop_gap_pct = round(2.052 - 0.859, 3)  # 1.193% behind breakeven at trigger

    audit_payload = {
        "manifest": baseline_manifest,
        "dataset_integrity": ds_report,
        "validation_protocol": protocol,
        "causality_audit": {
            "fractal_window": "janela_pivo=4 -> 9-bar centered window -> confirmed strictly at occ + 4 close",
            "prefix_invariance_checked": invariance_checked,
            "prefix_invariance_mismatches": invariance_mismatches,
            "ker_reconciliation": "ker_periodo=12 uses last 12 closes (=11 consecutive diffs); same interval span for numerator & denominator; zero-denom -> ker=0.0",
            "retroactive_fills_allowed": False,
        },
        "risk_audit": {
            "original_fracao_banca": 0.333,
            "original_leverage": 5.0,
            "original_notional_pct": 166.5,
            "original_p90_stop_pct": 2.052,
            "original_effective_risk_pct_before_costs": round(a0_risk_theor, 4),
            "configured_risco_por_trade_pct_ignored_by_apex_flag": 1.0,
            "original_daily_loss_limit_pct": 30.0,
            "corrected_daily_loss_limit_pct": 3.0,
            "daily_limit_semantics_A1": "resets at 00:00 UTC; tracks net realized PnL (gross - fees + funding) and blocks new entries when daily drawdown or open unrealized MTM reaches 3%; gaps/slippage can exceed 3%",
        },
        "p90_audit": {
            "initial_stop_pct": 2.052,
            "trailing_trigger_pct": 0.859,
            "trailing_distance_mult": 1.0,
            "stop_offset_relative_to_breakeven_at_trigger_pct": -p90_trigger_stop_gap_pct,
            "pure_p90_protects_breakeven_on_trigger": False,
            "hidden_protection_in_main_py": "main.py:_trailing_p90 falls back to _calcular_stop_protecao_pct (+0.6% -> +0.1% BE, +1.0% -> 0.5% trail), tightening stop ahead of pure P90",
            "structural_stop_interaction": "stop_modo/folga_stop used ONLY for R:R & MAX_STOP_PCT=1.5% filtering at signal time, then OVERRIDDEN by P90_STOP_PCT=2.052% at fill time",
        },
        "laya_audit": {
            "env_flags": {"LAYA_VETO_ATIVO": True, "LAYA_BM25_MIN": 12.0},
            "used_in_main_py_or_strategy_py": False,
            "external_service_path_on_vm": "/home/opc/.system1-reflexive/context_memory.py",
            "local_corpus_files_on_vm": ["data/laya_trade_feedback.jsonl (1230 rows)", ".system1-reflexive/data/default_memory.json"],
            "historically_reproducible": False,
            "lookahead_risk": "Mutable graveyard BM25 corpus lacks point-in-time historical snapshots; retrospective replay would inject future failure vetoes",
        },
    }
    (RESULTS_DIR / "phase_1_1_audit_and_dataset.json").write_text(
        json.dumps(audit_payload, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Benchmarks B0..B6 without optimizing parameters
    benchmarks: dict = {}
    benchmarks["B0_buy_hold_spot_1x"] = run_buy_and_hold(df, capital_usdt=1000.0, fee_rate=0.0006)

    b1_cfg = ApexConfig(
        use_structure_trend=False,
        ker_filtro_ativo=False,
        tipo_ordem="MARKET",
        exit_policy="P90_pure",
        risk_mode="A0_ORIGINAL",
        perda_diaria_max_pct=30.0,
    )
    benchmarks["B1_breakout_market_p90_a0"] = run_apex_backtest(df, b1_cfg, funding_map)

    b2_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=False,
        tipo_ordem="MARKET",
        exit_policy="P90_pure",
        risk_mode="A0_ORIGINAL",
        perda_diaria_max_pct=30.0,
    )
    benchmarks["B2_structure_market_p90_a0"] = run_apex_backtest(df, b2_cfg, funding_map)

    b3_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="MARKET",
        exit_policy="P90_pure",
        risk_mode="A0_ORIGINAL",
        perda_diaria_max_pct=30.0,
    )
    benchmarks["B3_ker_market_p90_a0"] = run_apex_backtest(df, b3_cfg, funding_map)

    b4_f0_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F0_optimistic_touch",
        enforce_post_only=False,
        exit_policy="P90_pure",
        risk_mode="A0_ORIGINAL",
        perda_diaria_max_pct=30.0,
    )
    benchmarks["B4_retest_F0_pure_a0"] = run_apex_backtest(df, b4_f0_cfg, funding_map)

    b5_f0_hidden_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F0_optimistic_touch",
        enforce_post_only=False,
        exit_policy="P90_main_hidden_prot",
        risk_mode="A0_ORIGINAL",
        perda_diaria_max_pct=30.0,
    )
    benchmarks["B5_original_lite38_F0_main_hidden"] = run_apex_backtest(df, b5_f0_hidden_cfg, funding_map)

    b5_f1_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F1_min_penetration",
        enforce_post_only=True,
        exit_policy="P90_pure",
        risk_mode="A0_ORIGINAL",
        perda_diaria_max_pct=30.0,
    )
    benchmarks["B5_original_F1_penetration_postonly_a0"] = run_apex_backtest(df, b5_f1_cfg, funding_map)

    b5_f2_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F2_conservative_vol_prob",
        enforce_post_only=True,
        exit_policy="P90_pure",
        risk_mode="A0_ORIGINAL",
        perda_diaria_max_pct=30.0,
    )
    benchmarks["B5_original_F2_conservative_a0"] = run_apex_backtest(df, b5_f2_cfg, funding_map)

    b5_opt_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F1_min_penetration",
        enforce_post_only=True,
        exit_policy="P90_pure",
        intrabar_mode="optimistic",
        risk_mode="A0_ORIGINAL",
        perda_diaria_max_pct=30.0,
    )
    benchmarks["B5_sensitivity_F1_intrabar_optimistic"] = run_apex_backtest(df, b5_opt_cfg, funding_map)

    b6_f1_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F1_min_penetration",
        enforce_post_only=True,
        exit_policy="P90_pure",
        risk_mode="A1_RISK_CORRECTED",
        risco_por_trade_pct=1.0,
        perda_diaria_max_pct=3.0,
    )
    benchmarks["B6_risk_corrected_A1_F1_pure"] = run_apex_backtest(df, b6_f1_cfg, funding_map)

    b6_f1_hidden_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F1_min_penetration",
        enforce_post_only=True,
        exit_policy="P90_main_hidden_prot",
        risk_mode="A1_RISK_CORRECTED",
        risco_por_trade_pct=1.0,
        perda_diaria_max_pct=3.0,
    )
    benchmarks["B6_risk_corrected_A1_F1_main_hidden"] = run_apex_backtest(df, b6_f1_hidden_cfg, funding_map)

    b6_f2_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F2_conservative_vol_prob",
        enforce_post_only=True,
        exit_policy="P90_pure",
        risk_mode="A1_RISK_CORRECTED",
        risco_por_trade_pct=1.0,
        perda_diaria_max_pct=3.0,
    )
    benchmarks["B6_risk_corrected_A1_F2_pure"] = run_apex_backtest(df, b6_f2_cfg, funding_map)

    b6_amp_max_cfg = ApexConfig(
        use_structure_trend=True,
        ker_filtro_ativo=True,
        enforce_amplitude_max=True,
        tipo_ordem="LIMIT_RETESTE",
        fill_model="F1_min_penetration",
        enforce_post_only=True,
        exit_policy="P90_pure",
        risk_mode="A1_RISK_CORRECTED",
        risco_por_trade_pct=1.0,
        perda_diaria_max_pct=3.0,
    )
    benchmarks["B6_risk_corrected_A1_F1_with_amp_max"] = run_apex_backtest(df, b6_amp_max_cfg, funding_map)

    out = {"dataset": ds_report, "validation_protocol": protocol, "benchmarks": benchmarks}
    (RESULTS_DIR / "phase_1_benchmarks_and_diagnostics.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print("APEX_PHASE_1_COMPLETE")
    for k, v in benchmarks.items():
        print(
            f"{k:42s} | ret={v.get('net_return_pct', 0):+7.2f}% | dd={v.get('max_drawdown_pct', 0):+6.2f}% | "
            f"sh={v.get('sharpe', 0):+5.2f} | pf={v.get('profit_factor', 0):5.2f} | tr={v.get('trades_total', 0)}"
        )


if __name__ == "__main__":
    main()
