"""Solana same-chain cycle and venue-filtered quote sample (read-only)."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from research.quant_lab.defi.sources import JsonHttpClient, JupiterQuote

ROOT = Path(__file__).resolve().parents[3]
SOL = JupiterQuote.SOL
USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
SIZE_USD = [5, 10, 25, 50, 100, 250, 500]
VENUES = ["Raydium CLMM", "Whirlpool", "Meteora DLMM", "Raydium", "Orca V2"]
CROSS_SIZES_USD = [5, 25, 100, 500]


def run(output: Path) -> Dict[str, Any]:
    # V1 is used only for venue filtering and routePlan pool IDs; it is legacy.
    client = JsonHttpClient(min_interval_seconds=2.1, cache_ttl_seconds=0.0)
    api = JupiterQuote(client)
    reference = client.get("https://api.jup.ag/price/v3", {"ids": SOL})
    sol_usd = float(reference[SOL]["usdPrice"])
    fee_samples = client.post("https://api.mainnet-beta.solana.com", {
        "jsonrpc": "2.0", "id": 1, "method": "getRecentPrioritizationFees", "params": [],
    }).get("result", [])
    priority_lamports = sorted(int(x.get("prioritizationFee", 0)) for x in fee_samples)
    priority_p90 = priority_lamports[min(len(priority_lamports) - 1, int(len(priority_lamports) * 0.9))] if priority_lamports else None
    # A pair of sequential signed swaps requires two base signature fees. This is
    # only a lower bound; priority fee and failure/landing costs remain excluded.
    base_fee_lamports = 2 * 5000
    min_base_fee_usd = base_fee_lamports / 1e9 * sol_usd
    rows: List[Dict[str, Any]] = []
    for usd in SIZE_USD:
        amount_sol = round(usd / sol_usd * 1e9)
        buy = api.quote_v1(SOL, USDT, amount_sol)
        buy_out = int(buy.get("outAmount", 0) or 0)
        buy_min = int(buy.get("otherAmountThreshold", buy_out) or buy_out)
        sell = api.quote_v1(USDT, SOL, buy_min) if buy_min else {"error": "No entry route"}
        sell_out = int(sell.get("outAmount", 0) or 0)
        sell_min = int(sell.get("otherAmountThreshold", sell_out) or sell_out)
        slot_buy = buy.get("contextSlot")
        slot_sell = sell.get("contextSlot")
        gross = (sell_min - amount_sol) / 1e9 * sol_usd if sell_min else None
        rows.append({
            "type": "AGGREGATOR_FULL_CYCLE", "size_usd": usd, "input_sol_lamports": amount_sol,
            "buy_usdt_expected_raw": buy_out or None, "buy_usdt_min_raw": buy_min or None,
            "sell_sol_expected_lamports": sell_out or None, "sell_sol_min_lamports": sell_min or None,
            "gross_pnl_usd_before_network_cost": round(gross, 8) if gross is not None else None,
            "gross_return_pct": round(gross / usd * 100, 8) if gross is not None else None,
            "two_tx_base_fee_lower_bound_usd": round(min_base_fee_usd, 8),
            "pnl_after_base_fee_upper_bound_usd": round(gross - min_base_fee_usd, 8) if gross is not None else None,
            "context_slots": [slot_buy, slot_sell], "same_reported_slot": bool(slot_buy and slot_buy == slot_sell),
            "buy_route": buy.get("routePlan"), "sell_route": sell.get("routePlan"),
            "buy_price_impact_fraction": buy.get("priceImpactPct"), "sell_price_impact_fraction": sell.get("priceImpactPct"),
            "status": ("TWO_QUOTES_SAME_SLOT" if slot_buy and slot_buy == slot_sell else "TWO_QUOTES_DIFFERENT_SLOTS") if sell_out else "ROUTE_FAILED",
            "network_cost_usd": None, "net_pnl_usd": None,
        })
        time.sleep(2.1)
    # A cross-pool screen compares independent pool IDs in the forward direction.
    # The route reversal per venue is queried and amountOut is passed through exactly.
    for usd in SIZE_USD:
        amount_sol = round(usd / sol_usd * 1e9)
        venue_results = []
        for venue in VENUES:
            buy = api.quote_v1(SOL, USDT, amount_sol, dexes=venue)
            buy_out = int(buy.get("outAmount", 0) or 0)
            buy_min = int(buy.get("otherAmountThreshold", buy_out) or buy_out)
            sell = api.quote_v1(USDT, SOL, buy_min, dexes=venue) if buy_min else {"error": "No entry route"}
            sell_out = int(sell.get("outAmount", 0) or 0)
            sell_min = int(sell.get("otherAmountThreshold", sell_out) or sell_out)
            gross = (sell_min - amount_sol) / 1e9 * sol_usd if sell_min else None
            venue_results.append({
                "venue_filter": venue, "status": "TWO_LEGS_QUOTED" if sell_out else "NO_ROUTE_OR_ERROR",
                "pool_ids": [[x.get("swapInfo", {}).get("ammKey") for x in (buy.get("routePlan") or [])],
                             [x.get("swapInfo", {}).get("ammKey") for x in (sell.get("routePlan") or [])]],
                "route_labels": [[x.get("swapInfo", {}).get("label") for x in (buy.get("routePlan") or [])],
                                 [x.get("swapInfo", {}).get("label") for x in (sell.get("routePlan") or [])]],
                "buy_usdt_expected_raw": buy_out or None, "buy_usdt_min_raw": buy_min or None,
                "sell_sol_expected_lamports": sell_out or None, "sell_sol_min_lamports": sell_min or None,
                "gross_pnl_usd_before_network_cost": round(gross, 8) if gross is not None else None,
                "two_tx_base_fee_lower_bound_usd": round(min_base_fee_usd, 8),
                "pnl_after_base_fee_upper_bound_usd": round(gross - min_base_fee_usd, 8) if gross is not None else None,
                "slots": [buy.get("contextSlot"), sell.get("contextSlot")],
                "buy_error": buy.get("errorCode") or buy.get("error"), "sell_error": sell.get("errorCode") or sell.get("error"),
            })
            time.sleep(2.1)
        rows.append({"type": "VENUE_FILTERED_FULL_CYCLES", "size_usd": usd, "input_sol_lamports": amount_sol,
                     "venues": venue_results, "network_cost_usd": None,
                     "atomicity": "Each quote reads current pre-trade state; same/near slot does not apply intermediate pool mutation."})
    # Cross-venue DEXDEX cycles: buy at one venue, then sell the exact returned
    # USDT amount at each different venue. Keep the matrix bounded to 4 notionals.
    for usd in CROSS_SIZES_USD:
        amount_sol = round(usd / sol_usd * 1e9)
        buys = {}
        for venue in VENUES:
            buys[venue] = api.quote_v1(SOL, USDT, amount_sol, dexes=venue)
            time.sleep(2.1)
        crosses = []
        for buy_venue in VENUES:
            buy = buys[buy_venue]
            received_expected = int(buy.get("outAmount", 0) or 0)
            received = int(buy.get("otherAmountThreshold", received_expected) or received_expected)
            if not received:
                for sell_venue in VENUES:
                    if sell_venue != buy_venue:
                        crosses.append({"buy_venue": buy_venue, "sell_venue": sell_venue,
                                        "status": "BUY_NO_ROUTE", "buy_error": buy.get("errorCode") or buy.get("error")})
                continue
            for sell_venue in VENUES:
                if sell_venue == buy_venue:
                    continue
                sell = api.quote_v1(USDT, SOL, received, dexes=sell_venue)
                returned = int(sell.get("outAmount", 0) or 0)
                returned_min = int(sell.get("otherAmountThreshold", returned) or returned)
                pnl = (returned_min - amount_sol) / 1e9 * sol_usd if returned_min else None
                buy_pools = [x.get("swapInfo", {}).get("ammKey") for x in buy.get("routePlan", [])]
                sell_pools = [x.get("swapInfo", {}).get("ammKey") for x in sell.get("routePlan", [])]
                crosses.append({
                    "buy_venue": buy_venue, "sell_venue": sell_venue,
                    "status": "TWO_INDEPENDENT_VENUE_QUOTES" if returned else "SELL_NO_ROUTE_OR_ERROR",
                    "different_pool_ids": bool(buy_pools and sell_pools and set(buy_pools).isdisjoint(sell_pools)),
                    "buy_pool_ids": buy_pools, "sell_pool_ids": sell_pools,
                    "buy_labels": [x.get("swapInfo", {}).get("label") for x in buy.get("routePlan", [])],
                    "sell_labels": [x.get("swapInfo", {}).get("label") for x in sell.get("routePlan", [])],
                    "buy_out_usdt_expected_raw": received_expected, "buy_out_usdt_min_raw": received,
                    "returned_sol_expected_lamports": returned or None, "returned_sol_min_lamports": returned_min or None,
                    "gross_pnl_usd_before_network_cost": round(pnl, 8) if pnl is not None else None,
                    "two_tx_base_fee_lower_bound_usd": round(min_base_fee_usd, 8),
                    "pnl_after_base_fee_upper_bound_usd": round(pnl - min_base_fee_usd, 8) if pnl is not None else None,
                    "slots": [buy.get("contextSlot"), sell.get("contextSlot")],
                    "sell_error": sell.get("errorCode") or sell.get("error"),
                    "network_cost_usd": None,
                })
                time.sleep(2.1)
        rows.append({"type": "CROSS_VENUE_FULL_CYCLES", "size_usd": usd,
                     "input_sol_lamports": amount_sol, "cycles": crosses,
                     "atomicity": "Sequential pre-trade quotes. Pool IDs are explicitly checked; no state changes or atomic simulation."})
    result = {
        "pilot_id": "D01-SOLANA-CYCLES-001", "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "classification": "SEQUENTIAL_EXECUTABLE_QUOTES_NOT_ATOMIC_SIMULATION",
        "source": "Jupiter legacy venue-filterable quote endpoint; v1 is used for diagnostic only",
        "stablecoin": {"symbol": "USDT", "mint": USDT}, "sol_usd_reference": sol_usd,
        "sol_price_source_slot": reference[SOL].get("blockId"), "sizes_usd": SIZE_USD,
        "network_fee": {"two_transaction_base_fee_lower_bound_usd": min_base_fee_usd,
                         "two_transaction_base_fee_lamports": base_fee_lamports,
                         "recent_priority_fee_sample_count": len(priority_lamports),
                         "recent_priority_fee_p90_micro_lamports_per_cu": priority_p90,
                         "priority_fee_in_cost": False, "full_net_pnl": "N/A: compute limit, priority settings, landing/failure costs, and atomic simulation unavailable"},
        "rows": rows,
        "limitations": ["Two quotes do not mutate pool reserves; this is not same-state atomic execution simulation.",
                        "No transaction was built, simulated, signed, or broadcast.",
                        "A route through an aggregator may span multiple venues; routePlan pool IDs must be inspected before claiming independence.",
                        "Legacy venue filtering is unstable; provider 400/no-route outcomes are retained.",
                        "No observation duration or opportunity frequency inference from this bounded sample."],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    return result


if __name__ == "__main__":
    print(json.dumps(run(ROOT / "research/quant_lab/artifacts/defi/d01_solana_cycles.jsonl"), indent=2))

