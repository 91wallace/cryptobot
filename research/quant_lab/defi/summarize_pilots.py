"""Offline aggregation of the latest bounded D01/D02 discovery pilots."""
from __future__ import annotations

import json
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List

ROOT = Path(__file__).resolve().parents[3]
ART = ROOT / "research/quant_lab/artifacts/defi"


def _last_jsonl(path: Path) -> Dict[str, Any]:
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not lines:
        raise ValueError("No records: {}".format(path))
    return json.loads(lines[-1])


def _percent(values: Iterable[float]) -> List[float]:
    return [float(x) for x in values if x is not None]


def summarize() -> Dict[str, Any]:
    sol = _last_jsonl(ART / "d01_solana_cycles.jsonl")
    bnb = _last_jsonl(ART / "d01_bnb_quoter.jsonl")
    d02 = _last_jsonl(ART / "d02_launch_cohorts.jsonl")
    base_sig_usd = 2 * 5000 / 1e9 * float(sol["sol_usd_reference"])

    sol_aggregate = [r for r in sol["rows"] if r["type"] == "AGGREGATOR_FULL_CYCLE"]
    sol_venue = [r for r in sol["rows"] if r["type"] == "VENUE_FILTERED_FULL_CYCLES"]
    sol_cross = [r for r in sol["rows"] if r["type"] == "CROSS_VENUE_FULL_CYCLES"]
    venue_cycles = [v for r in sol_venue for v in r["venues"]]
    cross_cycles = [c for r in sol_cross for c in r["cycles"]]
    cross_valid = [c for c in cross_cycles if c.get("status") == "TWO_INDEPENDENT_VENUE_QUOTES" and c.get("different_pool_ids")]
    bnb_internal = [r for r in bnb["rows"] if r["status"] == "TWO_QUOTES_LATEST" and not r.get("type")]
    bnb_stable = [r for r in bnb["rows"] if r.get("type") == "STABLECOIN_TRIANGLE"]
    bnb_cross = [r for r in bnb["rows"] if r["status"] == "CROSS_VENUE_FULL_QUOTES"]
    bnb_triangles = [r for r in bnb["rows"] if r.get("type") == "THREE_ASSET_TRIANGLE"]
    bnb_cross_pool = [r for r in bnb["rows"] if r.get("type") == "CROSS_FEE_TIER_POOL_CYCLE"]

    d02_metrics: Dict[str, Any] = {}
    for network, network_data in d02["networks"].items():
        cohort = network_data.get("cohort", [])
        if network == "solana":
            q = [p.get("micro_notional_roundtrip", {}) for p in cohort]
            enriched = [x for x in q if x]
            pnl = [float(x["gross_pnl_usd_before_network_fee"]) for x in enriched if x.get("gross_pnl_usd_before_network_fee") is not None]
            d02_metrics[network] = {
                "all_discovered_pools": len(cohort), "enriched_examples": len(enriched),
                "entry_quotes": sum(x.get("entry_status") == "QUOTE_OK" for x in enriched),
                "exit_quotes": sum(x.get("exit_status") == "QUOTE_OK" for x in enriched),
                "no_exit_quote": sum(x.get("exit_status") != "QUOTE_OK" for x in enriched),
                "quote_roundtrip_pnl_usd_before_network_fee": pnl,
                "positive_roundtrips_before_network_fee": sum(x > 0 for x in pnl),
            }
        else:
            q = [p.get("micro_notional_sellability", {}) for p in cohort]
            enriched = [x for x in q if x]
            pnl = [float(x["gross_pnl_usd_before_gas"]) for x in enriched if x.get("gross_pnl_usd_before_gas") is not None]
            d02_metrics[network] = {
                "all_discovered_pools": len(cohort), "enriched_examples": len(enriched),
                "entry_and_exit_quotes": sum(x.get("status") == "ENTRY_AND_EXIT_QUOTES" for x in enriched),
                "entry_no_route_or_revert": sum(x.get("status") == "ENTRY_NO_ROUTE_OR_REVERT" for x in enriched),
                "entry_quoted_exit_no_route": sum(x.get("status") == "ENTRY_QUOTED_EXIT_NO_ROUTE_OR_REVERT" for x in enriched),
                "quote_roundtrip_pnl_usd_before_gas": pnl,
                "positive_roundtrips_before_gas": sum(x > 0 for x in pnl),
            }

    return {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "classification": "SHORT_WINDOW_DESCRIPTIVE_QUOTES_NOT_EXECUTIONS",
        "source_record_times": {"solana_d01": sol["retrieved_at_utc"], "bnb_d01": bnb["retrieved_at_utc"], "d02": d02["retrieved_at_utc"]},
        "solana": {
            "reference_sol_usd": sol["sol_usd_reference"], "size_usd": sol["sizes_usd"],
            "aggregate_cycle_quotes": {"count": len(sol_aggregate), "positive_gross": sum((r.get("gross_pnl_usd_before_network_cost") or 0) > 0 for r in sol_aggregate),
                "rows": [{"size_usd": r["size_usd"], "gross_pnl_usd": r.get("gross_pnl_usd_before_network_cost"),
                          "after_two_base_fees_upper_bound_usd": round(r["gross_pnl_usd_before_network_cost"] - base_sig_usd, 8) if r.get("gross_pnl_usd_before_network_cost") is not None else None,
                          "same_slot": r.get("same_reported_slot")} for r in sol_aggregate]},
            "two_venue_same_venue_cycles": {"count": len(venue_cycles), "successful_quotes": sum(v.get("status") == "TWO_LEGS_QUOTED" for v in venue_cycles),
                "positive_gross": sum((v.get("gross_pnl_usd_before_network_cost") or 0) > 0 for v in venue_cycles),
                "positive_after_base_fee_upper_bound": sum((v.get("gross_pnl_usd_before_network_cost") or 0) - base_sig_usd > 0 for v in venue_cycles),
                "gross_pnl_min_max_usd": [min(_percent(v.get("gross_pnl_usd_before_network_cost") for v in venue_cycles)), max(_percent(v.get("gross_pnl_usd_before_network_cost") for v in venue_cycles))]},
            "cross_venue_cycles": {"count": len(cross_cycles), "distinct_pool_quotes": len(cross_valid),
                "positive_gross": sum((c.get("gross_pnl_usd_before_network_cost") or 0) > 0 for c in cross_valid),
                "positive_after_base_fee_upper_bound": sum((c.get("gross_pnl_usd_before_network_cost") or 0) - base_sig_usd > 0 for c in cross_valid),
                "best_gross_by_size_usd": {str(r["size_usd"]): max((c.get("gross_pnl_usd_before_network_cost") for c in r["cycles"] if c.get("different_pool_ids") and c.get("gross_pnl_usd_before_network_cost") is not None), default=None) for r in sol_cross}},
            "minimum_network_cost_lower_bound_usd_per_two_tx_cycle": round(base_sig_usd, 8),
            "full_net_pnl": "N/A: priority fees, route-specific compute usage, landing/failure risk, and same-state execution not priced.",
        },
        "bnb": {
            "reference_wbnb_usd": bnb["bnb_usd_reference"], "block_tag": "latest; calls sequential, may observe different blocks",
            "same_venue_cycles": {"count": len(bnb_internal), "gross_positive": sum((r.get("pnl_gross_usd") or 0) > 0 for r in bnb_internal),
                "net_positive_after_quoter_gas": sum((r.get("pnl_net_usd_estimated") or 0) > 0 for r in bnb_internal),
                "max_net_pnl_usd": max((r.get("pnl_net_usd_estimated") for r in bnb_internal if r.get("pnl_net_usd_estimated") is not None), default=None)},
            "stablecoin_cycles": {"count": len(bnb_stable), "net_positive_after_quoter_gas": sum((r.get("pnl_net_usd_estimated") or 0) > 0 for r in bnb_stable),
                "best_net_pnl_usd": max((r.get("pnl_net_usd_estimated") for r in bnb_stable if r.get("pnl_net_usd_estimated") is not None), default=None)},
            "three_asset_triangles": {"count": len(bnb_triangles), "successful_quote_cycles": sum(r.get("status") == "THREE_QUOTES_LATEST" for r in bnb_triangles),
                "net_positive_after_quoter_gas": sum((r.get("pnl_net_usd_estimated") or 0) > 0 for r in bnb_triangles),
                "best_net_pnl_usd": max((r.get("pnl_net_usd_estimated") for r in bnb_triangles if r.get("pnl_net_usd_estimated") is not None), default=None)},
            "cross_fee_tier_pool_cycles": {"count": len(bnb_cross_pool), "successful_quote_cycles": sum(r.get("status") == "TWO_POOL_QUOTES_LATEST" for r in bnb_cross_pool),
                "net_positive_after_quoter_gas": sum((r.get("pnl_net_usd_estimated") or 0) > 0 for r in bnb_cross_pool),
                "best_net_pnl_usd": max((r.get("pnl_net_usd_estimated") for r in bnb_cross_pool if r.get("pnl_net_usd_estimated") is not None), default=None)},
            "cross_venue_cycles": {"count": len(bnb_cross),
                "positive_gross": sum((r.get("pancake_to_uniswap_gross_pnl_usd") or 0) > 0 or (r.get("uniswap_to_pancake_gross_pnl_usd") or 0) > 0 for r in bnb_cross),
                "positive_after_estimated_gas": sum((r.get("pancake_to_uniswap_net_pnl_usd_estimated") or 0) > 0 or (r.get("uniswap_to_pancake_net_pnl_usd_estimated") or 0) > 0 for r in bnb_cross),
                "best_net_pnl_usd": max((v for r in bnb_cross for v in [r.get("pancake_to_uniswap_net_pnl_usd_estimated"), r.get("uniswap_to_pancake_net_pnl_usd_estimated")] if v is not None), default=None)},
            "full_net_pnl": "N/A for real execution: no state-mutating same-transaction simulation or transaction failure model.",
        },
        "d02": d02_metrics,
        "monthly_metrics": {"compound_monthly_return_pct": None, "return_last_30d_pct": None, "reason": "Independent size quotes and short-duration snapshots are not a return time series; not annualized."},
        "opportunity_duration": None, "capital_minimum_economic": None, "capital_reuse_rate": None,
        "all_atomic_simulations_succeeded": 0, "real_transactions": 0,
    }


if __name__ == "__main__":
    result = summarize()
    path = ART / "d01_d02_economic_summary.json"
    path.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))

