"""Reacquire Phase 11 OHLCV and funding datasets from Binance via CCXT.

Covers the cached datasets required by the corrected reruns:
  - run_q11: spot/perp 1h and 4h for BTC/ETH/SOL/BNB
  - volatility_breakout_3y: perp 1h + 8h funding for BTC/ETH/SOL
  - q12_multi_regime_wf: perp 4h + 8h funding for BTC/ETH/SOL/BNB
  - q11_complementary_pilots: 15m + funding for BTC/ETH/SOL

All ranges end strictly before the sealed cutoff 2025-05-30. Raw data must be
discarded after the runs are consolidated (2026-12-01 data policy).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import ccxt
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
DATASETS = ROOT / "research/quant_lab/datasets"
CUTOFF = pd.Timestamp("2025-05-30", tz="UTC")
START_ALL = pd.Timestamp("2021-11-30 12:00", tz="UTC")
START_15M = pd.Timestamp("2022-04-01", tz="UTC")
ASSETS = ("BTC", "ETH", "SOL", "BNB")


def fetch_ohlcv(ex: ccxt.Exchange, symbol: str, tf: str, since: pd.Timestamp) -> pd.DataFrame:
    step = ex.parse_timeframe(tf) * 1000
    cursor = int(since.timestamp() * 1000)
    end = int(CUTOFF.timestamp() * 1000)
    rows = []
    while cursor < end:
        batch = ex.fetch_ohlcv(symbol, tf, since=cursor, limit=1000)
        if not batch:
            break
        rows.extend(x for x in batch if x[0] < end)
        nxt = batch[-1][0] + step
        if nxt <= cursor:
            break
        cursor = nxt
        if cursor < end:
            time.sleep(ex.rateLimit / 1000)
    d = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    d = d.drop_duplicates("timestamp").sort_values("timestamp")
    d["timestamp"] = pd.to_datetime(d.timestamp, unit="ms", utc=True)
    return d[d.timestamp < CUTOFF].reset_index(drop=True)


def fetch_funding(ex: ccxt.Exchange, symbol: str, since: pd.Timestamp) -> pd.DataFrame:
    cursor = int(since.timestamp() * 1000)
    end = int(CUTOFF.timestamp() * 1000)
    rows = []
    while cursor < end:
        batch = ex.fetch_funding_rate_history(symbol, since=cursor, limit=1000)
        if not batch:
            break
        rows.extend(batch)
        nxt = int(batch[-1]["timestamp"]) + 1
        if nxt <= cursor:
            break
        cursor = nxt
        time.sleep(ex.rateLimit / 1000)
    d = pd.DataFrame(
        [{"timestamp": pd.to_datetime(x["timestamp"], unit="ms", utc=True), "funding_rate": float(x["fundingRate"])}
         for x in rows if x.get("timestamp") is not None and x.get("fundingRate") is not None]
    ).drop_duplicates("timestamp").sort_values("timestamp")
    return d[d.timestamp < CUTOFF].reset_index(drop=True)


def save(d: pd.DataFrame, path: Path, summary: dict, label: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    d.to_parquet(path, index=False)
    summary[label] = {"path": str(path.relative_to(ROOT)), "rows": int(len(d)),
                      "start": str(d.timestamp.min()) if len(d) else None,
                      "end": str(d.timestamp.max()) if len(d) else None}


def main() -> None:
    spot = ccxt.binance({"enableRateLimit": True})
    perp = ccxt.binanceusdm({"enableRateLimit": True})
    spot.load_markets()
    perp.load_markets()
    summary: dict = {}
    for asset in ASSETS:
        spot_sym = f"{asset}/USDT"
        perp_sym = f"{asset}/USDT:USDT"
        for tf in ("1h", "4h"):
            d = fetch_ohlcv(spot, spot_sym, tf, START_ALL)
            save(d, DATASETS / f"binance_spot_{asset}_{tf}.parquet", summary, f"spot_{asset}_{tf}")
            d = fetch_ohlcv(perp, perp_sym, tf, START_ALL)
            save(d, DATASETS / f"binanceusdm_perp_{asset}_{tf}.parquet", summary, f"perp_{asset}_{tf}")
            print(f"{asset} {tf} done", flush=True)
        f = fetch_funding(perp, perp_sym, START_ALL)
        save(f, DATASETS / f"binanceusdm_funding_{asset}_8h.parquet", summary, f"funding_{asset}")
        if asset in ("BTC", "ETH", "SOL"):
            save(f, DATASETS / "q12_candidate_validation" / f"{asset}_funding.parquet", summary, f"q12val_funding_{asset}")
            d15 = fetch_ohlcv(perp, perp_sym, "15m", START_15M)
            save(d15, DATASETS / "q12_candidate_validation" / f"{asset}_15m.parquet", summary, f"q12val_15m_{asset}")
        print(f"{asset} funding/15m done", flush=True)
    (ROOT / "research/quant_lab/artifacts/phase11_reacquisition_manifest.json").write_text(
        json.dumps({"acquired_at_utc": pd.Timestamp.utcnow().isoformat(), "cutoff_exclusive": str(CUTOFF),
                    "source": "CCXT Binance spot/USD-M (proxies for KuCoin operational data)",
                    "datasets": summary}, indent=2), encoding="utf-8")
    print(json.dumps({"datasets": len(summary)}))


if __name__ == "__main__":
    sys.exit(main())
