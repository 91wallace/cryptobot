"""Adapters for TA-Lib, VectorBT screening, NautilusTrader event-driven validation & Riskfolio-Lib."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd
import talib
import vectorbt as vbt

from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.currencies import USDT, BTC, Currency
from nautilus_trader.model.data import Bar, BarSpecification, BarType
from nautilus_trader.model.enums import (
    AccountType,
    AggregationSource,
    BarAggregation,
    OmsType,
    OrderSide,
    PriceType,
)
from nautilus_trader.model.identifiers import InstrumentId, Symbol, TraderId, Venue
from nautilus_trader.model.instruments import CryptoPerpetual
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.persistence.wranglers import BarDataWrangler
from nautilus_trader.trading.strategy import Strategy

from research.quant_lab import CAPITAL_INITIAL_USDT
from tools.portfolio import optimize_portfolio


def compute_ema(close: pd.Series, period: int) -> pd.Series:
    arr = talib.EMA(close.to_numpy(dtype=np.float64), timeperiod=int(period))
    return pd.Series(arr, index=close.index, name=f"ema_{period}")


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    arr = talib.ATR(
        df["high"].to_numpy(dtype=np.float64),
        df["low"].to_numpy(dtype=np.float64),
        df["close"].to_numpy(dtype=np.float64),
        timeperiod=int(period),
    )
    return pd.Series(arr, index=df.index, name=f"atr_{period}")


def run_vectorbt_screening(
    df: pd.DataFrame,
    target_leverage_signal: pd.Series,
    timeframe: str,
    *,
    init_cash: float = CAPITAL_INITIAL_USDT,
    fees: float = 0.0008,
    slippage: float = 0.0,
) -> Dict[str, Any]:
    """Run fast VectorBT portfolio screening executing signal[t-1] at open[t]."""
    ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    opens = pd.Series(df["open"].to_numpy(dtype=np.float64), index=ts_idx)
    # Shift causal signal by 1 bar so closed-candle signal[t-1] executes at open[t]
    target_pct = target_leverage_signal.reindex(ts_idx).shift(1).fillna(0.0)

    vbt_freq = {"1h": "1h", "4h": "4h", "1d": "1D"}[timeframe]
    pf = vbt.Portfolio.from_orders(
        close=opens,
        size=target_pct,
        size_type="targetpercent",
        init_cash=float(init_cash),
        fees=float(fees),
        slippage=float(slippage),
        freq=vbt_freq,
    )
    eq = pf.value()
    ret_pct = float(pf.total_return() * 100.0)
    sharpe = float(pf.sharpe_ratio()) if np.isfinite(pf.sharpe_ratio()) else 0.0
    max_dd = float(pf.max_drawdown() * 100.0) if np.isfinite(pf.max_drawdown()) else 0.0
    trades = int(pf.trades.count())
    return {
        "engine": "vectorbt",
        "equity_curve": eq,
        "net_return_pct": round(ret_pct, 4),
        "sharpe": round(sharpe, 4),
        "max_drawdown_pct": round(max_dd, 4),
        "trades": trades,
    }


class _TSMOMNautilusConfig(StrategyConfig, frozen=True):
    instrument_id: InstrumentId
    bar_type: BarType
    lookback: int
    allow_short: bool = True
    notional_fraction: float = 0.95


class _TSMOMNautilusStrategy(Strategy):
    """Causal TSMOM strategy for NautilusTrader event-driven parity verification."""

    def __init__(self, config: _TSMOMNautilusConfig) -> None:
        super().__init__(config)
        self.closes: list[float] = []
        self.current_dir: int = 0
        self.bars_seen: int = 0

    def on_start(self) -> None:
        self.subscribe_bars(self.config.bar_type)

    def on_bar(self, bar: Bar) -> None:
        close_px = float(bar.close)
        self.closes.append(close_px)
        self.bars_seen += 1
        L = self.config.lookback
        if len(self.closes) <= L:
            return

        mom = np.log(close_px / self.closes[-1 - L])
        if mom > 0:
            desired_dir = 1
        elif mom < 0 and self.config.allow_short:
            desired_dir = -1
        else:
            desired_dir = 0

        if desired_dir == self.current_dir:
            return

        inst = self.cache.instrument(self.config.instrument_id)
        acct = self.cache.account_for_venue(self.config.instrument_id.venue)
        if inst is None or acct is None:
            return

        # Close existing position first
        if self.current_dir != 0:
            self.close_all_positions(self.config.instrument_id)

        if desired_dir != 0:
            eq = float(acct.balance_total(USDT).as_double())
            if eq <= 10.0:
                self.current_dir = 0
                return
            target_notional = eq * self.config.notional_fraction
            raw_qty = target_notional / close_px
            qty = inst.make_qty(raw_qty)
            if float(qty) > 0:
                side = OrderSide.BUY if desired_dir > 0 else OrderSide.SELL
                order = self.order_factory.market(
                    instrument_id=self.config.instrument_id,
                    order_side=side,
                    quantity=qty,
                )
                self.submit_order(order)
                self.current_dir = desired_dir
            else:
                self.current_dir = 0
        else:
            self.current_dir = 0


def run_nautilus_tsmom_validation(
    df: pd.DataFrame,
    asset: str,
    timeframe: str,
    lookback: int,
    *,
    allow_short: bool = True,
    init_capital: float = CAPITAL_INITIAL_USDT,
    taker_fee: float = 0.0006,
    maker_fee: float = 0.0002,
) -> Dict[str, Any]:
    """Run an actual event-driven NautilusTrader BacktestEngine simulation on bar data."""
    venue = Venue("KUCOINFUT")
    base_ccy = Currency.from_str(asset)
    inst_id = InstrumentId(Symbol(f"{asset}USDTM"), venue)

    # Set precisions compatible with KuCoin contract scale
    price_prec = 2 if asset in ("BTC", "ETH", "BNB") else 3
    price_inc = "0.01" if price_prec == 2 else "0.001"
    size_prec = 4 if asset == "BTC" else (3 if asset in ("ETH", "BNB") else 2)
    size_inc = "0.0001" if size_prec == 4 else ("0.001" if size_prec == 3 else "0.01")

    instrument = CryptoPerpetual(
        instrument_id=inst_id,
        raw_symbol=Symbol(f"{asset}USDTM"),
        base_currency=base_ccy,
        quote_currency=USDT,
        settlement_currency=USDT,
        is_inverse=False,
        price_precision=price_prec,
        size_precision=size_prec,
        price_increment=Price.from_str(price_inc),
        size_increment=Quantity.from_str(size_inc),
        max_quantity=Quantity.from_str("100000"),
        min_quantity=Quantity.from_str(size_inc),
        maker_fee=Decimal(str(maker_fee)),
        taker_fee=Decimal(str(taker_fee)),
        ts_event=0,
        ts_init=0,
    )

    agg_map = {
        "1h": (1, BarAggregation.HOUR),
        "4h": (4, BarAggregation.HOUR),
        "1d": (1, BarAggregation.DAY),
    }
    step, agg = agg_map[timeframe]
    bar_spec = BarSpecification(step, agg, PriceType.LAST)
    bar_type = BarType(inst_id, bar_spec, AggregationSource.EXTERNAL)

    clean = df[["open", "high", "low", "close", "volume"]].copy()
    clean.index = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    wrangler = BarDataWrangler(bar_type=bar_type, instrument=instrument)
    bars = wrangler.process(clean)

    engine = BacktestEngine(config=BacktestEngineConfig(trader_id=TraderId("QUANTLAB-001")))
    try:
        engine.add_venue(
            venue=venue,
            oms_type=OmsType.NETTING,
            account_type=AccountType.MARGIN,
            starting_balances=[Money(init_capital, USDT)],
            bar_execution=True,
        )
        engine.add_instrument(instrument)
        engine.add_data(bars)

        strat_cfg = _TSMOMNautilusConfig(
            instrument_id=inst_id,
            bar_type=bar_type,
            lookback=int(lookback),
            allow_short=allow_short,
        )
        strategy = _TSMOMNautilusStrategy(config=strat_cfg)
        engine.add_strategy(strategy)
        engine.run()

        acct_report = engine.trader.generate_account_report(venue)
        fills_report = engine.trader.generate_order_fills_report()
        positions_report = engine.trader.generate_positions_report()

        final_eq = float(acct_report["total"].iloc[-1]) if not acct_report.empty and "total" in acct_report.columns else float(init_capital)
        net_ret_pct = (final_eq / init_capital - 1.0) * 100.0
        return {
            "engine": "nautilus_trader",
            "status": "OK",
            "bars": len(bars),
            "orders_filled": int(len(fills_report)),
            "positions_closed": int(len(positions_report)),
            "init_capital": float(init_capital),
            "final_equity": round(final_eq, 4),
            "net_return_pct": round(net_ret_pct, 4),
        }
    finally:
        engine.dispose()


def compute_riskfolio_weights(returns_df: pd.DataFrame, model: str = "HRP") -> Dict[str, float]:
    """Delegate multi-asset risk allocation to tools.portfolio.optimize_portfolio."""
    return optimize_portfolio(returns_df=returns_df, model=model, rm="MV")
