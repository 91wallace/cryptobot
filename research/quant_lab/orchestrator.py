"""Multi-wave Quant Research Lab orchestrator with bounded parallelism, global BH-FDR & handoff export."""

from __future__ import annotations

import json
import os
os.environ.setdefault("MPLBACKEND", "Agg")
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.catalog import PriorityLogger, export_catalog_json
from research.quant_lab.data_manager import build_all_datasets, fetch_and_save_kucoin_specs
from research.quant_lab.families.q01_tsmom import run_q01_research
from research.quant_lab.families.q02_mean_reversion import run_q02_research
from research.quant_lab.families.q03_csmom import run_q03_research
from research.quant_lab.families.wave2_wave3 import (
    run_q04_stat_arb,
    run_q05_funding_carry,
    run_q06_vol_risk_premium,
    run_q07_liquidity_sweep,
    run_q08_ofi,
)
from research.quant_lab.registry import ExperimentRegistry
from research.quant_lab.stats import benjamini_hochberg


def run_all_waves(max_workers: int = 4) -> Dict[str, Any]:
    """Execute shared infrastructure, Wave 1 (parallel), Wave 2 (parallel), Wave 3 (parallel) & global FDR."""
    export_catalog_json()
    prio = PriorityLogger()
    registry = ExperimentRegistry()

    prio.log(0, "SHARED_INFRA", "START", "Build immutable datasets, KuCoin specs & manifest")
    manifest = build_all_datasets(days_daily_4h=1825, days_1h=1825)
    kucoin_specs = fetch_and_save_kucoin_specs()

    # Wave 1: Q01, Q02, Q03 in parallel
    prio.log(1, "WAVE_1", "START", "Launch Q01_TSMOM, Q02_MEAN_REVERSION, Q03_CSMOM in parallel")
    wave_results: Dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=min(3, max_workers)) as pool:
        futs = {
            pool.submit(run_q01_research, registry, manifest, kucoin_specs): "Q01_TSMOM",
            pool.submit(run_q02_research, registry, manifest, kucoin_specs): "Q02_MEAN_REVERSION",
            pool.submit(run_q03_research, registry, manifest): "Q03_CSMOM",
        }
        for fut in as_completed(futs):
            fam = futs[fut]
            wave_results[fam] = fut.result()
            prio.log(1, fam, "COMPLETE", f"{fam} finished Wave 1 execution")

    # Wave 2: Q04, Q05 in parallel
    prio.log(2, "WAVE_2", "START", "Launch Q04_STAT_ARB and Q05_FUNDING_CARRY in parallel")
    with ThreadPoolExecutor(max_workers=min(2, max_workers)) as pool:
        futs = {
            pool.submit(run_q04_stat_arb, registry, manifest): "Q04_STAT_ARB",
            pool.submit(run_q05_funding_carry, registry, manifest): "Q05_FUNDING_CARRY",
        }
        for fut in as_completed(futs):
            fam = futs[fut]
            wave_results[fam] = fut.result()
            prio.log(2, fam, "COMPLETE", f"{fam} finished Wave 2 execution")

    # Wave 3: Q06, Q07, Q08 in parallel
    prio.log(3, "WAVE_3", "START", "Launch Q06_VOL_RISK_PREMIUM, Q07_LIQUIDITY_SWEEP, Q08_OFI in parallel")
    with ThreadPoolExecutor(max_workers=min(3, max_workers)) as pool:
        futs = {
            pool.submit(run_q06_vol_risk_premium, registry): "Q06_VOL_RISK_PREMIUM",
            pool.submit(run_q07_liquidity_sweep, registry, manifest, kucoin_specs): "Q07_LIQUIDITY_SWEEP",
            pool.submit(run_q08_ofi, registry): "Q08_OFI",
        }
        for fut in as_completed(futs):
            fam = futs[fut]
            wave_results[fam] = fut.result()
            prio.log(3, fam, "COMPLETE", f"{fam} finished Wave 3 execution")

    # Global BH-FDR across all evaluated active hypotheses (excluding passive controls & data-insufficient audits)
    all_recs = registry.all_records()
    active_recs = [
        r
        for r in all_recs
        if not r["variant"].startswith("CTRL_")
        and r["classification"] != "DATA_INSUFFICIENT"
        and "p_value" in r.get("metrics", {})
    ]
    if active_recs:
        global_q = benjamini_hochberg([float(r["metrics"]["p_value"]) for r in active_recs])
        for rec, gq in zip(active_recs, global_q):
            rec["metrics"]["global_q_fdr"] = round(gq, 6)

    reg_summary_path = registry.export_summary()
    reg_summary = json.loads(reg_summary_path.read_text(encoding="utf-8"))

    # Consolidated cross-family handoff JSON
    handoff = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_experiments": reg_summary["total_experiments"],
        "by_family": reg_summary["by_family"],
        "by_classification": reg_summary["by_classification"],
        "global_top_hypotheses": sorted(
            [
                {
                    "experiment_id": r["experiment_id"],
                    "family": r["family"],
                    "variant": r["variant"],
                    "asset": r["asset"],
                    "market": r["market"],
                    "timeframe": r["timeframe"],
                    "params": r["params"],
                    "net_return_pct": r["metrics"].get("net_return_pct"),
                    "cagr_pct": r["metrics"].get("cagr_pct"),
                    "sharpe": r["metrics"].get("sharpe"),
                    "max_drawdown_pct": r["metrics"].get("max_drawdown_pct"),
                    "p_value": r["metrics"].get("p_value"),
                    "q_fdr": r["metrics"].get("q_fdr"),
                    "global_q_fdr": r["metrics"].get("global_q_fdr"),
                    "classification": r["classification"],
                }
                for r in active_recs
            ],
            key=lambda x: (x["sharpe"] or -999.0),
            reverse=True,
        )[:25],
    }
    (ARTIFACTS_DIR / "handoff_summary.json").write_text(
        json.dumps(handoff, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return {"handoff": handoff, "waves": wave_results}


if __name__ == "__main__":
    res = run_all_waves(max_workers=4)
    print("Quant Research Lab orchestration complete!")
    print("Total experiments:", res["handoff"]["total_experiments"])
    print("By classification:", res["handoff"]["by_classification"])
