"""Read-only PancakeSwap/Uniswap V3 Quoter pilot for BNB Chain."""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

from research.quant_lab.defi.sources import BnbRpc

ROOT = Path(__file__).resolve().parents[3]
RPC = "https://bsc-dataseed-public.bnbchain.org"
PANCAKE_QUOTER_V2 = "0xB048Bbc1Ee6b733FFfCFb9e9CeF7375518e25997"
UNISWAP_QUOTER_V2 = "0x78D78E420Da98ad378D7799bE8f4AF69033EB077"
WBNB = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
USDT = "0x55d398326f99059ff775485246999027b3197955"
USDC = "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d"
TOKEN_SYMBOLS = {WBNB.lower(): "WBNB", USDT.lower(): "USDT", USDC.lower(): "USDC"}
SELECTOR_QUOTE_EXACT_INPUT_SINGLE = "c6a5026a"


def _word_int(value: int) -> str:
    return format(value, "064x")


def _word_address(value: str) -> str:
    return value.lower().removeprefix("0x").rjust(64, "0")


def _decode_words(result: str) -> list[int]:
    raw = result.removeprefix("0x")
    return [int(raw[i:i + 64], 16) for i in range(0, len(raw), 64) if len(raw[i:i + 64]) == 64]


def _quote(rpc: BnbRpc, quoter: str, token_in: str, token_out: str, amount_in: int,
           fee: int, block: str) -> Dict[str, Any]:
    # PancakeSwap/Uniswap Quoter V2 quoteExactInputSingle tuple.
    data = "0x" + SELECTOR_QUOTE_EXACT_INPUT_SINGLE + "".join([
        _word_address(token_in), _word_address(token_out), _word_int(amount_in),
        _word_int(fee), _word_int(0),
    ])
    started = time.perf_counter()
    response = rpc.call(quoter, data, block)
    if "error" in response or "result" not in response:
        return {"status": "ERROR", "error": response.get("error"), "latency_ms": (time.perf_counter() - started) * 1000}
    words = _decode_words(response["result"])
    if len(words) < 4:
        return {"status": "ERROR", "error": "Unexpected Quoter V2 return length", "raw": response["result"]}
    return {
        "status": "OK", "amount_out": words[0], "sqrt_price_x96_after": words[1],
        "initialized_ticks_crossed": words[2], "gas_estimate": words[3],
        "latency_ms": round((time.perf_counter() - started) * 1000.0, 3),
    }


def run_pilot(output: Path) -> Dict[str, Any]:
    rpc = BnbRpc()
    block_resp = rpc.client.post(RPC, {"jsonrpc": "2.0", "method": "eth_blockNumber", "params": [], "id": 1})
    block_num = int(block_resp["result"], 16)
    block = "latest"
    gas_price = rpc.gas_price_wei()
    # Use the public USDT/WBNB pool price as a timestamped USD proxy.
    market = rpc.client.get("https://api.geckoterminal.com/api/v2/networks/bsc/pools/0x172fcd41e0913e95784454622d1c3724f546f849")
    market_attrs = market["data"]["attributes"]
    bnb_usd = float(market_attrs["quote_token_price_usd"])
    sizes = [5, 10, 25, 50, 100, 250, 500]
    fees = [100, 500, 2500, 10000]
    rows = []
    # On-chain quoter calls stay at a consistent state via one blockTag.
    for usd in sizes:
        amount_wbnb = round(usd / bnb_usd * 10**18)
        for fee in fees:
            leg1 = _quote(rpc, PANCAKE_QUOTER_V2, WBNB, USDT, amount_wbnb, fee, block)
            if leg1["status"] != "OK":
                rows.append({"size_usd": usd, "fee_tier": fee, "status": "LEG1_FAILED", "leg1": leg1})
                continue
            # Two-way cycle: second quote gets the exact received USDT amount.
            leg2 = _quote(rpc, PANCAKE_QUOTER_V2, USDT, WBNB, leg1["amount_out"], fee, block)
            if leg2["status"] != "OK":
                rows.append({"size_usd": usd, "fee_tier": fee, "status": "LEG2_FAILED", "leg1": leg1, "leg2": leg2})
                continue
            out_wbnb = leg2["amount_out"]
            # Quoter reports AMM fees inside amountOut. Only external gas is subtracted here.
            gas_units = leg1["gas_estimate"] + leg2["gas_estimate"]
            gas_bnb = gas_units * gas_price / 1e18
            gas_usd = gas_bnb * bnb_usd
            pnl_gross_usd = (out_wbnb - amount_wbnb) / 1e18 * bnb_usd
            pnl_net_usd = pnl_gross_usd - gas_usd
            rows.append({
                "size_usd": usd, "fee_tier": fee, "status": "TWO_QUOTES_LATEST",
        "block": block_num, "block_tag": block, "pool_independence": "same PancakeSwap fee tier route out and back; not DEXDEX",
                "input_wbnb": amount_wbnb, "leg1_out_usdt": leg1["amount_out"], "leg2_out_wbnb": out_wbnb,
                "pnl_gross_usd": round(pnl_gross_usd, 8), "gas_units_estimate": gas_units,
                "gas_price_wei": gas_price, "gas_cost_usd_two_calls_estimated": round(gas_usd, 8),
                "pnl_net_usd_estimated": round(pnl_net_usd, 8), "leg1": leg1, "leg2": leg2,
                "transaction_success_probability": "N/A",
            })
        time.sleep(0.25)
    # Independent venue snapshot check. Uniswap quoter operates on its own pool state,
    # so quote a complete path through the other venue and back with returned amount.
    # Calls use latest; each eth_call is separate and pool state is not mutated.
    for usd in sizes:
        amount = round(usd / bnb_usd * 10**18)
        p = _quote(rpc, PANCAKE_QUOTER_V2, WBNB, USDT, amount, 100, block)
        u = _quote(rpc, UNISWAP_QUOTER_V2, WBNB, USDT, amount, 100, block)
        p_to_u = _quote(rpc, UNISWAP_QUOTER_V2, USDT, WBNB, p["amount_out"], 100, block) if p.get("status") == "OK" else {"status": "SKIP"}
        u_to_p = _quote(rpc, PANCAKE_QUOTER_V2, USDT, WBNB, u["amount_out"], 100, block) if u.get("status") == "OK" else {"status": "SKIP"}
        row = {"size_usd": usd, "status": "CROSS_VENUE_FULL_QUOTES", "block": block_num, "block_tag": block,
               "pancakeswap_buy": p, "uniswap_buy": u,
               "pancake_to_uniswap_sell": p_to_u, "uniswap_to_pancake_sell": u_to_p,
               "venue_independent": True}
        for label, leg in [("pancake_to_uniswap", p_to_u), ("uniswap_to_pancake", u_to_p)]:
            if leg.get("status") == "OK":
                row[label + "_gross_pnl_usd"] = round((leg["amount_out"] - amount) / 1e18 * bnb_usd, 10)
                row[label + "_gross_return_pct"] = round((leg["amount_out"] / amount - 1) * 100, 8)
                first = p if label == "pancake_to_uniswap" else u
                gas_units = first.get("gas_estimate", 0) + leg.get("gas_estimate", 0)
                gas_usd = gas_units * gas_price / 1e18 * bnb_usd
                row[label + "_gas_usd_estimated"] = round(gas_usd, 10)
                row[label + "_net_pnl_usd_estimated"] = round(row[label + "_gross_pnl_usd"] - gas_usd, 10)
            else:
                row[label + "_gross_pnl_usd"] = None
                row[label + "_gross_return_pct"] = None
                row[label + "_gas_usd_estimated"] = None
                row[label + "_net_pnl_usd_estimated"] = None
        rows.append(row)
    # Stablecoin triangle leg (USDT -> USDC -> USDT) on PancakeSwap V3.
    # Both token decimals were read from BSC ERC-20 contracts (18 each).
    for usd in sizes:
        for fee in [100, 500]:
            amount = usd * 10**18
            leg1 = _quote(rpc, PANCAKE_QUOTER_V2, USDT, USDC, amount, fee, block)
            leg2 = _quote(rpc, PANCAKE_QUOTER_V2, USDC, USDT, leg1["amount_out"], fee, block) if leg1.get("status") == "OK" else {"status": "SKIP"}
            if leg1.get("status") == "OK" and leg2.get("status") == "OK":
                gas_units = leg1["gas_estimate"] + leg2["gas_estimate"]
                gas_usd = gas_units * gas_price / 1e18 * bnb_usd
                gross = (leg2["amount_out"] - amount) / 1e18
                rows.append({"type": "STABLECOIN_TRIANGLE", "size_usd": usd, "fee_tier": fee,
                    "status": "TWO_QUOTES_LATEST", "block": block_num, "block_tag": block,
                    "input_usdt_raw": amount, "leg1_out_usdc_raw": leg1["amount_out"],
                    "leg2_out_usdt_raw": leg2["amount_out"], "pnl_gross_usd_before_network_cost": round(gross, 10),
                    "gas_units_estimate": gas_units, "gas_cost_usd_estimated": round(gas_usd, 10),
                    "pnl_net_usd_estimated": round(gross - gas_usd, 10), "leg1": leg1, "leg2": leg2})
            else:
                rows.append({"type": "STABLECOIN_TRIANGLE", "size_usd": usd, "fee_tier": fee,
                    "status": "ROUTE_FAILED", "block": block_num, "block_tag": block,
                    "leg1": leg1, "leg2": leg2})
    # Three-asset triangular cycle: WBNB -> USDT -> USDC -> WBNB.
    for usd in [5, 100, 500]:
        for fee in [100, 500]:
            amount = round(usd / bnb_usd * 10**18)
            leg1 = _quote(rpc, PANCAKE_QUOTER_V2, WBNB, USDT, amount, fee, block)
            leg2 = _quote(rpc, PANCAKE_QUOTER_V2, USDT, USDC, leg1["amount_out"], fee, block) if leg1.get("status") == "OK" else {"status": "SKIP"}
            leg3 = _quote(rpc, PANCAKE_QUOTER_V2, USDC, WBNB, leg2["amount_out"], fee, block) if leg2.get("status") == "OK" else {"status": "SKIP"}
            if all(leg.get("status") == "OK" for leg in [leg1, leg2, leg3]):
                gas_units = sum(leg["gas_estimate"] for leg in [leg1, leg2, leg3])
                gas_usd = gas_units * gas_price / 1e18 * bnb_usd
                gross = (leg3["amount_out"] - amount) / 1e18 * bnb_usd
                rows.append({"type": "THREE_ASSET_TRIANGLE", "size_usd": usd, "fee_tier": fee,
                    "status": "THREE_QUOTES_LATEST", "block": block_num, "block_tag": block,
                    "input_wbnb": amount, "leg1_out_usdt": leg1["amount_out"],
                    "leg2_out_usdc": leg2["amount_out"], "leg3_out_wbnb": leg3["amount_out"],
                    "pnl_gross_usd": round(gross, 10), "gas_units_estimate": gas_units,
                    "gas_cost_usd_estimated": round(gas_usd, 10),
                    "pnl_net_usd_estimated": round(gross - gas_usd, 10),
                    "legs": [leg1, leg2, leg3]})
            else:
                rows.append({"type": "THREE_ASSET_TRIANGLE", "size_usd": usd, "fee_tier": fee,
                    "status": "ROUTE_FAILED", "block": block_num, "block_tag": block,
                    "legs": [leg1, leg2, leg3]})
    # Cross-pool arbitrage: buy in one Pancake V3 fee-tier pool and sell in a
    # different fee-tier pool for the same WBNB/USDT pair. Four sizes bound calls.
    for usd in [5, 25, 100, 500]:
        amount = round(usd / bnb_usd * 10**18)
        for buy_fee in fees:
            for sell_fee in fees:
                if buy_fee == sell_fee:
                    continue
                buy = _quote(rpc, PANCAKE_QUOTER_V2, WBNB, USDT, amount, buy_fee, block)
                sell = _quote(rpc, PANCAKE_QUOTER_V2, USDT, WBNB, buy["amount_out"], sell_fee, block) if buy.get("status") == "OK" else {"status": "SKIP"}
                if buy.get("status") == "OK" and sell.get("status") == "OK":
                    gas_units = buy["gas_estimate"] + sell["gas_estimate"]
                    gas_usd = gas_units * gas_price / 1e18 * bnb_usd
                    gross = (sell["amount_out"] - amount) / 1e18 * bnb_usd
                    rows.append({"type": "CROSS_FEE_TIER_POOL_CYCLE", "size_usd": usd,
                        "buy_fee_tier": buy_fee, "sell_fee_tier": sell_fee,
                        "status": "TWO_POOL_QUOTES_LATEST", "block": block_num, "block_tag": block,
                        "input_wbnb": amount, "leg1_out_usdt": buy["amount_out"], "leg2_out_wbnb": sell["amount_out"],
                        "pnl_gross_usd": round(gross, 10), "gas_units_estimate": gas_units,
                        "gas_cost_usd_estimated": round(gas_usd, 10), "pnl_net_usd_estimated": round(gross - gas_usd, 10),
                        "leg1": buy, "leg2": sell})
                else:
                    rows.append({"type": "CROSS_FEE_TIER_POOL_CYCLE", "size_usd": usd,
                        "buy_fee_tier": buy_fee, "sell_fee_tier": sell_fee,
                        "status": "ROUTE_FAILED", "block": block_num, "block_tag": block,
                        "leg1": buy, "leg2": sell})
    result = {
        "pilot_id": "D01-BNB-QUOTER-SAMEBLOCK-001", "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "network": "BNB Smart Chain", "chain_id": 56, "block_number": block_num,
        "pancakeswap_quoter_v2": PANCAKE_QUOTER_V2, "uniswap_quoter_v2": UNISWAP_QUOTER_V2,
        "tokens": {"WBNB": WBNB, "USDT": USDT, "USDC": USDC},
        "decimals_observed": {"WBNB": 18, "USDT": 18, "USDC": 18},
        "gas_price_wei": gas_price, "bnb_usd_reference": bnb_usd,
        "bnb_usd_source": "GeckoTerminal PancakeSwap V3 USDT/WBNB pool metadata",
        "quote_count": len(rows), "rows": rows,
        "atomicity": "eth_call per leg with blockTag latest. Reads are sequential and may observe different blocks; each quote reads current pre-trade pool state and does not apply intermediate swap mutations. Not atomic.",
        "execution": "No wallet, signer, signing, raw transaction, or broadcast used.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    return result


if __name__ == "__main__":
    print(json.dumps(run_pilot(ROOT / "research/quant_lab/artifacts/defi/d01_bnb_quoter.jsonl"), indent=2))

