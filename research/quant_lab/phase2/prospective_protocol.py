"""Section 6 Statistical Governance & Pre-Registered Prospective Validation Protocol."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase2 import BASELINE_COMMIT, FROZEN_CARRY_CONFIG, FROZEN_TSMOM_CANDIDATES


def build_prospective_protocol() -> Dict[str, Any]:
    """Pre-register frozen candidates, null hypotheses, sample sizes & multiplicity budget."""
    reg_summary = json.loads((ARTIFACTS_DIR / "registry_summary.json").read_text(encoding="utf-8"))
    p2_tsmom = json.loads((ARTIFACTS_DIR / "phase2_tsmom.json").read_text(encoding="utf-8"))
    p2_carry = json.loads((ARTIFACTS_DIR / "phase2_funding_carry.json").read_text(encoding="utf-8"))

    # Derive required prospective sample horizons from observed trade frequency & N_eff
    tsm_protocols = []
    for cid, cfg in FROZEN_TSMOM_CANDIDATES.items():
        rec_row = next((r for r in p2_tsmom.get("engine_reconciliation", []) if r["candidate"] == cid), {})
        trades_3_5y = int(rec_row.get("exec_trades") or 1)
        # Approximate trades/year in 3.5-year Dev+Val window
        trades_per_yr = max(trades_3_5y / 3.5, 0.3)
        # Require at least 30 independent trade cycles or >= 180-365 days prospective window
        est_days_for_30_trades = int(math.ceil((30.0 / trades_per_yr) * 365.0))
        tsm_protocols.append(
            {
                "candidate_id": cid,
                "phase1_experiment_id": cfg["phase1_experiment_id"],
                "config": cfg,
                "primary_metric": "Annualized Sharpe (full 365d calendar) & Timing Alpha vs Exposure-Matched B&H",
                "null_hypothesis": "H0: Net prospective timing alpha <= 0 and Sharpe <= matched random/B&H control.",
                "observed_trades_per_year_dev_val": round(trades_per_yr, 2),
                "min_prospective_window_days": 180 if cfg["lookback"] <= 30 else 365,
                "days_needed_for_30_independent_signals": est_days_for_30_trades,
                "sample_limitation_note": (
                    "Low signal frequency (L=365 flips ~0.3-1x/yr) cannot accumulate 30 independent trades inside 180 days; "
                    "must evaluate signal IC/conditional daily returns alongside multi-quarter observation."
                    if cfg["lookback"] >= 180
                    else "Evaluate closed daily candles strictly > 2026-11-29T00:00:00Z."
                ),
                "pass_criteria": [
                    "Prospective Sharpe > 0.50 (full 365d calendar) over >= 180 closed daily candles",
                    "Beats exposure-matched Buy-and-Hold net return",
                    "Cumulative BH-FDR q <= 0.10 including Phase 1 multiplicity penalty",
                ],
                "fail_criteria": [
                    "Cumulative prospective net return <= 0 after 180d",
                    "Max drawdown exceeds 1.5x historical Dev+Val MaxDD",
                ],
            }
        )

    carry_protocols = []
    for asset in ("ETH", "SOL", "BTC"):
        c_row = next((r for r in p2_carry.get("consolidated_1000_ledger", []) if r["asset"] == asset), {})
        role = "PRIMARY" if asset in ("ETH", "SOL") else "EXPLORATORY_SECONDARY"
        carry_protocols.append(
            {
                "candidate_id": f"CARRY_{asset}",
                "role": role,
                "frozen_config": FROZEN_CARRY_CONFIG,
                "primary_metric": "Full-calendar consolidated net return & Sharpe after Spot+Perp fees, slippage & basis MtM",
                "null_hypothesis": "H0: Net consolidated carry return <= 0 or <= 4% APY risk-free cash benchmark.",
                "min_prospective_settlements": 270,  # 90 days * 3 settlements/day
                "min_prospective_window_days": 90,
                "pass_criteria": [
                    "Consolidated net PnL > 0 over >= 90 days (>= 270 8h settlements) with real Spot+Perp fills",
                    "Intraday MaxDD <= 3.0% and zero single-leg unhedged blowups",
                    "Exceeds stylized cash benchmark (4% APY prorated) when active >= 25% of window",
                ],
                "fail_criteria": [
                    "Consolidated net PnL < 0 due to negative basis drift or negative funding flip",
                    "Operational min-lot/margin rejection or single-leg failure loss > 2% equity",
                ],
                "phase2_ledger_net_pct": c_row.get("net_return_pct"),
            }
        )

    protocol = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": BASELINE_COMMIT,
        "prospective_start_gate_utc": "2026-11-29T00:00:00+00:00",
        "holdout_30pct_status": "SEALED_AND_UNTOUCHED (2025-05-30..2026-11-29 overlaps Grid/Apex/Fimathe; NOT treated as independent prospective data)",
        "cumulative_multiplicity_budget": {
            "phase1_total_trials": reg_summary["total_experiments"],
            "fdr_reset_prohibited": True,
            "rule": "All future prospective p-values must be evaluated against cumulative discovery family size without resetting BH-FDR.",
        },
        "secondary_families_status": {
            "suspended": ["Q02_MEAN_REVERSION", "Q03_CSMOM", "Q04_STAT_ARB", "Q07_LIQUIDITY_SWEEP"],
            "data_insufficient": {
                "Q06_VOL_RISK_PREMIUM": "Requires historical options IV surface & Greeks (e.g., Deribit options chain).",
                "Q08_OFI": "Requires continuous multi-week synchronized L2 orderbook + trade tape across BTC/ETH/SOL/BNB (current capture is 121.12s on SOLUSDTM).",
            },
        },
        "carry_protocols": carry_protocols,
        "tsmom_protocols": tsm_protocols,
    }
    (ARTIFACTS_DIR / "phase2_prospective_protocol.json").write_text(
        json.dumps(protocol, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return protocol
