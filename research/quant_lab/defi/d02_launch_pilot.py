"""Read-only new-pool cohort snapshot and route sellability pilot."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from research.quant_lab.defi.sources import BnbRpc, GeckoTerminal, JupiterQuote

ROOT = Path(__file__).resolve().parents[3]
WBNB = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
USDT = "0x55d398326f99059ff775485246999027b3197955"
PANCAKE_ROUTER_V2 = "0x10ed43c718714eb63d5aa57b78b54704e256024e"
SOL = JupiterQuote.SOL
PUMP_CURVE_PROGRAM = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"


def _word_int(value: int) -> str:
    return format(value, "064x")


def _word_address(value: str) -> str:
    return value.lower().removeprefix("0x").rjust(64, "0")


def _token_id(pool: Dict[str, Any], name: str) -> str:
    return ((pool.get("relationships", {}).get(name, {}).get("data") or {}).get("id") or "").split("_", 1)[-1]


def _pool_row(pool: Dict[str, Any]) -> Dict[str, Any]:
    a = pool.get("attributes") or {}
    rel = pool.get("relationships") or {}
    return {
        "pool_id": pool.get("id"), "pool_address": a.get("address"), "name": a.get("name"),
        "pool_created_at": a.get("pool_created_at"), "dex_id": (rel.get("dex", {}).get("data") or {}).get("id"),
        "base_token": _token_id(pool, "base_token"), "quote_token": _token_id(pool, "quote_token"),
        "price_usd": a.get("base_token_price_usd"), "reserve_usd": a.get("reserve_in_usd"),
        "volume_usd": a.get("volume_usd"), "source": "GeckoTerminal new_pools; candidate not preselected by outcome",
    }


def _detail_metrics(gecko: GeckoTerminal, network: str, pool_address: str) -> Dict[str, Any]:
    detail = gecko.pool(network, pool_address)
    a = (detail.get("data") or {}).get("attributes") or {}
    return {
        "reserve_usd": a.get("reserve_in_usd"), "pool_created_at": a.get("pool_created_at"),
        "volume_usd": a.get("volume_usd"), "transactions": a.get("transactions"),
        "price_change_percentage": a.get("price_change_percentage"),
        "latency_ms": detail.get("_latency_ms"),
    }


def _jupiter_quote(api: JupiterQuote, inp: str, out: str, amount: int) -> Dict[str, Any]:
    # Jupiter quote response identifies the concrete AMM key; both directions are queried.
    try:
        return api.quote_v1(inp, out, amount)
    except Exception as exc:
        return {"_error": str(exc)}


def _bsc_sellability(token: str, decimals: int, rpc: BnbRpc, bnb_usd: float) -> Dict[str, Any]:
    # Router getAmountsOut(uint256,address[]) through WBNB for ~$5 notional.
    # This is a read-only simulated call. Revert means no route through this router,
    # not proof of a honeypot; fee-on-transfer tokens may need supporting variants.
    amount_in = round(5.0 / bnb_usd * 10**18)
    data = "0xd06ca61f" + _word_int(amount_in) + _word_int(64) + _word_int(2) + _word_address(WBNB) + _word_address(token)
    started = time.perf_counter()
    response = rpc.call(PANCAKE_ROUTER_V2, data, "latest")
    if "error" in response:
        return {"status": "ENTRY_NO_ROUTE_OR_REVERT", "error": response["error"], "is_honeypot": "UNKNOWN", "latency_ms": round((time.perf_counter() - started) * 1000, 3)}
    raw = response.get("result", "0x")
    values = [int(raw[i:i + 64], 16) for i in range(2, len(raw), 64) if len(raw[i:i + 64]) == 64]
    if len(values) < 3:
        return {"status": "DECODE_ERROR", "is_honeypot": "UNKNOWN", "raw": raw}
    token_out = values[-1]
    sell_data = "0xd06ca61f" + _word_int(token_out) + _word_int(64) + _word_int(2) + _word_address(token) + _word_address(WBNB)
    sell = rpc.call(PANCAKE_ROUTER_V2, sell_data, "latest")
    if "error" in sell:
        return {"status": "ENTRY_QUOTED_EXIT_NO_ROUTE_OR_REVERT", "input_wbnb_raw": amount_in,
                "token_out_raw": token_out, "token_out": token_out / 10**decimals,
                "sell_error": sell["error"], "is_honeypot": "UNKNOWN",
                "latency_ms": round((time.perf_counter() - started) * 1000, 3)}
    raw_sell = sell.get("result", "0x")
    sell_values = [int(raw_sell[i:i + 64], 16) for i in range(2, len(raw_sell), 64) if len(raw_sell[i:i + 64]) == 64]
    returned = sell_values[-1] if len(sell_values) >= 3 else 0
    pnl = (returned - amount_in) / 1e18 * bnb_usd if returned else None
    return {"status": "ENTRY_AND_EXIT_QUOTES", "size_usd": 5.0, "bnb_usd_reference": bnb_usd,
            "input_wbnb_raw": amount_in, "token_out_raw": token_out, "token_out": token_out / 10**decimals,
            "returned_wbnb_raw": returned or None, "gross_pnl_usd_before_gas": round(pnl, 8) if pnl is not None else None,
            "is_honeypot": "UNKNOWN", "execution_confirmed": False,
            "latency_ms": round((time.perf_counter() - started) * 1000, 3)}


def _erc20_decimals(token: str, rpc: BnbRpc) -> int:
    response = rpc.call(token, "0x313ce567", "latest")
    if "error" in response or "result" not in response:
        raise ValueError("ERC20 decimals() failed: {}".format(response.get("error")))
    return int(response["result"], 16)


def run(output: Path, max_pools_per_chain: int = 20, quote_examples_per_chain: int = 3) -> Dict[str, Any]:
    gecko = GeckoTerminal()
    quote_api = JupiterQuote()
    rpc = BnbRpc()
    bnb_usd = 549.24  # Same-day PancakeSwap V3 USDT/WBNB pool quote captured in D01.
    now = datetime.now(timezone.utc)
    result: Dict[str, Any] = {
        "pilot_id": "D02-LAUNCH-COHORT-SNAPSHOT-001", "retrieved_at_utc": now.isoformat(),
        "classification": "PROSPECTIVE_DISCOVERY_SNAPSHOT", "no_wallet_or_transaction": True,
        "cohort_selection": "All pools in first public new_pools page up to the configured cap; no survivor or return filter.",
        "networks": {}, "limitations": [],
    }
    for network in ("solana", "bsc"):
        try:
            listing = gecko.new_pools(network)
            pools = listing.get("data") or []
            rows = [_pool_row(p) for p in pools[:max_pools_per_chain]]
            result["networks"][network] = {"status": "OK", "source_latency_ms": listing.get("_latency_ms"),
                "all_returned_count": len(pools), "cohort_count": len(rows), "cohort": rows}
            # Add trade counts/unique traders for a small fixed sample, retaining failures.
            for row in rows[:quote_examples_per_chain]:
                try:
                    row["pool_detail"] = _detail_metrics(gecko, network, row["pool_address"])
                except Exception as exc:
                    row["pool_detail"] = {"error": str(exc)}
                if network == "solana":
                    mint = row["base_token"]
                    price_ref = quote_api.client.get("https://api.jup.ag/price/v3", {"ids": SOL})
                    sol_usd = float(price_ref[SOL]["usdPrice"])
                    input_lamports = round(5.0 / sol_usd * 1e9)
                    in_q = _jupiter_quote(quote_api, SOL, mint, input_lamports)
                    if in_q.get("outAmount"):
                        back = _jupiter_quote(quote_api, mint, SOL, int(in_q["outAmount"]))
                    else:
                        back = {"_error": "No successful entry quote; exit quote not attempted"}
                    back_lamports = int(back.get("outAmount", 0) or 0)
                    row["micro_notional_roundtrip"] = {
                        "size_usd": 5.0, "sol_usd_reference": sol_usd,
                        "input_sol_lamports": input_lamports,
                        "returned_sol_lamports": back_lamports or None,
                        "gross_pnl_usd_before_network_fee": round((back_lamports - input_lamports) / 1e9 * sol_usd, 8) if back_lamports else None,
                        "entry_status": "QUOTE_OK" if in_q.get("outAmount") else "NO_ROUTE_OR_ERROR",
                        "entry_output_raw": in_q.get("outAmount"), "entry_error": in_q.get("_error") or in_q.get("error"),
                        "entry_route": in_q.get("routePlan"), "exit_status": "QUOTE_OK" if back.get("outAmount") else "NO_ROUTE_OR_ERROR",
                        "exit_output_raw": back.get("outAmount"), "exit_error": back.get("_error") or back.get("error"),
                        "exit_route": back.get("routePlan"), "execution_confirmed": False,
                    }
                else:
                    token = row["base_token"]
                    try:
                        dec = _erc20_decimals(token, rpc)
                        row["token_metadata"] = {"address": token, "decimals": dec, "source": "BSC eth_call decimals()"}
                        row["micro_notional_sellability"] = _bsc_sellability(token, dec, rpc, bnb_usd)
                    except Exception as exc:
                        row["token_metadata"] = {"error": str(exc)}
                        row["micro_notional_sellability"] = {"status": "UNKNOWN", "error": str(exc), "is_honeypot": "UNKNOWN"}
        except Exception as exc:
            result["networks"][network] = {"status": "ERROR", "error": str(exc), "cohort": []}
        time.sleep(2.2)
    result["limitations"].extend([
        "New-pool feed is a discovery source, not a complete launch universe; tokens never indexed by the provider may be missing.",
        "No launch-level backfill API was confirmed. Current discovery is prospective from retrieval time; no historical return is inferred.",
        "Solana quote round trips use two sequential router quotes and do not simulate pool state transition; no transaction success probability or priority-fee model is available from these responses.",
        "BSC Router getAmountsOut reverts are recorded as no route/revert and do not establish fraud. Contract tax, owner privileges and selling restrictions need contract-specific inspection.",
        "Wallet cohort, bonding curve state, buyer growth and developer wallet history require transaction/program event indexing beyond current feed fields.",
    ])
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    return result


if __name__ == "__main__":
    print(json.dumps(run(ROOT / "research/quant_lab/artifacts/defi/d02_launch_cohorts.jsonl"), indent=2))

