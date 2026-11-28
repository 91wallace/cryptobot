"""Market data adapter powered by CCXT."""

from __future__ import annotations

import time
from typing import Any, Dict, List

import ccxt
import pandas as pd


def get_exchange(exchange_id: str = "kucoinfutures") -> ccxt.Exchange:
    """Instantiate a public CCXT exchange client with rate limiting enabled."""
    exchange_cls = getattr(ccxt, exchange_id, None)
    if exchange_cls is None:
        raise ValueError(f"Exchange CCXT desconhecida: {exchange_id}")
    return exchange_cls({"enableRateLimit": True})


def fetch_ticker(symbol: str = "SOL/USDT:USDT", exchange_id: str = "kucoinfutures") -> Dict[str, Any]:
    """Fetch current ticker for a symbol on the given exchange."""
    ex = get_exchange(exchange_id)
    ticker = ex.fetch_ticker(symbol)
    return {
        "exchange": exchange_id,
        "symbol": symbol,
        "last": ticker.get("last"),
        "bid": ticker.get("bid"),
        "ask": ticker.get("ask"),
        "high": ticker.get("high"),
        "low": ticker.get("low"),
        "percentage": ticker.get("percentage"),
        "baseVolume": ticker.get("baseVolume"),
        "quoteVolume": ticker.get("quoteVolume"),
        "datetime": ticker.get("datetime"),
    }


def fetch_ohlcv_df(
    symbol: str = "SOL/USDT:USDT",
    timeframe: str = "5m",
    limit: int = 200,
    exchange_id: str = "kucoinfutures",
) -> pd.DataFrame:
    """Fetch OHLCV candles and return a clean DataFrame indexed by UTC timestamp."""
    ex = get_exchange(exchange_id)
    rows = ex.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.set_index("timestamp", drop=False)
    return df


def fetch_contract_info(symbol: str = "SOL/USDT:USDT") -> Dict[str, Any]:
    """Fetch KuCoin Futures contract specifications, mark/index prices and funding rate."""
    ex = get_exchange("kucoinfutures")
    ex.load_markets()
    mkt = ex.market(symbol)
    info = mkt.get("info") or {}

    return {
        "exchange": "kucoinfutures",
        "symbol": mkt.get("symbol", symbol),
        "native_id": mkt.get("id"),
        "contract_size": mkt.get("contractSize"),
        "is_inverse": info.get("isInverse"),
        "multiplier": info.get("multiplier"),
        "tick_size": info.get("tickSize"),
        "lot_size": info.get("lotSize"),
        "min_amount": (mkt.get("limits", {}).get("amount") or {}).get("min"),
        "max_leverage": info.get("maxLeverage") or (mkt.get("limits", {}).get("leverage") or {}).get("max"),
        "mark_price": info.get("markPrice"),
        "index_price": info.get("indexPrice"),
        "funding_fee_rate": info.get("fundingFeeRate"),
        "predicted_funding_fee_rate": info.get("predictedFundingFeeRate"),
    }


def fetch_ohlcv_paginated(
    symbol: str = "SOL/USDT:USDT",
    timeframe: str = "15m",
    days: int = 60,
    exchange_id: str = "kucoinfutures",
) -> pd.DataFrame:
    """Fetch multi-day OHLCV candles with automatic pagination and deduplication."""
    ex = get_exchange(exchange_id)
    tf_sec = int(ex.parse_timeframe(timeframe))
    tf_ms = tf_sec * 1000
    now_ms = int(time.time() * 1000)
    since = now_ms - int(days) * 86400 * 1000
    batch_limit = 200 if "kucoin" in exchange_id.lower() else 1000

    all_rows: List[list] = []
    while since < now_ms:
        batch = ex.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=batch_limit)
        if not batch:
            break
        all_rows.extend(batch)
        next_since = int(batch[-1][0]) + tf_ms
        if next_since <= since:
            break
        since = next_since
        if len(batch) < batch_limit and next_since >= now_ms - tf_ms:
            break

    if not all_rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    df = pd.DataFrame(all_rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.set_index("timestamp", drop=False)
    return df
