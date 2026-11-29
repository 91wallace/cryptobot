"""Phase 4 Runner: Execute Frente A, Frente B (Qlib + Factors + Models), Frente C (RD-Agent), Frente D (Data)."""

from __future__ import annotations

import os
os.environ.setdefault("MPLBACKEND", "Agg")
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict

from research.quant_lab.catalog import PriorityLogger
from research.quant_lab.phase4.alpha_discovery import run_alpha_discovery_pipeline
from research.quant_lab.phase4.specialized_data_plans import generate_specialized_data_plans
from research.quant_lab.phase4.tsmom_native_audit import run_frente_a_phase4_audit
from research.quant_lab.registry import ExperimentRegistry


def run_phase4() -> Dict[str, Any]:
    prio = PriorityLogger()
    registry = ExperimentRegistry()
    before = len(registry.all_records())

    prio.log(4, "PHASE4_START", "START", "Run Frente A (TSMOM Native Audit), Frente B/C (Qlib+Alpha+RD-Agent), Frente D (Specialized Data) in parallel")
    results: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = {
            pool.submit(run_frente_a_phase4_audit): "FRENTE_A",
            pool.submit(run_alpha_discovery_pipeline, registry): "FRENTE_BC",
            pool.submit(generate_specialized_data_plans): "FRENTE_D",
        }
        for fut in as_completed(futs):
            tag = futs[fut]
            results[tag] = fut.result()
            prio.log(4, tag, "COMPLETE", f"Phase 4 {tag} complete")

    # Record Phase 4 Alpha Discovery models & top evaluated factors in central registry
    ad = results["FRENTE_BC"]
    for m in ad.get("model_comparisons_val_oos", []):
        registry.record(
            family="Q01_ALPHA_DISCOVERY_P4",
            variant=m["model"],
            asset="BTC_ETH_SOL_BNB",
            market="perp",
            timeframe="1d",
            split="val_20pct_purged_oos",
            dataset_hash="qlib_panel_1d_perp",
            params={"horizon_bars": 7, "embargo_bars": 30},
            cost_model="kucoin_perp_m1.0",
            prior_exposure={"holdout_preserved": True, "prospective_preserved": True},
            metrics=m,
            classification="PROMISING_RESEARCH" if (m["sol_val_exec_sharpe"] > 0.5 and m["val_oos_p_value"] < 0.05) else "INCONCLUSIVE",
            decision="PHASE4_PURGED_OOS_EVALUATED",
        )

    # Record Funding Carry formal archival confirmation
    ca = results["FRENTE_A"]["funding_carry_archival_and_liquidation"]
    registry.record(
        family="Q05_FUNDING_CARRY",
        variant="P4_FORMAL_ARCHIVAL",
        asset="ETH_SOL_BTC",
        market="spot_perp_basis",
        timeframe="1h",
        split="dev_val_70pct",
        dataset_hash="archived_under_p3",
        params={"ma_steps": 21, "threshold_bps": 1.0},
        cost_model="idle_yield_lag_plus_transfer_haircut",
        prior_exposure={"holdout_preserved": True},
        metrics=ca,
        classification="ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS",
        decision="ARCHIVED_ACTIVE_RESEARCH_CLOSED",
        notes="Formal Phase 4 archival preserving Phase 1/2 statistical evidence.",
    )

    registry.export_summary()
    after = len(registry.all_records())
    prio.log(4, "PHASE4_COMPLETE", "COMPLETE", f"Phase 4 complete. Registry: {before} -> {after}")
    return {"frente_a": results["FRENTE_A"], "frente_bc": ad, "frente_d": results["FRENTE_D"], "registry_before": before, "registry_after": after}


if __name__ == "__main__":
    res = run_phase4()
    print("Phase 4 complete! Registry:", res["registry_before"], "->", res["registry_after"])
    print("Promising factors:", res["frente_bc"]["promising_factors_count"], "Rejected:", res["frente_bc"]["rejected_factors_count"])
    for m in res["frente_bc"]["model_comparisons_val_oos"]:
        print(" ", m["model"], "ValIC=", m["val_oos_rank_ic"], "SOL_Exec=", m["sol_val_exec_net_pct"], "SOL_NT=", m["sol_val_native_nt_net_pct"])
