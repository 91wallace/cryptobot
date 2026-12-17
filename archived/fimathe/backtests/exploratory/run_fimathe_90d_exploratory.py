"""90-day exploratory run of the existing Fimathe CA+C1 engine (v1.0 lineage).

NOT a v1.2.1 implementation and NOT confirmatory evidence: 90 days is below the
minimum sample required by the v1.2.1 power gate (A10). Raw OHLCV is fetched to a
temporary directory and discarded after the run (research data policy).

Usage:  py backtests/exploratory/run_fimathe_90d_exploratory.py
"""
from __future__ import annotations

import json
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BACKTESTS = ROOT / "backtests"
if str(BACKTESTS) not in sys.path:
    sys.path.insert(0, str(BACKTESTS))

from fimathe_ca_c1.engine import run_fimathe_backtest  # noqa: E402
from fimathe_ca_c1.state_machine import FimatheConfig  # noqa: E402

DAYS = 90
SYMBOL = "SOL/USDT:USDT"
EXCHANGE = "binanceusdm"
OUT = ROOT / "output" / "fimathe_90d_exploratory.json"


def fetch_5m(days: int) -> pd.DataFrame:
    import ccxt

    ex = ccxt.binanceusdm({"enableRateLimit": True, "timeout": 30000})
    tf_ms = 5 * 60 * 1000
    now_ms = int(time.time() * 1000)
    since = now_ms - days * 86400 * 1000
    rows = []
    while since < now_ms:
        batch = ex.fetch_ohlcv(SYMBOL, "5m", since=since, limit=1500)
        if not batch:
            break
        rows.extend(batch)
        nxt = int(batch[-1][0]) + tf_ms
        if nxt <= since:
            break
        since = nxt
        if len(batch) < 1500 and nxt >= now_ms - tf_ms:
            break
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.drop_duplicates("timestamp").sort_values("timestamp").reset_index(drop=True)
    return df


def aggregate_15m(df5: pd.DataFrame) -> pd.DataFrame:
    """Causal 15m aggregation: only complete 3x5m buckets, labeled by bucket start."""
    x = df5.set_index("timestamp")
    g = x.resample("15min", label="left", closed="left")
    agg = pd.DataFrame(
        {
            "open": g["open"].first(),
            "high": g["high"].max(),
            "low": g["low"].min(),
            "close": g["close"].last(),
            "volume": g["volume"].sum(),
            "count": g["close"].count(),
        }
    ).dropna()
    agg = agg[agg["count"] == 3].drop(columns=["count"])
    return agg.reset_index()


def day_block_lcb(trades: list, start_ts: pd.Timestamp, end_ts: pd.Timestamp, mean_block: int = 10,
                  n_boot: int = 5000, seed: int = 42) -> tuple[float, float]:
    """Stationary bootstrap (Politis-Romano) of mean R over calendar days, zero-R days included."""
    rng = np.random.default_rng(seed)
    days = pd.date_range(start_ts.floor("D"), end_ts.floor("D"), freq="D", tz="UTC")
    idx = {d: i for i, d in enumerate(days)}
    sums = np.zeros(len(days))
    counts = np.zeros(len(days))
    for t in trades:
        exit_ts = t["exit_ts"] if isinstance(t, dict) else t.exit_ts
        r = t["r_multiple"] if isinstance(t, dict) else t.r_multiple
        ts = pd.Timestamp(exit_ts)
        d = (ts.tz_convert("UTC") if ts.tzinfo else ts.tz_localize("UTC")).floor("D")
        if d in idx:
            sums[idx[d]] += r
            counts[idx[d]] += 1
    per_day = np.divide(sums, counts, out=np.zeros(len(days)), where=counts > 0)
    n = len(per_day)
    if n == 0:
        return float("nan"), float("nan")
    p_geom = 1.0 / mean_block
    boot = np.empty(n_boot)
    for b in range(n_boot):
        out = np.empty(n)
        i = int(rng.integers(0, n))
        for k in range(n):
            out[k] = per_day[i]
            if rng.random() < p_geom:
                i = int(rng.integers(0, n))
            else:
                i = (i + 1) % n
        boot[b] = out.mean()
    mu = per_day.mean()
    centered = boot - mu
    p = (1 + np.sum(centered >= mu)) / (n_boot + 1)
    return float(np.quantile(boot, 0.05)), float(p)


def summarize(res: dict, label: str, bars_per_day: int) -> dict:
    fin = res["metrics"]["financial"]
    op = res["metrics"]["operational"]
    trades = int(op["trades"])
    lcb, pval = day_block_lcb(res["trades"], pd.Timestamp(res["eval_window"]["start_utc"]),
                              pd.Timestamp(res["eval_window"]["end_utc"]))
    return {
        "lcb95_expectancy_r_day_block": round(lcb, 4),
        "p_value_one_sided": round(pval, 4),
        "a05_lcb_gt_0": "PASS" if lcb > 0 else "FAIL",
        "label": label,
        "trades": trades,
        "trades_per_day": round(trades / DAYS, 3),
        "win_rate_pct": fin["win_rate_pct"],
        "breakeven_win_rate_pct": fin.get("breakeven_win_rate_pct"),
        "payoff": fin.get("payoff"),
        "expectancy_r": fin.get("expectancy_r"),
        "profit_factor": fin.get("profit_factor"),
        "net_return_pct": fin.get("net_return_pct"),
        "max_drawdown_pct": fin.get("max_drawdown_pct"),
        "sharpe": fin.get("sharpe"),
        "avg_win_usdt": fin.get("avg_win_usdt"),
        "avg_loss_usdt": fin.get("avg_loss_usdt"),
        "n_effective_rough": trades,
        "n_required_tp1_delta010": 177,
        "n_required_tp2_delta010": 440,
        "power_gate_a10": "FAIL" if trades < 177 else "PASS_TP1_ONLY",
        "eval_start": res["eval_window"]["start_utc"],
        "eval_end": res["eval_window"]["end_utc"],
    }


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="fimathe90_"))
    print(f"fetching {DAYS}d of {SYMBOL} 5m from {EXCHANGE} ...")
    df5 = fetch_5m(DAYS)
    df15 = aggregate_15m(df5)
    print(f"   5m bars: {len(df5)}  15m bars: {len(df15)}  window: {df5.timestamp.iloc[0]} -> {df5.timestamp.iloc[-1]}")

    base = FimatheConfig()
    runs = [
        ("ABERTURA_DIA_TP1_M5", df5, replace(base, mode="ABERTURA_DIA", initial_target="TP_1")),
        ("ABERTURA_DIA_TP2_M5", df5, replace(base, mode="ABERTURA_DIA", initial_target="TP_2")),
        ("ABERTURA_DIA_TP1_M15", df15, replace(base, mode="ABERTURA_DIA", initial_target="TP_1", timeframe="15m")),
        ("PCM_TP1_M5", df5, replace(base, mode="PCM", initial_target="TP_1")),
        ("PCM_TP1_M15", df15, replace(base, mode="PCM", initial_target="TP_1", timeframe="15m")),
    ]
    out = {
        "run_utc": pd.Timestamp.now("UTC").isoformat(),
        "symbol": SYMBOL,
        "exchange": EXCHANGE,
        "days": DAYS,
        "engine": "backtests/fimathe_ca_c1 (STRAT_FIMATHE_CA_C1_V1, v1.0 lineage)",
        "spec_note": "Proxy for FIMATHE v1.2.1 CICLOS/PCM; not a v1.2.1 implementation. OHLCV only (no bid/ask).",
        "data_integrity": {
            "rows_5m": int(len(df5)),
            "rows_15m": int(len(df15)),
            "duplicates": int(df5.timestamp.duplicated().sum()),
            "nan_ohlcv": int(df5[["open", "high", "low", "close"]].isna().sum().sum()),
        },
        "results": [],
    }
    for label, df, cfg in runs:
        print(f"running {label} ...")
        res = run_fimathe_backtest(df, cfg)
        out["results"].append(summarize(res, label, 288))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps(out, indent=2))
    print(f"\nsaved: {OUT}")
    # research data policy: discard raw data
    for p in tmp.glob("*"):
        p.unlink()
    tmp.rmdir()


if __name__ == "__main__":
    main()
