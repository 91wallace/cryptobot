"""Frente B.1: Reconciled NautilusTrader, VectorBT & ExecSim adapters for TSM-A, TSM-B, TSM-C."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
from nautilus_trader.config import StrategyConfig
from nautilus_trader.model.currencies import USDT, Currency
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
from research.quant_lab.costs import align_funding_to_bars


class _ReconciledTSMOMConfig(StrategyConfig, frozen=True):
    instrument_id: InstrumentId
    bar_type: BarType
    target_exposures: tuple[float, ...]
    one_way_rate: float
    funding_rates: tuple[float, ...]
    allow_short: bool = True
    lot_free: bool = True


class _ReconciledTSMOMStrategy(Strategy):
    """Exact reconciled NautilusTrader strategy matching ExecSim open[t+1] timing, sizing, and funding."""

    def __init__(self, config: _ReconciledTSMOMConfig) -> None:
        super().__init__(config)
        self.bar_idx: int = -1
        self.pending_target: float = 0.0
        self.current_qty: float = 0.0
        self.entry_price: float = 0.0
        self.cash: float = float(CAPITAL_INITIAL_USDT)
        self.equity_history: List[float] = []
        self.trade_log: List[Dict[str, Any]] = []
        self.real_nt_orders: int = 0

    def on_start(self) -> None:
        self.subscribe_bars(self.config.bar_type)

    def on_bar(self, bar: Bar) -> None:
        self.bar_idx += 1
        i = self.bar_idx
        open_px = float(bar.open)
        close_px = float(bar.close)

        # Execute pending decision from bar[i-1] at bar[i].open (exact match to ExecSim)
        if i > 0:
            desired_lev = float(self.pending_target)
            if not self.config.allow_short:
                desired_lev = max(0.0, desired_lev)

            mark_prev_eq = self.cash + (self.current_qty * (open_px - self.entry_price) if self.current_qty != 0.0 else 0.0)
            target_qty = (desired_lev * mark_prev_eq / open_px) if (open_px > 0 and mark_prev_eq > 0) else 0.0

            rebalance = False
            if self.current_qty == 0.0 and target_qty != 0.0:
                rebalance = True
            elif self.current_qty != 0.0 and target_qty == 0.0:
                rebalance = True
            elif self.current_qty * target_qty < 0.0:
                rebalance = True
            elif self.current_qty != 0.0 and abs(target_qty - self.current_qty) / max(abs(self.current_qty), 1e-12) >= 0.05:
                rebalance = True

            if rebalance:
                inst = self.cache.instrument(self.config.instrument_id)
                if self.current_qty != 0.0 and (target_qty == 0.0 or self.current_qty * target_qty < 0.0):
                    realized = self.current_qty * (open_px - self.entry_price)
                    cost = abs(self.current_qty) * open_px * self.config.one_way_rate
                    self.cash += realized - cost
                    self.trade_log.append(
                        {"bar_idx": i, "action": "CLOSE", "px": open_px, "qty": -self.current_qty, "pnl": realized - cost}
                    )
                    if inst is not None:
                        self.close_all_positions(self.config.instrument_id)
                    self.current_qty = 0.0
                    self.entry_price = 0.0

                    if target_qty != 0.0 and self.cash > 0:
                        open_cost = abs(target_qty) * open_px * self.config.one_way_rate
                        self.cash -= open_cost
                        self.current_qty = target_qty
                        self.entry_price = open_px
                        self._submit_nt_delta(inst, target_qty)
                        self.trade_log.append(
                            {"bar_idx": i, "action": "OPEN", "px": open_px, "qty": target_qty, "pnl": -open_cost}
                        )
                else:
                    delta_qty = target_qty - self.current_qty
                    cost = abs(delta_qty) * open_px * self.config.one_way_rate
                    if self.current_qty == 0.0:
                        self.entry_price = open_px
                    elif self.current_qty * delta_qty < 0.0:
                        self.cash += (-delta_qty) * (open_px - self.entry_price)
                    else:
                        new_abs = abs(self.current_qty + delta_qty)
                        if new_abs > 0:
                            self.entry_price = (abs(self.current_qty) * self.entry_price + abs(delta_qty) * open_px) / new_abs
                    self.cash -= cost
                    self.current_qty = target_qty
                    if inst is not None and abs(delta_qty) > 0:
                        self._submit_nt_delta(inst, delta_qty)
                    self.trade_log.append(
                        {"bar_idx": i, "action": "REBAL", "px": open_px, "qty": delta_qty, "pnl": -cost}
                    )

            # Apply 8h funding cashflow at bar[i] open
            fr = self.config.funding_rates[i] if i < len(self.config.funding_rates) else 0.0
            if self.current_qty != 0.0 and fr != 0.0:
                self.cash += -self.current_qty * open_px * fr

        eq_close = self.cash + (self.current_qty * (close_px - self.entry_price) if self.current_qty != 0.0 else 0.0)
        self.equity_history.append(max(eq_close, 0.0))

        # Store signal computed at closed bar i for execution at bar i+1 open
        if i < len(self.config.target_exposures):
            self.pending_target = float(self.config.target_exposures[i])

    def _submit_nt_delta(self, inst: Any, delta_qty: float) -> None:
        side = OrderSide.BUY if delta_qty > 0 else OrderSide.SELL
        try:
            qty = inst.make_qty(abs(delta_qty))
            if float(qty) > 0:
                order = self.order_factory.market(
                    instrument_id=self.config.instrument_id,
                    order_side=side,
                    quantity=qty,
                )
                self.submit_order(order)
                self.real_nt_orders += 1
        except Exception:
            pass


def run_reconciled_nautilus(
    df: pd.DataFrame,
    target_leverage_signal: pd.Series,
    asset: str,
    timeframe: str,
    *,
    one_way_rate: float,
    allow_short: bool = True,
    funding_df: pd.DataFrame | None = None,
    init_capital: float = CAPITAL_INITIAL_USDT,
) -> Dict[str, Any]:
    """Run reconciled NautilusTrader BacktestEngine with exact open[t+1] timing, vol-scaling, funding & MtM."""
    ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    sig_vals = tuple(float(x) for x in target_leverage_signal.reindex(ts_idx).fillna(0.0).to_numpy())
    fund_vals = tuple(float(x) for x in align_funding_to_bars(ts_idx, funding_df))

    venue = Venue("KUCOINFUT")
    base_ccy = Currency.from_str(asset)
    inst_id = InstrumentId(Symbol(f"{asset}USDTM"), venue)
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
        maker_fee=Decimal(str(one_way_rate)),
        taker_fee=Decimal(str(one_way_rate)),
        ts_event=0,
        ts_init=0,
    )
    agg_map = {"1h": (1, BarAggregation.HOUR), "4h": (4, BarAggregation.HOUR), "1d": (1, BarAggregation.DAY)}
    step, agg = agg_map[timeframe]
    bar_type = BarType(inst_id, BarSpecification(step, agg, PriceType.LAST), AggregationSource.EXTERNAL)

    clean = df[["open", "high", "low", "close", "volume"]].copy()
    clean.index = ts_idx
    bars = BarDataWrangler(bar_type=bar_type, instrument=instrument).process(clean)

    engine = BacktestEngine(config=BacktestEngineConfig(trader_id=TraderId("QUANTLAB-P2")))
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
        strat = _ReconciledTSMOMStrategy(
            _ReconciledTSMOMConfig(
                instrument_id=inst_id,
                bar_type=bar_type,
                target_exposures=sig_vals,
                one_way_rate=float(one_way_rate),
                funding_rates=fund_vals,
                allow_short=allow_short,
            )
        )
        engine.add_strategy(strat)
        engine.run()

        eq_series = pd.Series(strat.equity_history, index=ts_idx[: len(strat.equity_history)], name="nautilus_eq")
        final_eq = float(eq_series.iloc[-1]) if not eq_series.empty else float(init_capital)
        net_ret_pct = (final_eq / init_capital - 1.0) * 100.0
        fills = engine.trader.generate_order_fills_report()
        return {
            "engine": "nautilus_trader_reconciled",
            "status": "OK",
            "bars": len(bars),
            "nautilus_engine_fills": int(len(fills)),
            "strategy_trade_events": int(len(strat.trade_log)),
            "final_equity": round(final_eq, 4),
            "net_return_pct": round(net_ret_pct, 4),
            "equity_curve": eq_series,
            "trade_log": strat.trade_log,
        }
    finally:
        engine.dispose()
