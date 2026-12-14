"""Phase 8 Broad-Universe Spot 1D Data Pipeline & Point-in-Time Dynamic Universe (Survivorship-Controlled)."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
import ccxt
import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5.trade_flow_pipeline import (
    _normalize_timestamp_to_ms,
    assert_authorized_date_range,
)
from research.quant_lab.phase8 import (
    BROAD_UNIVERSE_DIR,
    DATA_END_DATE,
    DATA_START_DATE,
    DELISTED_COLLAPSED_SYMBOLS,
    HOLDOUT_START_UTC,
    UNIVERSE_SIZES,
)

SPOT_MONTHLY_KLINES_URL = "https://data.binance.vision/data/spot/monthly/klines/{symbol}/1d/{symbol}-1d-{ym}.zip"

EXCLUDED_BASES = {
    "USDC", "BUSD", "FDUSD", "TUSD", "DAI", "USDP", "UST", "USDS", "USD1",
    "EUR", "EURI", "AEUR", "TRY", "BRL", "GBP", "AUD", "RUB", "NGN", "BIDR",
    "PAXG", "XAUT", "WBTC", "WBETH", "BETH", "STETH", "CBETH", "USDE", "USDJ",
    "TUSDOLD", "SUSD", "USDD", "PYUSD", "RLUSD", "BFUSD",
}
LEVERAGED_SUFFIXES = ("UP", "DOWN", "BULL", "BEAR")

# Core legacy & liquid Spot USDT universe ensuring >=55 active + delisted pool across 2021-2025
CORE_ACTIVE_CANDIDATES = [
    "BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "TRXUSDT",
    "LTCUSDT", "LINKUSDT", "AVAXUSDT", "DOTUSDT", "UNIUSDT", "ATOMUSDT", "ETCUSDT", "XLMUSDT",
    "BCHUSDT", "NEARUSDT", "FILUSDT", "VETUSDT", "ALGOUSDT", "ICPUSDT", "AAVEUSDT", "SANDUSDT",
    "MANAUSDT", "AXSUSDT", "THETAUSDT", "EGLDUSDT", "HBARUSDT", "CHZUSDT", "CRVUSDT", "COMPUSDT",
    "MKRUSDT", "SNXUSDT", "SUSHIUSDT", "YFIUSDT", "ZECUSDT", "DASHUSDT", "BATUSDT", "ENJUSDT",
    "GRTUSDT", "1INCHUSDT", "KSMUSDT", "RUNEUSDT", "ZILUSDT", "ICXUSDT", "ONTUSDT", "QTUMUSDT",
    "IOSTUSDT", "NEOUSDT", "IOTAUSDT", "ZRXUSDT", "KAVAUSDT", "CELOUSDT", "INJUSDT", "LDOUSDT",
    "OPUSDT", "ARBUSDT", "SUIUSDT", "APTUSDT", "SEIUSDT", "TIAUSDT", "FETUSDT", "TAOUSDT",
    "PEPEUSDT", "BONKUSDT", "WIFUSDT", "TONUSDT", "RENDERUSDT", "GALAUSDT", "DYDXUSDT", "ENSUSDT",
]


def discover_broad_spot_universe(max_active: int = 62) -> Tuple[List[str], Dict[str, Any]]:
    """Select active non-stablecoin/non-leveraged Binance Spot USDT symbols via CCXT + delisted controls."""
    ex = ccxt.binance({"enableRateLimit": True})
    mkts = ex.load_markets()
    tickers = ex.fetch_tickers()

    ranked: List[Tuple[str, float]] = []
    for ccxt_sym, m in mkts.items():
        if not (m.get("spot") and m.get("quote") == "USDT" and m.get("active")):
            continue
        base = str(m.get("base", "")).upper()
        if base in EXCLUDED_BASES or any(base.endswith(suf) for suf in LEVERAGED_SUFFIXES):
            continue
        native = str(m.get("id", "")).upper()
        qv = float((tickers.get(ccxt_sym) or {}).get("quoteVolume") or 0.0)
        ranked.append((native, qv))

    ranked.sort(key=lambda x: x[1], reverse=True)
    active_set = {s for s, _ in ranked}

    selected_active: List[str] = []
    for s in CORE_ACTIVE_CANDIDATES:
        if s in active_set and s not in selected_active:
            selected_active.append(s)
    for s, _ in ranked:
        if len(selected_active) >= max_active:
            break
        if s not in selected_active:
            selected_active.append(s)

    delisted = [s for s in DELISTED_COLLAPSED_SYMBOLS if s not in selected_active]
    return selected_active + delisted, {
        "ccxt_active_usdt_spot_total": len(ranked),
        "selected_active_count": len(selected_active),
        "delisted_control_count": len(delisted),
        "selected_active_symbols": selected_active,
        "delisted_control_symbols": delisted,
    }


def parse_spot_klines_csv_bytes(csv_bytes: bytes) -> pd.DataFrame:
    """Parse Binance Spot 1d klines CSV (handles optional header & ms/us timestamp transition)."""
    first_nl = csv_bytes.find(b"\n")
    first_line = (csv_bytes[:first_nl] if first_nl != -1 else csv_bytes).decode("utf-8", errors="ignore").strip().lower()
    has_header = "open_time" in first_line or "open" in first_line
    cols = [
        "open_time", "open", "high", "low", "close", "volume",
        "close_time", "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore",
    ]
    df = pd.read_csv(io.BytesIO(csv_bytes), header=0 if has_header else None, names=None if has_header else cols, low_memory=False)
    if has_header:
        df.columns = cols[: len(df.columns)]
    if df.empty:
        return pd.DataFrame()

    vals = pd.to_numeric(df["open_time"], errors="coerce").dropna().astype("int64")
    df = df.loc[vals.index].copy()
    v_arr = vals.to_numpy(dtype=np.int64)
    # Normalize per-row across s (<=10^10), ms (10^11..10^14), us (10^14..10^17), ns (>10^17)
    ts_ms = np.where(
        v_arr >= 10**17,
        v_arr // 1_000_000,
        np.where(v_arr >= 10**14, v_arr // 1_000, np.where(v_arr <= 10**10, v_arr * 1_000, v_arr)),
    )
    out = pd.DataFrame(
        {
            "timestamp": pd.to_datetime(ts_ms, unit="ms", utc=True),
            "open": pd.to_numeric(df["open"], errors="coerce"),
            "high": pd.to_numeric(df["high"], errors="coerce"),
            "low": pd.to_numeric(df["low"], errors="coerce"),
            "close": pd.to_numeric(df["close"], errors="coerce"),
            "volume": pd.to_numeric(df["volume"], errors="coerce"),
            "quote_volume": pd.to_numeric(df["quote_volume"], errors="coerce"),
        }
    )
    return out.dropna(subset=["timestamp", "open", "close"]).sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)


async def _fetch_month_klines(
    session: aiohttp.ClientSession,
    sem: asyncio.Semaphore,
    symbol: str,
    ym: str,
) -> Optional[pd.DataFrame]:
    url = SPOT_MONTHLY_KLINES_URL.format(symbol=symbol, ym=ym)
    async with sem:
        for attempt in range(3):
            try:
                async with session.get(url) as resp:
                    if resp.status == 404:
                        return None
                    resp.raise_for_status()
                    zbytes = await resp.read()
                with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
                    csv_name = [n for n in zf.namelist() if n.endswith(".csv")][0]
                    return parse_spot_klines_csv_bytes(zf.read(csv_name))
            except Exception:
                if attempt == 2:
                    return None
                await asyncio.sleep(0.4 * (attempt + 1))
    return None


async def _download_all_symbols(symbols: List[str], months: List[str]) -> Dict[str, pd.DataFrame]:
    timeout = aiohttp.ClientTimeout(total=30)
    connector = aiohttp.TCPConnector(limit=32)
    sem = asyncio.Semaphore(28)
    out: Dict[str, pd.DataFrame] = {}

    async with aiohttp.ClientSession(timeout=timeout, connector=connector, headers={"User-Agent": "CryptoBot-QuantLab/Phase8"}) as session:
        async def _one_sym(sym: str) -> Tuple[str, pd.DataFrame]:
            parts = await asyncio.gather(*[_fetch_month_klines(session, sem, sym, ym) for ym in months])
            frames = [p for p in parts if p is not None and not p.empty]
            if not frames:
                return sym, pd.DataFrame()
            df = pd.concat(frames, ignore_index=True).sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
            return sym, df

        res = await asyncio.gather(*[_one_sym(s) for s in symbols])
        for sym, df in res:
            out[sym] = df
    return out


def run_broad_universe_data_pipeline(force_refresh: bool = False) -> Dict[str, Any]:
    """Download, verify & cache Spot 1d OHLCV across ~60 active + 7 delisted controls (< 2025-05-30)."""
    assert_authorized_date_range(DATA_START_DATE, DATA_END_DATE)
    BROAD_UNIVERSE_DIR.mkdir(parents=True, exist_ok=True)
    cutoff = pd.Timestamp(HOLDOUT_START_UTC)

    symbols, disc_meta = discover_broad_spot_universe(max_active=62)
    months = [d.strftime("%Y-%m") for d in pd.date_range(DATA_START_DATE, DATA_END_DATE, freq="MS")]

    missing_syms = [
        s for s in symbols
        if force_refresh or not (BROAD_UNIVERSE_DIR / f"{s}_1d.parquet").exists()
    ]
    fetched: Dict[str, pd.DataFrame] = {}
    if missing_syms:
        fetched = asyncio.run(_download_all_symbols(missing_syms, months))

    delisted_set = set(DELISTED_COLLAPSED_SYMBOLS)
    symbol_records: Dict[str, Any] = {}
    valid_symbols: List[str] = []

    for sym in symbols:
        pq_path = BROAD_UNIVERSE_DIR / f"{sym}_1d.parquet"
        if sym in fetched and not fetched[sym].empty:
            df = fetched[sym]
            df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
            df = df[df["timestamp"] < cutoff].sort_values("timestamp").drop_duplicates("timestamp").reset_index(drop=True)
            if not df.empty:
                df.to_parquet(pq_path, index=False, compression="zstd")
        if not pq_path.exists():
            continue

        df = pd.read_parquet(pq_path)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df[df["timestamp"] < cutoff].reset_index(drop=True)
        if df.empty:
            continue
        valid_symbols.append(sym)
        last_ts = df["timestamp"].iloc[-1]
        is_delisted = sym in delisted_set or last_ts < pd.Timestamp("2025-05-20T00:00:00Z")
        symbol_records[sym] = {
            "symbol": sym,
            "is_delisted_or_migrated": bool(is_delisted),
            "rows": int(len(df)),
            "start_utc": str(df["timestamp"].iloc[0]),
            "end_utc": str(last_ts),
            "median_daily_quote_vol_usdt": round(float(df["quote_volume"].median()), 2),
            "parquet_sha256": hashlib.sha256(pq_path.read_bytes()).hexdigest(),
        }

    # Check PIT availability counts on key dates
    close_df, _, qvol_df, active_df, _ = build_pit_universe_panels(valid_symbols)
    pit_counts = {}
    for dt_str in ("2021-06-01", "2022-05-15", "2023-06-01", "2024-06-29", "2025-05-29"):
        ts = pd.Timestamp(f"{dt_str}T00:00:00Z")
        if ts in close_df.index:
            idx = int(close_df.index.get_loc(ts))
            eligible = [
                c for c in close_df.columns
                if bool(active_df.iloc[idx][c]) and int(active_df.iloc[: idx + 1][c].sum()) >= 60
            ]
            pit_counts[dt_str] = len(eligible)

    audit = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "80ed05a",
        "holdout_cutoff_utc": HOLDOUT_START_UTC,
        "window": {"start_date": DATA_START_DATE, "end_date": DATA_END_DATE},
        "discovery": disc_meta,
        "total_valid_symbols": len(valid_symbols),
        "active_symbols_count": sum(1 for v in symbol_records.values() if not v["is_delisted_or_migrated"]),
        "delisted_or_migrated_count": sum(1 for v in symbol_records.values() if v["is_delisted_or_migrated"]),
        "pit_eligible_symbols_by_date": pit_counts,
        "universe_sizes_supported": [n for n in UNIVERSE_SIZES if min(pit_counts.values(), default=0) >= n or max(pit_counts.values(), default=0) >= n],
        "survivorship_bias_disclosure": (
            "Includes 7 major delisted/collapsed/migrated Binance Spot tokens (LUNAUSDT, FTTUSDT, WAVESUSDT, XMRUSDT, "
            "OMGUSDT, SRMUSDT, MATICUSDT) with exact termination dates and a 5% forced-exit haircut. Residual survivorship "
            "bias remains for minor delisted tokens outside the top-tier control set."
        ),
        "symbols": symbol_records,
    }
    (ARTIFACTS_DIR / "phase8_data_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf-8")
    return audit


def build_pit_universe_panels(
    symbols: Optional[List[str]] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, Dict[str, pd.Timestamp]]:
    """Build aligned daily panels (close, open, quote_volume, active_mask) strictly < HOLDOUT_START_UTC."""
    cutoff = pd.Timestamp(HOLDOUT_START_UTC)
    if symbols is None:
        symbols = sorted(p.stem.replace("_1d", "") for p in BROAD_UNIVERSE_DIR.glob("*_1d.parquet"))

    full_idx = pd.date_range(DATA_START_DATE, DATA_END_DATE, freq="1D", tz="UTC")
    closes: Dict[str, pd.Series] = {}
    opens: Dict[str, pd.Series] = {}
    qvols: Dict[str, pd.Series] = {}
    actives: Dict[str, pd.Series] = {}
    last_dates: Dict[str, pd.Timestamp] = {}

    for sym in symbols:
        pq_path = BROAD_UNIVERSE_DIR / f"{sym}_1d.parquet"
        if not pq_path.exists():
            continue
        df = pd.read_parquet(pq_path)
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df[df["timestamp"] < cutoff].drop_duplicates("timestamp").set_index("timestamp").sort_index()
        if df.empty:
            continue
        last_dates[sym] = df.index[-1]
        re = df.reindex(full_idx)
        closes[sym] = re["close"].astype("float64")
        opens[sym] = re["open"].astype("float64")
        qvols[sym] = re["quote_volume"].fillna(0.0).astype("float64")
        actives[sym] = re["close"].notna()

    close_df = pd.DataFrame(closes, index=full_idx)
    open_df = pd.DataFrame(opens, index=full_idx)
    qvol_df = pd.DataFrame(qvols, index=full_idx)
    active_df = pd.DataFrame(actives, index=full_idx).fillna(False)
    return close_df, open_df, qvol_df, active_df, last_dates


def get_pit_members(
    date_idx: int,
    n_top: int,
    qvol_df: pd.DataFrame,
    active_df: pd.DataFrame,
    min_history_days: int = 60,
) -> List[str]:
    """Strictly causal Point-in-Time top-N liquidity selection using trailing 30d mean quote volume up to date_idx."""
    if date_idx < min_history_days - 1:
        return []
    win_start = max(0, date_idx - 29)
    act_now = active_df.iloc[date_idx]
    hist_counts = active_df.iloc[: date_idx + 1].sum(axis=0)
    eligible = act_now & (hist_counts >= min_history_days)
    if not eligible.any():
        return []
    liq_30d = qvol_df.iloc[win_start : date_idx + 1].mean(axis=0)
    liq_elig = liq_30d[eligible].sort_values(ascending=False)
    return list(liq_elig.index[:n_top])


if __name__ == "__main__":
    aud = run_broad_universe_data_pipeline()
    print(
        f"Valid symbols={aud['total_valid_symbols']} (active={aud['active_symbols_count']}, "
        f"delisted_ctrl={aud['delisted_or_migrated_count']}), PIT counts={aud['pit_eligible_symbols_by_date']}"
    )
