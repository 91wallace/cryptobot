"""Kaggle 180-Day Validation: DeFi Active Spot Grid (Grid Expert) & Solana CLMM V3.

All historical OHLCV, on-chain quotes (Jupiter v2 + PancakeSwap V3 Quoter V2),
and pool metadata are downloaded directly inside the Kaggle runtime from public
APIs (enable_internet=True). Zero pre-downloaded datasets are uploaded.

- Grid Expert 180d (1h execution + 4h EMA200): downloads 215d x 1h candles
  inside Kaggle via Coinbase Exchange public REST (~25s total for 4 pairs).
- Solana CLMM V3 (~178d x 1h on-chain volume): downloads Orca Whirlpool 1h OHLCV
  via GeckoTerminal (~90s for 4 pools) with per-page logging and bounded retries.

Zero wallets, private keys, signing, or transaction broadcast.
Writes compact metrics.json and report.md in the current working directory.
"""
from __future__ import annotations

import http.client
import json
import math
import socket
import statistics
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

socket.setdefaulttimeout(12.0)

USER_AGENT = "CryptoBot-D07-Kaggle-180d/1.4"
GECKO_BASE = "https://api.geckoterminal.com/api/v2"
COINBASE_BASE = "https://api.exchange.coinbase.com/products"
JUP_BASE = "https://api.jup.ag/swap/v2/order"
BSC_RPCS = (
    "https://bsc-rpc.publicnode.com",
    "https://bsc-dataseed-public.bnbchain.org",
)

PANCAKE_QUOTER_V2 = "0xB048Bbc1Ee6b733FFfCFb9e9CeF7375518e25997"
SELECTOR_QUOTE_EXACT_INPUT_SINGLE = "c6a5026a"

USDC_SOL = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SOL_MINT = "So11111111111111111111111111111111111111112"
JLP_MINT = "27G8MtK7VtTcCHkpASjSDdkWWYfoqT6ggEuKidVJidD4"
CBBTC_MINT = "cbbtcf3aa214zXHbiAZQwf4122FBYbraNdFqgw4iMij"

USDT_BSC = "0x55d398326f99059ff775485246999027b3197955"
WBNB_BSC = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
BTCB_BSC = "0x7130d2A12B9BCbFAe4f2634d864A1Ee1Ce3Ead9c"
ETH_BSC = "0x2170Ed0880ac9A755fd29B2688956BD959F933F8"

SOLANA_CLMM_POOLS = (
    {"label": "SOL/USDC 0.04%", "address": "Czfq3xZZDmsdGdUyrNLtRhGc47cXcZtLG4crryfu44zE", "fee_rate": 0.0004, "token_side": "base"},
    {"label": "cbBTC/USDC 0.04%", "address": "HxA6SKW5qA4o12fjVgTpXdq2YnZ5Zv1s7SB4FFomsyLM", "fee_rate": 0.0004, "token_side": "base"},
    {"label": "SOL/whETH 0.05%", "address": "HktfL7iwGKT5QHjywQkcDnZXScoh811k7akrMZJkCcEF", "fee_rate": 0.0005, "token_side": "quote"},
    {"label": "JLP/USDC 0.02%", "address": "6NUiVmsNjsi4AfsMsEiaezsaV9N4N1ZrD4jEnuWNRvyb", "fee_rate": 0.0002, "token_side": "base"},
)

BAND_WIDTHS = (0.05, 0.08, 0.10, 0.12, 0.15)
CLMM_POLICIES = (
    ("immediate", 1, 0.0, False),
    ("cooldown_6h", 6, 0.0, False),
    ("cooldown_12h_buf3", 12, 0.03, False),
    ("passive_hold", 1, 0.0, True),
)


class HttpPacer:
    def __init__(self, min_interval: float = 0.4, timeout: float = 10.0):
        self.min_interval = min_interval
        self.timeout = timeout
        self.last_mono = 0.0

    def get_json(self, url: str, params: Optional[Dict[str, Any]] = None, max_retries: int = 2) -> Any:
        full_url = f"{url}?{urlencode(params)}" if params else url
        for attempt in range(max_retries + 1):
            wait = self.min_interval - (time.monotonic() - self.last_mono)
            if wait > 0:
                time.sleep(wait)
            req = Request(full_url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
            try:
                with urlopen(req, timeout=self.timeout) as resp:
                    self.last_mono = time.monotonic()
                    return json.loads(resp.read().decode("utf-8"))
            except HTTPError as exc:
                self.last_mono = time.monotonic()
                if exc.code in (429, 502, 503, 504) and attempt < max_retries:
                    time.sleep(4.0 * (attempt + 1))
                    continue
                raise
            except (URLError, TimeoutError, OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
                self.last_mono = time.monotonic()
                if attempt < max_retries:
                    time.sleep(2.0 * (attempt + 1))
                    continue
                raise RuntimeError(f"GET failed for {full_url}: {exc}") from exc
        raise RuntimeError(f"Retries exhausted for {full_url}")


def bsc_eth_call(to: str, data: str) -> str:
    last_err: Optional[Exception] = None
    for url in BSC_RPCS:
        try:
            payload = {"jsonrpc": "2.0", "method": "eth_call", "params": [{"to": to, "data": data}, "latest"], "id": 1}
            req = Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            )
            with urlopen(req, timeout=6.0) as resp:
                row = json.loads(resp.read().decode("utf-8"))
            if "error" in row or "result" not in row:
                raise RuntimeError(f"RPC error: {row.get('error')}")
            return str(row["result"])
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"All BSC RPCs failed: {last_err}")


def bsc_gas_price_wei() -> int:
    for url in BSC_RPCS:
        try:
            payload = {"jsonrpc": "2.0", "method": "eth_gasPrice", "params": [], "id": 1}
            req = Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
            )
            with urlopen(req, timeout=6.0) as resp:
                row = json.loads(resp.read().decode("utf-8"))
            return int(row["result"], 16)
        except Exception:
            continue
    return 50_000_000


def quote_bsc_pancake_rt(tin: str, tout: str, amount_in_wei: int, fee: int, bnb_usd: float, gas_wei: int, usd_val: float) -> Optional[Dict[str, float]]:
    def wi(v: int) -> str:
        return format(v, "064x")

    def wa(v: str) -> str:
        return v.lower().removeprefix("0x").rjust(64, "0")

    def call_q(a_in: str, a_out: str, amt: int) -> Tuple[int, int]:
        data = "0x" + SELECTOR_QUOTE_EXACT_INPUT_SINGLE + wa(a_in) + wa(a_out) + wi(amt) + wi(fee) + wi(0)
        res = bsc_eth_call(PANCAKE_QUOTER_V2, data).removeprefix("0x")
        words = [int(res[i : i + 64], 16) for i in range(0, len(res), 64) if len(res[i : i + 64]) == 64]
        return words[0], words[3]

    try:
        out1, gas1 = call_q(tin, tout, amount_in_wei)
        out2, gas2 = call_q(tout, tin, out1)
        quote_fric_pct = (1.0 - (out2 / float(amount_in_wei))) * 100.0
        gas_usd = ((gas1 + gas2) * gas_wei / 1e18) * bnb_usd
        total_rt_pct = quote_fric_pct + (gas_usd / usd_val) * 100.0
        return {
            "quote_friction_pct": round(quote_fric_pct, 4),
            "gas_usd": round(gas_usd, 5),
            "total_rt_pct": round(total_rt_pct, 4),
        }
    except Exception:
        return None


def quote_jupiter_rt(pacer: HttpPacer, mint: str, usd_val: float, sol_usd: float) -> Optional[Dict[str, Any]]:
    amt_in = int(usd_val * 1_000_000)
    sol_gas_rt_usd = 0.00006 * sol_usd
    try:
        q1 = pacer.get_json(JUP_BASE, {"inputMint": USDC_SOL, "outputMint": mint, "amount": amt_in}, max_retries=0)
        out1 = int(q1["outAmount"])
        q2 = pacer.get_json(JUP_BASE, {"inputMint": mint, "outputMint": USDC_SOL, "amount": out1}, max_retries=0)
        out2 = int(q2["outAmount"])
        rt_usd = out2 / 1e6
        fric_pct = (1.0 - rt_usd / usd_val) * 100.0
        total_rt_pct = fric_pct + (sol_gas_rt_usd / usd_val) * 100.0
        route = "+".join(rp.get("swapInfo", {}).get("label", "?") for rp in q1.get("routePlan", []))
        return {
            "quote_friction_pct": round(fric_pct, 4),
            "gas_usd": round(sol_gas_rt_usd, 5),
            "total_rt_pct": round(total_rt_pct, 4),
            "route": route,
        }
    except Exception:
        return None


def fetch_coinbase_1h(pacer: HttpPacer, product: str, days: int = 215) -> List[List[float]]:
    """Fetch days of 1h candles from Coinbase Exchange public REST (18 calls for 215d)."""
    end_ts = (int(time.time()) // 3600) * 3600
    start_ts = end_ts - days * 86400
    by_ts: Dict[int, List[float]] = {}
    cursor_end = end_ts
    span = 290 * 3600
    while cursor_end > start_ts:
        cursor_start = max(start_ts, cursor_end - span)
        s_iso = datetime.fromtimestamp(cursor_start, timezone.utc).isoformat()
        e_iso = datetime.fromtimestamp(cursor_end, timezone.utc).isoformat()
        rows = pacer.get_json(
            f"{COINBASE_BASE}/{product}/candles",
            {"granularity": 3600, "start": s_iso, "end": e_iso},
            max_retries=2,
        )
        if isinstance(rows, list):
            for r in rows:
                ts = int(r[0])
                by_ts[ts] = [float(ts), float(r[3]), float(r[2]), float(r[1]), float(r[4]), float(r[5])]
        cursor_end = cursor_start - 3600
    return [by_ts[k] for k in sorted(by_ts.keys())]


def fetch_gt_1h(pacer: HttpPacer, network: str, addr: str, token_side: str, label: str, max_days: int = 178) -> List[List[float]]:
    """Fetch up to max_days (<=178d) of 1h OHLCV from GeckoTerminal with per-page progress."""
    by_ts: Dict[int, List[float]] = {}
    before_ts: Optional[int] = None
    min_ts = int(time.time()) - max_days * 86400
    for page in range(1, 7):
        params: Dict[str, Any] = {"aggregate": 1, "limit": 1000, "currency": "usd", "token": token_side}
        if before_ts is not None:
            params["before_timestamp"] = before_ts
        try:
            resp = pacer.get_json(f"{GECKO_BASE}/networks/{network}/pools/{addr}/ohlcv/hour", params, max_retries=2)
        except HTTPError as exc:
            if exc.code == 401:
                break
            print(f"    [{label}] page {page} HTTP {exc.code}, stopping pagination", flush=True)
            break
        except Exception as exc:
            print(f"    [{label}] page {page} err: {exc}", flush=True)
            break
        rows = ((resp.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or []
        if not rows:
            break
        oldest_in_batch: Optional[int] = None
        for r in rows:
            ts = int(r[0])
            if ts >= min_ts:
                by_ts[ts] = [float(x) for x in r[:6]]
            if oldest_in_batch is None or ts < oldest_in_batch:
                oldest_in_batch = ts
        print(f"    [{label}] page {page}: total {len(by_ts)}h", flush=True)
        if oldest_in_batch is None or oldest_in_batch <= min_ts or before_ts == oldest_in_batch:
            break
        before_ts = oldest_in_batch
    return [by_ts[k] for k in sorted(by_ts.keys())]


def build_ratio_candles(c1: List[List[float]], c2: List[List[float]]) -> List[List[float]]:
    m1 = {int(c[0]): c for c in c1}
    m2 = {int(c[0]): c for c in c2}
    common = sorted(set(m1) & set(m2))
    out: List[List[float]] = []
    for ts in common:
        a, b = m1[ts], m2[ts]
        if b[1] <= 0 or b[4] <= 0 or b[2] <= 0 or b[3] <= 0:
            continue
        o = a[1] / b[1]
        cl = a[4] / b[4]
        hi = max(o, cl, (a[2] / b[2] + a[4] / b[4]) * 0.5)
        lo = min(o, cl, (a[3] / b[3] + a[4] / b[4]) * 0.5)
        out.append([float(ts), o, max(o, cl, hi), min(o, cl, lo), cl, a[5]])
    return out


def compute_atr(candles: List[List[float]], period: int = 14) -> List[Optional[float]]:
    n = len(candles)
    out: List[Optional[float]] = [None] * n
    if n <= period:
        return out
    trs = [candles[0][2] - candles[0][3]]
    for i in range(1, n):
        h, l, pc = candles[i][2], candles[i][3], candles[i - 1][4]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    prev = sum(trs[1 : period + 1]) / float(period)
    out[period] = prev
    for i in range(period + 1, n):
        prev = (prev * (period - 1) + trs[i]) / float(period)
        out[i] = prev
    return out


def compute_4h_ema200_map(candles_1h: List[List[float]], ema_period: int = 200) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    """Resample 1h bars to closed 4h bars and project EMA200 + slope without lookahead."""
    buckets: Dict[int, float] = {}
    for c in candles_1h:
        b_ts = (int(c[0]) // 14400) * 14400
        buckets[b_ts] = c[4]
    sorted_b = sorted(buckets.keys())
    closes_4h = [buckets[b] for b in sorted_b]
    ema_4h: Dict[int, Optional[float]] = {}
    slope_4h: Dict[int, Optional[float]] = {}
    if len(closes_4h) >= ema_period:
        k = 2.0 / (ema_period + 1.0)
        prev = sum(closes_4h[:ema_period]) / float(ema_period)
        ema_4h[sorted_b[ema_period - 1]] = prev
        prev_vals = [prev]
        for idx in range(ema_period, len(closes_4h)):
            prev = closes_4h[idx] * k + prev * (1.0 - k)
            b_ts = sorted_b[idx]
            ema_4h[b_ts] = prev
            prev_vals.append(prev)
            if len(prev_vals) >= 4:
                base_v = prev_vals[-4]
                slope_4h[b_ts] = ((prev - base_v) / base_v) if base_v > 0 else 0.0

    ema_series: List[Optional[float]] = []
    slope_series: List[Optional[float]] = []
    for c in candles_1h:
        prev_b = ((int(c[0]) // 14400) - 1) * 14400
        ema_series.append(ema_4h.get(prev_b))
        slope_series.append(slope_4h.get(prev_b))
    return ema_series, slope_series


def simulate_spot_grid(
    candles: List[List[float]],
    ema_series: List[Optional[float]],
    slope_series: List[Optional[float]],
    atr_series: List[Optional[float]],
    rt_cost_pct: float,
    mode: str,
    min_step_pct: float,
    capital_usd: float = 1000.0,
) -> Dict[str, Any]:
    n = len(candles)
    p0 = candles[0][4]
    half_cost = (rt_cost_pct / 100.0) / 2.0

    cash = capital_usd
    base_qty = 0.0
    buys: List[float] = []
    sells: List[Tuple[float, float]] = []
    lot_usd = 0.0
    grid_active = False
    stop_price = 0.0
    cooldown_left = 0
    consec_stops = 0
    stopouts = 0
    trades = 0
    fees_usd = 0.0
    peak_eq = capital_usd
    max_dd = 0.0
    eq_curve: List[float] = []

    def add_fee(val: float) -> None:
        nonlocal fees_usd, trades
        fees_usd += val
        trades += 1

    def init_grid(idx: int, px: float) -> None:
        nonlocal cash, base_qty, buys, sells, lot_usd, grid_active, stop_price
        atr_val = atr_series[idx] or (px * (min_step_pct / 100.0))
        atr_pct = (atr_val / px) * 100.0 if px > 0 else min_step_pct
        step_pct = min_step_pct if mode == "static_grid" else max(min_step_pct, atr_pct * 0.75)
        n_side = 8
        eq_now = cash + base_qty * px
        lot_usd = (eq_now * 0.90) / float(2 * n_side)
        if lot_usd < 20.0:
            return
        target_base_usd = n_side * lot_usd
        cur_base_usd = base_qty * px
        diff_usd = target_base_usd - cur_base_usd
        if diff_usd > 5.0 and cash >= diff_usd:
            fee = diff_usd * half_cost
            base_qty += (diff_usd - fee) / px
            cash -= diff_usd
            add_fee(fee)
        elif diff_usd < -5.0:
            sell_usd = min(-diff_usd, cur_base_usd)
            qty_s = sell_usd / px
            fee = sell_usd * half_cost
            base_qty -= qty_s
            cash += (sell_usd - fee)
            add_fee(fee)

        buys = [px * ((1.0 - step_pct / 100.0) ** k) for k in range(1, n_side + 1)]
        lot_qty = lot_usd / px
        sells = [(px * ((1.0 + step_pct / 100.0) ** k), min(lot_qty, base_qty / n_side)) for k in range(1, n_side + 1)]
        lowest = buys[-1]
        stop_price = 0.0 if mode == "static_grid" else max(0.0, lowest - 2.0 * atr_val)
        grid_active = True

    def ema_allows(idx: int, px: float) -> bool:
        if mode != "ge_ema_atr_stop":
            return True
        ev = ema_series[idx]
        sl = slope_series[idx]
        if ev is None:
            return True
        if px >= ev * 0.997:
            return True
        return sl is not None and sl >= 0.0005 and px >= ev * 0.985

    if mode == "static_grid" or ema_allows(0, p0):
        init_grid(0, p0)

    for i in range(1, n):
        _, _, hi, lo, cl, _ = candles[i]

        if cooldown_left > 0:
            cooldown_left -= 1

        if not grid_active:
            if cooldown_left == 0 and ema_allows(i, cl):
                init_grid(i, cl)
        else:
            if stop_price > 0.0 and lo <= stop_price:
                if base_qty > 0.0:
                    gross = base_qty * stop_price
                    fee = gross * half_cost
                    fees_usd += fee
                    cash += (gross - fee)
                    base_qty = 0.0
                    trades += 1
                buys = []
                sells = []
                grid_active = False
                stopouts += 1
                consec_stops += 1
                cooldown_left = min(8, 2 * (2 ** (consec_stops - 1)))
            else:
                new_buys = []
                for bpx in buys:
                    if lo <= bpx and cash >= lot_usd:
                        fee = lot_usd * half_cost
                        fees_usd += fee
                        qty_b = (lot_usd - fee) / bpx
                        cash -= lot_usd
                        base_qty += qty_b
                        trades += 1
                        step_est = min_step_pct / 100.0
                        if atr_series[i] and cl > 0:
                            step_est = max(step_est, (atr_series[i] / cl) * 0.75)
                        sells.append((bpx * (1.0 + step_est), qty_b))
                    else:
                        new_buys.append(bpx)
                buys = new_buys

                new_sells = []
                for spx, qty_s in sells:
                    if hi >= spx and base_qty >= qty_s * 0.99:
                        qty_exec = min(qty_s, base_qty)
                        gross = qty_exec * spx
                        fee = gross * half_cost
                        fees_usd += fee
                        base_qty -= qty_exec
                        cash += (gross - fee)
                        trades += 1
                        consec_stops = 0
                        if ema_allows(i, cl):
                            step_est = min_step_pct / 100.0
                            if atr_series[i] and cl > 0:
                                step_est = max(step_est, (atr_series[i] / cl) * 0.75)
                            buys.append(spx * (1.0 - step_est))
                    else:
                        new_sells.append((spx, qty_s))
                sells = new_sells

                if mode == "ge_ema_atr_stop" and not ema_allows(i, cl) and base_qty * cl < 25.0:
                    buys = []
                    grid_active = False

        eq = cash + base_qty * cl
        eq_curve.append(eq)
        if eq > peak_eq:
            peak_eq = eq
        if peak_eq > 0:
            dd = ((peak_eq - eq) / peak_eq) * 100.0
            if dd > max_dd:
                max_dd = dd

    p_end = candles[-1][4]
    end_eq = cash + base_qty * p_end
    hodl50_end = 500.0 + 500.0 * (p_end / p0)
    net_pnl = end_eq - capital_usd
    hodl50_pnl = hodl50_end - capital_usd
    alpha = end_eq - hodl50_end

    step_day = max(1, n // 90)
    rets = []
    for k in range(step_day, len(eq_curve), step_day):
        prev_e = eq_curve[k - step_day]
        if prev_e > 0:
            rets.append((eq_curve[k] - prev_e) / prev_e)
    sharpe = 0.0
    if len(rets) >= 5:
        sd = statistics.stdev(rets)
        if sd > 0:
            sharpe = (statistics.mean(rets) / sd) * math.sqrt(365.0)

    return {
        "bars": n,
        "price_chg_pct": round(((p_end - p0) / p0) * 100.0, 2),
        "trades": trades,
        "round_trips_est": trades // 2,
        "stopouts": stopouts,
        "fees_usd": round(fees_usd, 2),
        "net_pnl_usd": round(net_pnl, 2),
        "net_pnl_pct": round((net_pnl / capital_usd) * 100.0, 2),
        "hodl50_pnl_usd": round(hodl50_pnl, 2),
        "alpha_vs_hodl50_usd": round(alpha, 2),
        "max_dd_pct": round(max_dd, 2),
        "sharpe_approx": round(sharpe, 2),
    }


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


def simulate_clmm_unhedged(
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
    slippage = 0.0003

    for _, _, hi, lo, close, vol_usd in candles:
        if hi <= lo:
            frac = 1.0 if pa <= lo <= pb else 0.0
        else:
            lo_c, hi_c = max(lo, pa), min(hi, pb)
            frac = max(0.0, (hi_c - lo_c) / (hi - lo))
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
        "max_dd_pct": round(max_dd, 2),
    }


def write_outputs(
    t_start: float,
    sol_usd: float,
    bnb_usd: float,
    live_quotes: Dict[str, Any],
    grid_pairs: List[Dict[str, Any]],
    grid_results: List[Dict[str, Any]],
    clmm_pool_info: List[Dict[str, Any]],
    clmm_results: List[Dict[str, Any]],
) -> Dict[str, Any]:
    grid_ranked = sorted(grid_results, key=lambda r: r["full_180d"]["alpha_vs_hodl50_usd"], reverse=True)
    clmm_25 = [r for r in clmm_results if r["tvl_floor_pct"] == 25]
    clmm_50 = [r for r in clmm_results if r["tvl_floor_pct"] == 50]
    clmm_25_ranked = sorted(clmm_25, key=lambda r: r["full_180d"]["alpha_vs_hodl_usd"], reverse=True)
    clmm_50_ranked = sorted(clmm_50, key=lambda r: r["full_180d"]["alpha_vs_hodl_usd"], reverse=True)

    elapsed = round(time.perf_counter() - t_start, 2)
    out = {
        "pilot_id": "D07-DEFI-GRID-EXPERT-AND-SOLANA-CLMM-180D",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_seconds": elapsed,
        "data_provenance": "100% downloaded inside Kaggle runtime from Coinbase Exchange (1h), GeckoTerminal (1h Orca), Jupiter v2, and BSC RPC",
        "live_quotes": live_quotes,
        "grid_summary": {
            "total_variants": len(grid_results),
            "alpha_pos_both_halves_count": sum(1 for r in grid_results if r["alpha_pos_both_halves"]),
            "best_per_pair": {
                gp["pair"]: next((r for r in grid_ranked if r["pair"] == gp["pair"]), None)
                for gp in grid_pairs
            },
            "top_15_variants": grid_ranked[:15],
        },
        "solana_clmm_summary": {
            "pools": clmm_pool_info,
            "tvl25_total_variants": len(clmm_25),
            "tvl25_alpha_pos_both_halves": sum(1 for r in clmm_25 if r["alpha_pos_both_halves"]),
            "tvl50_alpha_pos_both_halves": sum(1 for r in clmm_50 if r["alpha_pos_both_halves"]),
            "tvl25_best_per_pool": {
                p["label"]: next((r for r in clmm_25_ranked if r["pool"] == p["label"]), None)
                for p in SOLANA_CLMM_POOLS
            },
            "tvl50_best_per_pool": {
                p["label"]: next((r for r in clmm_50_ranked if r["pool"] == p["label"]), None)
                for p in SOLANA_CLMM_POOLS
            },
            "tvl25_top_10": clmm_25_ranked[:10],
        },
    }
    Path("metrics.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    md = [
        "# D07 DeFi Active Spot Grid (Grid Expert) & Solana CLMM V3 - Validacao 180 Dias",
        "",
        f"- **Gerado em:** {out['generated_utc']} | **Duracao:** {elapsed}s",
        "- **Origem dos dados:** baixados integralmente dentro do notebook Kaggle (Coinbase 1h, GeckoTerminal 1h Orca, Jupiter v2, PancakeSwap Quoter V2).",
        f"- **Precos de referencia no run:** SOL `${sol_usd:.2f}` | BNB `${bnb_usd:.2f}` (`{live_quotes['bsc_gas_gwei']} gwei`)",
        "",
        "## Parte 1 - Grid Expert Spot (180d, 1h + 4h EMA200, Capital $1,000)",
        f"- Variantes com alpha positivo sobre HODL 50/50 nas DUAS metades (H1 e H2): **{out['grid_summary']['alpha_pos_both_halves_count']} / {len(grid_results)}**",
        "",
        "| Rede | Par | Melhor Modo | MinStep | RT% | Ciclos | Stops | Net PnL | HODL 50/50 | Alpha vs HODL | MaxDD | H1 Alpha | H2 Alpha |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for gp in grid_pairs:
        r = out["grid_summary"]["best_per_pair"].get(gp["pair"])
        if not r:
            continue
        f, h1, h2 = r["full_180d"], r["h1_90d"], r["h2_90d"]
        md.append(
            f"| {r['net']} | {r['pair']} | {r['mode']} | {r['min_step_pct']}% | {r['rt_cost_pct']}% | "
            f"{f['round_trips_est']} | {f['stopouts']} | ${f['net_pnl_usd']} ({f['net_pnl_pct']}%) | "
            f"${f['hodl50_pnl_usd']} | ${f['alpha_vs_hodl50_usd']} | {f['max_dd_pct']}% | "
            f"${h1['alpha_vs_hodl50_usd']} | ${h2['alpha_vs_hodl50_usd']} |"
        )

    if clmm_results:
        md.extend([
            "",
            "## Parte 2 - Solana CLMM V3 Unhedged (Orca Whirlpools, 178d, 1h OHLCV, Capital $1,000)",
            f"- Variantes com alpha positivo em H1 e H2 (piso 25% TVL): **{out['solana_clmm_summary']['tvl25_alpha_pos_both_halves']} / {len(clmm_25)}**",
            f"- Variantes com alpha positivo em H1 e H2 (piso 50% TVL): **{out['solana_clmm_summary']['tvl50_alpha_pos_both_halves']} / {len(clmm_50)}**",
            "",
            "| Pool | TVL Piso | Band | Policy | Rebal | Fees | Net LP | HODL 50/50 | Alpha vs HODL | MaxDD | H1 Alpha | H2 Alpha |",
            "|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for p in SOLANA_CLMM_POOLS:
            for lbl, best_map in (("25%", out["solana_clmm_summary"]["tvl25_best_per_pool"]), ("50%", out["solana_clmm_summary"]["tvl50_best_per_pool"])):
                r = best_map.get(p["label"])
                if not r:
                    continue
                f, h1, h2 = r["full_180d"], r["h1_90d"], r["h2_90d"]
                md.append(
                    f"| {r['pool']} | {lbl} | +-{r['band_pct']}% | {r['policy']} | {f['rebalances']} | ${f['fees_usd']} | "
                    f"${f['net_pnl_usd']} ({f['net_pnl_pct']}%) | ${f['hodl_pnl_usd']} | ${f['alpha_vs_hodl_usd']} | "
                    f"{f['max_dd_pct']}% | ${h1['alpha_vs_hodl_usd']} | ${h2['alpha_vs_hodl_usd']} |"
                )

    Path("report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return out


def main() -> None:
    t_start = time.perf_counter()
    cb_pacer = HttpPacer(min_interval=0.40, timeout=10.0)
    jup_pacer = HttpPacer(min_interval=1.2, timeout=6.0)
    gt_pacer = HttpPacer(min_interval=5.0, timeout=15.0)

    print("1/4 Measuring live DeFi execution friction (Jupiter v2 + PancakeSwap Quoter V2)...", flush=True)
    sol_usd = 60.0
    try:
        sol_q = jup_pacer.get_json(JUP_BASE, {"inputMint": SOL_MINT, "outputMint": USDC_SOL, "amount": 1_000_000_000}, max_retries=0)
        sol_usd = int(sol_q["outAmount"]) / 1e6
    except Exception as exc:
        print(f"  Jupiter SOL price fallback ({exc})", flush=True)

    gas_wei = bsc_gas_price_wei()
    bnb_usd = 470.0
    try:
        def wi(v: int) -> str:
            return format(v, "064x")
        def wa(v: str) -> str:
            return v.lower().removeprefix("0x").rjust(64, "0")
        bnb_res = bsc_eth_call(PANCAKE_QUOTER_V2, "0x" + SELECTOR_QUOTE_EXACT_INPUT_SINGLE + wa(WBNB_BSC) + wa(USDT_BSC) + wi(10**18) + wi(100) + wi(0)).removeprefix("0x")
        bnb_usd = int(bnb_res[:64], 16) / 1e18
    except Exception as exc:
        print(f"  BSC BNB price fallback ({exc})", flush=True)

    live_quotes = {
        "sol_usd": round(sol_usd, 2),
        "bnb_usd": round(bnb_usd, 2),
        "bsc_gas_gwei": round(gas_wei / 1e9, 4),
        "solana": {
            "SOL/USDC": quote_jupiter_rt(jup_pacer, SOL_MINT, 50.0, sol_usd),
            "JLP/USDC": quote_jupiter_rt(jup_pacer, JLP_MINT, 50.0, sol_usd),
            "cbBTC/USDC": quote_jupiter_rt(jup_pacer, CBBTC_MINT, 50.0, sol_usd),
        },
        "bsc": {
            "WBNB/USDT 0.01%": quote_bsc_pancake_rt(USDT_BSC, WBNB_BSC, 50 * 10**18, 100, bnb_usd, gas_wei, 50.0),
            "BTCB/USDT 0.01%": quote_bsc_pancake_rt(USDT_BSC, BTCB_BSC, 50 * 10**18, 100, bnb_usd, gas_wei, 50.0),
            "ETH/USDT 0.01%": quote_bsc_pancake_rt(USDT_BSC, ETH_BSC, 50 * 10**18, 100, bnb_usd, gas_wei, 50.0),
            "BTCB/WBNB 0.01%": quote_bsc_pancake_rt(WBNB_BSC, BTCB_BSC, round((50.0 / bnb_usd) * 10**18), 100, bnb_usd, gas_wei, 50.0),
            "ETH/WBNB 0.01%": quote_bsc_pancake_rt(WBNB_BSC, ETH_BSC, round((50.0 / bnb_usd) * 10**18), 100, bnb_usd, gas_wei, 50.0),
        },
    }
    print(f"  Step 1 done in {round(time.perf_counter()-t_start,1)}s", flush=True)

    print("2/4 Downloading 215d x 1h candles inside Kaggle via Coinbase Exchange...", flush=True)
    cb_1h: Dict[str, List[List[float]]] = {}
    for sym in ("SOL-USD", "BNB-USD", "BTC-USD", "ETH-USD"):
        rows = fetch_coinbase_1h(cb_pacer, sym, days=215)
        cb_1h[sym] = rows
        print(f"  Coinbase 1h {sym}: {len(rows)} bars ({round(time.perf_counter()-t_start,1)}s)", flush=True)

    def get_rt(chain: str, key: str, fallback: float) -> float:
        q = (live_quotes.get(chain) or {}).get(key)
        return float(q["total_rt_pct"]) if q and "total_rt_pct" in q else fallback

    GRID_PAIRS = [
        {"net": "SOL", "pair": "SOL/USDC 0.04%", "candles": cb_1h["SOL-USD"], "rt_pct": get_rt("solana", "SOL/USDC", 0.036), "min_steps": (0.6, 1.0)},
        {"net": "SOL", "pair": "cbBTC/USDC 0.04%", "candles": cb_1h["BTC-USD"], "rt_pct": get_rt("solana", "cbBTC/USDC", 0.150), "min_steps": (0.8, 1.2)},
        {"net": "BSC", "pair": "WBNB/USDT 0.01%", "candles": cb_1h["BNB-USD"], "rt_pct": get_rt("bsc", "WBNB/USDT 0.01%", 0.030), "min_steps": (0.6, 1.0)},
        {"net": "BSC", "pair": "BTCB/USDT 0.01%", "candles": cb_1h["BTC-USD"], "rt_pct": get_rt("bsc", "BTCB/USDT 0.01%", 0.035), "min_steps": (0.6, 1.0)},
        {"net": "BSC", "pair": "ETH/USDT 0.01%", "candles": cb_1h["ETH-USD"], "rt_pct": get_rt("bsc", "ETH/USDT 0.01%", 0.035), "min_steps": (0.6, 1.0)},
        {"net": "BSC", "pair": "BTCB/WBNB 0.01%", "candles": build_ratio_candles(cb_1h["BTC-USD"], cb_1h["BNB-USD"]), "rt_pct": get_rt("bsc", "BTCB/WBNB 0.01%", 0.031), "min_steps": (0.4, 0.6)},
        {"net": "BSC", "pair": "ETH/WBNB 0.01%", "candles": build_ratio_candles(cb_1h["ETH-USD"], cb_1h["BNB-USD"]), "rt_pct": get_rt("bsc", "ETH/WBNB 0.01%", 0.033), "min_steps": (0.4, 0.6)},
    ]

    print("3/4 Running 180d Grid Expert simulations across 7 DeFi pairs...", flush=True)
    target_180d_bars = 180 * 24
    grid_results: List[Dict[str, Any]] = []
    for gp in GRID_PAIRS:
        all_c = gp["candles"]
        if len(all_c) < 300:
            continue
        eval_start = max(0, len(all_c) - target_180d_bars)
        ema_all, slope_all = compute_4h_ema200_map(all_c, ema_period=200)
        atr_all = compute_atr(all_c, period=14)
        c_eval = all_c[eval_start:]
        ema_eval = ema_all[eval_start:]
        slope_eval = slope_all[eval_start:]
        atr_eval = atr_all[eval_start:]
        mid = len(c_eval) // 2

        for ms in gp["min_steps"]:
            for mode in ("static_grid", "ge_atr_stop", "ge_ema_atr_stop"):
                full = simulate_spot_grid(c_eval, ema_eval, slope_eval, atr_eval, gp["rt_pct"], mode, ms)
                h1 = simulate_spot_grid(c_eval[:mid], ema_eval[:mid], slope_eval[:mid], atr_eval[:mid], gp["rt_pct"], mode, ms)
                h2 = simulate_spot_grid(c_eval[mid:], ema_eval[mid:], slope_eval[mid:], atr_eval[mid:], gp["rt_pct"], mode, ms)
                grid_results.append({
                    "net": gp["net"],
                    "pair": gp["pair"],
                    "rt_cost_pct": gp["rt_pct"],
                    "min_step_pct": ms,
                    "mode": mode,
                    "full_180d": full,
                    "h1_90d": h1,
                    "h2_90d": h2,
                    "alpha_pos_both_halves": h1["alpha_vs_hodl50_usd"] > 0 and h2["alpha_vs_hodl50_usd"] > 0,
                    "net_pos_both_halves": h1["net_pnl_usd"] > 0 and h2["net_pnl_usd"] > 0,
                })

    write_outputs(t_start, sol_usd, bnb_usd, live_quotes, GRID_PAIRS, grid_results, [], [])
    print(f"  Grid Expert done ({len(grid_results)} variants) at {round(time.perf_counter()-t_start,1)}s", flush=True)

    print("4/4 Downloading Solana Orca 178d x 1h via GeckoTerminal & running CLMM V3...", flush=True)
    clmm_pool_info: List[Dict[str, Any]] = []
    clmm_results: List[Dict[str, Any]] = []
    try:
        addrs_csv = ",".join(p["address"] for p in SOLANA_CLMM_POOLS)
        multi = gt_pacer.get_json(f"{GECKO_BASE}/networks/solana/pools/multi/{addrs_csv}", max_retries=2)
        meta_by_addr = {str((r.get("attributes") or {}).get("address") or ""): r for r in (multi.get("data") or [])}
    except Exception as exc:
        print(f"  GeckoTerminal multi metadata err: {exc}", flush=True)
        meta_by_addr = {}

    sol_rebal_gas_usd = 0.0001 * sol_usd
    for p in SOLANA_CLMM_POOLS:
        addr = p["address"]
        attrs = (meta_by_addr.get(addr) or {}).get("attributes") or {}
        tvl_usd = float(attrs.get("reserve_in_usd") or 0.0)
        candles_1h = fetch_gt_1h(gt_pacer, "solana", addr, p["token_side"], p["label"], max_days=178)
        print(f"  Solana CLMM {p['label']}: {len(candles_1h)}h (TVL=${tvl_usd:,.0f})", flush=True)
        if len(candles_1h) < 100 or tvl_usd <= 0:
            continue
        clmm_pool_info.append({
            "label": p["label"],
            "address": addr,
            "tvl_usd": round(tvl_usd, 2),
            "fee_pct": round(p["fee_rate"] * 100.0, 4),
            "hours_fetched": len(candles_1h),
            "start_utc": datetime.fromtimestamp(candles_1h[0][0], timezone.utc).isoformat(timespec="hours"),
            "end_utc": datetime.fromtimestamp(candles_1h[-1][0], timezone.utc).isoformat(timespec="hours"),
        })
        mid = len(candles_1h) // 2
        c_h1, c_h2 = candles_1h[:mid], candles_1h[mid:]
        for tvl_floor in (0.25, 0.50):
            eff_cap = tvl_floor * tvl_usd
            for w in BAND_WIDTHS:
                for pol_name, ch, buf, never in CLMM_POLICIES:
                    full = simulate_clmm_unhedged(candles_1h, p["fee_rate"], eff_cap, sol_rebal_gas_usd, w, ch, buf, never)
                    h1 = simulate_clmm_unhedged(c_h1, p["fee_rate"], eff_cap, sol_rebal_gas_usd, w, ch, buf, never)
                    h2 = simulate_clmm_unhedged(c_h2, p["fee_rate"], eff_cap, sol_rebal_gas_usd, w, ch, buf, never)
                    clmm_results.append({
                        "pool": p["label"],
                        "tvl_floor_pct": int(tvl_floor * 100),
                        "band_pct": round(w * 100.0, 1),
                        "policy": pol_name,
                        "full_180d": full,
                        "h1_90d": h1,
                        "h2_90d": h2,
                        "alpha_pos_both_halves": h1["alpha_vs_hodl_usd"] > 0 and h2["alpha_vs_hodl_usd"] > 0,
                        "net_pos_both_halves": h1["net_pnl_usd"] > 0 and h2["net_pnl_usd"] > 0,
                    })

    out = write_outputs(t_start, sol_usd, bnb_usd, live_quotes, GRID_PAIRS, grid_results, clmm_pool_info, clmm_results)
    print(json.dumps({
        "status": "OK",
        "elapsed_seconds": out["elapsed_seconds"],
        "grid_variants": len(grid_results),
        "grid_alpha_both_halves": out["grid_summary"]["alpha_pos_both_halves_count"],
        "clmm_25_alpha_both_halves": out["solana_clmm_summary"]["tvl25_alpha_pos_both_halves"],
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        traceback.print_exc()
        Path("error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
