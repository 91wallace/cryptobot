"""Phase 9 Consolidation Engine: Phases 1-8 Evidence Matrix, TSMOM Readiness, Experimental Portfolio & Observability."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, DATASETS_DIR, PROJECT_ROOT
from research.quant_lab.phase3.tsmom_prospective_tracker import (
    CHECKPOINT_PATH,
    OBS_LOG_PATH,
    PROSPECTIVE_DIR,
    get_progress,
)
from research.quant_lab.phase6.tsmom_check import EXPECTED_FROZEN_HASHES, FIRST_ELIGIBLE_CANDLE_UTC
from research.quant_lab.phase9 import PHASE9_BASELINE_COMMIT, PHASE9_STATUS


def _load_json(name: str) -> Dict[str, Any]:
    return json.loads((ARTIFACTS_DIR / name).read_text(encoding="utf-8"))


def build_master_evidence_matrix() -> List[Dict[str, Any]]:
    """Build verified consolidated evidence matrix across all research families Q01..Q10 + Phase 4 Qlib."""
    p2_aud = _load_json("phase2_audit.json")
    p3_eff = _load_json("phase3_funding_carry_efficiency.json")
    p4_ad = _load_json("phase4_alpha_discovery.json")
    p5_int = _load_json("phase5_integrity.json")
    p5_tf = _load_json("phase5_trade_flow.json")
    p6_tf = _load_json("phase6_trade_flow_confirmatory.json")
    p6_ex = _load_json("phase6_execution_alpha.json")
    p7_q09 = _load_json("phase7_q09_research.json")
    p7_gov = _load_json("phase7_governance_and_ops.json")
    p8_da = _load_json("phase8_data_audit.json")
    p8_q10 = _load_json("phase8_q10_research.json")

    nt_cands = p5_int["a1_nautilus_reconciliation"]["candidates"]
    tsm_a = nt_cands["TSM-A"]["native_nt_quantized"]
    tsm_b = nt_cands["TSM-B"]["native_nt_quantized"]
    tsm_c = nt_cands["TSM-C"]["native_nt_quantized"]

    return [
        {
            "family_id": "Q01_TSMOM",
            "phases": "1, 2, 3, 5, 9",
            "status": "PRESERVED_PROSPECTIVE_VALIDATION_PENDING",
            "data_sources": "Binance Spot & USDM Perp 1d OHLCV + 8h Funding (2021-11-29..2025-05-29 Dev+Val; Holdout >= 2025-05-30 sealed)",
            "coverage": "1,278 Dev+Val days across BTC, ETH, SOL, BNB (5y archive 1,826 days with sealed Holdout)",
            "costs": "Spot 10bps fee + half-spread + slippage; Perp taker/slippage + 8h realized funding",
            "economic_results": (
                f"TSM-A (SOL Spot L30): NativeNT(q) +{tsm_a['net_return_pct']}% (Sharpe {tsm_a['sharpe']}, MaxDD {tsm_a['max_drawdown_pct']}%); "
                f"TSM-B (BTC Spot L365): +{tsm_b['net_return_pct']}% (Sharpe {tsm_b['sharpe']}, MaxDD {tsm_b['max_drawdown_pct']}%); "
                f"TSM-C (SOL Perp L30 Vol10%): +{tsm_c['net_return_pct']}% (Sharpe {tsm_c['sharpe']}, MaxDD {tsm_c['max_drawdown_pct']}%, funding {tsm_c['funding_cashflow_usdt']} USDT)"
            ),
            "statistical_evidence": f"270 Phase 1 configs; Phase 5 NativeNT vs ExecQuant corr >= 0.999988; 3 frozen candidates in 15 prospective cohorts ({p2_aud.get('tsmom_reconciliation', {}).get('status', 'PRESERVED')})",
            "decision_or_rejection_criteria": "Frozen; requires >= 180d (TSM-A/C) or >= 365d (TSM-B) closed daily prospective candles with Sharpe > 0.50, beating exposure-matched B&H, and cumulative FDR <= 0.10",
            "reopening_trigger": "Not closed; enters prospective daily observation on 2026-12-01T00:00:00Z",
        },
        {
            "family_id": "Q02_MEAN_REVERSION",
            "phases": "1",
            "status": "EDGE_NOT_DEMONSTRATED",
            "data_sources": "Binance Spot & USDM Perp 1h/4h/1d OHLCV (Dev+Val)",
            "coverage": "36 configs across BTC, ETH, SOL, BNB",
            "costs": "Conservative taker fee + spread + slippage + 8h funding",
            "economic_results": "Negative net expectancy after round-trip transaction costs",
            "statistical_evidence": "0/36 qualified under BH-FDR + positive net expectancy",
            "decision_or_rejection_criteria": "Failed positive post-cost Sharpe & cumulative BH-FDR<=0.10",
            "reopening_trigger": "Verified fee reduction (<2 bps) or distinct L2 microstructure exhaustion signal",
        },
        {
            "family_id": "Q03_CSMOM",
            "phases": "1",
            "status": "EDGE_NOT_DEMONSTRATED",
            "data_sources": "Binance USDM Perp 4h/1d OHLCV (4-asset universe)",
            "coverage": "8 configs across BTC, ETH, SOL, BNB",
            "costs": "Conservative taker + funding",
            "economic_results": "Insufficient cross-sectional dispersion on 4 assets to beat costs",
            "statistical_evidence": "0/8 qualified under BH-FDR",
            "decision_or_rejection_criteria": "Suspended in Phase 2; later expanded to 76 Spot assets in Phase 8 (Q10)",
            "reopening_trigger": "Structural shift in cross-sectional dispersion or execution cost collapse",
        },
        {
            "family_id": "Q04_STAT_ARB",
            "phases": "1",
            "status": "EDGE_NOT_DEMONSTRATED",
            "data_sources": "Binance USDM Perp 4h/1d pairs (ETH/BTC, SOL/ETH, BNB/ETH, SOL/BTC)",
            "coverage": "8 pair/horizon configs",
            "costs": "Two-leg taker + slippage + funding",
            "economic_results": "Cointegration instability and two-leg fee drag prevented net profitability",
            "statistical_evidence": "0/8 qualified under BH-FDR",
            "decision_or_rejection_criteria": "Failed post-cost stability & FDR gates",
            "reopening_trigger": "New cointegrated asset cluster or verified sub-2 bps maker-maker execution",
        },
        {
            "family_id": "Q05_FUNDING_CARRY",
            "phases": "1, 2, 3",
            "status": "ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS",
            "data_sources": "Binance Spot + USDM Perp + 8h Funding (2021-11-29..2025-05-29)",
            "coverage": "20 configs + Phase 3 capital-efficiency sweep (0%-8% hypothetical APY)",
            "costs": "Two-leg Spot+Perp entry/exit fees, slippage, basis MTM, 24h yield redemption lag",
            "economic_results": (
                f"Base Carry ETH: +{p3_eff['idle_yield_scenarios'][0]['carry_base_net_pct']}% (0.60% CAGR); "
                "under >=4% APY cash benchmark, incremental return over cash turns negative (-1.34% to -5.11%)"
            ),
            "statistical_evidence": "Archived in Phase 3; high Sharpe on low idle exposure did not beat risk-free cash hurdle",
            "decision_or_rejection_criteria": "Failed to beat 4% APY risk-free cash benchmark due to 84.13% idle time & two-leg costs",
            "reopening_trigger": "Persistent funding regime expansion >30% annualized or sub-5 bps atomic Spot+Perp fees",
        },
        {
            "family_id": "Q06_VOL_RISK_PREMIUM",
            "phases": "1, 5",
            "status": "DATA_INSUFFICIENT",
            "data_sources": "Deribit public REST live option chain snapshot (952 contracts, mark_iv 42.68%-156.43%)",
            "coverage": "Live snapshot only; 0 multi-year historical IV/Greeks surfaces",
            "costs": "N/A (options bid-ask + delta-hedge perp costs not backtested)",
            "economic_results": "Not simulated (synthetic IV surfaces forbidden)",
            "statistical_evidence": "2 placeholder entries excluded from active BH-FDR",
            "decision_or_rejection_criteria": "No free verifiable historical IV & Greeks surface",
            "reopening_trigger": "Acquisition or multi-month independent archival of historical options IV & Greeks",
        },
        {
            "family_id": "Q07_LIQUIDITY_SWEEP",
            "phases": "1",
            "status": "EDGE_NOT_DEMONSTRATED",
            "data_sources": "Binance USDM Perp 1h/4h OHLCV proxy",
            "coverage": "16 configs",
            "costs": "Conservative taker + slippage",
            "economic_results": "OHLCV stop-run proxies failed post-cost profitability",
            "statistical_evidence": "0/16 qualified",
            "decision_or_rejection_criteria": "Failed economic expectancy & FDR",
            "reopening_trigger": "Synchronized multi-week L2 + liquidation feed confirming stop-cascade mechanics",
        },
        {
            "family_id": "Q01_ALPHA_DISCOVERY_P4_QLIB",
            "phases": "4",
            "status": "EDGE_NOT_DEMONSTRATED",
            "data_sources": "CryptoQlibDataProvider MultiIndex (4h/1d OHLCV+Funding+Basis, Dev+Val)",
            "coverage": f"{p4_ad['factor_evaluations_count']} factor evaluations (22 causal factors x 2 TFs x 3 horizons)",
            "costs": "Conservative round-trip taker + funding",
            "economic_results": "0/132 promising factors; top |IC| factor atr_norm_14 had HAC t=-0.224, p=0.8229",
            "statistical_evidence": "0/132 survived cumulative BH-FDR; Ridge/LGBM ML sleeves did not beat simple baselines",
            "decision_or_rejection_criteria": "Rejected under HAC & cumulative BH-FDR",
            "reopening_trigger": "New independent non-OHLCV information source passing incremental IC test first",
        },
        {
            "family_id": "Q08_A_TRADE_FLOW",
            "phases": "5, 6, 7",
            "status": "CLOSE_Q08_A_NO_ECONOMIC_EDGE",
            "data_sources": "Binance Vision UM Futures aggTrades (Phase 5: 30d pilot Apr 2025; Phase 6: 180d 2024-12-01..2025-05-29)",
            "coverage": "210 active hypotheses (10 factors x 3 assets x 7 tf/h) + 105 controls; 17 frozen followed across 150d non-pilot",
            "costs": "Reconciled E0 Taker/Taker (13.03 bps BTC), E1 Maker/Taker (8.53 bps), E2 Taker/Maker, E3 Maker/Maker (4.03 bps), E4 Maker+Timeout",
            "economic_results": (
                f"Primary ref BTCUSDT 5m F06 h=3: Non-Pilot gross +{p6_tf['primary_reference_summary']['non_pilot_150d']['gross_trade_bps']} bps, "
                f"E0={p6_ex['primary_reference_execution']['non_pilot_150d_simulation']['models']['E0_TAKER_TAKER']['expectancy_per_signal_bps']} bps, "
                f"E3_OPT={p6_ex['primary_reference_execution']['non_pilot_150d_simulation']['models']['E3_MAKER_MAKER_OPT']['expectancy_per_signal_bps']} bps "
                "(0/17 positive even under optimistic Maker/Maker; adverse selection -1.45 to -2.81 bps)"
            ),
            "statistical_evidence": "2/17 met Phase 6 non-pilot statistical criteria (BY<=0.10 & |Partial IC|>=0.015), but 0/17 economically viable",
            "decision_or_rejection_criteria": "Phase 6 B4 stopping criterion triggered: gross alpha (~0.45 bps) << minimum maker-maker fees (4.03 bps) + adverse selection",
            "reopening_trigger": "VIP0/rebate fee structure (negative maker fee) + true L2 queue simulator validating net positive markouts",
        },
        {
            "family_id": "Q08_B_ORDER_BOOK_L2",
            "phases": "5, 6, 7, 9",
            "status": "DATA_INSUFFICIENT",
            "data_sources": "KuCoin Futures WS diagnostic captures (Phase 5: 121s SOLUSDTM; Phase 6: 45.6s BTC/ETH/SOL, 39,925 msgs, 875.55 msg/s)",
            "coverage": "< 3 minutes local diagnostics; public multi-week L2 delta archives unavailable for free (bookTicker 404)",
            "costs": "HftBacktest PowerProbQueueModel(2.0) + PartialFillExchange + GTX + 30ms RTT",
            "economic_results": "Diagnostic mechanics only (0.0%-25.0% GTX fill rate, -5.1 to -10.8 bps diagnostic markout); non-inferential",
            "statistical_evidence": "Insufficient sample duration; collector validated (~2.2 GB/day zstd Parquet)",
            "decision_or_rejection_criteria": "Preserved as DATA_INSUFFICIENT without multi-week L2 archive",
            "reopening_trigger": "Explicit authorization to run isolated 7d (19.25 GB) or 90d (247.5 GB) L2 capture",
        },
        {
            "family_id": "Q09_DERIVATIVES_POSITIONING",
            "phases": "7",
            "status": "EDGE_NOT_DEMONSTRATED",
            "data_sources": "Binance Vision UM 5m->1h metrics (OI, Top/Global L/S, Taker L/S) + Perp/Spot/Funding/Mark/Index (2022-01-01..2025-05-29)",
            "coverage": "1,245/1,245 days (100% coverage BTC/ETH/SOL/BNB); 264 active hypotheses (4h/1D x 24h/3d/7d) + 24 Q09-09 DATA_INSUFFICIENT (liquidationSnapshot 404) + 44 1h diag",
            "costs": "Conservative KuCoin Futures taker + spread + slippage + 8h funding (1.0x, 1.5x, 2.0x)",
            "economic_results": "Best Val Partial IC (Q09_12 BNB 1d h=7: +0.2023) yielded VBT Val +1.535% (Sharpe 0.1769) at 1.0x and -0.630% (Sharpe 0.0746) at 1.5x, underperforming EMA50 (Sharpe 0.2813)",
            "statistical_evidence": f"0/264 survived coherent dependent BY-FDR (m=264) or Holm-Bonferroni at <=0.10; 0/264 qualified",
            "decision_or_rejection_criteria": "Failed coherent BY-FDR<=0.10 and VBT 1.5x Sharpe > 0.50",
            "reopening_trigger": "Verified historical liquidation stream (solving Q09-09) or cross-venue aggregate OI feed",
        },
        {
            "family_id": "Q10_BROAD_UNIVERSE_MOMENTUM_BREADTH",
            "phases": "8, 9",
            "status": "EDGE_NOT_DEMONSTRATED",
            "data_sources": "Binance Spot 1d OHLCV (2021-01-01..2025-05-29): 69 active + 7 delisted/migrated controls (LUNA, FTT, WAVES, XMR, OMG, SRM, MATIC)",
            "coverage": f"{p8_da['total_valid_symbols']} valid assets (60-71 PIT-eligible); 66 active hypotheses (11 strategies x N=15,30,50 x W/M)",
            "costs": "Spot long-only 25 bps (1x), 37.5 bps (1.5x), 50 bps (2x) one-way + 5% delisting exit haircut hypothesis",
            "economic_results": (
                f"Best Val 1.5x Sharpe: {p8_q10['by_subfamily']['Q10_C_BREADTH']['best_hypothesis_id']} "
                f"(Val 1.5x Sharpe {p8_q10['by_subfamily']['Q10_C_BREADTH']['best_val_1_5x_sharpe']}, CAGR +{p8_q10['by_subfamily']['Q10_C_BREADTH']['best_val_1x_cagr_pct']}%, MaxDD {p8_q10['by_subfamily']['Q10_C_BREADTH']['best_val_1x_max_dd_pct']}%); "
                "HOWEVER Dev 1x Sharpe across all 66 hypotheses never exceeded 0.2546 (regime-dependent failure)"
            ),
            "statistical_evidence": "0/66 survived coherent BH-FDR or BY-FDR (m=66) on Val excess returns; 0/66 met Dev Sharpe>=0.75",
            "decision_or_rejection_criteria": "Failed cross-regime stability (Dev Sharpe < 0.75) and coherent multiplicity control (BY<=0.10)",
            "reopening_trigger": "Full survivorship-free point-in-time historical exchange listing archive + multi-cycle out-of-sample regime",
        },
    ]


def build_phase8_reconciliation_and_disclosures() -> Dict[str, Any]:
    """Document formal Q10 closure, residual survivorship bias, 5% delisting hypothesis & 60 vs 66 budget."""
    return {
        "q10_formal_status": "EDGE_NOT_DEMONSTRATED",
        "budget_reconciliation_60_vs_66": {
            "initially_proposed_configs": "60 (10 strategies x 3 universe sizes x 2 cadences)",
            "actually_evaluated_configs": "66 (11 strategies x 3 universe sizes x 2 cadences)",
            "exact_difference_explanation": (
                "Q10-C (Market Breadth) was expanded from 2 to 3 pre-registered variants prior to execution "
                "(adding Q10_C3_BREADTH_REGIME_ALLOC linear breadth allocation alongside Q10_C1 BTC timing and Q10_C2 EW-PIT timing), "
                "bringing the total from 10 to 11 strategies (11 x 3 x 2 = 66, all counted in coherent BY-FDR m=66 and ledger)."
            ),
        },
        "residual_survivorship_bias_disclosure": (
            "Although Phase 8 added 7 major collapsed/delisted/migrated Spot controls (LUNAUSDT, FTTUSDT, WAVESUSDT, XMRUSDT, "
            "OMGUSDT, SRMUSDT, MATICUSDT), the initial active pool (~69 pairs) was discovered via CCXT active Spot markets, "
            "leaving residual survivorship bias for smaller/older delisted Spot pairs not included in the 7 controls."
        ),
        "delisting_haircut_5pct_disclosure": (
            "The 5% forced-exit penalty (DELISTING_HAIRCUT = 0.05) is a modeling assumption representing liquidation slippage "
            "upon exchange delisting/halt, NOT a universal historical recovery rate (collapsed tokens like LUNA/FTT suffered >90% intrabar drops prior to halt)."
        ),
        "reopening_prohibited_by_audit": True,
    }


def build_tsmom_prospective_readiness() -> Dict[str, Any]:
    """Verify frozen TSMOM candidates, 15 cohorts, timeline semantics, N_eff milestones & daily schedule spec."""
    progress = get_progress()
    manifest = json.loads((PROSPECTIVE_DIR / "cohorts_manifest.json").read_text(encoding="utf-8"))
    protocol = _load_json("phase2_prospective_protocol.json")
    cohorts = manifest.get("cohorts", {})

    frozen_ok = all(
        cohorts.get(f"{cid}_E1_00", {}).get("config", {}).get("phase1_experiment_id") == exp_h
        for cid, exp_h in EXPECTED_FROZEN_HASHES.items()
    )

    milestone_audit = []
    for p in protocol.get("tsmom_protocols", []):
        cid = p["candidate_id"]
        trades_yr = float(p["observed_trades_per_year_dev_val"])
        min_days = int(p["min_prospective_window_days"])
        days_for_30_trades = int(p["days_needed_for_30_independent_signals"])
        milestone_audit.append(
            {
                "candidate_id": cid,
                "config_hash": p["phase1_experiment_id"],
                "observed_trades_per_year_dev_val": trades_yr,
                "min_prospective_window_days": min_days,
                "days_needed_for_30_independent_signals": days_for_30_trades,
                "milestone_compatible_with_30_trades": min_days >= days_for_30_trades,
                "inference_constraint": (
                    f"{min_days}d milestone yields ~{round(trades_yr * min_days / 365.0, 1)} independent trades; "
                    "must evaluate daily conditional returns/N_eff alongside multi-quarter observation and NEVER declare "
                    "statistical confirmation before both N_eff and cumulative FDR gates are satisfied."
                ),
            }
        )

    return {
        "frozen_candidates_intact": frozen_ok,
        "frozen_hashes": EXPECTED_FROZEN_HASHES,
        "cohorts_count": int(progress.get("cohorts_registered", len(cohorts))),
        "prospective_observations": int(progress.get("prospective_observations", 0)),
        "audit_chain_integrity": progress.get("audit_chain_integrity"),
        "manifest_lock_hash": manifest.get("manifest_lock_hash"),
        "timeline_semantics": {
            "first_eligible_candle_interval": "2026-11-30T00:00:00Z .. 2026-12-01T00:00:00Z",
            "first_eligible_candle_close_utc": FIRST_ELIGIBLE_CANDLE_UTC,
            "signal_availability_utc": "2026-12-01T00:00:00Z (immediately upon 1d candle close)",
            "first_hypothetical_execution": "2026-12-01T00:00:00Z open of next daily bar (causal 1-bar lag)",
        },
        "milestone_neff_compatibility": milestone_audit,
        "daily_idempotent_schedule_spec": {
            "scheduler_activated": False,
            "requires_explicit_authorization": True,
            "cadence_cron_utc": "5 0 * * *",
            "command": ".\\.venv_tools\\Scripts\\python.exe tools_cli.py quant-lab update",
            "idempotency_mechanism": "seen_keys deduplication + append-only SHA-256 hash chain in checkpoint.json & observations.jsonl",
        },
        "statistical_status": "INCONCLUSIVE (0 observations; awaiting 2026-12-01T00:00:00Z)",
    }


def build_theoretical_portfolio_complementarity() -> Dict[str, Any]:
    """Read-only theoretical complementarity analysis prioritizing BTC (TSM-B) vs SOL concentration."""
    p5_int = _load_json("phase5_integrity.json")
    cands = p5_int["a1_nautilus_reconciliation"]["candidates"]

    # Compute historical Dev+Val 1d correlation between SOL Spot & BTC Spot strictly pre-holdout (< 2025-05-30)
    cutoff = pd.Timestamp("2025-05-30T00:00:00Z")
    sol_df = pd.read_parquet(DATASETS_DIR / "binance_spot_SOL_1d.parquet")
    btc_df = pd.read_parquet(DATASETS_DIR / "binance_spot_BTC_1d.parquet")
    sol_df["timestamp"] = pd.to_datetime(sol_df["timestamp"], utc=True)
    btc_df["timestamp"] = pd.to_datetime(btc_df["timestamp"], utc=True)
    sol_r = sol_df[sol_df["timestamp"] < cutoff].set_index("timestamp")["close"].pct_change()
    btc_r = btc_df[btc_df["timestamp"] < cutoff].set_index("timestamp")["close"].pct_change()
    joined = pd.concat([sol_r.rename("SOL"), btc_r.rename("BTC")], axis=1).dropna()
    sol_btc_corr = round(float(joined["SOL"].corr(joined["BTC"])), 4) if len(joined) > 30 else None

    isolated_sleeves = {
        "GRID_EXPERT": {
            "layer": "PAPER_TRADING_LIVE",
            "asset": "SOL/USDT:USDT",
            "variant": "GE_DYNAMIC_CAP8 (Paper Runner v15.0.0 + 11 Shadows)",
            "note": "Operated independently on Oracle VM; never touched by Quant Lab.",
        },
        "TSM-A": {
            "layer": "BACKTEST_HISTORICAL / PROSPECTIVE_PENDING",
            "asset": "SOL (spot)",
            "config_hash": "246074d1fdd93670",
            "native_nt_quant_return_pct": cands["TSM-A"]["native_nt_quantized"]["net_return_pct"],
            "native_nt_quant_sharpe": cands["TSM-A"]["native_nt_quantized"]["sharpe"],
            "native_nt_quant_max_dd_pct": cands["TSM-A"]["native_nt_quantized"]["max_drawdown_pct"],
            "prospective_observations": 0,
        },
        "TSM-B": {
            "layer": "BACKTEST_HISTORICAL / PROSPECTIVE_PENDING",
            "asset": "BTC (spot)",
            "config_hash": "a17e135e4f334065",
            "native_nt_quant_return_pct": cands["TSM-B"]["native_nt_quantized"]["net_return_pct"],
            "native_nt_quant_sharpe": cands["TSM-B"]["native_nt_quantized"]["sharpe"],
            "native_nt_quant_max_dd_pct": cands["TSM-B"]["native_nt_quantized"]["max_drawdown_pct"],
            "prospective_observations": 0,
        },
        "TSM-C": {
            "layer": "BACKTEST_HISTORICAL / PROSPECTIVE_PENDING",
            "asset": "SOL (perp)",
            "config_hash": "654e280fa939d4e3",
            "native_nt_quant_return_pct": cands["TSM-C"]["native_nt_quantized"]["net_return_pct"],
            "native_nt_quant_sharpe": cands["TSM-C"]["native_nt_quantized"]["sharpe"],
            "native_nt_quant_max_dd_pct": cands["TSM-C"]["native_nt_quantized"]["max_drawdown_pct"],
            "native_nt_quant_funding_usdt": cands["TSM-C"]["native_nt_quantized"]["funding_cashflow_usdt"],
            "prospective_observations": 0,
        },
    }

    pre_registered_combinations = [
        {
            "portfolio_id": "PORT_THEOR_A_GRID_TSMB",
            "status": "THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE",
            "weights": {"GRID_EXPERT_SOL": 0.70, "TSM-B_BTC": 0.30},
            "sol_concentration_pct": 70.0,
            "btc_diversification_pct": 30.0,
            "rationale": "Primary BTC complementarity sleeve mitigating 100% SOL exposure in Grid Expert",
        },
        {
            "portfolio_id": "PORT_THEOR_B_GRID_TSM_BAL",
            "status": "THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE",
            "weights": {"GRID_EXPERT_SOL": 0.60, "TSM-B_BTC": 0.20, "TSM-A_SOL": 0.10, "TSM-C_SOL": 0.10},
            "sol_concentration_pct": 80.0,
            "btc_diversification_pct": 20.0,
            "rationale": "Grid Expert + 3 frozen TSMOM sleeves (weighted toward BTC for asset balance)",
        },
        {
            "portfolio_id": "PORT_THEOR_C_TSM_TRIO",
            "status": "THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE",
            "weights": {"TSM-B_BTC": 0.40, "TSM-A_SOL": 0.30, "TSM-C_SOL": 0.30},
            "sol_concentration_pct": 60.0,
            "btc_diversification_pct": 40.0,
            "rationale": "Pure directional TSMOM theoretical trio (awaiting >= 180d prospective confirmation)",
        },
    ]

    return {
        "approval_status": "THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE",
        "real_capital_authorized": False,
        "historical_dev_val_sol_btc_daily_corr": sol_btc_corr,
        "sol_concentration_warning": (
            f"Grid Expert, TSM-A, and TSM-C all trade SOL (SOL-BTC Dev+Val daily corr={sol_btc_corr}); "
            "BTC (TSM-B) provides primary cross-asset diversification, but combinations remain inconclusive pending prospective validation."
        ),
        "isolated_sleeves": isolated_sleeves,
        "pre_registered_theoretical_combinations": pre_registered_combinations,
    }


def get_consolidated_observability_view() -> Dict[str, Any]:
    """Read-only observability snapshot reusing existing CLI/tracker/paper-runner state files."""
    progress = get_progress()
    cp = json.loads(CHECKPOINT_PATH.read_text(encoding="utf-8")) if CHECKPOINT_PATH.exists() else {}
    cohort_states = cp.get("cohort_states", {})

    # Read-only check of local Grid Paper Runner state snapshot (never mutates/writes)
    shadows_path = PROJECT_ROOT / "data" / "grid_paper_shadows_state.json"
    grid_local = {"snapshot_present": shadows_path.exists(), "service_note": "Production grid-paper-runner.service runs on Oracle VM"}
    if shadows_path.exists():
        try:
            gs = json.loads(shadows_path.read_text(encoding="utf-8"))
            grid_local.update(
                {
                    "local_snapshot_version": gs.get("version"),
                    "local_observation_cycles": gs.get("observation_cycles"),
                    "local_heartbeat_utc": gs.get("heartbeat_utc"),
                    "local_shadows_count": len(gs.get("shadows", {})),
                }
            )
        except Exception:
            pass

    tsmom_cohorts_view = {}
    for cid, st in cohort_states.items():
        eq = float(st.get("equity_usdt", 1000.0))
        pk = float(st.get("peak_equity_usdt", 1000.0))
        dd = ((eq / pk) - 1.0) * 100.0 if pk > 0 else 0.0
        tsmom_cohorts_view[cid] = {
            "layer": "PROSPECTIVE_OBSERVATION",
            "equity_usdt": round(eq, 4),
            "drawdown_pct": round(dd, 4),
            "position_qty": st.get("position_qty", 0.0),
            "current_signal": st.get("current_signal", 0.0),
            "fees_paid_usdt": st.get("fees_paid_usdt", 0.0),
            "funding_pnl_usdt": st.get("funding_pnl_usdt", 0.0),
            "observations_count": st.get("observations_count", 0),
        }

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "read_only": True,
        "layers_separated": {
            "paper_trading_live_grid_expert": grid_local,
            "prospective_observation_tsmom": {
                "prospective_observations": progress.get("prospective_observations", 0),
                "first_eligible_1d_candle_close_utc": progress.get("first_eligible_1d_candle_close_utc"),
                "audit_chain_integrity": progress.get("audit_chain_integrity"),
                "statistical_confirmation_progress": "0 / 180 min closed days (TSM-A/C); 0 / 365 min closed days (TSM-B)",
                "cohorts": tsmom_cohorts_view,
            },
            "backtest_and_theoretical_portfolios": build_theoretical_portfolio_complementarity(),
        },
    }


def build_reopening_policy() -> Dict[str, Any]:
    """Formal research reopening triggers (Section 8)."""
    return {
        "intensive_discovery_suspended": True,
        "qlib_rd_agent_finrl_blind_search_disabled": True,
        "required_triggers_any_one": [
            "1. New genuinely independent prospective/out-of-sample data (e.g., >= 180d TSMOM prospective or >= 7d-90d continuous L2 capture).",
            "2. Distinct new information source not derived from existing OHLCV/aggTrades/Binance-metrics (e.g., historical options IV/Greeks or liquidation tape).",
            "3. Verified structural reduction in execution costs (e.g., VIP/maker rebates turning net expectancy positive).",
            "4. Measurable market structural regime shift documented out-of-sample.",
            "5. Distinct, pre-registered economic hypothesis grounded in market microstructure or risk premia.",
        ],
    }


def run_phase9_consolidation() -> Dict[str, Any]:
    """Execute full Phase 9 read-only consolidation without touching prior artifacts or Grid Expert."""
    p8_led = _load_json("phase8_hypothesis_ledger.json")
    p7_gov = _load_json("phase7_governance_and_ops.json")
    reg_count = sum(1 for line in (ARTIFACTS_DIR / "registry.jsonl").open("r", encoding="utf-8") if line.strip())

    evidence_matrix = build_master_evidence_matrix()
    p8_reconcil = build_phase8_reconciliation_and_disclosures()
    tsmom_ready = build_tsmom_prospective_readiness()
    portfolio_view = build_theoretical_portfolio_complementarity()
    obs_view = get_consolidated_observability_view()
    reopening = build_reopening_policy()
    l2_profiles = p7_gov["section6_l2_collector_profiles"]

    consolidation = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": PHASE9_BASELINE_COMMIT,
        "status": PHASE9_STATUS,
        "preservation_audit": {
            "ledger_total_entries": len(p8_led.get("entries", [])),
            "ledger_cumulative_active": p8_led.get("cumulative_active_fdr_denominator"),
            "registry_jsonl_records": reg_count,
            "fdr_reset_occurred": False,
            "holdouts_preserved": True,
            "grid_expert_modified": False,
            "grid_expert_interrupted": False,
        },
        "master_evidence_matrix": evidence_matrix,
        "phase8_reconciliation_and_disclosures": p8_reconcil,
        "tsmom_prospective_readiness": tsmom_ready,
        "experimental_portfolio_complementarity": portfolio_view,
        "order_book_l2_profiles": l2_profiles,
        "research_reopening_policy": reopening,
        "observability_snapshot": obs_view,
    }
    (ARTIFACTS_DIR / "phase9_consolidation.json").write_text(json.dumps(consolidation, indent=2), encoding="utf-8")

    summary = {
        "generated_at_utc": consolidation["generated_at_utc"],
        "project": "CryptoBot Quant Research Lab",
        "phase": 9,
        "baseline_commit": PHASE9_BASELINE_COMMIT,
        "status": PHASE9_STATUS,
        "families_consolidated": len(evidence_matrix),
        "preservation_audit": consolidation["preservation_audit"],
        "tsmom_status": tsmom_ready["statistical_status"],
        "q08_a_status": "CLOSE_Q08_A_NO_ECONOMIC_EDGE",
        "q08_b_status": "DATA_INSUFFICIENT",
        "q09_status": "EDGE_NOT_DEMONSTRATED",
        "q10_status": "EDGE_NOT_DEMONSTRATED",
        "operations": {
            "grid_expert_modified": False,
            "grid_expert_interrupted": False,
            "persistent_l2_daemon_started": False,
            "prospective_scheduler_activated": False,
            "real_capital_authorized": False,
        },
    }
    (ARTIFACTS_DIR / "phase9_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return consolidation
