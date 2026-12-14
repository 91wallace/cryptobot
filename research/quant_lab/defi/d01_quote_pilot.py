"""D01 read-only cross-pool quote pilot; estimates are not executions."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research.quant_lab.defi.sources import BnbRpc, GeckoTerminal, JupiterQuote


PREREGISTERED = {
    "pilot_id": "D01-QUOTE-SNAPSHOT-001",
    "freeze_utc": "2026-11-30T14:45:00Z",
    "hypothesis": "Public pool and aggregator executable quotes may reveal repeated same-chain price dispersion after estimated pool fees and network costs.",
    "scope": ["D01-B", "D01-D", "D01-E"],
    "networks": ["solana", "bsc"],
    "assets": {"solana": ["SOL", "USDC"], "bsc": ["WBNB", "USDT", "USDC"]},
    "sizes_usd": [5, 10, 25, 50, 100, 250, 500],
    "sample_plan": "One discovery snapshot now, then one snapshot per minute for 24 hours if manually invoked; preserve all observations and failed/no-route quotes.",
    "candidate_rule": "Quote equal input amounts into candidate pools, then quote the actual output back to the input asset; only a full route with output above input plus all fixed/variable costs is executable-positive. Current API-only pilot records source quotes and does not infer this condition from spot prices.",
    "costs": "Record aggregator output, impact, pool fee metadata when available, RPC base fee, priority fee quote when available, and request latency; report missing costs as unknown and candidate as non-profitable/unevaluable.",
    "controls": ["no trade/no-opportunity", "single-pool spot-price comparison diagnostic"],
    "inference_limit": "A single snapshot is descriptive only. No monthly-return estimate, no historical claim from OHLCV, and no atomic execution claim.",
}


def _attributes(pool: Dict[str, Any]) -> Dict[str, Any]:
    return (pool.get("attributes") or {}) if isinstance(pool, dict) else {}


def collect_snapshot(output: Path, max_pools: int = 5) -> Dict[str, Any]:
    gecko = GeckoTerminal()
    started = time.perf_counter()
    result: Dict[str, Any] = {
        "pilot_id": PREREGISTERED["pilot_id"],
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "classification": "DESCRIPTIVE_QUOTE_SNAPSHOT",
        "estimates_are_execution": False,
        "no_trade_or_wallet_actions": True,
        "network_results": {},
        "limitations": [],
    }
    for network in ("solana", "bsc"):
        try:
            listing = gecko.new_pools(network)
            pools = listing.get("data") or []
            selected = pools[:max_pools]
            pool_rows: List[Dict[str, Any]] = []
            for pool in selected:
                attrs = _attributes(pool)
                pool_id = str(pool.get("id", ""))
                address = pool_id.split("_", 1)[-1]
                row = {
                    "pool_id": pool_id,
                    "address": address,
                    "name": attrs.get("name"),
                    "dex": attrs.get("dex_id"),
                    "base_token_price_usd": attrs.get("base_token_price_usd"),
                    "quote_token_price_usd": attrs.get("quote_token_price_usd"),
                    "reserve_in_usd": attrs.get("reserve_in_usd"),
                    "volume_usd": attrs.get("volume_usd"),
                    "pool_created_at": attrs.get("pool_created_at"),
                    "base_token_id": (pool.get("relationships", {}).get("base_token", {}).get("data") or {}).get("id"),
                    "quote_token_id": (pool.get("relationships", {}).get("quote_token", {}).get("data") or {}).get("id"),
                    "dex_id": (pool.get("relationships", {}).get("dex", {}).get("data") or {}).get("id"),
                    "price_quote_source": "GeckoTerminal metadata; not executable route output",
                }
                pool_rows.append(row)
            result["network_results"][network] = {
                "status": "OK",
                "source": "GeckoTerminal public API v2",
                "listing_latency_ms": listing.get("_latency_ms"),
                "listing_total_returned": len(pools),
                "pools": pool_rows,
            }
        except Exception as exc:
            result["network_results"][network] = {"status": "ERROR", "error": str(exc)}
    try:
        chain_id = BnbRpc().chain_id()
        result["bnb_rpc"] = {"status": "OK", "chain_id": chain_id, "expected_chain_id": 56, "matches": chain_id == 56}
    except Exception as exc:
        result["bnb_rpc"] = {"status": "ERROR", "error": str(exc)}
    result["elapsed_ms"] = round((time.perf_counter() - started) * 1000, 3)
    result["limitations"].extend([
        "This initial pilot is one point-in-time snapshot and cannot support frequency, persistence, monthly return, or capital efficiency estimates.",
        "Pool listing prices and reserves are screening data. No route-level round trip across independent venues has been computed yet.",
        "Historical OHLCV cannot reconstruct exact pool reserves or quote impact at each historical swap.",
        "No native Solana transaction simulation or BNB eth_call state override was performed; no signer, wallet, key, or mainnet transaction was used.",
    ])
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="research/quant_lab/artifacts/defi/d01_quote_snapshots.jsonl")
    parser.add_argument("--max-pools", type=int, default=5)
    args = parser.parse_args()
    record = collect_snapshot(Path(args.output), args.max_pools)
    print(json.dumps({
        "pilot_id": record["pilot_id"],
        "classification": record["classification"],
        "networks": {k: {"status": v.get("status"), "pool_count": len(v.get("pools", []))} for k, v in record["network_results"].items()},
        "bnb_rpc": record["bnb_rpc"],
        "elapsed_ms": record["elapsed_ms"],
    }, indent=2))


if __name__ == "__main__":
    main()

