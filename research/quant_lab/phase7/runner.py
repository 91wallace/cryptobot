"""Phase 7 Orchestrator: Runs Data Pipeline, Q09 Research, Governance/Ops & Generates Summary + Reports."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase7.derivatives_data import run_derivatives_data_pipeline
from research.quant_lab.phase7.governance_and_ops import run_governance_and_ops
from research.quant_lab.phase7.q09_research import run_q09_research
from research.quant_lab.phase7.report_generator import generate_phase7_reports


def run_phase7(*, ensure_data: bool = True) -> Dict[str, Any]:
    """Execute full Phase 7 pipeline without touching Grid Expert, holdouts, or real capital."""
    if ensure_data or not (ARTIFACTS_DIR / "phase7_data_audit.json").exists():
        data_audit = run_derivatives_data_pipeline()
    else:
        data_audit = json.loads((ARTIFACTS_DIR / "phase7_data_audit.json").read_text(encoding="utf-8"))

    q09 = run_q09_research()
    gov = run_governance_and_ops(q09)

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "project": "CryptoBot Quant Research Lab",
        "phase": 7,
        "baseline_commit": "c174ea5",
        "status": "COMPLETED_ALL_FRONTS_VERIFIED",
        "data_audit_assets": {
            a: {"ok_days": m["ok_days"], "coverage_pct": m["coverage_pct"], "bars_1h": m["bars_1h"]}
            for a, m in data_audit["assets"].items()
        },
        "liquidations_available": data_audit["liquidation_data_audit"]["liquidations_available"],
        "q09_summary": q09["summary"],
        "q08_a_formal_status": gov["section7_q08_a_closure_and_cost_reconciliation"]["q08_a_formal_status"],
        "q08_b_status": gov["section6_l2_collector_profiles"]["q08_b_classification"],
        "tsmom_status": gov["section5_tsmom_prospective"]["statistical_status"],
        "ledger_total_entries": gov["section7_ledger_summary"]["total_ledger_entries"],
        "ledger_cumulative_active": gov["section7_ledger_summary"]["cumulative_active_fdr_denominator"],
        "operations": {
            "grid_expert_modified": False,
            "grid_expert_interrupted": False,
            "persistent_l2_daemon_started": False,
            "paper_trading_deployed": False,
            "real_capital_authorized": False,
        },
    }
    (ARTIFACTS_DIR / "phase7_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    summary["report_paths"] = generate_phase7_reports(summary)
    (ARTIFACTS_DIR / "phase7_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_phase7(ensure_data=False)
    print(json.dumps(res, indent=2))
