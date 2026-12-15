"""30-day capacity pilot: daily-anchored VWAP + EMA9 confluence on 1h perpetuals.

Fixed rules from vwap_ema9_preregister.json. No parameter search. Raw candles
stay in memory; only the consolidated JSON artifact is written.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import ccxt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "research/quant_lab/artifacts/vwap_ema9_pilot_30d.json"
PAIRS = ("SOL/USDT:USDT", "BTC/USDT:USDT", "ETH/USDT:USDT", "BNB/USDT:USDT", "XRP/USDT:USDT")
EXCHANGE, TF = "kucoinfutures", "1h"
EVAL_DAYS, WARM_DAYS = 30, 30
CAPITAL, RISK_PCT = 1000.0, 0.01
STOP_ATR, TARGET_R, TIME_STOP = 1.5, 2.0, 24
FEE, SLIP = 0.0006, 0.0001


def fetch(symbol: str):
    ex = getattr(ccxt, EXCHANGE)({"enableRateLimit": True, "timeout": 30000})
    ex.load_markets()
    now = ex.milliseconds()
    start = now - (EVAL_DAYS + WARM_DAYS) * 86_400_000
    since, rows = start, []
    while since < now:
        batch = ex.fetch_ohlcv(symbol, TF, since=since, limit=200)
        if not batch:
            break
        rows.extend(batch)
        nxt = batch[-1][0] + 3_600_000
        if nxt <= since:
            break
        since = nxt
        time.sleep(ex.rateLimit / 1000)
    d = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    d = d.drop_duplicates("timestamp").sort_values("timestamp")
    d["timestamp"] = pd.to_datetime(d.timestamp, unit="ms", utc=True)
    funding = {}
    try:
        since, raw = start, []
        while since < now:
            batch = ex.fetch_funding_rate_history(symbol, since=since, limit=1000)
            if not batch:
                break
            raw.extend(batch)
            nxt = int(batch[-1]["timestamp"]) + 1
            if nxt <= since:
                break
            since = nxt
        funding = {pd.Timestamp(x["timestamp"], unit="ms", tz="UTC"): float(x["fundingRate"])
                   for x in raw if x.get("timestamp") is not None and x.get("fundingRate") is not None}
    except Exception as exc:  # funding is optional for the capacity check
        print(f"  funding indisponível em {symbol}: {type(exc).__name__}")
    return d.reset_index(drop=True), funding


def indicators(d: pd.DataFrame):
    close, high, low = (d[k].astype(float) for k in ("close", "high", "low"))
    ema = close.ewm(span=9, adjust=False).mean()
    typical = (high + low + close) / 3.0
    day = d.timestamp.dt.floor("D")
    volume = d.volume.astype(float)
    vwap = (typical * volume).groupby(day).cumsum() / volume.groupby(day).cumsum().replace(0, np.nan)
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14, min_periods=14).mean()
    return ema.to_numpy(), vwap.to_numpy(), atr.to_numpy()


def run(d: pd.DataFrame, funding: dict) -> dict:
    ema, vwap, atr = indicators(d)
    o, h, l, c = (d[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    ts = d.timestamp
    eval_start = ts.iloc[-1] - pd.Timedelta(days=EVAL_DAYS)
    equity, peak, max_dd = CAPITAL, CAPITAL, 0.0
    trades, pos, pending = [], None, None

    for i in range(30, len(d) - 1):
        if pos is not None:
            rate = funding.get(ts.iloc[i])
            if rate is not None:
                equity -= pos["qty"] * c[i] * rate * pos["side"]
                pos["funding"] += pos["qty"] * c[i] * rate * pos["side"]
            stop_hit = l[i] <= pos["stop"] if pos["side"] > 0 else h[i] >= pos["stop"]
            target_hit = h[i] >= pos["target"] if pos["side"] > 0 else l[i] <= pos["target"]
            exit_px = reason = None
            if stop_hit:
                exit_px, reason = pos["stop"], "stop"
            elif target_hit:
                exit_px, reason = pos["target"], "target"
            elif i - pos["idx"] >= TIME_STOP:
                exit_px, reason = c[i], "time"
            if exit_px is not None:
                gross = (exit_px - pos["entry"]) * pos["qty"] * pos["side"]
                fees = pos["qty"] * (pos["entry"] + exit_px) * (FEE + SLIP)
                equity += gross - fees
                risk_amount = pos["qty"] * pos["stop_dist"]
                trades.append({
                    "side": "long" if pos["side"] > 0 else "short", "entry_ts": str(pos["ts"]),
                    "exit_ts": str(ts.iloc[i]), "bars": i - pos["idx"], "reason": reason,
                    "entry": round(pos["entry"], 6), "exit": round(float(exit_px), 6),
                    "r_gross": round(gross / risk_amount, 4),
                    "r_net": round((gross - fees + pos["funding"]) / risk_amount, 4),
                    "fees_usdt": round(fees, 4), "funding_usdt": round(pos["funding"], 6),
                    "equity_after": round(equity, 4),
                })
                pos = None
                peak = max(peak, equity)
                max_dd = min(max_dd, (equity / peak - 1.0) * 100.0)
            continue  # no new entry on a bar where a position was managed

        if pending is not None and pending["idx"] == i:
            stop_dist = STOP_ATR * pending["atr"]
            if stop_dist > 0 and equity > 0:
                qty = equity * RISK_PCT / stop_dist
                pos = {"side": pending["side"], "entry": o[i], "qty": qty, "stop_dist": stop_dist,
                       "stop": o[i] - pending["side"] * stop_dist,
                       "target": o[i] + pending["side"] * TARGET_R * stop_dist,
                       "idx": i, "ts": str(ts.iloc[i]), "funding": 0.0}
            pending = None

        if ts.iloc[i] >= eval_start and not np.isnan(ema[i]) and not np.isnan(vwap[i]) and not np.isnan(atr[i]) and not np.isnan(ema[i - 1]):
            long_ok = c[i] > vwap[i] and ema[i] > vwap[i]
            short_ok = c[i] < vwap[i] and ema[i] < vwap[i]
            cross_up = c[i - 1] <= ema[i - 1] and c[i] > ema[i]
            cross_dn = c[i - 1] >= ema[i - 1] and c[i] < ema[i]
            if (long_ok and cross_up) or (short_ok and cross_dn):
                pending = {"idx": i + 1, "atr": atr[i], "side": 1 if long_ok else -1}

    rs = [t["r_net"] for t in trades]
    wins, losses = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    window = d[d.timestamp >= eval_start]
    return {
        "bars_evaluated": int(len(window)),
        "trades": len(trades),
        "win_rate_pct": round(100.0 * len(wins) / len(rs), 2) if rs else None,
        "mean_r_net": round(float(np.mean(rs)), 4) if rs else None,
        "sum_r_net": round(float(np.sum(rs)), 4) if rs else 0.0,
        "profit_factor_r": round(sum(wins) / abs(sum(losses)), 4) if losses and sum(losses) != 0 else None,
        "net_return_pct": round((equity / CAPITAL - 1.0) * 100.0, 4),
        "max_drawdown_pct": round(max_dd, 4),
        "fees_usdt": round(sum(t["fees_usdt"] for t in trades), 4),
        "funding_usdt": round(sum(t["funding_usdt"] for t in trades), 6),
        "buy_hold_pct": round((window.close.iloc[-1] / window.close.iloc[0] - 1.0) * 100.0, 4) if len(window) > 1 else None,
        "trade_log": trades,
    }


def main() -> int:
    results = {}
    for symbol in PAIRS:
        print("fetch/run", symbol, flush=True)
        d, funding = fetch(symbol)
        if len(d) < 200:
            results[symbol] = {"status": "INSUFFICIENT_DATA", "bars": len(d)}
            continue
        quality = {"rows": len(d), "start": str(d.timestamp.min()), "end": str(d.timestamp.max()),
                   "duplicates": int(d.timestamp.duplicated().sum()),
                   "missing_ohlcv": int(d[["open", "high", "low", "close", "volume"]].isna().sum().sum()),
                   "funding_points": len(funding)}
        results[symbol] = {"status": "OK", "data_quality": quality, **run(d, funding)}
        r = results[symbol]
        print(f"  trades={r['trades']} meanR={r['mean_r_net']} net%={r['net_return_pct']} dd%={r['max_drawdown_pct']}", flush=True)

    ok = [r for r in results.values() if r.get("status") == "OK"]
    aggregate = {
        "pairs_ok": len(ok),
        "trades": int(sum(r["trades"] for r in ok)),
        "mean_r_net": round(float(np.mean([t for r in ok for t in [r["mean_r_net"]] if t is not None])), 4) if any(r["mean_r_net"] is not None for r in ok) else None,
        "sum_r_net": round(float(sum(r["sum_r_net"] for r in ok)), 4),
        "net_return_pct_sum": round(float(sum(r["net_return_pct"] for r in ok)), 4),
        "positive_pairs": sum(1 for r in ok if (r["mean_r_net"] or 0) > 0),
    }
    payload = {
        "status": "HISTORICAL_EXPLORATORY_30D_CAPACITY_CHECK",
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "preregistration": "research/quant_lab/phase11/vwap_ema9_preregister.json",
        "exchange": EXCHANGE, "timeframe": TF, "evaluation_days": EVAL_DAYS,
        "rules": "daily-anchored VWAP + EMA9 regime; EMA9 cross trigger; next-open entry; "
                 "1.5 ATR stop; 2R target; 24-bar time stop; 1% risk; fees+slippage+funding",
        "aggregate": aggregate,
        "results": results,
        "limitations": [
            "This is one mechanical formalization of a caption, not the author's exact rules.",
            "30 days and five correlated pairs: capacity check only, no statistical claim.",
            "Taker fees on both sides; maker entry would change the cost profile.",
            "Intrabar stop/target ties resolve to the stop (conservative).",
        ],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    print("aggregate:", aggregate)
    print("saved:", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
