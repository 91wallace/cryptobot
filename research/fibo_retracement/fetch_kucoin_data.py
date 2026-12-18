"""Download KuCoin Futures data for the Fibonacci study.

Fetches, for the five study pairs:
  * closed OHLCV candles (M15 and H1),
  * the real funding-rate settlement history,
  * contract metadata (tick, lot, multiplier, fees, risk tiers).

Everything is saved under ``--out-dir`` together with a manifest and a data
quality report.  The script is idempotent: existing files are overwritten.

Usage (from this directory):
    py fetch_kucoin_data.py --out-dir ../../../data/market_cache/kucoin_futures
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import pandas as pd

from fibo_data import build_bars, build_funding, last_closed_bar_open, ms_to_iso
from fibo_spec import PAIRS, PAIR_SYMBOLS, PERIOD_START_MS, TIMEFRAMES

API_BASE = "https://api-futures.kucoin.com"
KLINE_LIMIT = 200
FUNDING_WINDOW_MS = 25 * 24 * 60 * 60 * 1000
SLEEP_S = 0.15


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------
def http_get_json(url: str, retries: int = 6, timeout: int = 30) -> dict:
    last_err: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "fibo-research/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            if payload.get("code") not in (None, "200000"):
                raise RuntimeError(f"API error code={payload.get('code')} msg={payload.get('msg')}")
            return payload
        except (urllib.error.URLError, TimeoutError, ConnectionError, RuntimeError) as exc:
            last_err = exc
            time.sleep(min(2 ** attempt, 20) * 0.5)
        except json.JSONDecodeError as exc:
            last_err = exc
            time.sleep(1.0)
    raise RuntimeError(f"GET failed after {retries} attempts: {url} ({last_err})")


# ---------------------------------------------------------------------------
# Fetchers
# ---------------------------------------------------------------------------
def parse_kline_row(item: Sequence) -> Tuple[int, float, float, float, float, float]:
    """Map a raw KuCoin kline row to ``(ts, open, high, low, close, volume)``.

    KuCoin actually returns ``[time, open, high, low, close, volume, turnover]``
    even though the public docs describe ``[time, open, close, high, low, ...]``.
    The mapping is verified by an OHLC-consistency check in ``build_bars``.
    """
    return (
        int(item[0]),
        float(item[1]),
        float(item[2]),
        float(item[3]),
        float(item[4]),
        float(item[5]),
    )


def fetch_klines(symbol: str, tf_ms: int, start_ms: int, end_ms: int) -> pd.DataFrame:
    """All closed candles on the regular grid, paginated 200 bars per call."""
    rows: Dict[int, Tuple[float, ...]] = {}
    window = KLINE_LIMIT * tf_ms
    cur = start_ms
    calls = 0
    while cur <= end_ms:
        to = min(cur + window - 1, end_ms)
        url = (
            f"{API_BASE}/api/v1/kline/query?symbol={symbol}"
            f"&granularity={tf_ms // 60000}&from={cur}&to={to}"
        )
        payload = http_get_json(url)
        for item in payload.get("data") or []:
            ts, o, h, l, c, v = parse_kline_row(item)
            if ts < start_ms or ts > end_ms:
                continue
            rows[ts] = (o, h, l, c, v)
        calls += 1
        if calls % 100 == 0:
            print(f"  klines {symbol}: {calls} calls, {len(rows)} bars", flush=True)
        cur += window
        time.sleep(SLEEP_S)
    df = pd.DataFrame(
        [(ts, *vals) for ts, vals in sorted(rows.items())],
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    return df


def fetch_funding(symbol: str, start_ms: int, end_ms: int) -> pd.DataFrame:
    rows: Dict[int, float] = {}
    cur = start_ms
    calls = 0
    while cur <= end_ms:
        to = min(cur + FUNDING_WINDOW_MS - 1, end_ms)
        url = f"{API_BASE}/api/v1/contract/funding-rates?symbol={symbol}&from={cur}&to={to}"
        payload = http_get_json(url)
        for item in payload.get("data") or []:
            ts = int(item["timepoint"])
            if start_ms <= ts <= end_ms:
                rows[ts] = float(item["fundingRate"])
        calls += 1
        time.sleep(SLEEP_S)
        cur += FUNDING_WINDOW_MS
    return pd.DataFrame(
        [(ts, rate) for ts, rate in sorted(rows.items())], columns=["timestamp", "rate"]
    )


def fetch_contract_meta(symbol: str) -> dict:
    contract = http_get_json(f"{API_BASE}/api/v1/contracts/{symbol}")["data"]
    try:
        risk = http_get_json(f"{API_BASE}/api/v1/contracts/risk-limit/{symbol}")["data"]
    except RuntimeError:
        risk = []
    tiers = [
        {
            "level": int(t.get("level", i + 1)),
            "min_risk_limit": float(t.get("minRiskLimit", 0.0)),
            "max_risk_limit": float(t.get("maxRiskLimit", 0.0)),
            "maintain_margin": float(t.get("maintainMargin", 0.0)),
            "max_leverage": float(t.get("maxLeverage", 0.0)),
        }
        for i, t in enumerate(risk or [])
    ]
    return {
        "symbol": contract["symbol"],
        "tick_size": float(contract["tickSize"]),
        "lot_size": float(contract["lotSize"]),
        "multiplier": float(contract["multiplier"]),
        "max_leverage": float(contract.get("maxLeverage", 0.0)),
        "maker_fee": float(contract.get("makerFeeRate", 0.0002)),
        "taker_fee": float(contract.get("takerFeeRate", 0.0006)),
        "maintain_margin": float(contract.get("maintainMargin", 0.0)),
        "mmr_tiers": tiers,
        "min_contracts": float(contract["lotSize"]),
        "max_leverage_limit": float(contract.get("maxLeverage", 0.0)),
        "funding_interval_ms": int(contract.get("fundingRateGranularity", 8 * 3600 * 1000)),
        "fetched_at_ms": int(time.time() * 1000),
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out-dir", default="data", help="directory for raw data + manifest")
    p.add_argument("--start", default="2025-01-01T00:00:00Z")
    p.add_argument("--pairs", default=",".join(PAIRS))
    p.add_argument("--timeframes", default="M15,H1")
    p.add_argument("--skip-candles", action="store_true")
    p.add_argument("--skip-funding", action="store_true")
    p.add_argument("--skip-meta", action="store_true")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    out_dir = Path(args.out_dir)
    raw = out_dir / "raw"
    for sub in ("candles", "funding", "meta"):
        (raw / sub).mkdir(parents=True, exist_ok=True)
    pairs = [p.strip() for p in args.pairs.split(",") if p.strip()]
    tfs = [t.strip() for t in args.timeframes.split(",") if t.strip()]
    start_ts = pd.Timestamp(args.start)
    if start_ts.tzinfo is None:
        start_ts = start_ts.tz_localize("UTC")
    else:
        start_ts = start_ts.tz_convert("UTC")
    start_ms = int(start_ts.value // 1_000_000)
    now_ms = int(time.time() * 1000)

    manifest: dict = {
        "api_base": API_BASE,
        "start_ms": start_ms,
        "start_iso": ms_to_iso(start_ms),
        "fetched_at_ms": now_ms,
        "fetched_at_iso": ms_to_iso(now_ms),
        "pairs": {},
        "timeframes": {},
        "files": {},
    }

    for tf_name in tfs:
        if tf_name not in TIMEFRAMES:
            raise SystemExit(f"unknown timeframe {tf_name}")
        tf_ms = TIMEFRAMES[tf_name]
        manifest["timeframes"][tf_name] = {
            "tf_ms": tf_ms,
            "end_ms": last_closed_bar_open(now_ms, tf_ms),
            "end_iso": ms_to_iso(last_closed_bar_open(now_ms, tf_ms)),
        }

    for pair in pairs:
        symbol = PAIR_SYMBOLS[pair]
        print(f"[{pair}] {symbol}", flush=True)
        entry = {"symbol": symbol}
        manifest["pairs"][pair] = entry

        if not args.skip_meta:
            meta = fetch_contract_meta(symbol)
            path = raw / "meta" / f"meta_{symbol}.json"
            path.write_text(json.dumps(meta, indent=2), encoding="utf-8")
            entry["meta_file"] = str(path.relative_to(out_dir))
            manifest["files"][str(path.relative_to(out_dir))] = sha256_file(path)
            print(f"  meta: tick={meta['tick_size']} lot={meta['lot_size']} mult={meta['multiplier']}", flush=True)

        if not args.skip_funding:
            end_ms = max(v["end_ms"] for v in manifest["timeframes"].values())
            funding = fetch_funding(symbol, start_ms, end_ms)
            path = raw / "funding" / f"funding_{symbol}.csv"
            funding.to_csv(path, index=False)
            entry["funding_file"] = str(path.relative_to(out_dir))
            entry["funding_rows"] = int(len(funding))
            manifest["files"][str(path.relative_to(out_dir))] = sha256_file(path)
            print(f"  funding: {len(funding)} settlements", flush=True)

        if not args.skip_candles:
            for tf_name in tfs:
                tf_ms = TIMEFRAMES[tf_name]
                end_ms = manifest["timeframes"][tf_name]["end_ms"]
                df = fetch_klines(symbol, tf_ms, start_ms, end_ms)
                path = raw / "candles" / f"candles_{symbol}_{tf_name}.csv"
                df.to_csv(path, index=False)
                entry.setdefault("candle_files", {})[tf_name] = str(path.relative_to(out_dir))
                entry.setdefault("candle_rows", {})[tf_name] = int(len(df))
                manifest["files"][str(path.relative_to(out_dir))] = sha256_file(path)
                print(f"  {tf_name}: {len(df)} closed bars -> {path.name}", flush=True)

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")
    print(f"manifest: {manifest_path}", flush=True)

    # Validation report (reuses the same cleaning code as the backtest).
    report_rows = []
    for tf_name in tfs:
        tf_ms = TIMEFRAMES[tf_name]
        end_ms = manifest["timeframes"][tf_name]["end_ms"]
        for pair in pairs:
            symbol = PAIR_SYMBOLS[pair]
            df = pd.read_csv(raw / "candles" / f"candles_{symbol}_{tf_name}.csv")
            _, quality = build_bars(df, pair, tf_name, tf_ms, start_ms, end_ms)
            fund_df = pd.read_csv(raw / "funding" / f"funding_{symbol}.csv")
            funding, fq = build_funding(fund_df, pair, 8 * 3600 * 1000)
            exp, pres, pct = funding.coverage(start_ms, end_ms)
            row = {"pair": pair, "timeframe": tf_name, **quality, **fq,
                   "funding_expected": exp, "funding_present": pres, "funding_coverage_pct": round(pct * 100, 3)}
            report_rows.append(row)
    report = pd.DataFrame(report_rows)
    report_path = out_dir / "data_quality_raw.csv"
    report.to_csv(report_path, index=False)
    print(report.to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
