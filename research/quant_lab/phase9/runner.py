"""Phase 9 Orchestrator: Runs Read-Only Research Consolidation & Generates Master Documentation."""

from __future__ import annotations

import json
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase9.consolidation import run_phase9_consolidation
from research.quant_lab.phase9.report_generator import generate_phase9_reports


def run_phase9() -> Dict[str, Any]:
    """Execute Phase 9 consolidation & report generation cleanly."""
    consolidation = run_phase9_consolidation()
    report_paths = generate_phase9_reports(consolidation)
    summary = json.loads((ARTIFACTS_DIR / "phase9_summary.json").read_text(encoding="utf-8"))
    summary["report_paths"] = report_paths
    (ARTIFACTS_DIR / "phase9_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


if __name__ == "__main__":
    print(json.dumps(run_phase9(), indent=2))
