"""Kaggle Advanced Backtest: US Liquid ETFs for Micro-Capital ($10) Retail Accounts.

Downloads daily OHLC, Adj Close, and dividends directly from Yahoo Finance v8 inside
the Kaggle runtime (no pre-downloaded datasets required). Evaluates 14 classic causal
ETF strategies + 3 benchmarks across:
- Long multi-regime history (2007-2026: SPY, QQQ, IWM, EFA, TLT, IEF, GLD, SHV)
- Modern retail parity window (2020-2026: VOO, SGOV, QQQ, IWM, EFA, TLT, GLD)
- Dedicated Last 90 Calendar Days operational zoom starting at $10.00

Models $10 vs $100 vs $10,000 execution constraints ($1.00 min order, cent rounding,
zero-commission retail spread vs IBKR Pro 1% fee drag) and Gross vs Net 30% US
non-resident dividend withholding tax. Computes expanding Walk-Forward OOS,
Stationary Block Bootstrap (2,000 draws), Deflated Sharpe Ratio, and BH/BY-FDR.

Zero emojis, zero look-ahead bias. Writes compact metrics.json and report.md in CWD.
"""
from __future__ import annotations

import http.client
import json
import math
import socket
import subprocess
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

socket.setdefaulttimeout(15.0)

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
YAHOO_HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")

LONG_UNIVERSE = ["SPY", "QQQ", "IWM", "EFA", "TLT", "IEF", "GLD", "SHV"]
MODERN_UNIVERSE = ["VOO", "QQQ", "IWM", "EFA", "TLT", "IEF", "GLD", "SGOV"]

REGIME_WINDOWS = [
    ("2008_GFC", "2008-01-01", "2009-03-31"),
    ("2010_2019_BULL", "2010-01-01", "2019-12-31"),
    ("2020_COVID", "2020-02-01", "2020-06-30"),
    ("2022_RATE_BEAR", "2022-01-01", "2022-12-31"),
    ("2023_2026_MODERN", "2023-01-01", "2026-12-31"),
]

COST_SCENARIOS = [
    {"id": "C0_ZERO_IDEAL", "spread_bps": 0.0, "sec_taf_bps": 0.0, "ibkr_pro_1pct": False, "min_order_usd": 0.0, "quantize_cents": False},
    {"id": "C1_RETAIL_BASE", "spread_bps": 3.0, "sec_taf_bps": 0.3, "ibkr_pro_1pct": False, "min_order_usd": 1.0, "quantize_cents": True},
    {"id": "C2_RETAIL_STRESS", "spread_bps": 10.0, "sec_taf_bps": 0.3, "ibkr_pro_1pct": False, "min_order_usd": 1.0, "quantize_cents": True},
    {"id": "C3_IBKR_PRO_1PCT", "spread_bps": 3.0, "sec_taf_bps": 0.3, "ibkr_pro_1pct": True, "min_order_usd": 1.0, "quantize_cents": True},
]

STRATEGY_META: Dict[str, str] = {
    "BM_SPY_BH": "Benchmark",
    "BM_60_40": "Benchmark",
    "BM_CASH_SHV": "Benchmark",
    "DM_GEM_CLASSIC": "DualMomentum",
    "DM_MULTI_12M": "DualMomentum",
    "DM_MULTI_6M": "DualMomentum",
    "DM_BLEND_3_6_12": "DualMomentum",
    "TREND_SPY_SMA200": "TrendVol",
    "TREND_QQQ_SMA200": "TrendVol",
    "VOL_MANAGED_SPY": "TrendVol",
    "TREND_VOL_SPY_QQQ": "TrendVol",
    "MR_CONNORS_RSI2_SPY": "MeanReversion",
    "MR_CONNORS_RSI2_QQQ": "MeanReversion",
    "MR_IBS_SPY": "MeanReversion",
    "MR_IBS_IWM": "MeanReversion",
    "RP_4ASSET_MONTHLY": "RiskParity",
    "RP_TREND_4ASSET": "RiskParity",
}


def _ensure_curl_cffi_session() -> Any:
    """Return a curl_cffi chrome-impersonated session (installing only curl_cffi if missing)."""
    try:
        from curl_cffi import requests as c_req
    except ImportError:
        print("Installing curl_cffi for Yahoo Finance TLS session...", flush=True)
        subprocess.check_call(
            [sys.executable, "-m", "pip", "install", "-q", "curl_cffi"],
            timeout=60,
        )
        from curl_cffi import requests as c_req

    sess = c_req.Session(impersonate="chrome")
    try:
        sess.get("https://fc.yahoo.com", timeout=8)
    except Exception:
        pass
    return sess


def _parse_yahoo_chart_payload(payload: Dict[str, Any], ticker: str) -> Dict[str, Any]:
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise RuntimeError(f"Yahoo chart error for {ticker}: {chart['error']}")
    res_list = chart.get("result") or []
    if not res_list:
        raise RuntimeError(f"Empty Yahoo result for {ticker}")

    res = res_list[0]
    meta = res.get("meta") or {}
    gmtoffset = int(meta.get("gmtoffset", -18000))
    ts_list = res.get("timestamp") or []
    quote = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    adj_list = (((res.get("indicators") or {}).get("adjclose") or [{}])[0]).get("adjclose") or []

    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []

    dates: List[str] = []
    o_arr: List[float] = []
    h_arr: List[float] = []
    l_arr: List[float] = []
    c_arr: List[float] = []
    a_arr: List[float] = []
    seen_dates = set()

    for i, ts in enumerate(ts_list):
        c_val = closes[i] if i < len(closes) else None
        a_val = adj_list[i] if i < len(adj_list) else None
        if c_val is None or a_val is None or not (math.isfinite(c_val) and math.isfinite(a_val)):
            continue
        if c_val <= 0.0 or a_val <= 0.0:
            continue
        o_val = opens[i] if i < len(opens) and opens[i] is not None and opens[i] > 0 else c_val
        h_val = highs[i] if i < len(highs) and highs[i] is not None and highs[i] > 0 else max(o_val, c_val)
        l_val = lows[i] if i < len(lows) and lows[i] is not None and lows[i] > 0 else min(o_val, c_val)
        dt_str = datetime.fromtimestamp(int(ts) + gmtoffset, tz=timezone.utc).strftime("%Y-%m-%d")
        if dt_str in seen_dates:
            continue
        seen_dates.add(dt_str)
        dates.append(dt_str)
        o_arr.append(float(o_val))
        h_arr.append(float(max(h_val, o_val, c_val)))
        l_arr.append(float(min(l_val, o_val, c_val)))
        c_arr.append(float(c_val))
        a_arr.append(float(a_val))

    if len(dates) < 30:
        raise RuntimeError(f"Insufficient rows for {ticker}: {len(dates)}")

    return {
        "ticker": ticker,
        "dates": dates,
        "open": np.asarray(o_arr, dtype=np.float64),
        "high": np.asarray(h_arr, dtype=np.float64),
        "low": np.asarray(l_arr, dtype=np.float64),
        "close": np.asarray(c_arr, dtype=np.float64),
        "adj_close": np.asarray(a_arr, dtype=np.float64),
    }


def fetch_all_tickers_yfinance(tickers: List[str], start_date: str = "2007-02-01") -> Dict[str, Dict[str, Any]]:
    """Fetch all required tickers directly via curl_cffi Yahoo v8 (fast fail if IP blocked)."""
    sess = _ensure_curl_cffi_session()
    p1 = int(datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    p2 = int(time.time()) + 86400
    params = urlencode({
        "period1": p1,
        "period2": p2,
        "interval": "1d",
        "events": "div,splits",
        "includeAdjustedClose": "true",
    })
    raw_map: Dict[str, Dict[str, Any]] = {}
    for t in tickers:
        last_err: Optional[Exception] = None
        for attempt in range(2):
            host = YAHOO_HOSTS[attempt % len(YAHOO_HOSTS)]
            url = f"{host}/v8/finance/chart/{t}?{params}"
            try:
                time.sleep(0.6)
                resp = sess.get(url, timeout=12)
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP {resp.status_code}")
                parsed = _parse_yahoo_chart_payload(resp.json(), t)
                raw_map[t] = parsed
                print(f"  Fetched {t}: {len(parsed['dates'])}d ({parsed['dates'][0]}->{parsed['dates'][-1]})", flush=True)
                break
            except Exception as exc:
                last_err = exc
                time.sleep(1.5)
        if t not in raw_map:
            raise RuntimeError(f"Failed to fetch {t} via curl_cffi Yahoo v8: {last_err}")
    return raw_map


def slice_ticker_from_date(item: Dict[str, Any], start_date: str) -> Dict[str, Any]:
    dates = item["dates"]
    idx0 = next((i for i, d in enumerate(dates) if d >= start_date), len(dates))
    return {
        "ticker": item["ticker"],
        "dates": dates[idx0:],
        "open": item["open"][idx0:],
        "high": item["high"][idx0:],
        "low": item["low"][idx0:],
        "close": item["close"][idx0:],
        "adj_close": item["adj_close"][idx0:],
    }


def fetch_yahoo_daily(
    ticker: str,
    start_date: str = "2007-02-01",
    end_date: Optional[str] = None,
    min_interval: float = 0.35,
    max_retries: int = 3,
) -> Dict[str, Any]:
    """Download daily split-adjusted OHLC + total-return Adj Close from Yahoo Finance v8."""
    p1 = int(datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
    if end_date:
        p2 = int(datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()) + 86400
    else:
        p2 = int(time.time()) + 86400
    params = urlencode({
        "period1": p1,
        "period2": p2,
        "interval": "1d",
        "events": "div,splits",
        "includeAdjustedClose": "true",
    })

    last_err: Optional[Exception] = None
    payload: Optional[Dict[str, Any]] = None
    for attempt in range(max_retries):
        host = YAHOO_HOSTS[attempt % len(YAHOO_HOSTS)]
        url = f"{host}/v8/finance/chart/{ticker}?{params}"
        req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            time.sleep(min_interval)
            with urlopen(req, timeout=20.0) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except (HTTPError, URLError, TimeoutError, OSError, http.client.HTTPException, json.JSONDecodeError) as exc:
            last_err = exc
            time.sleep(1.5 * (attempt + 1))

    if payload is None:
        raise RuntimeError(f"Failed to fetch {ticker} from Yahoo Finance: {last_err}")

    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise RuntimeError(f"Yahoo chart error for {ticker}: {chart['error']}")
    res_list = chart.get("result") or []
    if not res_list:
        raise RuntimeError(f"Empty Yahoo result for {ticker}")

    res = res_list[0]
    meta = res.get("meta") or {}
    gmtoffset = int(meta.get("gmtoffset", -18000))
    ts_list = res.get("timestamp") or []
    quote = ((res.get("indicators") or {}).get("quote") or [{}])[0]
    adj_list = (((res.get("indicators") or {}).get("adjclose") or [{}])[0]).get("adjclose") or []

    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []

    dates: List[str] = []
    o_arr: List[float] = []
    h_arr: List[float] = []
    l_arr: List[float] = []
    c_arr: List[float] = []
    a_arr: List[float] = []
    seen_dates = set()

    for i, ts in enumerate(ts_list):
        c_val = closes[i] if i < len(closes) else None
        a_val = adj_list[i] if i < len(adj_list) else None
        if c_val is None or a_val is None or not (math.isfinite(c_val) and math.isfinite(a_val)):
            continue
        if c_val <= 0.0 or a_val <= 0.0:
            continue
        o_val = opens[i] if i < len(opens) and opens[i] is not None and opens[i] > 0 else c_val
        h_val = highs[i] if i < len(highs) and highs[i] is not None and highs[i] > 0 else max(o_val, c_val)
        l_val = lows[i] if i < len(lows) and lows[i] is not None and lows[i] > 0 else min(o_val, c_val)
        dt_str = datetime.fromtimestamp(int(ts) + gmtoffset, tz=timezone.utc).strftime("%Y-%m-%d")
        if dt_str in seen_dates:
            continue
        seen_dates.add(dt_str)
        dates.append(dt_str)
        o_arr.append(float(o_val))
        h_arr.append(float(max(h_val, o_val, c_val)))
        l_arr.append(float(min(l_val, o_val, c_val)))
        c_arr.append(float(c_val))
        a_arr.append(float(a_val))

    if len(dates) < 30:
        raise RuntimeError(f"Insufficient rows for {ticker}: {len(dates)}")

    return {
        "ticker": ticker,
        "dates": dates,
        "open": np.asarray(o_arr, dtype=np.float64),
        "high": np.asarray(h_arr, dtype=np.float64),
        "low": np.asarray(l_arr, dtype=np.float64),
        "close": np.asarray(c_arr, dtype=np.float64),
        "adj_close": np.asarray(a_arr, dtype=np.float64),
    }


def align_universe_data(raw_map: Dict[str, Dict[str, Any]], tickers: List[str]) -> Dict[str, Any]:
    """Align all tickers onto the common trading date intersection."""
    common_dates = sorted(set.intersection(*(set(raw_map[t]["dates"]) for t in tickers)))
    if len(common_dates) < 60:
        raise RuntimeError(f"Common calendar intersection too short: {len(common_dates)}")

    n = len(common_dates)
    m = len(tickers)
    open_mat = np.empty((n, m), dtype=np.float64)
    close_mat = np.empty((n, m), dtype=np.float64)
    adj_mat = np.empty((n, m), dtype=np.float64)
    prices_adj: Dict[str, np.ndarray] = {}
    high_adj: Dict[str, np.ndarray] = {}
    low_adj: Dict[str, np.ndarray] = {}
    close_raw: Dict[str, np.ndarray] = {}
    high_raw: Dict[str, np.ndarray] = {}
    low_raw: Dict[str, np.ndarray] = {}

    for col, t in enumerate(tickers):
        d_map = {d: idx for idx, d in enumerate(raw_map[t]["dates"])}
        idxs = [d_map[d] for d in common_dates]
        o = raw_map[t]["open"][idxs]
        h = raw_map[t]["high"][idxs]
        l = raw_map[t]["low"][idxs]
        c = raw_map[t]["close"][idxs]
        a = raw_map[t]["adj_close"][idxs]
        ratio = a / c

        open_mat[:, col] = o
        close_mat[:, col] = c
        adj_mat[:, col] = a
        prices_adj[t] = a
        high_adj[t] = h * ratio
        low_adj[t] = l * ratio
        close_raw[t] = c
        high_raw[t] = h
        low_raw[t] = l

    return {
        "dates": common_dates,
        "tickers": list(tickers),
        "open_mat": open_mat,
        "close_mat": close_mat,
        "adj_mat": adj_mat,
        "prices_adj": prices_adj,
        "high_adj": high_adj,
        "low_adj": low_adj,
        "close_raw": close_raw,
        "high_raw": high_raw,
        "low_raw": low_raw,
    }


def compute_net_tax_returns(
    close_px: np.ndarray,
    adj_close_px: np.ndarray,
    tax_rate: float = 0.30,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Split split-adjusted price return vs dividend yield and apply US withholding tax."""
    n = len(close_px)
    r_gross = np.zeros(n, dtype=np.float64)
    r_price = np.zeros(n, dtype=np.float64)
    r_net = np.zeros(n, dtype=np.float64)
    if n < 2:
        return r_gross, r_price, r_net

    r_gross[1:] = (adj_close_px[1:] / adj_close_px[:-1]) - 1.0
    r_price[1:] = (close_px[1:] / close_px[:-1]) - 1.0
    div_ret = np.maximum(0.0, r_gross - r_price)
    r_net[1:] = r_gross[1:] - tax_rate * div_ret[1:]
    return r_gross, r_price, r_net


def _calc_rsi_wilder(series: np.ndarray, period: int = 2) -> np.ndarray:
    """Causal Wilder RSI."""
    n = len(series)
    rsi = np.full(n, 50.0, dtype=np.float64)
    if n <= period:
        return rsi
    diff = np.diff(series, prepend=series[0])
    gains = np.maximum(diff, 0.0)
    losses = np.maximum(-diff, 0.0)
    avg_g = float(np.mean(gains[1 : period + 1]))
    avg_l = float(np.mean(losses[1 : period + 1]))
    for i in range(period, n):
        if i > period:
            avg_g = (avg_g * (period - 1) + gains[i]) / period
            avg_l = (avg_l * (period - 1) + losses[i]) / period
        if avg_l <= 1e-12:
            rsi[i] = 100.0 if avg_g > 1e-12 else 50.0
        else:
            rs = avg_g / avg_l
            rsi[i] = 100.0 - (100.0 / (1.0 + rs))
    return rsi


def _rolling_sma(arr: np.ndarray, window: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < window:
        return out
    cs = np.cumsum(np.insert(arr, 0, 0.0))
    out[window - 1 :] = (cs[window:] - cs[:-window]) / float(window)
    return out


def _rolling_ann_vol(arr: np.ndarray, window: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan, dtype=np.float64)
    if n <= window:
        return out
    rets = np.zeros(n, dtype=np.float64)
    rets[1:] = (arr[1:] / arr[:-1]) - 1.0
    s = pd.Series(rets).rolling(window).std(ddof=1).to_numpy(dtype=np.float64)
    return s * math.sqrt(252.0)


def _month_end_mask(dates: List[str]) -> np.ndarray:
    n = len(dates)
    mask = np.zeros(n, dtype=bool)
    for i in range(n - 1):
        if dates[i][:7] != dates[i + 1][:7]:
            mask[i] = True
    if n > 0:
        mask[n - 1] = True
    return mask


def build_strategy_weights(
    prices_adj: Dict[str, np.ndarray],
    high_adj: Dict[str, np.ndarray],
    low_adj: Dict[str, np.ndarray],
    close_raw: Dict[str, np.ndarray],
    high_raw: Dict[str, np.ndarray],
    low_raw: Dict[str, np.ndarray],
    dates: List[str],
    universe: List[str],
    cash_ticker: str = "SHV",
    equity_core_ticker: str = "SPY",
    warmup: int = 252,
) -> Dict[str, np.ndarray]:
    """Construct causal target allocation matrices (decided at close t, traded at t+1 open)."""
    n = len(dates)
    m = len(universe)
    idx_of = {t: i for i, t in enumerate(universe)}
    c_idx = idx_of[cash_ticker]
    core_idx = idx_of[equity_core_ticker]
    qqq_idx = idx_of["QQQ"]
    efa_idx = idx_of["EFA"]
    iwm_idx = idx_of["IWM"]
    tlt_idx = idx_of["TLT"]
    ief_idx = idx_of["IEF"]
    gld_idx = idx_of["GLD"]

    month_ends = _month_end_mask(dates)
    sma200 = {t: _rolling_sma(prices_adj[t], 200) for t in universe}
    sma5 = {t: _rolling_sma(prices_adj[t], 5) for t in universe}
    vol20 = {t: _rolling_ann_vol(prices_adj[t], 20) for t in universe}
    vol60 = {t: _rolling_ann_vol(prices_adj[t], 60) for t in universe}
    rsi2 = {t: _calc_rsi_wilder(prices_adj[t], 2) for t in universe}

    ibs_map: Dict[str, np.ndarray] = {}
    for t in (equity_core_ticker, "IWM"):
        span = high_raw[t] - low_raw[t]
        ibs_map[t] = np.where(span > 1e-12, (close_raw[t] - low_raw[t]) / span, 0.5)

    def _ret(t: str, lb: int, i: int) -> float:
        if i < lb:
            return 0.0
        return float(prices_adj[t][i] / prices_adj[t][i - lb] - 1.0)

    out: Dict[str, np.ndarray] = {k: np.zeros((n, m), dtype=np.float64) for k in STRATEGY_META}

    # Benchmarks
    out["BM_SPY_BH"][:, core_idx] = 1.0
    out["BM_CASH_SHV"][:, c_idx] = 1.0
    out["BM_60_40"][:, core_idx] = 0.60
    out["BM_60_40"][:, ief_idx] = 0.40

    # Monthly tactical & risk parity strategies
    dm_assets = [equity_core_ticker, "QQQ", "EFA", "TLT", "GLD"]
    rp_assets = [equity_core_ticker, "TLT", "GLD", cash_ticker]

    cur_gem = np.zeros(m, dtype=np.float64)
    cur_gem[c_idx] = 1.0
    cur_dm12 = cur_gem.copy()
    cur_dm6 = cur_gem.copy()
    cur_dm_blend = cur_gem.copy()
    cur_tv_sq = cur_gem.copy()
    cur_rp = np.zeros(m, dtype=np.float64)
    cur_rp[c_idx] = 1.0
    cur_rp_tr = cur_rp.copy()

    # Daily stateful flags for mean reversion
    in_rsi_spy = False
    in_rsi_qqq = False
    in_ibs_spy = False
    in_ibs_iwm = False
    last_vol_w = 0.0

    start_eval = max(1, min(warmup, n - 1))
    for i in range(n):
        if i < start_eval:
            for k in (
                "DM_GEM_CLASSIC",
                "DM_MULTI_12M",
                "DM_MULTI_6M",
                "DM_BLEND_3_6_12",
                "TREND_SPY_SMA200",
                "TREND_QQQ_SMA200",
                "VOL_MANAGED_SPY",
                "TREND_VOL_SPY_QQQ",
                "RP_4ASSET_MONTHLY",
                "RP_TREND_4ASSET",
            ):
                out[k][i, c_idx] = 1.0
            continue

        is_rebal = (i == start_eval) or bool(month_ends[i])

        # Monthly Dual Momentum & Risk Parity
        if is_rebal:
            # 1) Antonacci GEM
            r_core_12 = _ret(equity_core_ticker, min(252, i), i)
            r_efa_12 = _ret("EFA", min(252, i), i)
            r_cash_12 = _ret(cash_ticker, min(252, i), i)
            best_eq_idx = core_idx if r_core_12 >= r_efa_12 else efa_idx
            best_eq_ret = max(r_core_12, r_efa_12)
            cur_gem = np.zeros(m, dtype=np.float64)
            cur_gem[best_eq_idx if best_eq_ret > r_cash_12 else c_idx] = 1.0

            # 2) Multi-Asset Dual Momentum 12M
            lb12 = min(252, i)
            cash_12 = _ret(cash_ticker, lb12, i)
            best_t = max(dm_assets, key=lambda t: _ret(t, lb12, i))
            cur_dm12 = np.zeros(m, dtype=np.float64)
            cur_dm12[idx_of[best_t] if _ret(best_t, lb12, i) > cash_12 else c_idx] = 1.0

            # 3) Multi-Asset Dual Momentum 6M
            lb6 = min(126, i)
            cash_6 = _ret(cash_ticker, lb6, i)
            best_t6 = max(dm_assets, key=lambda t: _ret(t, lb6, i))
            cur_dm6 = np.zeros(m, dtype=np.float64)
            cur_dm6[idx_of[best_t6] if _ret(best_t6, lb6, i) > cash_6 else c_idx] = 1.0

            # 4) Blended 3-6-12M Dual Momentum
            def _blend_score(t: str) -> float:
                return (
                    _ret(t, min(63, i), i)
                    + _ret(t, min(126, i), i)
                    + _ret(t, min(252, i), i)
                ) / 3.0

            best_tb = max(dm_assets, key=_blend_score)
            cur_dm_blend = np.zeros(m, dtype=np.float64)
            cur_dm_blend[idx_of[best_tb] if _blend_score(best_tb) > _blend_score(cash_ticker) else c_idx] = 1.0

            # 5) Trend + Vol-Scaled Winner (SPY vs QQQ)
            r_qqq_6 = _ret("QQQ", min(126, i), i)
            r_spy_6 = _ret(equity_core_ticker, min(126, i), i)
            pick = "QQQ" if r_qqq_6 > r_spy_6 else equity_core_ticker
            cur_tv_sq = np.zeros(m, dtype=np.float64)
            s_val = sma200[pick][i]
            v_val = vol20[pick][i]
            if math.isfinite(s_val) and prices_adj[pick][i] > s_val and math.isfinite(v_val) and v_val > 1e-6:
                w_risk = min(1.0, max(0.0, 0.16 / v_val))
                cur_tv_sq[idx_of[pick]] = w_risk
                cur_tv_sq[c_idx] = 1.0 - w_risk
            else:
                cur_tv_sq[c_idx] = 1.0

            # 6) Risk Parity 4-Asset Monthly
            inv_vols = {}
            for t in rp_assets:
                v60 = vol60[t][i]
                v_eff = max(0.015, float(v60)) if math.isfinite(v60) else 0.15
                inv_vols[t] = 1.0 / v_eff
            tot_iv = sum(inv_vols.values())
            cur_rp = np.zeros(m, dtype=np.float64)
            for t in rp_assets:
                cur_rp[idx_of[t]] = inv_vols[t] / tot_iv

            # 7) Risk Parity + SMA200 Trend Filter
            cur_rp_tr = np.zeros(m, dtype=np.float64)
            for t in rp_assets:
                w_t = cur_rp[idx_of[t]]
                if t == cash_ticker:
                    cur_rp_tr[c_idx] += w_t
                else:
                    s_t = sma200[t][i]
                    if math.isfinite(s_t) and prices_adj[t][i] > s_t:
                        cur_rp_tr[idx_of[t]] = w_t
                    else:
                        cur_rp_tr[c_idx] += w_t

        out["DM_GEM_CLASSIC"][i] = cur_gem
        out["DM_MULTI_12M"][i] = cur_dm12
        out["DM_MULTI_6M"][i] = cur_dm6
        out["DM_BLEND_3_6_12"][i] = cur_dm_blend
        out["TREND_VOL_SPY_QQQ"][i] = cur_tv_sq
        out["RP_4ASSET_MONTHLY"][i] = cur_rp
        out["RP_TREND_4ASSET"][i] = cur_rp_tr

        # Daily Trend SMA200
        s_spy = sma200[equity_core_ticker][i]
        out["TREND_SPY_SMA200"][i, core_idx if (math.isfinite(s_spy) and prices_adj[equity_core_ticker][i] > s_spy) else c_idx] = 1.0

        s_qqq = sma200["QQQ"][i]
        out["TREND_QQQ_SMA200"][i, qqq_idx if (math.isfinite(s_qqq) and prices_adj["QQQ"][i] > s_qqq) else c_idx] = 1.0

        # Vol-Managed SPY (Moreira & Muir style, capped at 1.0 unleveraged, 10% deadband to avoid churn)
        v_spy = vol20[equity_core_ticker][i]
        if math.isfinite(v_spy) and v_spy > 1e-6:
            target_vm = min(1.0, max(0.0, (0.15 / v_spy) ** 2))
        else:
            target_vm = 0.5
        if i == start_eval or abs(target_vm - last_vol_w) >= 0.10:
            last_vol_w = target_vm
        out["VOL_MANAGED_SPY"][i, core_idx] = last_vol_w
        out["VOL_MANAGED_SPY"][i, c_idx] = 1.0 - last_vol_w

        # Short-Term Mean Reversion (idle cash = 0% USD cash to avoid double spread)
        # Connors RSI(2) on SPY/VOO
        if in_rsi_spy:
            if math.isfinite(sma5[equity_core_ticker][i]) and prices_adj[equity_core_ticker][i] > sma5[equity_core_ticker][i]:
                in_rsi_spy = False
        else:
            if math.isfinite(s_spy) and prices_adj[equity_core_ticker][i] > s_spy and rsi2[equity_core_ticker][i] < 10.0:
                in_rsi_spy = True
        if in_rsi_spy:
            out["MR_CONNORS_RSI2_SPY"][i, core_idx] = 1.0

        # Connors RSI(2) on QQQ
        if in_rsi_qqq:
            if math.isfinite(sma5["QQQ"][i]) and prices_adj["QQQ"][i] > sma5["QQQ"][i]:
                in_rsi_qqq = False
        else:
            if math.isfinite(s_qqq) and prices_adj["QQQ"][i] > s_qqq and rsi2["QQQ"][i] < 10.0:
                in_rsi_qqq = True
        if in_rsi_qqq:
            out["MR_CONNORS_RSI2_QQQ"][i, qqq_idx] = 1.0

        # IBS Mean Reversion on SPY/VOO
        if in_ibs_spy:
            if close_raw[equity_core_ticker][i] > high_raw[equity_core_ticker][i - 1] or ibs_map[equity_core_ticker][i] > 0.80:
                in_ibs_spy = False
        else:
            if math.isfinite(s_spy) and prices_adj[equity_core_ticker][i] > s_spy and ibs_map[equity_core_ticker][i] < 0.20:
                in_ibs_spy = True
        if in_ibs_spy:
            out["MR_IBS_SPY"][i, core_idx] = 1.0

        # IBS Mean Reversion on IWM
        s_iwm = sma200["IWM"][i]
        if in_ibs_iwm:
            if close_raw["IWM"][i] > high_raw["IWM"][i - 1] or ibs_map["IWM"][i] > 0.80:
                in_ibs_iwm = False
        else:
            if math.isfinite(s_iwm) and prices_adj["IWM"][i] > s_iwm and ibs_map["IWM"][i] < 0.20:
                in_ibs_iwm = True
        if in_ibs_iwm:
            out["MR_IBS_IWM"][i, iwm_idx] = 1.0

    return out


def _ibkr_pro_commission(trade_usd: float) -> float:
    if trade_usd <= 0.0:
        return 0.0
    return max(0.01, min(0.01 * trade_usd, 0.35))


def simulate_portfolio(
    open_raw: np.ndarray,
    close_raw: np.ndarray,
    adj_close: np.ndarray,
    signal_weights: np.ndarray,
    init_capital: float = 10.0,
    spread_bps: float = 3.0,
    sec_taf_bps: float = 0.3,
    ibkr_pro_1pct: bool = False,
    min_order_usd: float = 1.0,
    quantize_cents: bool = True,
    tax_rate: float = 0.30,
    start_idx: int = 0,
    rebalance_mask: Optional[np.ndarray] = None,
) -> Dict[str, Any]:
    """Causal t-close -> (t+1)-open fractional micro-capital portfolio simulator."""
    n, m = close_raw.shape
    start_idx = max(0, min(start_idx, n - 2))

    # Precompute daily gap & intrabar returns for every asset
    intrabar = np.zeros((n, m), dtype=np.float64)
    gap_ret = np.zeros((n, m), dtype=np.float64)
    for col in range(m):
        r_gross, _, r_net = compute_net_tax_returns(close_raw[:, col], adj_close[:, col], tax_rate=tax_rate)
        r_eff = r_net if tax_rate > 0.0 else r_gross
        intrabar[:, col] = np.where(open_raw[:, col] > 0.0, (close_raw[:, col] / open_raw[:, col]) - 1.0, 0.0)
        denom = np.where(np.abs(1.0 + intrabar[:, col]) > 1e-12, 1.0 + intrabar[:, col], 1.0)
        gap_ret[1:, col] = ((1.0 + r_eff[1:]) / denom[1:]) - 1.0

    cash_usd = float(init_capital)
    pos_usd = np.zeros(m, dtype=np.float64)
    eq_len = n - start_idx
    equity_curve = np.empty(eq_len, dtype=np.float64)
    equity_curve[0] = float(init_capital)
    exposure_sum = 0.0
    trades = 0
    skipped_small_orders = 0
    total_fees_usd = 0.0
    total_turnover_usd = 0.0
    prev_tgt = np.zeros(m, dtype=np.float64)

    for t in range(start_idx + 1, n):
        # 1) Overnight gap on existing holdings
        pos_usd = pos_usd * (1.0 + gap_ret[t])
        eq_open = cash_usd + float(np.sum(pos_usd))

        tgt_w = np.clip(signal_weights[t - 1], 0.0, 1.0)
        w_sum = float(np.sum(tgt_w))
        if w_sum > 1.0 + 1e-12:
            tgt_w = tgt_w / w_sum

        should_check = (
            (t == start_idx + 1)
            or (not np.allclose(tgt_w, prev_tgt, atol=1e-9))
            or (rebalance_mask is not None and bool(rebalance_mask[t - 1]))
        )

        if should_check and eq_open > 0.0:
            tgt_usd = eq_open * tgt_w
            deltas = tgt_usd - pos_usd

            # Sells first
            for col in range(m):
                d = deltas[col]
                if d >= -1e-9:
                    continue
                sell_req = min(pos_usd[col], -d)
                is_full_exit = tgt_w[col] <= 1e-12 and pos_usd[col] > 1e-9
                if sell_req < min_order_usd and not is_full_exit:
                    skipped_small_orders += 1
                    continue
                if quantize_cents and not is_full_exit:
                    sell_req = math.floor(sell_req * 100.0 + 1e-9) / 100.0
                if sell_req <= 1e-9:
                    continue
                fee = sell_req * ((spread_bps + sec_taf_bps) / 10000.0)
                if ibkr_pro_1pct:
                    fee += _ibkr_pro_commission(sell_req)
                pos_usd[col] = max(0.0, pos_usd[col] - sell_req)
                cash_usd += max(0.0, sell_req - fee)
                total_fees_usd += fee
                total_turnover_usd += sell_req
                trades += 1

            # Buys second (strictly funded by available cash)
            buy_reqs = np.zeros(m, dtype=np.float64)
            for col in range(m):
                d = deltas[col]
                if d <= 1e-9:
                    continue
                if d < min_order_usd:
                    skipped_small_orders += 1
                    continue
                buy_reqs[col] = math.floor(d * 100.0 + 1e-9) / 100.0 if quantize_cents else d

            tot_buy = float(np.sum(buy_reqs))
            if tot_buy > 1e-9 and cash_usd > 1e-9:
                est_fees = 0.0
                for col in range(m):
                    b_val = float(buy_reqs[col])
                    if b_val >= min_order_usd and b_val > 1e-9:
                        est_fees += b_val * (spread_bps / 10000.0)
                        if ibkr_pro_1pct:
                            est_fees += _ibkr_pro_commission(b_val)
                if tot_buy + est_fees > cash_usd:
                    max_afford = max(0.0, cash_usd - est_fees)
                    scale = max_afford / tot_buy
                    buy_reqs = buy_reqs * scale
                    if quantize_cents:
                        buy_reqs = np.floor(buy_reqs * 100.0 + 1e-9) / 100.0

                for col in range(m):
                    b = float(buy_reqs[col])
                    if b < min_order_usd or b <= 1e-9:
                        if 1e-9 < b < min_order_usd:
                            skipped_small_orders += 1
                        continue
                    fee = b * (spread_bps / 10000.0)
                    if ibkr_pro_1pct:
                        fee += _ibkr_pro_commission(b)
                    if b + fee > cash_usd:
                        b = max(0.0, cash_usd - fee)
                        if quantize_cents:
                            b = math.floor(b * 100.0 + 1e-9) / 100.0
                    if b <= 1e-9 or (b < min_order_usd and min_order_usd > 0.0):
                        continue
                    cash_usd = max(0.0, cash_usd - b - fee)
                    pos_usd[col] += b
                    total_fees_usd += fee
                    total_turnover_usd += b
                    trades += 1

            prev_tgt = tgt_w.copy()

        # 2) Intrabar move from open[t] -> close[t]
        pos_usd = pos_usd * (1.0 + intrabar[t])
        eq_close = cash_usd + float(np.sum(pos_usd))
        equity_curve[t - start_idx] = eq_close
        if eq_close > 0.0:
            exposure_sum += float(np.sum(pos_usd)) / eq_close

    avg_eq = float(np.mean(equity_curve)) if len(equity_curve) > 0 else init_capital
    years = max((eq_len - 1) / 252.0, 1.0 / 252.0)
    final_eq = float(equity_curve[-1])
    net_ret_pct = ((final_eq / init_capital) - 1.0) * 100.0
    cagr_pct = (((final_eq / init_capital) ** (1.0 / years)) - 1.0) * 100.0 if final_eq > 0.0 else -100.0

    peaks = np.maximum.accumulate(np.maximum(equity_curve, 1e-12))
    dd_pct = (equity_curve - peaks) / peaks * 100.0
    max_dd_pct = float(np.min(dd_pct)) if len(dd_pct) > 0 else 0.0

    daily_rets = np.zeros(max(0, eq_len - 1), dtype=np.float64)
    if eq_len > 1:
        daily_rets = (equity_curve[1:] / np.maximum(equity_curve[:-1], 1e-12)) - 1.0

    sharpe = 0.0
    sortino = 0.0
    if len(daily_rets) >= 5:
        sd = float(np.std(daily_rets, ddof=1))
        if sd > 1e-12:
            sharpe = float((np.mean(daily_rets) / sd) * math.sqrt(252.0))
        down = daily_rets[daily_rets < 0.0]
        down_sd = float(np.sqrt(np.mean(down ** 2))) if len(down) > 0 else 0.0
        if down_sd > 1e-12:
            sortino = float((np.mean(daily_rets) / down_sd) * math.sqrt(252.0))

    calmar = float(cagr_pct / abs(max_dd_pct)) if abs(max_dd_pct) > 1e-6 else 0.0
    annual_turnover = (total_turnover_usd / max(avg_eq, 1e-9)) / years if avg_eq > 0 else 0.0

    return {
        "init_capital": round(float(init_capital), 4),
        "final_equity": round(final_eq, 6),
        "net_return_pct": round(net_ret_pct, 4),
        "cagr_pct": round(cagr_pct, 4),
        "sharpe": round(sharpe, 4),
        "sortino": round(sortino, 4),
        "calmar": round(calmar, 4),
        "max_dd_pct": round(max_dd_pct, 4),
        "trades": int(trades),
        "skipped_small_orders": int(skipped_small_orders),
        "total_fees_usd": round(total_fees_usd, 4),
        "fee_drag_pct": round((total_fees_usd / max(init_capital, 1e-9)) * 100.0, 4),
        "annual_turnover": round(annual_turnover, 4),
        "avg_exposure_pct": round((exposure_sum / max(1, eq_len - 1)) * 100.0, 2),
        "equity_curve": equity_curve,
        "daily_returns": daily_rets,
    }


def newey_west_tstat(values: np.ndarray, max_lag: Optional[int] = None) -> Dict[str, float]:
    x = values[np.isfinite(values)]
    n = len(x)
    if n < 8:
        return {"n": float(n), "n_eff": float(n), "t_stat": 0.0, "p_value": 1.0}
    mean_x = float(np.mean(x))
    e = x - mean_x
    L = max(1, min(max_lag or int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0))), n - 2))
    gamma0 = float(np.dot(e, e)) / n
    nw_var = gamma0
    acf_sum = 0.0
    var_tot = float(np.dot(e, e))
    for l in range(1, L + 1):
        w = 1.0 - (l / (L + 1.0))
        gamma_l = float(np.dot(e[l:], e[:-l])) / n
        nw_var += 2.0 * w * gamma_l
        if var_tot > 0.0:
            rho = float(np.dot(e[l:], e[:-l])) / var_tot
            if rho > 0.0:
                acf_sum += w * rho
    nw_var = max(nw_var, 1e-18)
    se = math.sqrt(nw_var / n)
    t_stat = mean_x / se if se > 1e-12 else 0.0
    n_eff = max(1.0, min(float(n), n / max(1.0, 1.0 + 2.0 * acf_sum)))
    p_val = float(2.0 * scipy_stats.t.sf(abs(t_stat), df=max(1.0, n_eff - 1.0)))
    return {"n": float(n), "n_eff": round(n_eff, 2), "t_stat": round(t_stat, 4), "p_value": p_val}


def stationary_block_bootstrap_metrics(
    returns: np.ndarray,
    n_boot: int = 2000,
    mean_block_len: int = 20,
    seed: int = 42,
) -> Dict[str, Any]:
    x = returns[np.isfinite(returns)]
    n = len(x)
    if n < 20:
        return {"sharpe_ci95": [0.0, 0.0], "cagr_ci95": [0.0, 0.0], "max_dd_ci95": [0.0, 0.0], "prob_loss_1y_pct": 0.0}
    rng = np.random.default_rng(seed)
    p = 1.0 / max(1.0, float(mean_block_len))
    x_wrap = np.concatenate([x, x])
    exp_blocks = max(4, int(math.ceil((n * p) * 2.0)) + 16)

    sharpes = np.empty(n_boot, dtype=np.float64)
    cagrs = np.empty(n_boot, dtype=np.float64)
    maxdds = np.empty(n_boot, dtype=np.float64)
    years = n / 252.0

    for b in range(n_boot):
        chunks = []
        total = 0
        while total < n:
            starts = rng.integers(0, n, size=exp_blocks)
            lengths = np.minimum(rng.geometric(p, size=exp_blocks), n)
            for s, l in zip(starts, lengths):
                chunks.append(x_wrap[s : s + l])
                total += int(l)
                if total >= n:
                    break
        sample = np.concatenate(chunks)[:n]
        sd = float(np.std(sample, ddof=1))
        sharpes[b] = (float(np.mean(sample)) / sd) * math.sqrt(252.0) if sd > 1e-12 else 0.0
        eq = np.cumprod(1.0 + sample)
        cagrs[b] = ((float(eq[-1]) ** (1.0 / years)) - 1.0) * 100.0 if eq[-1] > 0 else -100.0
        pk = np.maximum.accumulate(np.maximum(eq, 1e-12))
        maxdds[b] = float(np.min((eq - pk) / pk) * 100.0)

    # Empirical 1y rolling loss probability
    prob_loss_1y = 0.0
    if n >= 252:
        log_eq = np.cumsum(np.log(np.maximum(1.0 + x, 1e-12)))
        roll_1y = np.exp(log_eq[252:] - log_eq[:-252]) - 1.0
        prob_loss_1y = float(np.mean(roll_1y < 0.0) * 100.0)

    return {
        "sharpe_ci95": [round(float(np.percentile(sharpes, 2.5)), 4), round(float(np.percentile(sharpes, 97.5)), 4)],
        "cagr_ci95": [round(float(np.percentile(cagrs, 2.5)), 2), round(float(np.percentile(cagrs, 97.5)), 2)],
        "max_dd_ci95": [round(float(np.percentile(maxdds, 2.5)), 2), round(float(np.percentile(maxdds, 97.5)), 2)],
        "prob_loss_1y_pct": round(prob_loss_1y, 2),
    }


def deflated_sharpe_ratio(returns: np.ndarray, n_trials: int, ann_factor: float = 252.0) -> float:
    """Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio probability in [0, 1]."""
    x = returns[np.isfinite(returns)]
    t = len(x)
    if t < 10:
        return 0.0
    sd = float(np.std(x, ddof=1))
    if sd <= 1e-12:
        return 0.0
    sr_daily = float(np.mean(x)) / sd
    if not math.isfinite(sr_daily):
        return 0.0

    # Expected maximum daily SR across n_trials under normal null
    n_eff_trials = max(2, int(n_trials))
    gamma_em = 0.5772156649
    z1 = scipy_stats.norm.ppf(1.0 - 1.0 / n_eff_trials)
    z2 = scipy_stats.norm.ppf(1.0 - 1.0 / (n_eff_trials * math.e))
    sr_var_trials = 1.0 / max(1.0, float(t))
    sr0 = math.sqrt(sr_var_trials) * ((1.0 - gamma_em) * z1 + gamma_em * z2)

    skew = float(scipy_stats.skew(x, bias=False)) if t > 3 else 0.0
    kurt = float(scipy_stats.kurtosis(x, fisher=False, bias=False)) if t > 4 else 3.0
    denom_sq = max(1e-12, 1.0 - skew * sr_daily + ((kurt - 1.0) / 4.0) * (sr_daily ** 2))
    z_dsr = ((sr_daily - sr0) * math.sqrt(t - 1.0)) / math.sqrt(denom_sq)
    return float(scipy_stats.norm.cdf(z_dsr))


def benjamini_hochberg(p_values: List[float]) -> List[float]:
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda kv: kv[1])
    q_sorted = np.empty(m, dtype=np.float64)
    prev = 1.0
    for rev in range(m - 1, -1, -1):
        rank = rev + 1
        q = min(prev, (float(indexed[rev][1]) * m) / rank)
        q_sorted[rev] = min(1.0, max(0.0, q))
        prev = q_sorted[rev]
    out = [1.0] * m
    for pos, (orig_idx, _) in enumerate(indexed):
        out[orig_idx] = float(q_sorted[pos])
    return out


def benjamini_yekutieli(p_values: List[float]) -> List[float]:
    m = len(p_values)
    if m == 0:
        return []
    c_m = sum(1.0 / float(k) for k in range(1, m + 1))
    bh = benjamini_hochberg([min(1.0, float(p) * c_m) for p in p_values])
    return bh


def _summarize_slice(dates: List[str], returns: np.ndarray, start_d: str, end_d: str) -> Dict[str, Any]:
    idxs = [i for i, d in enumerate(dates) if start_d <= d <= end_d]
    if len(idxs) < 10:
        return {"days": len(idxs), "ret_pct": None, "max_dd_pct": None, "sharpe": None}
    sub = returns[idxs]
    eq = np.cumprod(1.0 + sub)
    ret_pct = (float(eq[-1]) - 1.0) * 100.0
    pk = np.maximum.accumulate(np.maximum(eq, 1e-12))
    mdd = float(np.min((eq - pk) / pk) * 100.0)
    sd = float(np.std(sub, ddof=1))
    sr = (float(np.mean(sub)) / sd) * math.sqrt(252.0) if sd > 1e-12 else 0.0
    return {"days": len(idxs), "ret_pct": round(ret_pct, 2), "max_dd_pct": round(mdd, 2), "sharpe": round(sr, 3)}


def run_walk_forward(
    dates_eval: List[str],
    daily_rets_by_strat: Dict[str, np.ndarray],
    active_names: List[str],
    cash_rets: np.ndarray,
    spy_rets: np.ndarray,
    initial_train_years: int = 5,
) -> Dict[str, Any]:
    """Expanding Walk-Forward OOS: pick top strategy in-sample each year, test next year OOS."""
    years = sorted({int(d[:4]) for d in dates_eval})
    if len(years) <= initial_train_years:
        return {"folds": [], "oos_cagr_pct": None, "oos_sharpe": None, "oos_max_dd_pct": None}

    oos_rets: List[float] = []
    oos_spy: List[float] = []
    oos_cash: List[float] = []
    folds: List[Dict[str, Any]] = []

    for split_pos in range(initial_train_years, len(years)):
        test_yr = years[split_pos]
        train_idx = [i for i, d in enumerate(dates_eval) if int(d[:4]) < test_yr]
        test_idx = [i for i, d in enumerate(dates_eval) if int(d[:4]) == test_yr]
        if len(train_idx) < 252 or len(test_idx) < 20:
            continue

        best_name = active_names[0]
        best_sr = -999.0
        for name in active_names:
            tr = daily_rets_by_strat[name][train_idx]
            ex = tr - cash_rets[train_idx]
            sd = float(np.std(ex, ddof=1))
            sr = (float(np.mean(ex)) / sd) * math.sqrt(252.0) if sd > 1e-12 else -999.0
            if sr > best_sr:
                best_sr = sr
                best_name = name

        te = daily_rets_by_strat[best_name][test_idx]
        te_spy = spy_rets[test_idx]
        te_cash = cash_rets[test_idx]
        oos_rets.extend(te.tolist())
        oos_spy.extend(te_spy.tolist())
        oos_cash.extend(te_cash.tolist())

        yr_ret = (float(np.prod(1.0 + te)) - 1.0) * 100.0
        spy_yr = (float(np.prod(1.0 + te_spy)) - 1.0) * 100.0
        folds.append({
            "year": test_yr,
            "selected_strategy": best_name,
            "train_excess_sharpe": round(best_sr, 3),
            "oos_ret_pct": round(yr_ret, 2),
            "spy_ret_pct": round(spy_yr, 2),
        })

    if not oos_rets:
        return {"folds": folds, "oos_cagr_pct": None, "oos_sharpe": None, "oos_max_dd_pct": None}

    arr = np.asarray(oos_rets, dtype=np.float64)
    arr_spy = np.asarray(oos_spy, dtype=np.float64)
    eq = np.cumprod(1.0 + arr)
    eq_spy = np.cumprod(1.0 + arr_spy)
    yrs = len(arr) / 252.0
    cagr = ((float(eq[-1]) ** (1.0 / yrs)) - 1.0) * 100.0
    spy_cagr = ((float(eq_spy[-1]) ** (1.0 / yrs)) - 1.0) * 100.0
    pk = np.maximum.accumulate(np.maximum(eq, 1e-12))
    pk_spy = np.maximum.accumulate(np.maximum(eq_spy, 1e-12))
    mdd = float(np.min((eq - pk) / pk) * 100.0)
    mdd_spy = float(np.min((eq_spy - pk_spy) / pk_spy) * 100.0)
    sr = (float(np.mean(arr)) / float(np.std(arr, ddof=1))) * math.sqrt(252.0) if np.std(arr, ddof=1) > 1e-12 else 0.0
    sr_spy = (float(np.mean(arr_spy)) / float(np.std(arr_spy, ddof=1))) * math.sqrt(252.0) if np.std(arr_spy, ddof=1) > 1e-12 else 0.0

    return {
        "folds": folds,
        "oos_days": len(arr),
        "oos_cagr_pct": round(cagr, 2),
        "oos_sharpe": round(sr, 3),
        "oos_max_dd_pct": round(mdd, 2),
        "spy_oos_cagr_pct": round(spy_cagr, 2),
        "spy_oos_sharpe": round(sr_spy, 3),
        "spy_oos_max_dd_pct": round(mdd_spy, 2),
    }


def run_full_study() -> Dict[str, Any]:
    t0 = time.perf_counter()
    print("1/4 Downloading Long & Modern US Liquid ETFs (single 10-ticker batch)...", flush=True)
    all_tickers = sorted(set(LONG_UNIVERSE) | set(MODERN_UNIVERSE))
    raw_all = fetch_all_tickers_yfinance(all_tickers, start_date="2007-02-01")
    raw_long = {t: raw_all[t] for t in LONG_UNIVERSE}
    aligned_long = align_universe_data(raw_long, LONG_UNIVERSE)
    dates_long = aligned_long["dates"]
    warmup_long = 252
    dates_eval_long = dates_long[warmup_long + 1 :]
    month_ends_long = _month_end_mask(dates_long)

    print(
        f"  Long aligned: {len(dates_long)} days ({dates_long[0]} -> {dates_long[-1]}), "
        f"eval={len(dates_eval_long)} days",
        flush=True,
    )

    strat_weights_long = build_strategy_weights(
        prices_adj=aligned_long["prices_adj"],
        high_adj=aligned_long["high_adj"],
        low_adj=aligned_long["low_adj"],
        close_raw=aligned_long["close_raw"],
        high_raw=aligned_long["high_raw"],
        low_raw=aligned_long["low_raw"],
        dates=dates_long,
        universe=LONG_UNIVERSE,
        cash_ticker="SHV",
        equity_core_ticker="SPY",
        warmup=warmup_long,
    )

    print("2/4 Running full cost x capital x tax matrix on Long History...", flush=True)
    active_names = [k for k, fam in STRATEGY_META.items() if fam != "Benchmark"]
    all_names = list(STRATEGY_META.keys())
    long_results: Dict[str, Dict[str, Any]] = {}
    daily_rets_c1_net: Dict[str, np.ndarray] = {}

    def _rebal_mask_for(name: str, mask_m: np.ndarray) -> Optional[np.ndarray]:
        if name.startswith("DM_") or name.startswith("RP_") or name == "BM_60_40":
            return mask_m
        return None

    # First run Cash & SPY under C1_RETAIL_BASE Net 30% tax for excess-return tests
    for name in all_names:
        rmask = _rebal_mask_for(name, month_ends_long)
        entry: Dict[str, Any] = {"family": STRATEGY_META[name], "scenarios": {}}
        for cap in (10.0, 100.0, 10000.0):
            for sc in COST_SCENARIOS:
                # Only run full cap sweep on C1_RETAIL_BASE, and all scenarios on $10
                if cap != 10.0 and sc["id"] != "C1_RETAIL_BASE":
                    continue
                for tax_lbl, tax_r in (("GROSS", 0.0), ("NET30", 0.30)):
                    if cap != 10.0 and tax_lbl != "NET30":
                        continue
                    sim = simulate_portfolio(
                        open_raw=aligned_long["open_mat"],
                        close_raw=aligned_long["close_mat"],
                        adj_close=aligned_long["adj_mat"],
                        signal_weights=strat_weights_long[name],
                        init_capital=cap,
                        spread_bps=sc["spread_bps"],
                        sec_taf_bps=sc["sec_taf_bps"],
                        ibkr_pro_1pct=sc["ibkr_pro_1pct"],
                        min_order_usd=sc["min_order_usd"],
                        quantize_cents=sc["quantize_cents"],
                        tax_rate=tax_r,
                        start_idx=warmup_long,
                        rebalance_mask=rmask,
                    )
                    key = f"cap{int(cap)}_{sc['id']}_{tax_lbl}"
                    if cap == 10.0 and sc["id"] == "C1_RETAIL_BASE" and tax_lbl == "NET30":
                        daily_rets_c1_net[name] = sim["daily_returns"]
                        boot = stationary_block_bootstrap_metrics(sim["daily_returns"], n_boot=2000, mean_block_len=20, seed=42)
                        dsr = deflated_sharpe_ratio(sim["daily_returns"], n_trials=len(active_names))
                        regimes = {
                            r_name: _summarize_slice(dates_eval_long, sim["daily_returns"], r_s, r_e)
                            for r_name, r_s, r_e in REGIME_WINDOWS
                        }
                        entry["bootstrap_c1_net30_10usd"] = boot
                        entry["dsr_c1_net30_10usd"] = round(dsr, 4)
                        entry["regimes_c1_net30_10usd"] = regimes
                    sim_compact = {k: v for k, v in sim.items() if k not in ("equity_curve", "daily_returns")}
                    entry["scenarios"][key] = sim_compact
        long_results[name] = entry

    # Excess return HAC t-stat & BH/BY-FDR vs Cash (SHV) under $10 C1_RETAIL_BASE NET30
    cash_r = daily_rets_c1_net["BM_CASH_SHV"]
    spy_r = daily_rets_c1_net["BM_SPY_BH"]
    p_vals = []
    for name in active_names:
        nw_vs_cash = newey_west_tstat(daily_rets_c1_net[name] - cash_r, max_lag=10)
        # One-sided excess return test (mean > cash)
        t_one = nw_vs_cash["t_stat"]
        p_one = nw_vs_cash["p_value"] / 2.0 if t_one > 0.0 else 1.0 - (nw_vs_cash["p_value"] / 2.0)
        long_results[name]["hac_vs_cash"] = {"t_stat": nw_vs_cash["t_stat"], "p_one_sided": round(p_one, 6), "n_eff": nw_vs_cash["n_eff"]}
        p_vals.append(p_one)

    bh_q = benjamini_hochberg(p_vals)
    by_q = benjamini_yekutieli(p_vals)
    for idx, name in enumerate(active_names):
        long_results[name]["q_bh"] = round(bh_q[idx], 6)
        long_results[name]["q_by"] = round(by_q[idx], 6)

    wf_res = run_walk_forward(dates_eval_long, daily_rets_c1_net, active_names, cash_r, spy_r, initial_train_years=5)

    print("3/4 Slicing Modern Retail Parity (2020-2026: VOO + SGOV) & 90-day zoom...", flush=True)
    raw_mod = {t: slice_ticker_from_date(raw_all[t], "2020-05-26") for t in MODERN_UNIVERSE}
    aligned_mod = align_universe_data(raw_mod, MODERN_UNIVERSE)
    dates_mod = aligned_mod["dates"]
    warmup_mod = 252
    month_ends_mod = _month_end_mask(dates_mod)

    strat_weights_mod = build_strategy_weights(
        prices_adj=aligned_mod["prices_adj"],
        high_adj=aligned_mod["high_adj"],
        low_adj=aligned_mod["low_adj"],
        close_raw=aligned_mod["close_raw"],
        high_raw=aligned_mod["high_raw"],
        low_raw=aligned_mod["low_raw"],
        dates=dates_mod,
        universe=MODERN_UNIVERSE,
        cash_ticker="SGOV",
        equity_core_ticker="VOO",
        warmup=warmup_mod,
    )

    # Last 90 calendar days slice on modern universe (using full warmup prior to slice!)
    last_dt = datetime.strptime(dates_mod[-1], "%Y-%m-%d")
    cutoff_90d = (last_dt - timedelta(days=90)).strftime("%Y-%m-%d")
    idx_90d = next((i for i, d in enumerate(dates_mod) if d >= cutoff_90d), max(warmup_mod, len(dates_mod) - 63))
    idx_90d = max(warmup_mod, idx_90d)

    modern_results: Dict[str, Any] = {}
    zoom_90d_results: Dict[str, Any] = {}
    for name in all_names:
        rmask = _rebal_mask_for(name, month_ends_mod)
        sim_mod = simulate_portfolio(
            open_raw=aligned_mod["open_mat"],
            close_raw=aligned_mod["close_mat"],
            adj_close=aligned_mod["adj_mat"],
            signal_weights=strat_weights_mod[name],
            init_capital=10.0,
            spread_bps=3.0,
            sec_taf_bps=0.3,
            ibkr_pro_1pct=False,
            min_order_usd=1.0,
            quantize_cents=True,
            tax_rate=0.30,
            start_idx=warmup_mod,
            rebalance_mask=rmask,
        )
        sim_90d = simulate_portfolio(
            open_raw=aligned_mod["open_mat"],
            close_raw=aligned_mod["close_mat"],
            adj_close=aligned_mod["adj_mat"],
            signal_weights=strat_weights_mod[name],
            init_capital=10.0,
            spread_bps=3.0,
            sec_taf_bps=0.3,
            ibkr_pro_1pct=False,
            min_order_usd=1.0,
            quantize_cents=True,
            tax_rate=0.30,
            start_idx=idx_90d,
            rebalance_mask=rmask,
        )
        sim_90d_ibkr = simulate_portfolio(
            open_raw=aligned_mod["open_mat"],
            close_raw=aligned_mod["close_mat"],
            adj_close=aligned_mod["adj_mat"],
            signal_weights=strat_weights_mod[name],
            init_capital=10.0,
            spread_bps=3.0,
            sec_taf_bps=0.3,
            ibkr_pro_1pct=True,
            min_order_usd=1.0,
            quantize_cents=True,
            tax_rate=0.30,
            start_idx=idx_90d,
            rebalance_mask=rmask,
        )
        modern_results[name] = {k: v for k, v in sim_mod.items() if k not in ("equity_curve", "daily_returns")}
        zoom_90d_results[name] = {
            "c1_retail_net30": {k: v for k, v in sim_90d.items() if k not in ("equity_curve", "daily_returns")},
            "c3_ibkr_net30": {k: v for k, v in sim_90d_ibkr.items() if k not in ("equity_curve", "daily_returns")},
        }

    print("4/4 Writing compact metrics.json and report.md...", flush=True)
    elapsed = round(time.perf_counter() - t0, 2)
    ranked_long = sorted(
        all_names,
        key=lambda n: long_results[n]["scenarios"]["cap10_C1_RETAIL_BASE_NET30"]["sharpe"],
        reverse=True,
    )
    ranked_90d = sorted(
        all_names,
        key=lambda n: zoom_90d_results[n]["c1_retail_net30"]["net_return_pct"],
        reverse=True,
    )

    out = {
        "study_id": "US-ETF-MICRO-10USD-ADVANCED-BACKTEST",
        "generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_seconds": elapsed,
        "long_window": {
            "universe": LONG_UNIVERSE,
            "full_start": dates_long[0],
            "eval_start": dates_eval_long[0],
            "end": dates_long[-1],
            "eval_days": len(dates_eval_long),
        },
        "modern_window": {
            "universe": MODERN_UNIVERSE,
            "eval_start": dates_mod[warmup_mod + 1],
            "end": dates_mod[-1],
            "zoom_90d_start": dates_mod[idx_90d],
            "zoom_90d_days": len(dates_mod) - 1 - idx_90d,
        },
        "ranked_long_by_sharpe": ranked_long,
        "ranked_90d_by_return": ranked_90d,
        "long_results": long_results,
        "walk_forward_oos": wf_res,
        "modern_2021_2026_c1_net30_10usd": modern_results,
        "zoom_90d_10usd": zoom_90d_results,
    }
    Path("metrics.json").write_text(json.dumps(out, indent=2), encoding="utf-8")

    md: List[str] = [
        "# US Liquid ETFs Micro-Capital ($10) Advanced Backtest",
        "",
        f"- **Generated (UTC):** {out['generated_utc']} | **Elapsed:** {elapsed}s",
        f"- **Long History (eval):** {dates_eval_long[0]} -> {dates_long[-1]} ({len(dates_eval_long)} trading days; SPY/SHV)",
        f"- **Modern Parity (VOO/SGOV):** {dates_mod[warmup_mod + 1]} -> {dates_mod[-1]} | **90d Zoom:** {dates_mod[idx_90d]} -> {dates_mod[-1]} ({len(dates_mod) - 1 - idx_90d} trading days)",
        "- **Base Retail Model ($10):** $0 brokerage (Nomad/Inter), 3 bps spread + 0.3 bps sell SEC/TAF, $1.00 min order, cent quantization, 30% US dividend withholding tax.",
        "",
        "## 1. Long Multi-Regime Ranking ($10 Initial, C1 Retail Base, Net 30% Div Tax)",
        "| Strategy | Family | CAGR% | Net% | End $10 | Sharpe | Sharpe 95% CI | MaxDD% | Trades | Skipped<$1 | DSR | q_BY |",
        "|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|",
    ]
    for name in ranked_long:
        r = long_results[name]
        s = r["scenarios"]["cap10_C1_RETAIL_BASE_NET30"]
        b = r["bootstrap_c1_net30_10usd"]
        q_by = r.get("q_by", "-")
        md.append(
            f"| {name} | {r['family']} | {s['cagr_pct']}% | {s['net_return_pct']}% | ${s['final_equity']:.2f} | "
            f"{s['sharpe']:.3f} | [{b['sharpe_ci95'][0]:.2f}, {b['sharpe_ci95'][1]:.2f}] | {s['max_dd_pct']:.2f}% | "
            f"{s['trades']} | {s['skipped_small_orders']} | {r['dsr_c1_net30_10usd']:.3f} | {q_by} |"
        )

    md.extend([
        "",
        "## 2. Micro-Capital Friction & Cost Stress ($10 vs $100 vs $10k + IBKR Pro 1% + Tax Impact)",
        "| Strategy | $10 C0 Gross CAGR | $10 C1 Gross CAGR | $10 C1 Net30 CAGR | $10 C2 Stress CAGR | $10 IBKR1% Net30 CAGR | $10k C1 Net30 CAGR |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for name in ranked_long[:10]:
        sc = long_results[name]["scenarios"]
        md.append(
            f"| {name} | {sc['cap10_C0_ZERO_IDEAL_GROSS']['cagr_pct']}% | {sc['cap10_C1_RETAIL_BASE_GROSS']['cagr_pct']}% | "
            f"{sc['cap10_C1_RETAIL_BASE_NET30']['cagr_pct']}% | {sc['cap10_C2_RETAIL_STRESS_NET30']['cagr_pct']}% | "
            f"{sc['cap10_C3_IBKR_PRO_1PCT_NET30']['cagr_pct']}% | {sc['cap10000_C1_RETAIL_BASE_NET30']['cagr_pct']}% |"
        )

    md.extend([
        "",
        "## 3. Expanding Walk-Forward OOS (Train >= 5y, Test 1y Forward, $10 C1 Net30)",
        f"- **Concatenated OOS:** CAGR `{wf_res['oos_cagr_pct']}%`, Sharpe `{wf_res['oos_sharpe']}`, MaxDD `{wf_res['oos_max_dd_pct']}%` vs SPY B&H CAGR `{wf_res['spy_oos_cagr_pct']}%`, Sharpe `{wf_res['spy_oos_sharpe']}`, MaxDD `{wf_res['spy_oos_max_dd_pct']}%`",
        "",
        "| Year | Selected In-Sample | OOS Return% | SPY Return% |",
        "|---:|---|---:|---:|",
    ])
    for f in wf_res.get("folds", []):
        md.append(f"| {f['year']} | {f['selected_strategy']} | {f['oos_ret_pct']}% | {f['spy_ret_pct']}% |")

    md.extend([
        "",
        f"## 4. Dedicated Last 90 Calendar Days Zoom ($10.00 in VOO/SGOV Universe: {dates_mod[idx_90d]} -> {dates_mod[-1]})",
        "*Note: 90 calendar days (~62-64 trading days) is a short recent operational check, not a stand-alone statistical proof.*",
        "| Strategy | $10 End (Nomad/Inter C1) | 90d Net% | MaxDD% | Trades | Fees USD | $10 End (IBKR Pro 1%) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for name in ranked_90d:
        z1 = zoom_90d_results[name]["c1_retail_net30"]
        z3 = zoom_90d_results[name]["c3_ibkr_net30"]
        md.append(
            f"| {name} | ${z1['final_equity']:.2f} | {z1['net_return_pct']}% | {z1['max_dd_pct']:.2f}% | "
            f"{z1['trades']} | ${z1['total_fees_usd']:.4f} | ${z3['final_equity']:.2f} |"
        )

    Path("report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps({"status": "OK", "elapsed_seconds": elapsed, "top_long": ranked_long[0], "top_90d": ranked_90d[0]}))
    return out


if __name__ == "__main__":
    try:
        run_full_study()
    except Exception:
        traceback.print_exc()
        Path("error.txt").write_text(traceback.format_exc(), encoding="utf-8")
        raise
