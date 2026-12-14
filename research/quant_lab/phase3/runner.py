"""Phase 3 Runner: Audit -> Frente A Tracker -> Frente B Carry Efficiency -> Frente C & Grid -> Registry."""

from __future__ import annotations

import os
os.environ.setdefault("MPLBACKEND", "Agg")
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict

from research.quant_lab.catalog import PriorityLogger
from research.quant_lab.phase3.audit_phase2 import run_phase2_final_audit
from research.quant_lab.phase3.funding_carry_efficiency import run_frente_b_carry_efficiency
from research.quant_lab.phase3.future_discovery_audit import run_future_discovery_audit
from research.quant_lab.phase3.grid_complementarity import run_grid_complementarity_analysis
from research.quant_lab.phase3.tsmom_prospective_tracker import (
    audit_integrity,
    compare_cohorts,
    get_progress,
    init_cohorts,
    update_prospective,
)
from research.quant_lab.registry import ExperimentRegistry


def run_phase3() -> Dict[str, Any]:
    prio = PriorityLogger()
    registry = ExperimentRegistry()
    before_count = len(registry.all_records())

    prio.log(3, "PHASE3_AUDIT", "START", "Run Phase 2 final audit (native Nautilus independence & SOL perm carry root cause)")
    audit = run_phase2_final_audit()

    prio.log(3, "PHASE3_FRENTES", "START", "Initialize TSMOM prospective tracker and run Carry Efficiency, Future Discovery & Grid Complementarity")
    init_cohorts(force=False)
    tracker_update = update_prospective()

    results: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = {
            pool.submit(run_frente_b_carry_efficiency): "CARRY_EFF",
            pool.submit(run_future_discovery_audit): "FUTURE_DISC",
            pool.submit(run_grid_complementarity_analysis): "GRID_COMP",
        }
        for fut in as_completed(futs):
            k = futs[fut]
            results[k] = fut.result()
            prio.log(3, k, "COMPLETE", f"Phase 3 {k} complete")

    # Append Phase 3 Carry Economic Decision records to central registry (preserving all 352 prior records)
    for dec in results["CARRY_EFF"]["economic_decisions"]:
        registry.record(
            family="Q05_FUNDING_CARRY",
            variant="P3_CAPITAL_EFFICIENCY_IDLE_YIELD",
            asset=dec["asset"],
            market="spot_perp_basis",
            timeframe="1h",
            split="dev_val_70pct",
            dataset_hash=f"phase3_idle_yield_4pct_{dec['asset']}",
            params={"asset": dec["asset"], "ma_steps": 21, "threshold_bps": 1.0, "idle_apy_ref": 0.04, "redemption_lag_h": 24},
            cost_model="idle_yield_lag_plus_transfer_haircut",
            prior_exposure={"holdout_preserved": True},
            metrics=dec,
            classification=dec["economic_classification"],
            decision="ECONOMIC_EVALUATION_COMPLETE",
            notes="Statistical evidence (PROMISING_RESEARCH) preserved; economic viability evaluated against remunerated cash.",
        )

    registry.export_summary()
    after_count = len(registry.all_records())
    prio.log(3, "PHASE3_COMPLETE", "COMPLETE", f"Phase 3 complete. Registry: {before_count} -> {after_count}")
    return {
        "audit": audit,
        "tracker_progress": get_progress(),
        "tracker_update": tracker_update,
        "tracker_cohorts": compare_cohorts(),
        "tracker_integrity": audit_integrity(),
        "carry_efficiency": results["CARRY_EFF"],
        "future_discovery": results["FUTURE_DISC"],
        "grid_complementarity": results["GRID_COMP"],
        "registry_before": before_count,
        "registry_after": after_count,
    }


if __name__ == "__main__":
    out = run_phase3()
    print("Phase 3 complete! Registry:", out["registry_before"], "->", out["registry_after"])
    print("Prospective observations:", out["tracker_progress"]["prospective_observations"], "Integrity:", out["tracker_integrity"]["hash_chain"]["valid"])
