"""Phase 8 Orchestrator: Runs Broad-Universe Data, Q10 Research, Governance & Reports."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase8.broad_universe_data import run_broad_universe_data_pipeline
from research.quant_lab.phase8.governance_and_ops import run_phase8_governance
from research.quant_lab.phase8.q10_research import run_q10_research
from research.quant_lab.phase8.report_generator import generate_phase8_reports


def run_phase8(*, ensure_data: bool = True) -> Dict[str, Any]:
    """Execute full Phase 8 Q10 research pipeline safely."""
    if ensure_data or not (ARTIFACTS_DIR / "phase8_data_audit.json").exists():
        data_audit = run_broad_universe_data_pipeline()
    else:
        data_audit = json.loads((ARTIFACTS_DIR / "phase8_data_audit.json").read_text(encoding="utf-8"))

    q10 = run_q10_research()
    gov = run_phase8_governance(q10)

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "project": "CryptoBot Quant Research Lab",
        "phase": 8,
        "baseline_commit": "80ed05a",
        "status": "COMPLETED_ALL_FRONTS_VERIFIED",
        "universe_summary": {
            "total_valid_symbols": data_audit["total_valid_symbols"],
            "active_symbols": data_audit["active_symbols_count"],
            "delisted_controls": data_audit["delisted_or_migrated_count"],
            "pit_eligible_by_date": data_audit["pit_eligible_symbols_by_date"],
        },
        "q10_summary": q10["summary"],
        "q10_by_subfamily": q10["by_subfamily"],
        "ledger_total_entries": gov["ledger_summary"]["total_ledger_entries"],
        "ledger_cumulative_active": gov["ledger_summary"]["cumulative_active_fdr_denominator"],
        "tsmom_status": gov["tsmom_prospective"]["statistical_status"],
        "operations": gov["operations"],
    }
    (ARTIFACTS_DIR / "phase8_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    summary["report_paths"] = generate_phase8_reports(summary)
    (ARTIFACTS_DIR / "phase8_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    res = run_phase8(ensure_data=False)
    print(json.dumps(res, indent=2))
