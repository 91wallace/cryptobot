"""Multi-alternative HFT viability suite on real 2-minute KuCoin Futures capture."""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import polars as pl
from numba import njit

from hftbacktest import (
    BUY,
    GTX,
    LIMIT,
    BacktestAsset,
    HashMapMarketDepthBacktest,
    Recorder,
    SELL,
)
from hftbacktest.order import IOC

from nautilus_trader.backtest.engine import BacktestEngine
from nautilus_trader.backtest.models import LatencyModel, MakerTakerFeeModel
from nautilus_trader.config import BacktestEngineConfig, LoggingConfig, StrategyConfig
from nautilus_trader.model.currencies import USDT, Currency
from nautilus_trader.model.data import QuoteTick, TradeTick
from nautilus_trader.model.enums import (
    AccountType,
    AggressorSide,
    BookType,
    OmsType,
    OrderSide,
    TimeInForce,
)
from nautilus_trader.model.identifiers import InstrumentId, Symbol, TradeId, TraderId, Venue
from nautilus_trader.model.instruments import CryptoPerpetual
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.trading.strategy import Strategy

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

warnings.filterwarnings("ignore", category=RuntimeWarning)

INITIAL_CAPITAL = 1000.0
ORDER_CONTRACTS = 14.0      # 14 contracts * 0.1 = 1.4 SOL (~$100 notional at ~$71)
MAX_POS_CONTRACTS = 70.0    # 70 contracts * 0.1 = 7.0 SOL (~$500 max inventory)


def build_hft_asset(
    snapshot_path: Path,
    stream_path: Path,
    tick_size: float,
    lot_size: float,
    contract_size: float,
    rtt_ms: float,
    maker_fee: float,
    taker_fee: float,
) -> BacktestAsset:
    """Create a configured HftBacktest BacktestAsset with latency and KuCoin fee model."""
    half_lat_ns = int((rtt_ms / 2.0) * 1_000_000)
    return (
        BacktestAsset()
        .data([str(stream_path)])
        .initial_snapshot(str(snapshot_path))
        .linear_asset(contract_size)
        .constant_order_latency(half_lat_ns, half_lat_ns)
        .power_prob_queue_model(2.0)
        .no_partial_fill_exchange()
        .trading_value_fee_model(maker_fee, taker_fee)
        .tick_size(tick_size)
        .lot_size(lot_size)
    )


@njit
def _sync_mm_orders(
    hbt: HashMapMarketDepthBacktest,
    asset_no: int,
    next_order_id: np.uint64,
    quote_bid: bool,
    quote_ask: bool,
    bid_tick: int,
    ask_tick: int,
    order_qty: float,
    tick_size: float,
    buy_limit_exceeded: bool,
    sell_limit_exceeded: bool,
) -> np.uint64:
    """Maintain at most one resting post-only bid and ask without order_id collisions."""
    hbt.clear_inactive_orders(asset_no)

    keep_bid = False
    keep_ask = False
    bid_busy = False
    ask_busy = False

    orders = hbt.orders(asset_no)
    order_values = orders.values()
    while order_values.has_next():
        order = order_values.get()
        if order.side == BUY:
            if quote_bid and (not buy_limit_exceeded) and (order.price_tick == bid_tick) and (not keep_bid):
                keep_bid = True
            else:
                if order.cancellable:
                    hbt.cancel(asset_no, order.order_id, False)
                else:
                    bid_busy = True
        elif order.side == SELL:
            if quote_ask and (not sell_limit_exceeded) and (order.price_tick == ask_tick) and (not keep_ask):
                keep_ask = True
            else:
                if order.cancellable:
                    hbt.cancel(asset_no, order.order_id, False)
                else:
                    ask_busy = True

    if quote_bid and (not buy_limit_exceeded) and (not keep_bid) and (not bid_busy):
        next_order_id += np.uint64(1)
        hbt.submit_buy_order(
            asset_no,
            next_order_id,
            bid_tick * tick_size,
            order_qty,
            GTX,
            LIMIT,
            False,
        )

    if quote_ask and (not sell_limit_exceeded) and (not keep_ask) and (not ask_busy):
        next_order_id += np.uint64(1)
        hbt.submit_sell_order(
            asset_no,
            next_order_id,
            ask_tick * tick_size,
            order_qty,
            GTX,
            LIMIT,
            False,
        )

    return next_order_id


@njit
def run_mm_strategy(
    hbt: HashMapMarketDepthBacktest,
    recorder,
    half_spread_bps: float,
    half_spread_ticks_min: float,
    skew_ticks: float,
    obi_alpha_ticks: float,
    obi_gate: float,
    order_qty: float,
    max_pos_qty: float,
    tick_size: float,
) -> bool:
    """Parameterized GTX post-only market maker (covers Tight MM, Wide MM, and OBI Maker)."""
    asset_no = 0
    next_order_id = np.uint64(100)

    while hbt.elapse(100_000_000) == 0:
        depth = hbt.depth(asset_no)
        best_bid = depth.best_bid
        best_ask = depth.best_ask

        if best_bid <= 0.0 or best_ask <= 0.0 or best_bid >= best_ask:
            continue

        mid = 0.5 * (best_bid + best_ask)
        pos = hbt.position(asset_no)

        obi = 0.0
        if obi_alpha_ticks != 0.0 or obi_gate < 1.0:
            bid_vol = 0.0
            ask_vol = 0.0
            for k in range(5):
                bid_vol += depth.bid_qty_at_tick(depth.best_bid_tick - k)
                ask_vol += depth.ask_qty_at_tick(depth.best_ask_tick + k)
            tot_vol = bid_vol + ask_vol
            if tot_vol > 0.0:
                obi = (bid_vol - ask_vol) / tot_vol

        fair = mid + (obi_alpha_ticks * tick_size * obi) - (skew_ticks * tick_size * (pos / max_pos_qty))
        half_spread = max(half_spread_ticks_min * tick_size, mid * (half_spread_bps / 10000.0))

        raw_bid = fair - half_spread
        raw_ask = fair + half_spread

        if half_spread_bps <= 0.0:
            bid_tick = min(int(np.floor(raw_bid / tick_size)), depth.best_bid_tick)
            ask_tick = max(int(np.ceil(raw_ask / tick_size)), depth.best_ask_tick)
        else:
            bid_tick = min(int(np.round(raw_bid / tick_size)), depth.best_bid_tick)
            ask_tick = max(int(np.round(raw_ask / tick_size)), depth.best_ask_tick)

        if bid_tick >= depth.best_ask_tick:
            bid_tick = depth.best_ask_tick - 1
        if ask_tick <= depth.best_bid_tick:
            ask_tick = depth.best_bid_tick + 1
        if bid_tick >= ask_tick:
            bid_tick = depth.best_bid_tick
            ask_tick = depth.best_ask_tick

        buy_limit_exceeded = pos >= max_pos_qty
        sell_limit_exceeded = pos <= -max_pos_qty
        quote_bid = obi > -obi_gate
        quote_ask = obi < obi_gate

        next_order_id = _sync_mm_orders(
            hbt,
            asset_no,
            next_order_id,
            quote_bid,
            quote_ask,
            bid_tick,
            ask_tick,
            order_qty,
            tick_size,
            buy_limit_exceeded,
            sell_limit_exceeded,
        )
        recorder.record(hbt)

    return True


@njit
def run_obi_taker(
    hbt: HashMapMarketDepthBacktest,
    recorder,
    order_qty: float,
    tick_size: float,
    lot_size: float,
) -> bool:
    """Aggressive IOC Limit Taker triggered by Top-5 OBI + 1s micro-momentum."""
    asset_no = 0
    next_order_id = np.uint64(100000)

    mid_buf = np.zeros(10, dtype=np.float64)
    buf_count = 0
    step = 0
    entry_px = 0.0
    entry_step = 0
    last_exit_step = -10

    while hbt.elapse(100_000_000) == 0:
        hbt.clear_inactive_orders(asset_no)
        depth = hbt.depth(asset_no)
        best_bid = depth.best_bid
        best_ask = depth.best_ask
        if best_bid <= 0.0 or best_ask <= 0.0 or best_bid >= best_ask:
            continue

        mid = 0.5 * (best_bid + best_ask)
        mid_1s_ago = mid_buf[step % 10]
        mid_buf[step % 10] = mid
        buf_count += 1

        # Wait if any IOC order is still in flight
        has_inflight = hbt.orders(asset_no).values().has_next()
        pos = hbt.position(asset_no)

        if not has_inflight:
            if abs(pos) < 0.5 * lot_size:
                if buf_count > 10 and (step - last_exit_step) >= 5:
                    bid_vol = 0.0
                    ask_vol = 0.0
                    for k in range(5):
                        bid_vol += depth.bid_qty_at_tick(depth.best_bid_tick - k)
                        ask_vol += depth.ask_qty_at_tick(depth.best_ask_tick + k)
                    tot_vol = bid_vol + ask_vol
                    obi = (bid_vol - ask_vol) / tot_vol if tot_vol > 0.0 else 0.0

                    if obi > 0.55 and mid > mid_1s_ago:
                        next_order_id += np.uint64(1)
                        px = best_ask + 2.0 * tick_size
                        hbt.submit_buy_order(asset_no, next_order_id, px, order_qty, IOC, LIMIT, False)
                        entry_px = best_ask
                        entry_step = step
                    elif obi < -0.55 and mid < mid_1s_ago:
                        next_order_id += np.uint64(1)
                        px = best_bid - 2.0 * tick_size
                        hbt.submit_sell_order(asset_no, next_order_id, px, order_qty, IOC, LIMIT, False)
                        entry_px = best_bid
                        entry_step = step
            else:
                exit_now = False
                if pos > 0.0 and entry_px > 0.0:
                    ret_bps = (best_bid - entry_px) / entry_px * 10000.0
                    if ret_bps >= 8.0 or ret_bps <= -6.0 or (step - entry_step) >= 150:
                        next_order_id += np.uint64(1)
                        px = best_bid - 2.0 * tick_size
                        hbt.submit_sell_order(asset_no, next_order_id, px, abs(pos), IOC, LIMIT, False)
                        exit_now = True
                elif pos < 0.0 and entry_px > 0.0:
                    ret_bps = (entry_px - best_ask) / entry_px * 10000.0
                    if ret_bps >= 8.0 or ret_bps <= -6.0 or (step - entry_step) >= 150:
                        next_order_id += np.uint64(1)
                        px = best_ask + 2.0 * tick_size
                        hbt.submit_buy_order(asset_no, next_order_id, px, abs(pos), IOC, LIMIT, False)
                        exit_now = True
                if exit_now:
                    last_exit_step = step

        recorder.record(hbt)
        step += 1

    return True


def extract_hft_metrics(
    rec: np.ndarray,
    contract_size: float,
    initial_capital: float = INITIAL_CAPITAL,
) -> Dict[str, Any]:
    """Compute exact 2-minute PnL, fee drag, drawdown, volume, and inventory from Recorder."""
    mask = np.isfinite(rec["price"]) & (rec["price"] > 0.0)
    valid = rec[mask]
    if len(valid) == 0:
        return {
            "gross_pnl": 0.0,
            "fees_paid": 0.0,
            "net_pnl": 0.0,
            "net_ret_pct": 0.0,
            "max_dd_usdt": 0.0,
            "num_trades": 0,
            "volume_usdt": 0.0,
            "bps_per_dollar": 0.0,
            "final_pos_contracts": 0.0,
            "max_pos_usdt": 0.0,
        }

    equity_wo_fee = valid["balance"] + valid["position"] * valid["price"] * contract_size
    equity_net = equity_wo_fee - valid["fee"]

    eq_curve = np.concatenate(([0.0], equity_net))
    peaks = np.maximum.accumulate(eq_curve)
    max_dd = float(np.max(peaks - eq_curve))

    gross_pnl = float(equity_wo_fee[-1])
    fees_paid = float(valid["fee"][-1])
    net_pnl = float(equity_net[-1])
    volume_usdt = float(valid["trading_value"][-1])
    num_trades = int(valid["num_trades"][-1])
    final_pos = float(valid["position"][-1])
    max_pos_usdt = float(np.max(np.abs(valid["position"]) * valid["price"] * contract_size))
    bps_per_dollar = (net_pnl / volume_usdt * 10000.0) if volume_usdt > 0.0 else 0.0

    return {
        "gross_pnl": round(gross_pnl, 4),
        "fees_paid": round(fees_paid, 4),
        "net_pnl": round(net_pnl, 4),
        "net_ret_pct": round((net_pnl / initial_capital) * 100.0, 4),
        "max_dd_usdt": round(max_dd, 4),
        "num_trades": num_trades,
        "volume_usdt": round(volume_usdt, 2),
        "bps_per_dollar": round(bps_per_dollar, 3),
        "final_pos_contracts": round(final_pos, 2),
        "max_pos_usdt": round(max_pos_usdt, 2),
    }


def run_single_hft(
    name: str,
    strategy_kind: str,
    snapshot_path: Path,
    stream_path: Path,
    specs: Dict[str, Any],
    rtt_ms: float,
    maker_fee: float,
    taker_fee: float,
    mm_params: Tuple[float, float, float, float, float] | None = None,
) -> Dict[str, Any]:
    """Run one HftBacktest scenario and return standardized metrics."""
    tick_size = float(specs["tickSize"])
    lot_size = float(specs["lotSize"])
    contract_size = float(specs["multiplier"])

    asset = build_hft_asset(
        snapshot_path=snapshot_path,
        stream_path=stream_path,
        tick_size=tick_size,
        lot_size=lot_size,
        contract_size=contract_size,
        rtt_ms=rtt_ms,
        maker_fee=maker_fee,
        taker_fee=taker_fee,
    )
    hbt = HashMapMarketDepthBacktest([asset])
    recorder = Recorder(1, 20_000)

    if strategy_kind == "mm":
        assert mm_params is not None
        hs_bps, hs_ticks_min, skew_t, obi_a, obi_g = mm_params
        run_mm_strategy(
            hbt,
            recorder.recorder,
            hs_bps,
            hs_ticks_min,
            skew_t,
            obi_a,
            obi_g,
            ORDER_CONTRACTS,
            MAX_POS_CONTRACTS,
            tick_size,
        )
    elif strategy_kind == "taker":
        run_obi_taker(hbt, recorder.recorder, ORDER_CONTRACTS, tick_size, lot_size)
    else:
        raise ValueError(f"Unknown strategy_kind: {strategy_kind}")

    metrics = extract_hft_metrics(recorder.get(0), contract_size=contract_size)
    hbt.close()
    metrics["engine"] = "HftBacktest"
    metrics["strategy"] = name
    metrics["rtt_ms"] = rtt_ms
    metrics["maker_fee_bps"] = round(maker_fee * 10000.0, 2)
    metrics["taker_fee_bps"] = round(taker_fee * 10000.0, 2)
    return metrics


# ---------------------------------------------------------------------------
# NautilusTrader Strategies & Runner
# ---------------------------------------------------------------------------


class NautilusMMConfig(StrategyConfig, frozen=True):
    instrument_id: str
    order_qty_sol: float = 1.4
    max_pos_sol: float = 7.0
    skew_ticks: float = 2.0
    tick_size: float = 0.001
    throttle_ns: int = 100_000_000


class NautilusTightMMStrategy(Strategy):
    """Post-only BBO market maker on NautilusTrader QuoteTicks."""

    def __init__(self, config: NautilusMMConfig):
        super().__init__(config)
        self.instrument_id = InstrumentId.from_str(config.instrument_id)
        self.last_eval_ns = 0

    def on_start(self) -> None:
        self.subscribe_quote_ticks(self.instrument_id)

    def on_quote_tick(self, tick: QuoteTick) -> None:
        if tick.ts_event - self.last_eval_ns < self.config.throttle_ns:
            return
        self.last_eval_ns = tick.ts_event

        bid = tick.bid_price.as_double()
        ask = tick.ask_price.as_double()
        if bid <= 0.0 or ask <= bid:
            return

        # Skip cycle if any order is still inflight
        if self.cache.orders_inflight(instrument_id=self.instrument_id):
            return

        net_pos = float(self.portfolio.net_position(self.instrument_id))
        mid = 0.5 * (bid + ask)
        ts = self.config.tick_size
        skew = self.config.skew_ticks * ts * (net_pos / self.config.max_pos_sol)
        fair = mid - skew

        target_bid = min(round(np.floor((fair - ts) / ts) * ts, 3), bid)
        target_ask = max(round(np.ceil((fair + ts) / ts) * ts, 3), ask)
        if target_bid >= ask:
            target_bid = round(ask - ts, 3)
        if target_ask <= bid:
            target_ask = round(bid + ts, 3)

        buy_ok = net_pos < self.config.max_pos_sol
        sell_ok = net_pos > -self.config.max_pos_sol

        open_orders = self.cache.orders_open(instrument_id=self.instrument_id)
        keep_bid = False
        keep_ask = False
        for order in open_orders:
            opx = order.price.as_double()
            if order.side == OrderSide.BUY:
                if buy_ok and abs(opx - target_bid) < 1e-6 and not keep_bid:
                    keep_bid = True
                else:
                    self.cancel_order(order)
            elif order.side == OrderSide.SELL:
                if sell_ok and abs(opx - target_ask) < 1e-6 and not keep_ask:
                    keep_ask = True
                else:
                    self.cancel_order(order)

        qty = Quantity.from_str(f"{self.config.order_qty_sol:.1f}")
        if buy_ok and not keep_bid:
            order = self.order_factory.limit(
                instrument_id=self.instrument_id,
                order_side=OrderSide.BUY,
                quantity=qty,
                price=Price.from_str(f"{target_bid:.3f}"),
                time_in_force=TimeInForce.GTC,
                post_only=True,
            )
            self.submit_order(order)

        if sell_ok and not keep_ask:
            order = self.order_factory.limit(
                instrument_id=self.instrument_id,
                order_side=OrderSide.SELL,
                quantity=qty,
                price=Price.from_str(f"{target_ask:.3f}"),
                time_in_force=TimeInForce.GTC,
                post_only=True,
            )
            self.submit_order(order)


class NautilusMicroTakerConfig(StrategyConfig, frozen=True):
    instrument_id: str
    order_qty_sol: float = 1.4
    tp_bps: float = 8.0
    sl_bps: float = 6.0
    max_hold_ns: int = 15_000_000_000


class NautilusMicroTakerStrategy(Strategy):
    """Market-order scalper driven by rolling 1s TradeTick buyer/seller flow imbalance."""

    def __init__(self, config: NautilusMicroTakerConfig):
        super().__init__(config)
        self.instrument_id = InstrumentId.from_str(config.instrument_id)
        self.trade_window: List[Tuple[int, float, float]] = []
        self.last_bid = 0.0
        self.last_ask = 0.0
        self.entry_px = 0.0
        self.entry_ns = 0
        self.last_exit_ns = 0

    def on_start(self) -> None:
        self.subscribe_quote_ticks(self.instrument_id)
        self.subscribe_trade_ticks(self.instrument_id)

    def on_trade_tick(self, tick: TradeTick) -> None:
        signed = 1.0 if tick.aggressor_side == AggressorSide.BUYER else -1.0
        vol = tick.size.as_double()
        self.trade_window.append((tick.ts_event, signed * vol, vol))
        cutoff = tick.ts_event - 1_000_000_000
        while self.trade_window and self.trade_window[0][0] < cutoff:
            self.trade_window.pop(0)

    def on_quote_tick(self, tick: QuoteTick) -> None:
        self.last_bid = tick.bid_price.as_double()
        self.last_ask = tick.ask_price.as_double()
        if self.last_bid <= 0.0 or self.last_ask <= self.last_bid:
            return

        if self.cache.orders_inflight(instrument_id=self.instrument_id):
            return

        net_pos = float(self.portfolio.net_position(self.instrument_id))
        now_ns = tick.ts_event

        if abs(net_pos) < 0.05:
            if (now_ns - self.last_exit_ns) < 500_000_000 or len(self.trade_window) < 3:
                return
            tot_vol = sum(item[2] for item in self.trade_window)
            if tot_vol <= 0.0:
                return
            flow_imb = sum(item[1] for item in self.trade_window) / tot_vol
            qty = Quantity.from_str(f"{self.config.order_qty_sol:.1f}")
            if flow_imb > 0.65:
                order = self.order_factory.market(
                    instrument_id=self.instrument_id,
                    order_side=OrderSide.BUY,
                    quantity=qty,
                )
                self.submit_order(order)
                self.entry_px = self.last_ask
                self.entry_ns = now_ns
            elif flow_imb < -0.65:
                order = self.order_factory.market(
                    instrument_id=self.instrument_id,
                    order_side=OrderSide.SELL,
                    quantity=qty,
                )
                self.submit_order(order)
                self.entry_px = self.last_bid
                self.entry_ns = now_ns
        else:
            if self.entry_px <= 0.0:
                return
            if net_pos > 0.0:
                ret_bps = (self.last_bid - self.entry_px) / self.entry_px * 10000.0
                exit_side = OrderSide.SELL
            else:
                ret_bps = (self.entry_px - self.last_ask) / self.entry_px * 10000.0
                exit_side = OrderSide.BUY

            if ret_bps >= self.config.tp_bps or ret_bps <= -self.config.sl_bps or (now_ns - self.entry_ns) >= self.config.max_hold_ns:
                qty = Quantity.from_str(f"{abs(net_pos):.1f}")
                order = self.order_factory.market(
                    instrument_id=self.instrument_id,
                    order_side=exit_side,
                    quantity=qty,
                )
                self.submit_order(order)
                self.last_exit_ns = now_ns


def _parse_money(val: Any) -> float:
    if hasattr(val, "as_double"):
        return float(val.as_double())
    s = str(val).replace("USDT", "").replace(",", "").strip()
    if not s or s == "None":
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def build_nautilus_ticks(
    bbo_df: pl.DataFrame,
    trades_df: pl.DataFrame,
    instrument: CryptoPerpetual,
    multiplier: float,
) -> List[Any]:
    """Convert captured BBO + Trades Polars DataFrames into sorted Nautilus ticks."""
    ticks: List[Any] = []
    inst_id = instrument.id

    for ts_ns, bid_px, bid_qty, ask_px, ask_qty in bbo_df.iter_rows():
        b_sol = max(0.1, round(float(bid_qty) * multiplier, 1))
        a_sol = max(0.1, round(float(ask_qty) * multiplier, 1))
        ticks.append(
            QuoteTick(
                instrument_id=inst_id,
                bid_price=Price.from_str(f"{float(bid_px):.3f}"),
                ask_price=Price.from_str(f"{float(ask_px):.3f}"),
                bid_size=Quantity.from_str(f"{b_sol:.1f}"),
                ask_size=Quantity.from_str(f"{a_sol:.1f}"),
                ts_event=int(ts_ns),
                ts_init=int(ts_ns),
            )
        )

    for idx, (ts_ns, side, px, qty) in enumerate(trades_df.iter_rows()):
        t_sol = max(0.1, round(float(qty) * multiplier, 1))
        aggr = AggressorSide.BUYER if str(side).lower() == "buy" else AggressorSide.SELLER
        ticks.append(
            TradeTick(
                instrument_id=inst_id,
                price=Price.from_str(f"{float(px):.3f}"),
                size=Quantity.from_str(f"{t_sol:.1f}"),
                aggressor_side=aggr,
                trade_id=TradeId(f"T{idx}"),
                ts_event=int(ts_ns),
                ts_init=int(ts_ns),
            )
        )

    ticks.sort(key=lambda t: (t.ts_init, 0 if isinstance(t, QuoteTick) else 1))
    return ticks


def run_single_nautilus(
    name: str,
    strategy_cls: type,
    ticks: List[Any],
    instrument: CryptoPerpetual,
    specs: Dict[str, Any],
    rtt_ms: float,
    last_mid: float,
) -> Dict[str, Any]:
    """Run one NautilusTrader tick-by-tick backtest and extract comparable metrics."""
    venue = Venue("KUCOIN")
    half_lat_ns = int((rtt_ms / 2.0) * 1_000_000)

    engine = BacktestEngine(
        BacktestEngineConfig(
            trader_id=TraderId(f"HFT-{name.replace(' ', '')[:10]}"),
            logging=LoggingConfig(log_level="ERROR"),
        )
    )
    engine.add_venue(
        venue=venue,
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        starting_balances=[Money(INITIAL_CAPITAL, USDT)],
        base_currency=USDT,
        default_leverage=Decimal(5),
        fee_model=MakerTakerFeeModel(),
        latency_model=LatencyModel(base_latency_nanos=half_lat_ns),
        book_type=BookType.L1_MBP,
        trade_execution=True,
        liquidity_consumption=True,
        queue_position=True,
    )
    engine.add_instrument(instrument)
    engine.add_data(ticks)

    if strategy_cls is NautilusTightMMStrategy:
        strat = strategy_cls(
            NautilusMMConfig(
                instrument_id=str(instrument.id),
                tick_size=float(specs["tickSize"]),
            )
        )
    else:
        strat = strategy_cls(
            NautilusMicroTakerConfig(instrument_id=str(instrument.id))
        )

    engine.add_strategy(strat)
    engine.run()

    acct_df = engine.trader.generate_account_report(venue)
    fills_df = engine.trader.generate_order_fills_report()
    pos_df = engine.trader.generate_positions_report()

    totals = acct_df["total"].astype(float).values if not acct_df.empty else np.array([INITIAL_CAPITAL])
    realized_net = float(totals[-1]) - INITIAL_CAPITAL
    unrealized = float(engine.portfolio.unrealized_pnl(instrument.id).as_double()) if engine.portfolio.unrealized_pnl(instrument.id) is not None else 0.0
    net_pos_sol = float(engine.portfolio.net_position(instrument.id))
    net_pnl = realized_net + unrealized

    peaks = np.maximum.accumulate(totals)
    max_dd = float(np.max(peaks - totals)) if len(totals) > 0 else 0.0

    # Extract commissions & traded notional from fills report
    fees_paid = 0.0
    volume_usdt = 0.0
    num_trades = int(len(fills_df))
    if not fills_df.empty:
        if "commissions" in fills_df.columns:
            for c in fills_df["commissions"]:
                if isinstance(c, list):
                    fees_paid += sum(_parse_money(x) for x in c)
                else:
                    fees_paid += _parse_money(c)
        if "avg_px" in fills_df.columns and "filled_qty" in fills_df.columns:
            px_s = fills_df["avg_px"].astype(float)
            qty_s = fills_df["filled_qty"].astype(float)
            volume_usdt = float((px_s * qty_s).sum())

    if fees_paid == 0.0 and not pos_df.empty and "commissions" in pos_df.columns:
        for c in pos_df["commissions"]:
            fees_paid += _parse_money(c)

    gross_pnl = net_pnl + fees_paid
    bps_per_dollar = (net_pnl / volume_usdt * 10000.0) if volume_usdt > 0.0 else 0.0

    engine.dispose()

    return {
        "engine": "NautilusTrader",
        "strategy": name,
        "rtt_ms": rtt_ms,
        "maker_fee_bps": round(float(specs["makerFeeRate"]) * 10000.0, 2),
        "taker_fee_bps": round(float(specs["takerFeeRate"]) * 10000.0, 2),
        "gross_pnl": round(gross_pnl, 4),
        "fees_paid": round(fees_paid, 4),
        "net_pnl": round(net_pnl, 4),
        "net_ret_pct": round((net_pnl / INITIAL_CAPITAL) * 100.0, 4),
        "max_dd_usdt": round(max_dd, 4),
        "num_trades": num_trades,
        "volume_usdt": round(volume_usdt, 2),
        "bps_per_dollar": round(bps_per_dollar, 3),
        "final_pos_contracts": round(net_pos_sol / float(specs["multiplier"]), 2),
        "max_pos_usdt": round(abs(net_pos_sol) * last_mid, 2),
    }


def _print_table(title: str, rows: List[Dict[str, Any]], extra_cols: List[str] | None = None) -> None:
    print(f"\n=== {title} ===")
    cols = ["engine", "strategy", "rtt_ms"]
    if extra_cols:
        cols.extend(extra_cols)
    cols.extend([
        "num_trades",
        "volume_usdt",
        "gross_pnl",
        "fees_paid",
        "net_pnl",
        "bps_per_dollar",
        "max_dd_usdt",
        "final_pos_contracts",
    ])
    df = pl.DataFrame(rows).select(cols)
    with pl.Config(tbl_rows=50, tbl_cols=20, tbl_width_chars=180):
        print(df)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run KuCoin HFT viability backtests (HftBacktest + NautilusTrader).")
    parser.add_argument("--data-dir", default="data/hft_capture")
    args = parser.parse_args()

    data_dir = Path(args.data_dir)
    meta = json.loads((data_dir / "metadata.json").read_text(encoding="utf-8"))
    specs = meta["contract"]
    micro = meta["microstructure"]
    lat = meta["latency"]
    counts = meta["counts"]
    vol = meta["volume"]

    snap_path = Path(meta["files"]["snapshot_npz"])
    stream_path = Path(meta["files"]["stream_npz"])
    bbo_df = pl.read_parquet(meta["files"]["bbo_parquet"])
    trades_df = pl.read_parquet(meta["files"]["trades_parquet"])

    mid_open = float(micro["mid_price"]["open"])
    spread_med_bps = float(micro["spread_bps"]["median"])
    spread_med_ticks = float(micro["spread_ticks"]["median"])
    maker_rt_bps = float(specs["makerFeeRate"]) * 2.0 * 10000.0
    mixed_rt_bps = (float(specs["makerFeeRate"]) + float(specs["takerFeeRate"])) * 10000.0
    taker_rt_bps = float(specs["takerFeeRate"]) * 2.0 * 10000.0
    maker_rt_ticks = round((maker_rt_bps / 10000.0) * mid_open / float(specs["tickSize"]), 1)
    fee_to_spread_ratio = maker_rt_bps / spread_med_bps if spread_med_bps > 0 else float("inf")

    print("=" * 96)
    print(" DIAGNOSTICO DE MICROESTRUTURA & BREAKEVEN — KUCOIN FUTURES (SOLUSDTM, 2 MINUTOS)")
    print("=" * 96)
    print(
        f"Janela util         : {meta['stream_duration_s']:.2f}s | "
        f"L2={counts['filtered_l2_deltas']} ({counts['l2_events_per_sec']}/s) | "
        f"Trades={counts['filtered_trades']} ({counts['trades_per_sec']}/s) | "
        f"Vol={vol['notional_usdt']:,.2f} USDT"
    )
    print(
        f"Mid Price           : O={micro['mid_price']['open']} H={micro['mid_price']['high']} "
        f"L={micro['mid_price']['low']} C={micro['mid_price']['close']} "
        f"(Range={micro['mid_price']['range_bps']} bps)"
    )
    print(
        f"Spread Real         : med={spread_med_ticks} ticks ({spread_med_bps} bps) | "
        f"mean={micro['spread_ticks']['mean']} ticks ({micro['spread_bps']['mean']} bps) | "
        f"p95={micro['spread_ticks']['p95']} ticks ({micro['spread_bps']['p95']} bps)"
    )
    print(
        f"Latencias Medidas   : Local WS RTT={lat['local_ws_rtt']['median_ms']} ms | "
        f"Local REST RTT={lat['local_rest_rtt']['median_ms']} ms | "
        f"Oracle VM RTT={lat['oracle_vm_reference_rtt_ms']} ms ({lat['oracle_vm_measured_range_ms'][0]}-{lat['oracle_vm_measured_range_ms'][1]} ms)"
    )
    print(
        f"Breakeven Varejo    : Maker+Maker={maker_rt_bps:.1f} bps (~{maker_rt_ticks} ticks) | "
        f"Maker+Taker={mixed_rt_bps:.1f} bps | Taker+Taker={taker_rt_bps:.1f} bps | "
        f"TaxaMakerRT / SpreadMed = {fee_to_spread_ratio:.1f}x"
    )

    maker_retail = float(specs["makerFeeRate"])
    taker_retail = float(specs["takerFeeRate"])

    # Section B - Table 1: All strategies at 5ms vs 300ms RTT under KuCoin retail fees
    mm_configs: List[Tuple[str, Tuple[float, float, float, float, float]]] = [
        ("1A Tight MM (BBO)", (0.0, 1.0, 2.0, 0.0, 2.0)),
        ("1B Wide MM (3bps)", (3.0, 1.0, 3.0, 0.0, 2.0)),
        ("1B Wide MM (5bps)", (5.0, 1.0, 4.0, 0.0, 2.0)),
        ("1C OBI Maker (2.5bps)", (2.5, 1.0, 2.0, 6.0, 0.35)),
    ]

    table1_rows: List[Dict[str, Any]] = []
    for rtt in (5.0, 300.0):
        for name, params in mm_configs:
            table1_rows.append(
                run_single_hft(name, "mm", snap_path, stream_path, specs, rtt, maker_retail, taker_retail, params)
            )
        table1_rows.append(
            run_single_hft("1D OBI Taker (IOC)", "taker", snap_path, stream_path, specs, rtt, maker_retail, taker_retail)
        )

    _print_table("TABELA 1: HftBacktest L2 (Taxa Varejo KuCoin +0.02% / +0.06%) — 5ms vs 300ms", table1_rows)

    # Section B - Table 2: Latency x Fee Tier matrix on 1A Tight MM and 1C OBI Maker
    fee_tiers = [
        ("Varejo (+2/+6 bps)", 0.0002, 0.0006),
        ("Zero-Maker (0/+3 bps)", 0.0000, 0.0003),
        ("VIP Rebate (-0.5/+2.5 bps)", -0.00005, 0.00025),
    ]
    latencies = (5.0, 50.0, 150.0, 300.0)
    table2_rows: List[Dict[str, Any]] = []
    for strat_name, params in (mm_configs[0], mm_configs[3]):
        for tier_label, mk, tk in fee_tiers:
            for rtt in latencies:
                row = run_single_hft(strat_name, "mm", snap_path, stream_path, specs, rtt, mk, tk, params)
                row["fee_tier"] = tier_label
                table2_rows.append(row)

    _print_table(
        "TABELA 2: Sensibilidade Latencia (ms) x Tier de Taxa (HftBacktest L2)",
        table2_rows,
        extra_cols=["fee_tier"],
    )

    # Sanity check fee signs
    for row in table2_rows:
        if row["num_trades"] > 0:
            if row["maker_fee_bps"] > 0 and row["fees_paid"] <= 0:
                raise AssertionError(f"Expected positive fee for {row}")
            if row["maker_fee_bps"] < 0 and row["fees_paid"] >= 0:
                raise AssertionError(f"Expected negative fee (rebate) for {row}")

    # Section C: NautilusTrader Tick-by-Tick comparison on the exact same 2-minute stream
    inst = CryptoPerpetual(
        instrument_id=InstrumentId(Symbol(f"{specs['symbol']}-PERP"), Venue("KUCOIN")),
        raw_symbol=Symbol(specs["symbol"]),
        base_currency=Currency.from_str("SOL"),
        quote_currency=USDT,
        settlement_currency=USDT,
        is_inverse=False,
        price_precision=3,
        size_precision=1,
        price_increment=Price.from_str("0.001"),
        size_increment=Quantity.from_str("0.1"),
        max_quantity=Quantity.from_str("100000.0"),
        min_quantity=Quantity.from_str("0.1"),
        max_notional=None,
        min_notional=Money(1.0, USDT),
        max_price=Price.from_str("100000.000"),
        min_price=Price.from_str("0.001"),
        margin_init=Decimal("0.20"),
        margin_maint=Decimal("0.10"),
        maker_fee=Decimal(str(specs["makerFeeRate"])),
        taker_fee=Decimal(str(specs["takerFeeRate"])),
        ts_event=0,
        ts_init=0,
    )
    ticks = build_nautilus_ticks(bbo_df, trades_df, inst, multiplier=float(specs["multiplier"]))
    last_mid = float(micro["mid_price"]["close"])

    nautilus_rows: List[Dict[str, Any]] = []
    for rtt in (5.0, 300.0):
        nautilus_rows.append(
            run_single_nautilus("NT Tight MM (L1 BBO)", NautilusTightMMStrategy, ticks, inst, specs, rtt, last_mid)
        )
        nautilus_rows.append(
            run_single_nautilus("NT Micro Taker (Market)", NautilusMicroTakerStrategy, ticks, inst, specs, rtt, last_mid)
        )

    _print_table("TABELA 3: NautilusTrader Tick-a-Tick (QuoteTick + TradeTick) — Taxa Varejo KuCoin", nautilus_rows)

    compare_rows = [
        r for r in table1_rows if r["strategy"] in ("1A Tight MM (BBO)", "1D OBI Taker (IOC)")
    ] + nautilus_rows
    _print_table("TABELA 4: Comparativo Direto HftBacktest (L2 Fila) vs NautilusTrader (L1 Quote+Trade)", compare_rows)

    report = {
        "metadata": meta,
        "breakeven": {
            "maker_rt_bps": round(maker_rt_bps, 2),
            "maker_rt_ticks": maker_rt_ticks,
            "mixed_rt_bps": round(mixed_rt_bps, 2),
            "taker_rt_bps": round(taker_rt_bps, 2),
            "fee_to_median_spread_ratio": round(fee_to_spread_ratio, 2),
        },
        "table1_hftbacktest_strategies": table1_rows,
        "table2_latency_fee_matrix": table2_rows,
        "table3_nautilus_tick": nautilus_rows,
    }
    report_path = data_dir / "viability_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\n[OK] Relatorio completo salvo em: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
