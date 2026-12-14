"""Offline and runtime verification tests for tools/ package."""

from __future__ import annotations

import numpy as np
import pandas as pd

from pathlib import Path

from tools.backtest_vbt import run_ma_crossover
from tools.grid_expert import (
    analyze_grid_regime,
    compute_ema_direction_series,
    compute_glft_skew,
    design_grid_plan,
    simulate_grid_backtest,
)
from tools.hft_bridge import run_hft_smoke
from tools.indicators import compute_indicators
from tools.market import fetch_contract_info, get_exchange
from tools.metrics import compute_metrics
from tools.nautilus_bridge import run_nautilus_smoke
from tools.portfolio import optimize_portfolio
from tools.pricing import price_european_option
from tools.registry import probe_all


def _make_ohlcv(n: int = 120) -> pd.DataFrame:
    rng = np.random.default_rng(42)
    closes = 100.0 + np.cumsum(rng.normal(0.05, 1.2, size=n))
    highs = closes + np.abs(rng.normal(0.5, 0.3, size=n))
    lows = closes - np.abs(rng.normal(0.5, 0.3, size=n))
    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    volumes = rng.uniform(100.0, 1000.0, size=n)
    idx = pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC")
    return pd.DataFrame(
        {
            "timestamp": idx,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes,
        },
        index=idx,
    )


def test_registry_has_all_18_repos():
    items = probe_all()
    assert len(items) == 18
    by_id = {item["id"]: item for item in items}
    for required_id in (
        "ccxt",
        "ta-lib",
        "quantstats",
        "riskfolio-lib",
        "quantlib",
        "vectorbt",
        "nautilus_trader",
        "hftbacktest",
    ):
        assert by_id[required_id]["status"] == "OPERACIONAL", f"{required_id} falhou: {by_id[required_id]['error']}"


def test_ccxt_exchange_instantiation():
    ex = get_exchange("kucoinfutures")
    assert ex.id == "kucoinfutures"


def test_talib_indicators():
    df = _make_ohlcv(120)
    res = compute_indicators(df)
    assert res["candles"] == 120
    assert res["ema_9"] is not None
    assert res["rsi_14"] is not None
    assert res["macd"] is not None
    assert res["atr_14"] is not None


def test_quantstats_metrics():
    rng = np.random.default_rng(7)
    idx = pd.date_range("2026-01-01", periods=60, freq="1D")
    rets = pd.Series(rng.normal(0.002, 0.015, size=60), index=idx)
    res = compute_metrics(rets)
    assert res["periods"] == 60
    assert res["sharpe"] is not None
    assert res["max_drawdown_pct"] is not None


def test_riskfolio_optimize():
    rng = np.random.default_rng(99)
    idx = pd.date_range("2026-01-01", periods=90, freq="1D")
    rets = pd.DataFrame(
        {
            "BTC/USDT": rng.normal(0.001, 0.03, size=90),
            "ETH/USDT": rng.normal(0.0012, 0.035, size=90),
            "SOL/USDT": rng.normal(0.0015, 0.05, size=90),
        },
        index=idx,
    )
    weights = optimize_portfolio(rets, model="HRP", rm="MV")
    assert set(weights.keys()) == {"BTC/USDT", "ETH/USDT", "SOL/USDT"}
    assert abs(sum(weights.values()) - 1.0) < 1e-4


def test_quantlib_option_pricing():
    res = price_european_option(spot=150.0, strike=160.0, rate=0.05, volatility=0.7, days_to_maturity=30, option_type="call")
    assert res["npv"] > 0.0
    assert 0.0 < res["delta"] < 1.0


def test_vectorbt_ma_crossover():
    df = _make_ohlcv(200)
    res = run_ma_crossover(df["close"], fast_window=10, slow_window=30)
    assert res["bars"] == 200
    assert res["end_value"] is not None


def test_nautilus_smoke():
    res = run_nautilus_smoke()
    assert res["status"] == "OPERACIONAL"
    assert res["trader_id"] == "CRYPTOBOT-001"


def test_hftbacktest_smoke():
    res = run_hft_smoke()
    assert res["status"] == "OPERACIONAL"
    assert "BacktestAsset" in res["available_symbols"]


def test_kucoin_futures_api_doc_and_helper():
    doc_path = Path(__file__).resolve().parent.parent / "docs" / "KUCOIN_FUTURES_API.md"
    assert doc_path.exists()
    content = doc_path.read_text(encoding="utf-8")
    assert "https://api-futures.kucoin.com" in content
    assert "KC-API-SIGN" in content
    assert "330005" in content
    assert callable(fetch_contract_info)


def test_grid_expert_regime_glft_plan_and_backtest():
    # Serie lateral oscilatoria deterministica (ideal para Grid)
    n = 160
    t = np.linspace(0, 16 * np.pi, n)
    closes = 100.0 + 2.5 * np.sin(t)
    highs = closes + 0.6
    lows = closes - 0.6
    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": idx,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": np.full(n, 500.0),
        },
        index=idx,
    )

    regime = analyze_grid_regime(df)
    assert regime["decision"] in ("FAVORAVEL", "CAUTELA", "DESFAVORAVEL")
    assert 0.0 <= regime["ker_14"] <= 1.0
    assert 0.0 <= regime["hurst"] <= 1.0

    skew_pos = compute_glft_skew(mid_price=100.0, inventory_ratio=0.8, volatility=0.05, gamma=0.5)
    assert skew_pos["reservation_price"] < 100.0

    plan = design_grid_plan(df, capital_usdt=100.0, leverage=3.0)
    assert plan["levels"] == sorted(plan["levels"])
    assert plan["net_profit_per_grid_pct"] > 0.0
    assert plan["hard_stop_low"] < plan["lower_price"]

    bt = simulate_grid_backtest(
        df,
        lower_price=plan["lower_price"],
        upper_price=plan["upper_price"],
        num_levels=plan["num_levels"],
        grid_type=plan["grid_type"],
        capital_usdt=100.0,
        leverage=3.0,
    )
    assert bt["completed_cycles"] > 0
    assert bt["bars"] == n

    doc_path = Path(__file__).resolve().parent.parent / "docs" / "GRID_TRADING_EXPERT.md"
    assert doc_path.exists()


def test_ema_direction_series():
    n = 120
    idx = pd.date_range("2026-01-01", periods=n, freq="1h", tz="UTC")
    up_close = np.linspace(100.0, 140.0, n)
    down_close = np.linspace(140.0, 100.0, n)

    df_up = pd.DataFrame(
        {"timestamp": idx, "open": up_close, "high": up_close + 0.5, "low": up_close - 0.5, "close": up_close, "volume": np.full(n, 100.0)}
    )
    df_down = pd.DataFrame(
        {"timestamp": idx, "open": down_close, "high": down_close + 0.5, "low": down_close - 0.5, "close": down_close, "volume": np.full(n, 100.0)}
    )

    sig_up = compute_ema_direction_series(df_up, period=20, tf_minutes=60)
    sig_down = compute_ema_direction_series(df_down, period=20, tf_minutes=60)
    assert sig_up.iloc[-1] == "LONG"
    assert sig_down.iloc[-1] == "SHORT"
