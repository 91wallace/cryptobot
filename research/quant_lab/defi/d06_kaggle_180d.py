"""Kaggle 180-Day Validation: Unhedged PancakeSwap V3 CLMM LP across Blue-Chip BSC Pools.

Evaluates 5 liquid PancakeSwap V3 stable-quote pools across 180 days (4320h) x
5 band widths (5%, 8%, 10%, 12%, 15%) x 4 rebalance policies (immediate, cooldown_6h,
cooldown_12h_buf3, passive_hold) over Full 180d, First 90d (H1), and Last 90d (H2).

Zero wallets, private keys, signing, or transaction broadcast.
Writes compact metrics.json and report.md in the current working directory.
"""
from __future__ import annotations

import http.client
import json
import math
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

GECKO_BASE = "https://api.geckoterminal.com/api/v2"
USER_AGENT = "CryptoBot-D06-Kaggle-180d/1.0"
BSC_RPCS = (
    "https://bsc-rpc.publicnode.com",
    "https://bsc-dataseed-public.bnbchain.org",
)

SELECTOR_SLOT0 = "0x3850c7bd"
SELECTOR_LIQUIDITY = "0x1a686502"
SELECTOR_FEE = "0xddca3f43"
SELECTOR_TOKEN0 = "0x0dfe1681"
SELECTOR_TOKEN1 = "0xd21220a7"
SELECTOR_DECIMALS = "0x313ce567"
Q96 = 2 ** 96

BSC_STABLES = {
    "0x55d398326f99059ff775485246999027b3197955",
    "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d",
    "0xe9e7cea3dedca5984780bafc599bd69add087d56",
    "0x8d0d000ee44948fc98c9b98a4fa4921476f08b0d",
}

TARGET_POOLS = (
    {"label": "USDT/WBNB 0.01%", "address": "0x172fcd41e0913e95784454622d1c3724f546f849"},
    {"label": "USDT/WBNB 0.05%", "address": "0x36696169c63e42cd08ce11f5deebbcebae652050"},
    {"label": "ETH/USDT 0.01%", "address": "0x9f599f3d64a9d99ea21e68127bb6ce99f893da61"},
    {"label": "USDT/BTCB 0.01%", "address": "0x247f51881d1e3ae0f759afb801413a6c948ef442"},
    {"label": "USDT/BTCB 0.05%", "address": "0x46cf1cf8c69595804ba91dfdd8d6b960c9b0a7c4"},
)

BAND_WIDTHS = (0.05, 0.08, 0.10, 0.12, 0.15)
POLICIES = (
    ("immediate", 1, 0.0, False),
    ("cooldown_6h", 6, 0.0, False),
    ("cooldown_12h_buf3", 12, 0.03, False),
    ("passive_hold", 1, 0.0, True),
)


class HttpPacer:
    def __init__(self, min_interval: float = 4.2):
        self.min_interval = min_interval
        self.last_mono = 0.0

    def get_json(self, url: str, params: Optional[Dict[str, Any]] = None, max_retries: int = 5) -> Dict[str, Any]:
        full_url = f"{url}?{urlencode(params)}" if params else url
        for attempt in range(max_retries + 1):
            wait = self.min_interval - (time.monotonic() - self.last_mono)
            if wait > 0:
                time.sleep(wait)
            req = Request(full_url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
            try:
                with urlopen(req, timeout=20.0) as resp:
                    self.last_mono = time.monotonic()
                    return json.loads(resp.read().decode("utf-8"))
            except HTTPError as exc:
                self.last_mono = time.monotonic()
                if exc.code in (429, 502, 503, 504) and attempt < max_retries:
                    time.sleep(8.0 * (attempt + 1))
                    continue
                raise
            except (URLError, TimeoutError, OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
                self.last_mono = time.monotonic()
                if attempt < max_retries:
                    time.sleep(4.0 * (attempt + 1))
                    continue
                raise RuntimeError(f"GET failed for {full_url}: {exc}") from exc
        raise RuntimeError(f"Retries exhausted for {full_url}")


def rpc_call_batch(calls: List[Dict[str, Any]], chunk_size: int = 10) -> List[Dict[str, Any]]:
    last_err: Optional[Exception] = None
    for url in BSC_RPCS:
        try:
            out: List[Dict[str, Any]] = []
            for start in range(0, len(calls), chunk_size):
                chunk = [dict(c, jsonrpc="2.0", id=i + 1) for i, c in enumerate(calls[start : start + chunk_size])]
                req = Request(
                    url,
                    data=json.dumps(chunk, separators=(",", ":")).encode("utf-8"),
                    headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
                )
                with urlopen(req, timeout=15.0) as resp:
                    rows = json.loads(resp.read().decode("utf-8"))
                by_id = {int(r["id"]): r for r in rows}
                for i in range(1, len(chunk) + 1):
                    row = by_id[i]
                    if "error" in row:
                        raise RuntimeError(f"RPC error: {row['error']}")
                    out.append(row)
            return out
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"All BSC RPC endpoints failed: {last_err}")


def fetch_180d_candles(pacer: HttpPacer, addr: str, token_side: str, target_hours: int = 4320) -> List[List[float]]:
    by_ts: Dict[int, List[float]] = {}
    before_ts: Optional[int] = None
    for _ in range(6):
        params: Dict[str, Any] = {"aggregate": 1, "limit": 1000, "currency": "usd", "token": token_side}
        if before_ts is not None:
            params["before_timestamp"] = before_ts
        resp = pacer.get_json(f"{GECKO_BASE}/networks/bsc/pools/{addr}/ohlcv/hour", params)
        rows = ((resp.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
        if not rows:
            break
        oldest_in_batch: Optional[int] = None
        for r in rows:
            ts = int(r[0])
            by_ts[ts] = [float(x) for x in r[:6]]
            if oldest_in_batch is None or ts < oldest_in_batch:
                oldest_in_batch = ts
        if len(by_ts) >= target_hours or oldest_in_batch is None or before_ts == oldest_in_batch:
            break
        before_ts = oldest_in_batch
    ordered = [by_ts[k] for k in sorted(by_ts.keys())]
    return ordered[-target_hours:] if len(ordered) > target_hours else ordered


def active_band_capital_usd(
    liquidity_raw: int,
    sqrt_price_x96: int,
    dec0: int,
    dec1: int,
    price0_usd: float,
    price1_usd: float,
    band_width_pct: float,
) -> float:
    if liquidity_raw <= 0 or sqrt_price_x96 <= 0:
        return 0.0
    sqrt_p = sqrt_price_x96 / float(Q96)
    sqrt_a = sqrt_p * math.sqrt(1.0 - band_width_pct)
    sqrt_b = sqrt_p * math.sqrt(1.0 + band_width_pct)
    dx_raw = float(liquidity_raw) * ((1.0 / sqrt_p) - (1.0 / sqrt_b))
    dy_raw = float(liquidity_raw) * (sqrt_p - sqrt_a)
    return max(0.0, dx_raw * (10.0 ** (-dec0)) * price0_usd + dy_raw * (10.0 ** (-dec1)) * price1_usd)


def v3_liquidity_for_capital(capital_usd: float, p0: float, pa: float, pb: float) -> float:
    sp, sa, sb = math.sqrt(p0), math.sqrt(pa), math.sqrt(pb)
    unit_val = ((1.0 / sp) - (1.0 / sb)) * p0 + (sp - sa)
    return capital_usd / unit_val if unit_val > 0 else 0.0


def v3_amounts_and_value(liq_h: float, price: float, pa: float, pb: float) -> Tuple[float, float, float]:
    sa, sb = math.sqrt(pa), math.sqrt(pb)
    if price <= pa:
        x = liq_h * ((1.0 / sa) - (1.0 / sb))
        return x, 0.0, x * price
    if price >= pb:
        y = liq_h * (sb - sa)
        return 0.0, y, y
    sp = math.sqrt(price)
    x = liq_h * ((1.0 / sp) - (1.0 / sb))
    y = liq_h * (sp - sa)
    return x, y, x * price + y


def candle_overlap_fraction(low: float, high: float, pa: float, pb: float) -> float:
    if high <= low:
        return 1.0 if pa <= low <= pb else 0.0
    lo, hi = max(low, pa), min(high, pb)
    return max(0.0, (hi - lo) / (high - low))


def simulate_unhedged(
    candles: List[List[float]],
    fee_rate: float,
    eff_band_usd: float,
    gas_usd: float,
    w: float,
    confirm_hours: int,
    buffer_pct: float,
    never_rebalance: bool,
    capital_usd: float = 1000.0,
) -> Dict[str, Any]:
    p0 = candles[0][1]
    pa, pb = p0 * (1.0 - w), p0 * (1.0 + w)
    liq_h = v3_liquidity_for_capital(capital_usd, p0, pa, pb)
    hodl_base = (0.5 * capital_usd) / p0
    hodl_quote = 0.5 * capital_usd

    share = capital_usd / (eff_band_usd + capital_usd)
    fees_usd = 0.0
    swap_costs = 0.0
    gas_costs = 0.0
    rebalances = 0
    in_range_hours = 0.0
    outside_streak = 0
    peak_eq = capital_usd
    max_dd = 0.0
    slippage = 0.0002

    for _, _, hi, lo, close, vol_usd in candles:
        frac = candle_overlap_fraction(lo, hi, pa, pb)
        in_range_hours += frac
        fees_usd += vol_usd * fee_rate * frac * share

        x_cur, _, v_cur = v3_amounts_and_value(liq_h, close, pa, pb)
        eq_now = v_cur + fees_usd
        if eq_now > peak_eq:
            peak_eq = eq_now
        if peak_eq > 0:
            dd = ((peak_eq - eq_now) / peak_eq) * 100.0
            if dd > max_dd:
                max_dd = dd

        is_out = close <= pa or close >= pb
        outside_streak = (outside_streak + 1) if is_out else 0
        breached_buf = buffer_pct > 0 and (close <= pa * (1.0 - buffer_pct) or close >= pb * (1.0 + buffer_pct))
        if not never_rebalance and is_out and (outside_streak >= confirm_hours or breached_buf):
            outside_streak = 0
            pa_n, pb_n = close * (1.0 - w), close * (1.0 + w)
            tmp_liq = v3_liquidity_for_capital(v_cur, close, pa_n, pb_n)
            x_tgt, _, _ = v3_amounts_and_value(tmp_liq, close, pa_n, pb_n)
            sc = abs(x_tgt - x_cur) * close * (fee_rate + slippage)
            swap_costs += sc
            gas_costs += gas_usd
            rebalances += 1
            v_after = max(0.0, v_cur - sc - gas_usd)
            pa, pb = pa_n, pb_n
            liq_h = v3_liquidity_for_capital(v_after, close, pa, pb)

    p_end = candles[-1][4]
    _, _, v_end = v3_amounts_and_value(liq_h, p_end, pa, pb)
    hodl_end = hodl_base * p_end + hodl_quote
    unhedged_eq = v_end + fees_usd
    net_pnl = unhedged_eq - capital_usd
    hodl_pnl = hodl_end - capital_usd
    alpha = unhedged_eq - hodl_end

    return {
        "hours": len(candles),
        "price_chg_pct": round(((p_end - p0) / p0) * 100.0, 2),
        "in_range_pct": round((in_range_hours / len(candles)) * 100.0, 2),
        "rebalances": rebalances,
        "fees_usd": round(fees_usd, 2),
        "costs_usd": round(swap_costs + gas_costs, 2),
        "hodl_pnl_usd": round(hodl_pnl, 2),
        "net_pnl_usd": round(net_pnl, 2),
        "net_pnl_pct": round((net_pnl / capital_usd) * 100.0, 2),
        "alpha_vs_hodl_usd": round(alpha, 2),
        "alpha_vs_hodl_pct": round((alpha / capital_usd) * 100.0, 2),
        "max_dd_pct": round(max_dd, 2),
    }


def main() -> None:
    t_start = time.perf_counter()
    pacer = HttpPacer(min_interval=4.2)

    print("Fetching multi-pool metadata and batched BSC RPC state...", flush=True)

    addrs_csv = ",".join(p["address"].lower() for p in TARGET_POOLS)
    multi = pacer.get_json(f"{GECKO_BASE}/networks/bsc/pools/multi/{addrs_csv}")
    meta_by_addr = {
        str((r.get("attributes") or {}).get("address") or "").lower(): r
        for r in (multi.get("data") or [])
    }

    # Batched BSC RPC state
    rpc_calls: List[Dict[str, Any]] = [{"method": "eth_gasPrice", "params": []}]
    for p in TARGET_POOLS:
        a = p["address"].lower()
        rpc_calls.extend([
            {"method": "eth_call", "params": [{"to": a, "data": SELECTOR_SLOT0}, "latest"]},
            {"method": "eth_call", "params": [{"to": a, "data": SELECTOR_LIQUIDITY}, "latest"]},
            {"method": "eth_call", "params": [{"to": a, "data": SELECTOR_FEE}, "latest"]},
            {"method": "eth_call", "params": [{"to": a, "data": SELECTOR_TOKEN0}, "latest"]},
            {"method": "eth_call", "params": [{"to": a, "data": SELECTOR_TOKEN1}, "latest"]},
        ])
    rpc_res = rpc_call_batch(rpc_calls, chunk_size=10)
    gas_price_wei = int(rpc_res[0]["result"], 16)

    onchain: Dict[str, Dict[str, Any]] = {}
    tokens = set()
    for idx, p in enumerate(TARGET_POOLS):
        base = 1 + idx * 5
        t0 = "0x" + str(rpc_res[base + 3]["result"])[-40:].lower()
        t1 = "0x" + str(rpc_res[base + 4]["result"])[-40:].lower()
        tokens.update([t0, t1])
        onchain[p["address"].lower()] = {
            "sqrt_price_x96": int(str(rpc_res[base]["result"])[2:66], 16),
            "liquidity_raw": int(rpc_res[base + 1]["result"], 16),
            "fee_rate": int(rpc_res[base + 2]["result"], 16) / 1_000_000.0,
            "token0": t0,
            "token1": t1,
        }
    tok_list = sorted(tokens)
    dec_rows = rpc_call_batch(
        [{"method": "eth_call", "params": [{"to": t, "data": SELECTOR_DECIMALS}, "latest"]} for t in tok_list],
        chunk_size=10,
    )
    decs = {t: int(r["result"], 16) for t, r in zip(tok_list, dec_rows)}

    bnb_usd = 500.0
    candles_map: Dict[str, List[List[float]]] = {}
    pool_info_summary: List[Dict[str, Any]] = []
    for p in TARGET_POOLS:
        addr = p["address"].lower()
        row = meta_by_addr[addr]
        attrs = row["attributes"]
        rels = row["relationships"]
        base_id = ((rels.get("base_token") or {}).get("data") or {}).get("id") or ""
        base_tok = base_id.split("_", 1)[-1].lower() if "_" in base_id else ""
        bp = float(attrs.get("base_token_price_usd") or 0.0)
        qp = float(attrs.get("quote_token_price_usd") or 0.0)
        tvl = float(attrs.get("reserve_in_usd") or 0.0)
        if "WBNB" in p["label"]:
            bnb_usd = qp if base_tok in BSC_STABLES else bp
        side = "quote" if base_tok in BSC_STABLES else "base"
        candles = fetch_180d_candles(pacer, addr, side, target_hours=4320)
        print(f"Fetched {p['label']}: {len(candles)}h (TVL=${tvl:,.0f})", flush=True)
        candles_map[addr] = candles

        st = onchain[addr]
        st["dec0"] = decs[st["token0"]]
        st["dec1"] = decs[st["token1"]]
        st["p0_usd"] = bp if st["token0"] == base_tok else qp
        st["p1_usd"] = qp if st["token0"] == base_tok else bp
        st["tvl_usd"] = tvl
        pool_info_summary.append({
            "label": p["label"],
            "address": addr,
            "tvl_usd": round(tvl, 2),
            "fee_pct": round(st["fee_rate"] * 100.0, 4),
            "hours_fetched": len(candles),
            "start_utc": datetime.fromtimestamp(candles[0][0], timezone.utc).isoformat(timespec="hours"),
            "end_utc": datetime.fromtimestamp(candles[-1][0], timezone.utc).isoformat(timespec="hours"),
        })

    gas_rebalance_usd = (280_000 * gas_price_wei / 1e18) * bnb_usd
    variants: List[Dict[str, Any]] = []

    for p in TARGET_POOLS:
        addr = p["address"].lower()
        st = onchain[addr]
        c_all = candles_map[addr]
        mid = len(c_all) // 2
        c_h1, c_h2 = c_all[:mid], c_all[mid:]

        for w in BAND_WIDTHS:
            active_cap = active_band_capital_usd(
                st["liquidity_raw"], st["sqrt_price_x96"], st["dec0"], st["dec1"], st["p0_usd"], st["p1_usd"], w
            )
            eff_cap = max(active_cap, 0.25 * st["tvl_usd"])
            for pol_name, ch, buf, never in POLICIES:
                full = simulate_unhedged(c_all, st["fee_rate"], eff_cap, gas_rebalance_usd, w, ch, buf, never)
                h1 = simulate_unhedged(c_h1, st["fee_rate"], eff_cap, gas_rebalance_usd, w, ch, buf, never)
                h2 = simulate_unhedged(c_h2, st["fee_rate"], eff_cap, gas_rebalance_usd, w, ch, buf, never)
                variants.append({
                    "pool": p["label"],
                    "band_pct": round(w * 100.0, 1),
                    "policy": pol_name,
                    "eff_band_usd": round(eff_cap, 2),
                    "full_180d": full,
                    "h1_90d": h1,
                    "h2_90d": h2,
                    "alpha_pos_both_halves": h1["alpha_vs_hodl_usd"] > 0 and h2["alpha_vs_hodl_usd"] > 0,
                    "net_pos_both_halves": h1["net_pnl_usd"] > 0 and h2["net_pnl_usd"] > 0,
                })

    ranked_alpha = sorted(variants, key=lambda r: r["full_180d"]["alpha_vs_hodl_usd"], reverse=True)
    consistent_alpha = [r for r in ranked_alpha if r["alpha_pos_both_halves"]]
    elapsed = round(time.perf_counter() - t_start, 2)

    out = {
        "pilot_id": "D06-PANCAKESWAP-V3-CLMM-UNHEDGED-180D",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_seconds": elapsed,
        "gas_price_wei": gas_price_wei,
        "bnb_usd_ref": round(bnb_usd, 2),
        "estimated_rebalance_gas_usd": round(gas_rebalance_usd, 4),
        "total_variants": len(variants),
        "pools": pool_info_summary,
        "consistent_positive_alpha_count": len(consistent_alpha),
        "top_15_by_alpha_vs_hodl": ranked_alpha[:15],
        "bottom_5_by_alpha_vs_hodl": ranked_alpha[-5:],
        "best_per_pool": {
            p["label"]: next((r for r in ranked_alpha if r["pool"] == p["label"]), None)
            for p in TARGET_POOLS
        },
    }
    Path("metrics.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    md = [
        "# D06 PancakeSwap V3 Unhedged CLMM - Validacao 180 Dias",
        "",
        f"- **Gerado em:** {out['generated_utc']} | **Duracao:** {elapsed}s | **Variantes:** {len(variants)}",
        f"- **Variantes com alpha positivo sobre HODL nas DUAS metades (H1 90d e H2 90d):** {len(consistent_alpha)} / {len(variants)}",
        "",
        "## Cobertura de Dados",
        "| Pool | TVL USD | Fee | Horas | Inicio | Fim |",
        "|---|---:|---:|---:|---|---|",
    ]
    for pi in pool_info_summary:
        md.append(f"| {pi['label']} | ${pi['tvl_usd']:,.0f} | {pi['fee_pct']}% | {pi['hours_fetched']} | {pi['start_utc']} | {pi['end_utc']} |")

    md.extend([
        "",
        "## Melhor Variante por Pool (por Alpha vs HODL 50/50 em 180d, capital $1,000)",
        "| Pool | Band | Policy | Rebal | Fees | Costs | Net LP | HODL 50/50 | Alpha vs HODL | MaxDD | H1 Alpha | H2 Alpha |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for p in TARGET_POOLS:
        r = out["best_per_pool"][p["label"]]
        if not r:
            continue
        f, h1, h2 = r["full_180d"], r["h1_90d"], r["h2_90d"]
        md.append(
            f"| {r['pool']} | +-{r['band_pct']}% | {r['policy']} | {f['rebalances']} | ${f['fees_usd']} | "
            f"${f['costs_usd']} | ${f['net_pnl_usd']} ({f['net_pnl_pct']}%) | ${f['hodl_pnl_usd']} | "
            f"${f['alpha_vs_hodl_usd']} ({f['alpha_vs_hodl_pct']}%) | {f['max_dd_pct']}% | "
            f"${h1['alpha_vs_hodl_usd']} | ${h2['alpha_vs_hodl_usd']} |"
        )

    md.extend([
        "",
        "## Top 10 Geral por Alpha vs HODL (180d)",
        "| Pool | Band | Policy | Rebal | InRange% | Net LP | Alpha vs HODL | MaxDD | H1 Alpha | H2 Alpha |",
        "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for r in ranked_alpha[:10]:
        f, h1, h2 = r["full_180d"], r["h1_90d"], r["h2_90d"]
        md.append(
            f"| {r['pool']} | +-{r['band_pct']}% | {r['policy']} | {f['rebalances']} | {f['in_range_pct']}% | "
            f"${f['net_pnl_usd']} ({f['net_pnl_pct']}%) | ${f['alpha_vs_hodl_usd']} | {f['max_dd_pct']}% | "
            f"${h1['alpha_vs_hodl_usd']} | ${h2['alpha_vs_hodl_usd']} |"
        )
    Path("report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "OK",
        "elapsed_seconds": elapsed,
        "total_variants": len(variants),
        "consistent_positive_alpha_count": len(consistent_alpha),
    }))


if __name__ == "__main__":
    main()
