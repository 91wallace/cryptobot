"""Reacquire Q14-Q16 1m bars from Binance Vision UM Futures monthly klines.

The original pilot used aggTrades-derived 1m bars. Raw aggTrades are not
reacquirable at reasonable cost, but monthly 1m klines are the same exchange
trades aggregated per minute: identical OHLCV, quote volume and therefore
per-minute VWAP (quote_volume / volume). The pilot's agg_trade_count is unused.
See q14_16_data_source_amendment_03.json.
"""
from __future__ import annotations

import io
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = ROOT / "research/quant_lab/datasets/microstructure"
START = pd.Timestamp("2024-12-01", tz="UTC")
END = pd.Timestamp("2025-05-30", tz="UTC")
ASSETS = ("BTC", "ETH", "SOL")
BASE = "https://data.binance.vision/data/futures/um/monthly/klines/{sym}/1m/{sym}-1m-{ym}.zip"
COLUMNS = [
    "open_time", "open", "high", "low", "close", "volume", "close_time",
    "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore",
]


def _download(url: str, attempts: int = 3) -> bytes:
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                return resp.read()
        except Exception as exc:  # network errors are retried a bounded number of times
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"download failed after {attempts} attempts: {url}: {last}")


def _read_zip(payload: bytes, ym: str) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(payload)) as zf:
        name = zf.namelist()[0]
        raw = zf.read(name)
    frame = pd.read_csv(io.BytesIO(raw), header=None)
    if isinstance(frame.iloc[0, 0], str):
        frame = frame.iloc[1:].reset_index(drop=True)
    frame = frame.iloc[:, : len(COLUMNS)]
    frame.columns = COLUMNS
    for col in COLUMNS:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    months = pd.period_range(START.tz_localize(None), (END - pd.Timedelta(days=1)).tz_localize(None), freq="M")
    summary = {}
    for asset in ASSETS:
        sym = f"{asset}USDT"
        frames = []
        for month in months:
            ym = f"{month.year}-{month.month:02d}"
            frames.append(_read_zip(_download(BASE.format(sym=sym, ym=ym)), ym))
        d = pd.concat(frames, ignore_index=True)
        ot = d["open_time"].to_numpy(dtype="float64")
        unit = "us" if float(ot.max()) > 1e15 else "ms"
        d["timestamp"] = pd.to_datetime(d["open_time"], unit=unit, utc=True)
        d = d.sort_values("timestamp").drop_duplicates("timestamp")
        d = d[(d.timestamp >= START) & (d.timestamp < END)].reset_index(drop=True)
        d["volume"] = d["volume"].astype(float)
        d["quote_volume"] = d["quote_volume"].astype(float)
        d["agg_trade_count"] = d["count"].astype(float)
        d["vwap"] = d["quote_volume"] / d["volume"].replace(0, float("nan"))
        out = d[["timestamp", "open", "high", "low", "close", "volume", "quote_volume", "agg_trade_count", "vwap"]]
        path = OUT_DIR / f"{sym}_1m_20241201_20250529.parquet"
        out.to_parquet(path, index=False, compression="zstd")
        summary[asset] = {"path": str(path.relative_to(ROOT)), "rows": int(len(out)),
                          "start": str(out.timestamp.min()), "end": str(out.timestamp.max()),
                          "zero_volume_minutes": int((out.volume == 0).sum())}
        print(asset, summary[asset], flush=True)
    print(summary)


if __name__ == "__main__":
    sys.exit(main())
