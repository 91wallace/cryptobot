"""Phase 2 Parallel Runner: Audit -> Sync Data -> Frente A & Frente B in parallel -> Protocol -> Registry."""

from __future__ import annotations

import os
os.environ.setdefault("MPLBACKEND", "Agg")
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict

from research.quant_lab.catalog import PriorityLogger
from research.quant_lab.phase2.audit_phase1 import run_phase1_audit
from research.quant_lab.phase2.funding_carry_ledger import run_frente_a_funding_carry
from research.quant_lab.phase2.prospective_protocol import build_prospective_protocol
from research.quant_lab.phase2.sync_market_data import build_synchronized_carry_datasets
from research.quant_lab.phase2.tsmom_validation import run_frente_b_tsmom
from research.quant_lab.registry import ExperimentRegistry


def run_phase2() -> Dict[str, Any]:
    prio = PriorityLogger()
    registry = ExperimentRegistry()
    initial_count = len(registry.all_records())

    prio.log(2, "PHASE2_AUDIT", "START", "Audit Phase 1 (437d402) across 12 dimensions & synchronize 1h Mark/Index/Spot/Perp data")
    audit = run_phase1_audit()
    data_manifest = build_synchronized_carry_datasets()

    # Execute Frente A (Funding Carry) and Frente B (TSMOM) in parallel
    prio.log(2, "PHASE2_PARALLEL", "START", "Run Frente A (Q05_FUNDING_CARRY) and Frente B (Q01_TSMOM) in parallel")
    results: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        futs = {
            pool.submit(run_frente_a_funding_carry): "FRENTE_A",
            pool.submit(run_frente_b_tsmom): "FRENTE_B",
        }
        for fut in as_completed(futs):
            tag = futs[fut]
            results[tag] = fut.result()
            prio.log(2, tag, "COMPLETE", f"{tag} completed Phase 2 deep validation")

    protocol = build_prospective_protocol()

    # Append Phase 2 confirmation records into central registry without overwriting Phase 1 (346 records)
    for row in results["FRENTE_A"]["consolidated_1000_ledger"]:
        asset = row["asset"]
        cls = "PROMISING_RESEARCH" if (asset in ("ETH", "SOL") and row["net_return_pct"] > 0) else "INCONCLUSIVE"
        registry.record(
            family="Q05_FUNDING_CARRY",
            variant="P2_CONSOLIDATED_1H_LEDGER_MA21_THR1.0bps",
            asset=asset,
            market="spot_perp_basis",
            timeframe="1h",
            split="dev_val_70pct",
            dataset_hash=data_manifest["datasets"].get(f"binanceusdm_mark_{asset}_1h", {}).get("sha256", "sync1h")[:16],
            params={"ma_steps_8h": 21, "threshold_bps": 1.0, "init_capital": 1000.0},
            cost_model="spot_plus_perp_1h_mtm_basis",
            prior_exposure={"holdout_preserved": True},
            metrics=row,
            classification=cls,
            decision="PHASE2_VALIDATED_PRIMARY" if asset in ("ETH", "SOL") else "PHASE2_SECONDARY_REFERENCE",
            notes="Phase 2 1h synchronized Spot+Perp+Mark+Funding ledger validation.",
        )

    for rec_row in results["FRENTE_B"]["engine_reconciliation"]:
        registry.record(
            family="Q01_TSMOM",
            variant=f"P2_RECONCILED_{rec_row['candidate']}",
            asset=rec_row["candidate"],
            market="spot_or_perp",
            timeframe="1d",
            split="dev_val_70pct",
            dataset_hash=rec_row["phase1_experiment_id"],
            params={"reconciled_engines": ["ExecSim", "VectorBT", "NautilusTrader"]},
            cost_model="reconciled_m1.0",
            prior_exposure={"holdout_preserved": True},
            metrics=rec_row,
            classification="INCONCLUSIVE",
            decision="PHASE2_RECONCILED_FROZEN_CONFIRMATION",
            notes="Phase 2 cross-engine reconciliation; remains INCONCLUSIVE pending prospective validation.",
        )

    registry.export_summary()
    final_count = len(registry.all_records())
    prio.log(2, "PHASE2_COMPLETE", "COMPLETE", f"Phase 2 complete. Registry records: {initial_count} -> {final_count}")
    return {
        "audit": audit,
        "data_manifest": data_manifest,
        "frente_a": results["FRENTE_A"],
        "frente_b": results["FRENTE_B"],
        "protocol": protocol,
        "registry_count_before": initial_count,
        "registry_count_after": final_count,
    }


if __name__ == "__main__":
    out = run_phase2()
    print("Phase 2 complete! Registry:", out["registry_count_before"], "->", out["registry_count_after"])
