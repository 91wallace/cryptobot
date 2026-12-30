"""D06 Simplified Pilot: PancakeSwap V3 Concentrated Liquidity (CLMM LP) on BSC.

Evaluates top liquid PancakeSwap V3 stable-quote pools using:
1. Live read-only BSC JSON-RPC batch (slot0, liquidity, fee, token0, token1, decimals, gasPrice)
2. GeckoTerminal 7-day hourly OHLCV candles (168h real price & volume)
3. Exact V3 range accounting:
   - Unhedged CLMM LP (fees earned vs Impermanent Loss vs rebalance swap/gas costs vs 50/50 HODL)
   - Delta-Hedged CLMM LP (adding short perp hedge at rebalances with taker fee + funding cost)

Zero wallets, private keys, signing, or transaction broadcast.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from research.quant_lab.defi.sources import BnbRpc, DataSourceError, GeckoTerminal, JsonHttpClient

SELECTOR_SLOT0 = "0x3850c7bd"
SELECTOR_LIQUIDITY = "0x1a686502"
SELECTOR_FEE = "0xddca3f43"
SELECTOR_TOKEN0 = "0x0dfe1681"
SELECTOR_TOKEN1 = "0xd21220a7"
SELECTOR_DECIMALS = "0x313ce567"

Q96 = 2 ** 96

BSC_STABLES = {
    "0x55d398326f99059ff775485246999027b3197955",  # USDT
    "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d",  # USDC
    "0xe9e7cea3dedca5984780bafc599bd69add087d56",  # BUSD
    "0x8d0d000ee44948fc98c9b98a4fa4921476f08b0d",  # USD1
}

# Liquid PancakeSwap V3 stable-quote pools on BSC (verified live)
DEFAULT_V3_POOLS = (
    {"label": "USDT/WBNB 0.01%", "address": "0x172fcd41e0913e95784454622d1c3724f546f849", "has_perp": True},
    {"label": "ETH/USDT 0.01%", "address": "0x9f599f3d64a9d99ea21e68127bb6ce99f893da61", "has_perp": True},
    {"label": "USDT/BTCB 0.01%", "address": "0x247f51881d1e3ae0f759afb801413a6c948ef442", "has_perp": True},
    {"label": "ZEC/USDT 0.05%", "address": "0x6701b287c8170d6c290c6f4ef426782bd61ae310", "has_perp": True},
    {"label": "AT/USDT 0.01%", "address": "0x0022f0dcd574a1e646250eebd086781823434504", "has_perp": False},
    {"label": "DGAI/USDT 0.01%", "address": "0x0e6e1f47c64f517fc9dc35698718c7dfc708d534", "has_perp": False},
)


@dataclass(frozen=True)
class ClmmSimConfig:
    capital_usd: float = 1000.0
    band_width_pct: float = 0.03          # +/- 3% concentrated band
    rebalance_slippage_rate: float = 0.0002  # 2 bps conservative swap slippage
    rebalance_gas_units: int = 280_000    # burn + swap + mint on BSC V3
    min_effective_tvl_frac: float = 0.25  # conservative floor vs total pool TVL
    perp_taker_fee_rate: float = 0.0006   # 6 bps CEX perp taker fee
    perp_funding_daily_rate: float = 0.0003  # 3 bps/day conservative borrow/funding cost
    rebalance_confirm_hours: int = 1      # consecutive hours outside range before recenter
    rebalance_buffer_pct: float = 0.0     # immediate recenter if close breaches boundary by extra buffer
    never_rebalance: bool = False         # hold initial band with zero rebalances


def active_band_capital_usd(
    liquidity_raw: int,
    sqrt_price_x96: int,
    dec0: int,
    dec1: int,
    price0_usd: float,
    price1_usd: float,
    band_width_pct: float,
) -> float:
    """Convert raw V3 L_active into equivalent USD capital inside [1-w, 1+w] around current tick."""
    if liquidity_raw <= 0 or sqrt_price_x96 <= 0 or band_width_pct <= 0 or band_width_pct >= 1:
        return 0.0
    sqrt_p = sqrt_price_x96 / float(Q96)
    sqrt_a = sqrt_p * math.sqrt(1.0 - band_width_pct)
    sqrt_b = sqrt_p * math.sqrt(1.0 + band_width_pct)
    dx_raw = float(liquidity_raw) * ((1.0 / sqrt_p) - (1.0 / sqrt_b))
    dy_raw = float(liquidity_raw) * (sqrt_p - sqrt_a)
    usd0 = dx_raw * (10.0 ** (-dec0)) * price0_usd
    usd1 = dy_raw * (10.0 ** (-dec1)) * price1_usd
    return max(0.0, usd0 + usd1)


def v3_liquidity_for_capital(capital_usd: float, p0: float, pa: float, pb: float) -> float:
    """Compute human-unit V3 L for capital_usd when p0 is strictly inside [pa, pb]."""
    if capital_usd <= 0 or p0 <= pa or p0 >= pb:
        return 0.0
    sp = math.sqrt(p0)
    sa = math.sqrt(pa)
    sb = math.sqrt(pb)
    dx = (1.0 / sp) - (1.0 / sb)
    dy = sp - sa
    unit_val = dx * p0 + dy
    return capital_usd / unit_val if unit_val > 0 else 0.0


def v3_amounts_and_value(liquidity_h: float, price: float, pa: float, pb: float) -> Tuple[float, float, float]:
    """Return (base_qty, quote_usd, total_usd) for a human-unit V3 position at price."""
    if liquidity_h <= 0 or price <= 0:
        return 0.0, 0.0, 0.0
    sa = math.sqrt(pa)
    sb = math.sqrt(pb)
    if price <= pa:
        x = liquidity_h * ((1.0 / sa) - (1.0 / sb))
        return x, 0.0, x * price
    if price >= pb:
        y = liquidity_h * (sb - sa)
        return 0.0, y, y
    sp = math.sqrt(price)
    x = liquidity_h * ((1.0 / sp) - (1.0 / sb))
    y = liquidity_h * (sp - sa)
    return x, y, x * price + y


def candle_overlap_fraction(low: float, high: float, pa: float, pb: float) -> float:
    """Conservative fraction of candle [low, high] spent inside [pa, pb]."""
    if high <= low:
        return 1.0 if pa <= low <= pb else 0.0
    lo = max(low, pa)
    hi = min(high, pb)
    if hi <= lo:
        return 0.0
    return (hi - lo) / (high - low)


def simulate_clmm_window(
    candles_oldest_first: List[List[float]],
    fee_rate: float,
    effective_pool_band_usd: float,
    rebalance_gas_usd: float,
    cfg: ClmmSimConfig,
) -> Dict[str, Any]:
    """Simulate a concentrated V3 position over hourly candles [ts, o, h, l, c, vol_usd]."""
    if len(candles_oldest_first) < 2:
        raise ValueError("Need at least 2 candles")

    p0 = float(candles_oldest_first[0][1])
    if p0 <= 0 or effective_pool_band_usd <= 0:
        raise ValueError("Invalid price or pool capital")

    w = cfg.band_width_pct
    pa = p0 * (1.0 - w)
    pb = p0 * (1.0 + w)
    cap = cfg.capital_usd
    liq_h = v3_liquidity_for_capital(cap, p0, pa, pb)
    x0, y0, _ = v3_amounts_and_value(liq_h, p0, pa, pb)

    # Track 50/50 HODL benchmark
    hodl_base = (0.5 * cap) / p0
    hodl_quote = 0.5 * cap

    # Delta-hedge perpetual state
    short_qty = x0
    short_entry_p = p0
    hedge_realized_pnl = 0.0
    hedge_fees_paid = short_qty * p0 * cfg.perp_taker_fee_rate
    funding_paid = 0.0

    fees_earned_usd = 0.0
    rebalances = 0
    rebalance_swap_cost_usd = 0.0
    rebalance_gas_cost_usd = 0.0
    in_range_hours = 0.0
    outside_streak = 0
    peak_unhedged_eq = cap
    max_drawdown_pct = 0.0

    share = cap / (effective_pool_band_usd + cap)

    for cndl in candles_oldest_first:
        _, _, hi, lo, close, vol_usd = [float(v) for v in cndl[:6]]
        frac = candle_overlap_fraction(lo, hi, pa, pb)
        in_range_hours += frac
        fees_earned_usd += vol_usd * fee_rate * frac * share

        # Conservative hourly funding on current short notional
        funding_paid += (short_qty * close) * (cfg.perp_funding_daily_rate / 24.0)

        x_cur, y_cur, v_cur = v3_amounts_and_value(liq_h, close, pa, pb)
        eq_now = v_cur + fees_earned_usd
        if eq_now > peak_unhedged_eq:
            peak_unhedged_eq = eq_now
        if peak_unhedged_eq > 0:
            dd_now = ((peak_unhedged_eq - eq_now) / peak_unhedged_eq) * 100.0
            if dd_now > max_drawdown_pct:
                max_drawdown_pct = dd_now

        is_outside = close <= pa or close >= pb
        outside_streak = (outside_streak + 1) if is_outside else 0
        buf = cfg.rebalance_buffer_pct
        breached_buffer = buf > 0 and (close <= pa * (1.0 - buf) or close >= pb * (1.0 + buf))
        should_rebalance = (
            not cfg.never_rebalance
            and is_outside
            and (outside_streak >= max(1, cfg.rebalance_confirm_hours) or breached_buffer)
        )

        # Out-of-range rebalance at candle close
        if should_rebalance:
            outside_streak = 0
            # Re-center around close: target split is roughly 50/50
            pa_new = close * (1.0 - w)
            pb_new = close * (1.0 + w)
            tmp_liq = v3_liquidity_for_capital(v_cur, close, pa_new, pb_new)
            x_target, _, _ = v3_amounts_and_value(tmp_liq, close, pa_new, pb_new)
            swap_usd = abs(x_target - x_cur) * close
            swap_cost = swap_usd * (fee_rate + cfg.rebalance_slippage_rate)
            total_reb_cost = swap_cost + rebalance_gas_usd
            rebalance_swap_cost_usd += swap_cost
            rebalance_gas_cost_usd += rebalance_gas_usd
            rebalances += 1

            v_after = max(0.0, v_cur - total_reb_cost)
            pa, pb = pa_new, pb_new
            liq_h = v3_liquidity_for_capital(v_after, close, pa, pb)
            x_new, _, _ = v3_amounts_and_value(liq_h, close, pa, pb)

            # Adjust perpetual short hedge to new base exposure
            hedge_realized_pnl += short_qty * (short_entry_p - close)
            delta_qty = abs(x_new - short_qty)
            hedge_fees_paid += delta_qty * close * cfg.perp_taker_fee_rate
            short_qty = x_new
            short_entry_p = close

    p_end = float(candles_oldest_first[-1][4])
    x_end, y_end, v_end = v3_amounts_and_value(liq_h, p_end, pa, pb)
    hodl_end = hodl_base * p_end + hodl_quote

    # Mark remaining hedge to close at p_end
    hedge_final_pnl = hedge_realized_pnl + short_qty * (short_entry_p - p_end)
    hedge_close_fee = (short_qty * p_end) * cfg.perp_taker_fee_rate
    total_hedge_costs = hedge_fees_paid + hedge_close_fee + funding_paid

    unhedged_equity = v_end + fees_earned_usd
    unhedged_net_pnl = unhedged_equity - cap
    lp_vs_hodl_edge = unhedged_equity - hodl_end

    hedged_equity = unhedged_equity + hedge_final_pnl - total_hedge_costs
    hedged_net_pnl = hedged_equity - cap

    hours = float(len(candles_oldest_first))
    in_range_pct = round((in_range_hours / hours) * 100.0, 2)
    unhedged_pct = (unhedged_net_pnl / cap) * 100.0
    hedged_pct = (hedged_net_pnl / cap) * 100.0

    return {
        "hours": int(hours),
        "p_start": round(p0, 6),
        "p_end": round(p_end, 6),
        "price_change_pct": round(((p_end - p0) / p0) * 100.0, 2),
        "in_range_pct": in_range_pct,
        "pool_share_pct": round(share * 100.0, 4),
        "rebalances": rebalances,
        "fees_earned_usd": round(fees_earned_usd, 2),
        "rebalance_swap_cost_usd": round(rebalance_swap_cost_usd, 2),
        "rebalance_gas_cost_usd": round(rebalance_gas_cost_usd, 2),
        "hodl_50_50_pnl_usd": round(hodl_end - cap, 2),
        "unhedged_net_pnl_usd": round(unhedged_net_pnl, 2),
        "unhedged_net_pnl_pct": round(unhedged_pct, 2),
        "unhedged_max_drawdown_pct": round(max_drawdown_pct, 2),
        "lp_vs_hodl_edge_usd": round(lp_vs_hodl_edge, 2),
        "hedged_net_pnl_usd": round(hedged_net_pnl, 2),
        "hedged_net_pnl_pct": round(hedged_pct, 2),
        "hedge_costs_usd": round(total_hedge_costs, 2),
        "final_base_qty": round(x_end, 6),
        "final_quote_usd": round(y_end, 2),
    }


BSC_RPC_CANDIDATES = (
    "https://bsc-rpc.publicnode.com",
    "https://bsc-dataseed-public.bnbchain.org",
)


def _rpc_batch_with_fallback(rpc: BnbRpc, calls: List[Dict[str, Any]], chunk_size: int = 10) -> List[Dict[str, Any]]:
    last_exc: Optional[Exception] = None
    for url in BSC_RPC_CANDIDATES:
        rpc.URL = url
        try:
            out: List[Dict[str, Any]] = []
            for start in range(0, len(calls), chunk_size):
                out.extend(rpc.batch(calls[start : start + chunk_size]))
            return out
        except DataSourceError as exc:
            last_exc = exc
            continue
    raise DataSourceError(f"All BSC RPC endpoints failed: {last_exc}")


def _fetch_onchain_pool_states(rpc: BnbRpc, pools_meta: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Fetch slot0, liquidity, fee, token0, token1, decimals in chunked batched RPC calls."""
    calls: List[Dict[str, Any]] = []
    for p in pools_meta:
        addr = p["address"]
        calls.extend([
            {"method": "eth_call", "params": [{"to": addr, "data": SELECTOR_SLOT0}, "latest"]},
            {"method": "eth_call", "params": [{"to": addr, "data": SELECTOR_LIQUIDITY}, "latest"]},
            {"method": "eth_call", "params": [{"to": addr, "data": SELECTOR_FEE}, "latest"]},
            {"method": "eth_call", "params": [{"to": addr, "data": SELECTOR_TOKEN0}, "latest"]},
            {"method": "eth_call", "params": [{"to": addr, "data": SELECTOR_TOKEN1}, "latest"]},
        ])
    res = _rpc_batch_with_fallback(rpc, calls, chunk_size=10)
    out: Dict[str, Dict[str, Any]] = {}
    tokens = set()
    for idx, p in enumerate(pools_meta):
        base = idx * 5
        s0_hex = str(res[base]["result"])
        liq = int(res[base + 1]["result"], 16)
        fee_raw = int(res[base + 2]["result"], 16)
        t0 = "0x" + str(res[base + 3]["result"])[-40:].lower()
        t1 = "0x" + str(res[base + 4]["result"])[-40:].lower()
        sqrt_p_x96 = int(s0_hex[2:66], 16)
        tokens.add(t0)
        tokens.add(t1)
        out[p["address"].lower()] = {
            "sqrt_price_x96": sqrt_p_x96,
            "liquidity_raw": liq,
            "fee_raw": fee_raw,
            "fee_rate": fee_raw / 1_000_000.0,
            "token0": t0,
            "token1": t1,
        }

    token_list = sorted(tokens)
    dec_res = _rpc_batch_with_fallback(
        rpc,
        [{"method": "eth_call", "params": [{"to": t, "data": SELECTOR_DECIMALS}, "latest"]} for t in token_list],
        chunk_size=10,
    )
    decs = {t: int(row["result"], 16) for t, row in zip(token_list, dec_res)}
    for st in out.values():
        st["dec0"] = decs.get(st["token0"], 18)
        st["dec1"] = decs.get(st["token1"], 18)
    return out


def _gecko_get_with_backoff(
    client: JsonHttpClient,
    url: str,
    params: Optional[Dict[str, Any]] = None,
    max_retries: int = 3,
) -> Dict[str, Any]:
    for attempt in range(max_retries + 1):
        try:
            return client.get(url, params)
        except DataSourceError as exc:
            if "429" in str(exc) and attempt < max_retries:
                time.sleep(6.0 * (attempt + 1))
                continue
            raise
    raise DataSourceError("Unreachable retry loop")


def run_pilot(
    hours: int = 168,
    band_widths: Tuple[float, ...] = (0.02, 0.05),
    capital_usd: float = 1000.0,
) -> Dict[str, Any]:
    """Run simplified live-data CLMM V3 pilot across top liquid BSC pools."""
    gecko_client = JsonHttpClient(user_agent="CryptoBot-D06-CLMM/0.1", min_interval_seconds=4.5)
    gecko = GeckoTerminal(client=gecko_client)
    rpc = BnbRpc()
    rpc.URL = BSC_RPC_CANDIDATES[0]

    gas_price_wei = rpc.gas_price_wei()
    pools_meta: List[Dict[str, Any]] = []
    ohlcv_by_addr: Dict[str, List[List[float]]] = {}
    bnb_usd_ref = 600.0

    # Batch pool metadata in a single multi-pool GET to minimize GeckoTerminal rate usage
    addrs_csv = ",".join(item["address"].lower() for item in DEFAULT_V3_POOLS)
    multi_resp = _gecko_get_with_backoff(
        gecko.client,
        f"{gecko.BASE}/networks/bsc/pools/multi/{addrs_csv}",
    )
    by_addr: Dict[str, Dict[str, Any]] = {}
    for row in multi_resp.get("data") or []:
        addr_k = str((row.get("attributes") or {}).get("address") or "").lower()
        if addr_k:
            by_addr[addr_k] = row

    for item in DEFAULT_V3_POOLS:
        addr = item["address"].lower()
        data = by_addr.get(addr)
        if data is None:
            pool_info = _gecko_get_with_backoff(gecko.client, f"{gecko.BASE}/networks/bsc/pools/{addr}")
            data = pool_info.get("data") or {}
        attrs = data.get("attributes") or {}
        rels = data.get("relationships") or {}
        base_id = ((rels.get("base_token") or {}).get("data") or {}).get("id") or ""
        base_tok = base_id.split("_", 1)[-1].lower() if "_" in base_id else ""
        bp = float(attrs.get("base_token_price_usd") or 0.0)
        qp = float(attrs.get("quote_token_price_usd") or 0.0)
        tvl = float(attrs.get("reserve_in_usd") or 0.0)
        if "WBNB" in item["label"]:
            bnb_usd_ref = qp if base_tok in BSC_STABLES else bp

        ohlcv_token = "quote" if base_tok in BSC_STABLES else "base"
        ohlcv_resp = _gecko_get_with_backoff(
            gecko.client,
            f"{gecko.BASE}/networks/bsc/pools/{addr}/ohlcv/hour",
            {"aggregate": 1, "limit": hours, "currency": "usd", "token": ohlcv_token},
        )
        raw_candles = ((ohlcv_resp.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
        candles_oldest = list(reversed(raw_candles))

        pools_meta.append({
            "label": item["label"],
            "address": addr,
            "has_perp": item["has_perp"],
            "base_token": base_tok,
            "base_price_usd": bp,
            "quote_price_usd": qp,
            "tvl_usd": tvl,
        })
        ohlcv_by_addr[addr] = candles_oldest

    onchain = _fetch_onchain_pool_states(rpc, pools_meta)
    gas_rebalance_usd = (280_000 * gas_price_wei / 1e18) * bnb_usd_ref

    results: List[Dict[str, Any]] = []
    for meta in pools_meta:
        addr = meta["address"]
        st = onchain[addr]
        p0_usd = meta["base_price_usd"] if st["token0"] == meta["base_token"] else meta["quote_price_usd"]
        p1_usd = meta["quote_price_usd"] if st["token0"] == meta["base_token"] else meta["base_price_usd"]
        candles = ohlcv_by_addr[addr]

        for w in band_widths:
            cfg = ClmmSimConfig(capital_usd=capital_usd, band_width_pct=w)
            active_cap_usd = active_band_capital_usd(
                st["liquidity_raw"],
                st["sqrt_price_x96"],
                st["dec0"],
                st["dec1"],
                p0_usd,
                p1_usd,
                w,
            )
            tvl_floor_usd = meta["tvl_usd"] * cfg.min_effective_tvl_frac
            eff_cap_usd = max(active_cap_usd, tvl_floor_usd)

            sim = simulate_clmm_window(
                candles_oldest_first=candles,
                fee_rate=st["fee_rate"],
                effective_pool_band_usd=eff_cap_usd,
                rebalance_gas_usd=gas_rebalance_usd,
                cfg=cfg,
            )
            results.append({
                "pool": meta["label"],
                "address": addr,
                "has_perp": meta["has_perp"],
                "fee_pct": round(st["fee_rate"] * 100.0, 4),
                "tvl_usd": round(meta["tvl_usd"], 2),
                "onchain_active_band_usd": round(active_cap_usd, 2),
                "effective_band_usd_conservative": round(eff_cap_usd, 2),
                "band_width_pct": round(w * 100.0, 1),
                **sim,
            })

    return {
        "pilot_id": "D06-PANCAKESWAP-V3-CLMM-PILOT-001",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "capital_usd_per_pool": capital_usd,
        "lookback_hours": hours,
        "gas_price_wei": gas_price_wei,
        "bnb_usd_ref": round(bnb_usd_ref, 2),
        "estimated_rebalance_gas_usd": round(gas_rebalance_usd, 4),
        "no_trade": True,
        "rows": results,
    }


if __name__ == "__main__":
    summary = run_pilot()
    out_path = Path("/tmp/d06_pancake_v3_clmm_pilot.json")
    out_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
