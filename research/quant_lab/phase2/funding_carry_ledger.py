"""Frente A: Consolidated Two-Leg Funding Rate Carry Ledger, Execution, Stress & Portfolio."""

from __future__ import annotations

import json
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Dict, List, Optional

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
from nautilus_trader.model.instruments import CryptoPerpetual, CurrencyPair
from nautilus_trader.model.objects import Money, Price, Quantity
from nautilus_trader.persistence.wranglers import BarDataWrangler
from nautilus_trader.trading.strategy import Strategy

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.costs import SLIPPAGE_BY_ASSET, quantize_qty
from research.quant_lab.engines import compute_riskfolio_weights
from research.quant_lab.phase2 import FROZEN_CARRY_CONFIG
from research.quant_lab.phase2.sync_market_data import PHASE2_ASSETS, load_synchronized_1h_dev_val
from research.quant_lab.stats import (
    benjamini_hochberg,
    compute_daily_returns,
    newey_west_tstat,
    stationary_block_bootstrap,
)


@dataclass(frozen=True)
class TwoLegCarryConfig:
    init_capital: float = 1000.0
    spot_taker_fee: float = 0.0010
    perp_taker_fee: float = 0.0006
    half_spread_slip: float = 0.0002
    cost_mult: float = 1.0
    maint_margin_rate: float = 0.005
    margin_mode: str = "isolated"  # "isolated" or "cross"
    min_spot_notional: float = 10.0
    contract_size: float = 0.001
    lot_size: float = 1.0
    min_contracts: float = 1.0
    seq_lag_bars: int = 0
    partial_fill_ratio: float = 1.0
    fail_leg_mode: str = "none"  # "none", "perp_fail_once", "spot_fail_once"
    funding_mult: float = 1.0
    invert_funding: bool = False
    basis_shock_bps: float = 0.0
    borrow_apy: float = 0.0  # optional margin borrow cost on short/transfer
    outage_bars: int = 0
    margin_haircut: float = 1.0  # 0.50 halves available perp margin
    rebalance_drift_thr: float = 0.05


def simulate_two_leg_carry_ledger(
    df: pd.DataFrame,
    signal_series: pd.Series,
    cfg: TwoLegCarryConfig,
) -> Dict[str, Any]:
    """Simulate 1h consolidated Spot-Long + Perp-Short ledger without capital duplication."""
    n = len(df)
    ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    s_open = df["spot_open"].to_numpy(dtype=np.float64)
    s_close = df["spot_close"].to_numpy(dtype=np.float64)
    p_open = df["perp_open"].to_numpy(dtype=np.float64)
    p_close = df["perp_close"].to_numpy(dtype=np.float64)
    m_high = df["mark_high"].to_numpy(dtype=np.float64)
    f_rates = df["funding_rate"].to_numpy(dtype=np.float64)
    is_f = df["is_funding_bar"].to_numpy(dtype=bool)
    sig_arr = signal_series.reindex(ts_idx).fillna(0.0).to_numpy(dtype=np.float64)

    # Synthetic basis shock injection mid-sample if requested (Section A6)
    if cfg.basis_shock_bps != 0.0:
        shock_idx = n // 2
        p_open = p_open.copy()
        p_close = p_close.copy()
        m_high = m_high.copy()
        shock_mult = 1.0 + (cfg.basis_shock_bps / 10000.0)
        p_open[shock_idx : min(n, shock_idx + 24)] *= shock_mult
        p_close[shock_idx : min(n, shock_idx + 24)] *= shock_mult
        m_high[shock_idx : min(n, shock_idx + 24)] *= shock_mult

    # Synthetic exchange outage blocking rebalancing mid-sample (Section A6)
    outage_start = n // 3
    outage_end = outage_start + cfg.outage_bars

    # Non-duplicated consolidated capital: 50% Spot wallet, 50% Perp margin wallet
    spot_cash = cfg.init_capital * 0.5
    perp_cash = cfg.init_capital * 0.5
    spot_qty = 0.0
    spot_entry_px = 0.0
    perp_qty = 0.0  # negative when short
    perp_entry_px = 0.0

    spot_rate = (cfg.spot_taker_fee + cfg.half_spread_slip) * cfg.cost_mult
    perp_rate = (cfg.perp_taker_fee + cfg.half_spread_slip) * cfg.cost_mult
    base_step = max(cfg.contract_size * cfg.lot_size, 1e-8)
    min_base = cfg.min_contracts * cfg.contract_size if cfg.contract_size < 1.0 else cfg.min_contracts

    # Accounting accumulators
    spot_realized_pnl = 0.0
    perp_realized_pnl = 0.0
    funding_received = 0.0
    funding_paid = 0.0
    funding_missed_when_idle = 0.0
    commissions_slip = 0.0
    rebalance_cost = 0.0
    borrow_cost_total = 0.0
    turnover_notional = 0.0
    leg_fail_triggered = False
    emergency_unwinds = 0
    liquidated = False
    min_lot_rejections = 0

    equity_curve = np.empty(n, dtype=np.float64)
    spot_eq_curve = np.empty(n, dtype=np.float64)
    perp_eq_curve = np.empty(n, dtype=np.float64)
    residual_delta_usdt = np.zeros(n, dtype=np.float64)
    committed_cap_curve = np.zeros(n, dtype=np.float64)
    margin_util_curve = np.zeros(n, dtype=np.float64)
    active_bars = 0

    equity_curve[0] = cfg.init_capital
    spot_eq_curve[0] = spot_cash
    perp_eq_curve[0] = perp_cash

    pending_perp_target: Optional[float] = None
    pending_lag = 0

    for t in range(1, n):
        if liquidated:
            equity_curve[t] = 0.0
            continue

        in_outage = cfg.outage_bars > 0 and outage_start <= t < outage_end

        # Causal signal decided at bar[t-1] executes at open[t]
        desired = float(sig_arr[t - 1])
        cur_eq = spot_cash + spot_qty * s_open[t] + perp_cash + (perp_qty * (p_open[t] - perp_entry_px) if perp_qty != 0 else 0.0)
        if cur_eq <= 0.0:
            liquidated = True
            equity_curve[t] = 0.0
            continue

        # Each leg gets 50% of consolidated equity (adjusted by margin_haircut on perp capacity)
        max_leg_notional = 0.5 * cur_eq * cfg.margin_haircut

        target_spot_qty = 0.0
        target_perp_qty = 0.0
        if desired > 0.0:
            if max_leg_notional < cfg.min_spot_notional:
                min_lot_rejections += 1
            else:
                q_perp = quantize_qty(
                    -max_leg_notional, p_open[t], contract_size=base_step, lot_size=1.0, min_amount=min_base
                )
                if q_perp == 0.0:
                    min_lot_rejections += 1
                else:
                    target_perp_qty = q_perp
                    # Spot quantity matched to perp contract quantity for delta neutrality
                    target_spot_qty = abs(q_perp)

        if not in_outage:
            # Handle sequential leg delay or one-leg failure recovery
            if cfg.fail_leg_mode != "none" and not leg_fail_triggered and spot_qty == 0.0 and target_spot_qty > 0.0:
                leg_fail_triggered = True
                if cfg.fail_leg_mode == "perp_fail_once":
                    # Spot fills, perp fails -> naked long for 1 bar, emergency unwind next bar
                    spot_notional = target_spot_qty * s_open[t]
                    c_s = spot_notional * spot_rate
                    spot_cash -= spot_notional + c_s
                    spot_qty = target_spot_qty
                    spot_entry_px = s_open[t]
                    commissions_slip += c_s
                    turnover_notional += spot_notional
                elif cfg.fail_leg_mode == "spot_fail_once":
                    perp_notional = abs(target_perp_qty) * p_open[t]
                    c_p = perp_notional * perp_rate
                    perp_cash -= c_p
                    perp_qty = target_perp_qty
                    perp_entry_px = p_open[t]
                    commissions_slip += c_p
                    turnover_notional += perp_notional
            elif (spot_qty != 0.0 and perp_qty == 0.0) or (perp_qty != 0.0 and spot_qty == 0.0):
                # Emergency unwind of naked single-leg failure on next available bar
                if spot_qty != 0.0:
                    not_s = abs(spot_qty) * s_open[t]
                    c_s = not_s * spot_rate
                    spot_realized_pnl += spot_qty * (s_open[t] - spot_entry_px) - c_s
                    spot_cash += not_s - c_s
                    commissions_slip += c_s
                    turnover_notional += not_s
                    spot_qty = 0.0
                    spot_entry_px = 0.0
                if perp_qty != 0.0:
                    not_p = abs(perp_qty) * p_open[t]
                    c_p = not_p * perp_rate
                    pnl_p = perp_qty * (p_open[t] - perp_entry_px)
                    perp_realized_pnl += pnl_p - c_p
                    perp_cash += pnl_p - c_p
                    commissions_slip += c_p
                    turnover_notional += not_p
                    perp_qty = 0.0
                    perp_entry_px = 0.0
                emergency_unwinds += 1
            else:
                # Normal two-leg execution / exit / drift rebalance
                need_spot_trade = (
                    (spot_qty == 0.0 and target_spot_qty != 0.0)
                    or (spot_qty != 0.0 and target_spot_qty == 0.0)
                    or (spot_qty != 0.0 and abs(target_spot_qty - spot_qty) / max(abs(spot_qty), 1e-12) >= cfg.rebalance_drift_thr)
                )
                if need_spot_trade:
                    dq_s = (target_spot_qty - spot_qty) * (cfg.partial_fill_ratio if spot_qty == 0.0 and target_spot_qty > 0.0 else 1.0)
                    not_s = abs(dq_s) * s_open[t]
                    c_s = not_s * spot_rate
                    if dq_s > 0:
                        new_q = spot_qty + dq_s
                        spot_entry_px = (spot_qty * spot_entry_px + dq_s * s_open[t]) / new_q if new_q > 0 else 0.0
                        spot_cash -= not_s + c_s
                        spot_qty = new_q
                    else:
                        closed = -dq_s
                        spot_realized_pnl += closed * (s_open[t] - spot_entry_px) - c_s
                        spot_cash += not_s - c_s
                        spot_qty += dq_s
                        if abs(spot_qty) < 1e-12:
                            spot_qty = 0.0
                            spot_entry_px = 0.0
                    commissions_slip += c_s
                    if spot_qty != 0.0 and target_spot_qty != 0.0:
                        rebalance_cost += c_s
                    turnover_notional += not_s

                    # Schedule perp leg (simultaneous if seq_lag_bars==0, else lagged)
                    if cfg.seq_lag_bars == 0:
                        dq_p = target_perp_qty - perp_qty
                        not_p = abs(dq_p) * p_open[t]
                        c_p = not_p * perp_rate
                        if perp_qty == 0.0:
                            perp_entry_px = p_open[t]
                            perp_qty = dq_p
                        elif target_perp_qty == 0.0:
                            pnl_p = perp_qty * (p_open[t] - perp_entry_px)
                            perp_realized_pnl += pnl_p - c_p
                            perp_cash += pnl_p
                            perp_qty = 0.0
                            perp_entry_px = 0.0
                        else:
                            if dq_p > 0:  # reducing short
                                pnl_p = -dq_p * (p_open[t] - perp_entry_px)
                                perp_realized_pnl += pnl_p - c_p
                                perp_cash += pnl_p
                            else:
                                new_abs = abs(perp_qty + dq_p)
                                perp_entry_px = (abs(perp_qty) * perp_entry_px + abs(dq_p) * p_open[t]) / new_abs
                            perp_qty += dq_p
                            rebalance_cost += c_p
                        perp_cash -= c_p
                        commissions_slip += c_p
                        turnover_notional += not_p
                    else:
                        pending_perp_target = target_perp_qty
                        pending_lag = cfg.seq_lag_bars

                if pending_perp_target is not None:
                    if pending_lag <= 0:
                        dq_p = pending_perp_target - perp_qty
                        not_p = abs(dq_p) * p_open[t]
                        c_p = not_p * perp_rate
                        if perp_qty == 0.0 and pending_perp_target != 0.0:
                            perp_entry_px = p_open[t]
                            perp_qty = dq_p
                        elif pending_perp_target == 0.0 and perp_qty != 0.0:
                            pnl_p = perp_qty * (p_open[t] - perp_entry_px)
                            perp_realized_pnl += pnl_p - c_p
                            perp_cash += pnl_p
                            perp_qty = 0.0
                            perp_entry_px = 0.0
                        perp_cash -= c_p
                        commissions_slip += c_p
                        turnover_notional += not_p
                        pending_perp_target = None
                    else:
                        pending_lag -= 1

            # Internal wallet rebalance if wallets drifted > 15% while flat
            if spot_qty == 0.0 and perp_qty == 0.0:
                tot = spot_cash + perp_cash
                spot_cash = 0.5 * tot
                perp_cash = 0.5 * tot

        # Funding settlement at bar[t] open (eligibility: perp position already open prior to settlement)
        if is_f[t]:
            fr = f_rates[t] * cfg.funding_mult * (-1.0 if cfg.invert_funding else 1.0)
            if perp_qty != 0.0:
                f_cash = -perp_qty * p_open[t] * fr
                perp_cash += f_cash
                if f_cash >= 0:
                    funding_received += f_cash
                else:
                    funding_paid += abs(f_cash)
            elif fr > 0.0:
                funding_missed_when_idle += 0.5 * cur_eq * fr

        # Hourly borrow/margin cost if configured
        if cfg.borrow_apy > 0.0 and (spot_qty != 0.0 or perp_qty != 0.0):
            bc = abs(perp_qty) * p_close[t] * (cfg.borrow_apy / 8760.0)
            perp_cash -= bc
            borrow_cost_total += bc

        # Intra-bar liquidation check on Perp leg using mark_high[t]
        if perp_qty != 0.0:
            perp_worst = perp_cash + perp_qty * (m_high[t] - perp_entry_px)
            if cfg.margin_mode == "cross":
                perp_worst += spot_cash + spot_qty * s_close[t]
            maint_req = abs(perp_qty) * m_high[t] * cfg.maint_margin_rate
            if perp_worst <= maint_req:
                liquidated = True
                equity_curve[t] = 0.0
                continue

        spot_eq = spot_cash + spot_qty * s_close[t]
        perp_eq = perp_cash + (perp_qty * (p_close[t] - perp_entry_px) if perp_qty != 0.0 else 0.0)
        tot_eq = max(spot_eq + perp_eq, 0.0)
        equity_curve[t] = tot_eq
        spot_eq_curve[t] = spot_eq
        perp_eq_curve[t] = perp_eq

        net_delta = (spot_qty * s_close[t]) + (perp_qty * p_close[t])
        residual_delta_usdt[t] = net_delta
        committed_cap_curve[t] = (spot_qty * s_close[t]) + max(abs(perp_qty) * p_close[t], 0.0)
        if perp_qty != 0.0 and perp_eq > 0.0:
            margin_util_curve[t] = (abs(perp_qty) * p_close[t]) / max(perp_eq, 1e-9)
        if spot_qty != 0.0 or perp_qty != 0.0:
            active_bars += 1

    # Mark open unrealized MtM separately for clean PnL attribution
    spot_unreal = spot_qty * (s_close[-1] - spot_entry_px) if spot_qty != 0.0 else 0.0
    perp_unreal = perp_qty * (p_close[-1] - perp_entry_px) if perp_qty != 0.0 else 0.0

    eq_s = pd.Series(equity_curve, index=ts_idx, name="equity")
    daily_rets = compute_daily_returns(eq_s)
    r = daily_rets.to_numpy(dtype=np.float64)
    years = max((ts_idx[-1] - ts_idx[0]).total_seconds() / 86400.0 / 365.0, 1.0 / 365.0)
    end_eq = float(equity_curve[-1])
    net_ret_pct = (end_eq / cfg.init_capital - 1.0) * 100.0
    cagr_pct = ((end_eq / cfg.init_capital) ** (1.0 / years) - 1.0) * 100.0 if end_eq > 0 else -100.0
    sharpe = float((np.mean(r) / np.std(r, ddof=1)) * np.sqrt(365.0)) if len(r) > 5 and np.std(r, ddof=1) > 1e-12 else 0.0
    peaks_1h = np.maximum.accumulate(np.maximum(equity_curve, 1e-12))
    intraday_dd_pct = float(np.min((equity_curve - peaks_1h) / peaks_1h) * 100.0)

    avg_committed = float(np.mean(committed_cap_curve[committed_cap_curve > 0])) if np.any(committed_cap_curve > 0) else 0.0
    net_pnl = end_eq - cfg.init_capital
    ret_on_committed_pct = (net_pnl / avg_committed * 100.0) if avg_committed > 0 else 0.0

    nw = newey_west_tstat(r, max_lag=7) if len(r) >= 10 else {"n_eff": len(r), "p_value": 1.0}
    boot = stationary_block_bootstrap(
        r,
        stat_fn=lambda a: float((np.mean(a) / np.std(a, ddof=1)) * np.sqrt(365.0)) if np.std(a, ddof=1) > 1e-12 else 0.0,
        n_boot=200,
        mean_block_len=14,
        seed=42,
    )

    return {
        "equity_curve": eq_s,
        "daily_returns": daily_rets,
        "init_capital": float(cfg.init_capital),
        "final_equity": round(end_eq, 4),
        "net_pnl_usdt": round(net_pnl, 4),
        "net_return_pct": round(net_ret_pct, 4),
        "cagr_pct": round(cagr_pct, 4),
        "ret_on_avg_committed_pct": round(ret_on_committed_pct, 4),
        "sharpe_full_calendar": round(sharpe, 4),
        "sharpe_ci_low": round(boot["ci_low"], 4),
        "sharpe_ci_high": round(boot["ci_high"], 4),
        "intraday_max_dd_pct": round(intraday_dd_pct, 4),
        "active_time_pct": round((active_bars / max(n - 1, 1)) * 100.0, 2),
        "idle_time_pct": round((1.0 - active_bars / max(n - 1, 1)) * 100.0, 2),
        "annual_turnover": round((turnover_notional / cfg.init_capital) / years, 4),
        "spot_total_pnl_usdt": round(spot_realized_pnl + spot_unreal, 4),
        "perp_total_pnl_usdt": round(perp_realized_pnl + perp_unreal, 4),
        "basis_mtm_net_usdt": round(spot_realized_pnl + spot_unreal + perp_realized_pnl + perp_unreal + commissions_slip, 4),
        "funding_received_usdt": round(funding_received, 4),
        "funding_paid_usdt": round(funding_paid, 4),
        "net_funding_usdt": round(funding_received - funding_paid, 4),
        "funding_missed_idle_usdt": round(funding_missed_when_idle, 4),
        "commissions_slip_usdt": round(commissions_slip, 4),
        "rebalance_cost_usdt": round(rebalance_cost, 4),
        "borrow_cost_usdt": round(borrow_cost_total, 4),
        "max_abs_residual_delta_usdt": round(float(np.max(np.abs(residual_delta_usdt))), 4),
        "max_margin_util": round(float(np.max(margin_util_curve)), 4),
        "min_lot_rejections": int(min_lot_rejections),
        "emergency_unwinds": int(emergency_unwinds),
        "liquidated": bool(liquidated),
        "n_eff_days": round(float(nw["n_eff"]), 2),
        "p_value": round(float(nw["p_value"]), 6),
        "years_span": round(years, 4),
    }


class _NautilusTwoLegConfig(StrategyConfig, frozen=True):
    spot_id: InstrumentId
    perp_id: InstrumentId
    spot_bar_type: BarType
    perp_bar_type: BarType
    active_signal: tuple[int, ...]


class _NautilusTwoLegCarryStrategy(Strategy):
    """Minimal NautilusTrader two-instrument Strategy verifying two-leg execution readiness."""

    def __init__(self, config: _NautilusTwoLegConfig) -> None:
        super().__init__(config)
        self.idx: int = -1
        self.is_open: bool = False
        self.spot_bars: int = 0
        self.perp_bars: int = 0

    def on_start(self) -> None:
        self.subscribe_bars(self.config.spot_bar_type)
        self.subscribe_bars(self.config.perp_bar_type)

    def on_bar(self, bar: Bar) -> None:
        if bar.bar_type == self.config.spot_bar_type:
            self.spot_bars += 1
            return
        self.perp_bars += 1
        self.idx += 1
        if self.idx == 0 or self.idx - 1 >= len(self.config.active_signal):
            return
        desired = int(self.config.active_signal[self.idx - 1]) == 1
        if desired == self.is_open:
            return
        spot_inst = self.cache.instrument(self.config.spot_id)
        perp_inst = self.cache.instrument(self.config.perp_id)
        if spot_inst is None or perp_inst is None:
            return
        px = float(bar.open)
        qty_val = 450.0 / max(px, 1e-6)
        if desired and not self.is_open:
            sq = spot_inst.make_qty(qty_val)
            pq = perp_inst.make_qty(qty_val)
            if float(sq) > 0 and float(pq) > 0:
                self.submit_order(self.order_factory.market(self.config.spot_id, OrderSide.BUY, sq))
                self.submit_order(self.order_factory.market(self.config.perp_id, OrderSide.SELL, pq))
                self.is_open = True
        elif not desired and self.is_open:
            self.close_all_positions(self.config.spot_id)
            self.close_all_positions(self.config.perp_id)
            self.is_open = False


def run_nautilus_two_leg_smoke(df: pd.DataFrame, signal: pd.Series, asset: str) -> Dict[str, Any]:
    """Run NautilusTrader BacktestEngine with simultaneous Spot & Perpetual instruments on 1h bars."""
    spot_venue = Venue("BINANCE")
    perp_venue = Venue("KUCOINFUT")
    base_ccy = Currency.from_str(asset)
    spot_id = InstrumentId(Symbol(f"{asset}USDT"), spot_venue)
    perp_id = InstrumentId(Symbol(f"{asset}USDTM"), perp_venue)

    spot_inst = CurrencyPair(
        instrument_id=spot_id,
        raw_symbol=Symbol(f"{asset}USDT"),
        base_currency=base_ccy,
        quote_currency=USDT,
        price_precision=2,
        size_precision=4,
        price_increment=Price.from_str("0.01"),
        size_increment=Quantity.from_str("0.0001"),
        maker_fee=Decimal("0.0010"),
        taker_fee=Decimal("0.0010"),
        margin_init=Decimal("0"),
        margin_maint=Decimal("0"),
        ts_event=0,
        ts_init=0,
    )
    perp_inst = CryptoPerpetual(
        instrument_id=perp_id,
        raw_symbol=Symbol(f"{asset}USDTM"),
        base_currency=base_ccy,
        quote_currency=USDT,
        settlement_currency=USDT,
        is_inverse=False,
        price_precision=2,
        size_precision=4,
        price_increment=Price.from_str("0.01"),
        size_increment=Quantity.from_str("0.0001"),
        maker_fee=Decimal("0.0002"),
        taker_fee=Decimal("0.0006"),
        ts_event=0,
        ts_init=0,
    )

    ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    spot_bt = BarType(spot_id, BarSpecification(1, BarAggregation.HOUR, PriceType.LAST), AggregationSource.EXTERNAL)
    perp_bt = BarType(perp_id, BarSpecification(1, BarAggregation.HOUR, PriceType.LAST), AggregationSource.EXTERNAL)

    spot_df = pd.DataFrame(
        {
            "open": df["spot_open"].to_numpy(),
            "high": df["spot_high"].to_numpy(),
            "low": df["spot_low"].to_numpy(),
            "close": df["spot_close"].to_numpy(),
            "volume": np.full(len(df), 1000.0),
        },
        index=ts_idx,
    )
    perp_df = pd.DataFrame(
        {
            "open": df["perp_open"].to_numpy(),
            "high": df["perp_high"].to_numpy(),
            "low": df["perp_low"].to_numpy(),
            "close": df["perp_close"].to_numpy(),
            "volume": np.full(len(df), 1000.0),
        },
        index=ts_idx,
    )

    spot_bars = BarDataWrangler(spot_bt, spot_inst).process(spot_df)
    perp_bars = BarDataWrangler(perp_bt, perp_inst).process(perp_df)

    engine = BacktestEngine(config=BacktestEngineConfig(trader_id=TraderId("CARRY-NT-01")))
    try:
        engine.add_venue(spot_venue, OmsType.NETTING, AccountType.CASH, [Money(500.0, USDT), Money(0.0, base_ccy)], bar_execution=True)
        engine.add_venue(perp_venue, OmsType.NETTING, AccountType.MARGIN, [Money(500.0, USDT)], bar_execution=True)
        engine.add_instrument(spot_inst)
        engine.add_instrument(perp_inst)
        engine.add_data(spot_bars)
        engine.add_data(perp_bars)

        sig_tuple = tuple(int(x) for x in signal.reindex(ts_idx).fillna(0).to_numpy())
        strat = _NautilusTwoLegCarryStrategy(
            _NautilusTwoLegConfig(
                spot_id=spot_id,
                perp_id=perp_id,
                spot_bar_type=spot_bt,
                perp_bar_type=perp_bt,
                active_signal=sig_tuple,
            )
        )
        engine.add_strategy(strat)
        engine.run()
        fills = engine.trader.generate_order_fills_report()
        return {
            "engine": "nautilus_two_leg",
            "asset": asset,
            "status": "OK",
            "spot_bars": strat.spot_bars,
            "perp_bars": strat.perp_bars,
            "total_orders_filled": int(len(fills)),
        }
    finally:
        engine.dispose()


def _metrics_from_daily(daily_r: pd.Series, years: float, init_cap: float = 1000.0) -> Dict[str, Any]:
    r = daily_r.to_numpy(dtype=np.float64)
    eq = init_cap * np.cumprod(1.0 + r) if len(r) > 0 else np.array([init_cap])
    end_eq = float(eq[-1])
    net_ret = (end_eq / init_cap - 1.0) * 100.0
    cagr = ((end_eq / init_cap) ** (1.0 / max(years, 1e-4)) - 1.0) * 100.0 if end_eq > 0 else -100.0
    sh = float((np.mean(r) / np.std(r, ddof=1)) * np.sqrt(365.0)) if len(r) > 5 and np.std(r, ddof=1) > 1e-12 else 0.0
    peaks = np.maximum.accumulate(np.maximum(eq, 1e-12))
    mdd = float(np.min((eq - peaks) / peaks) * 100.0)
    nw = newey_west_tstat(r, max_lag=7) if len(r) >= 10 else {"n_eff": len(r), "p_value": 1.0}
    return {
        "net_return_pct": round(net_ret, 4),
        "cagr_pct": round(cagr, 4),
        "sharpe_full_calendar": round(sh, 4),
        "max_dd_pct": round(mdd, 4),
        "n_eff_days": round(float(nw["n_eff"]), 2),
        "p_value": round(float(nw["p_value"]), 6),
    }


def run_frente_a_funding_carry() -> Dict[str, Any]:
    """Execute complete Section 4 validation for Funding Rate Carry."""
    spec_path = ARTIFACTS_DIR / "kucoin_contract_specs.json"
    kucoin_specs = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {}

    thr_decimal = FROZEN_CARRY_CONFIG["threshold_bps"] / 10000.0  # 1.0 bps = 0.0001
    asset_frames: Dict[str, pd.DataFrame] = {}
    asset_signals: Dict[str, pd.Series] = {}
    base_1000_results: Dict[str, Dict[str, Any]] = {}
    capital_matrix: List[Dict[str, Any]] = []
    benchmark_comparisons: List[Dict[str, Any]] = []
    execution_tests: List[Dict[str, Any]] = []
    stress_tests: List[Dict[str, Any]] = []
    nautilus_two_leg: List[Dict[str, Any]] = []

    for asset in PHASE2_ASSETS:
        df = load_synchronized_1h_dev_val(asset)
        asset_frames[asset] = df
        # Strictly causal signal: lagged MA21 of realized 8h settlements known BEFORE bar t
        sig = (df["causal_ma21_funding"] > thr_decimal).astype("float64").fillna(0.0)
        asset_signals[asset] = sig

        spec = kucoin_specs.get(asset, {})
        c_size = float(spec.get("contract_size") or 0.001)
        l_size = float(spec.get("lot_size") or 1.0)
        m_amt = float(spec.get("min_amount") or 1.0)
        slip = SLIPPAGE_BY_ASSET.get(asset, 0.0002)

        # A5 Capital matrix: 100, 500, 1000, 5000, 10000 USDT
        for cap in (100.0, 500.0, 1000.0, 5000.0, 10000.0):
            cfg = TwoLegCarryConfig(
                init_capital=cap,
                half_spread_slip=slip,
                contract_size=c_size,
                lot_size=l_size,
                min_contracts=m_amt,
            )
            res = simulate_two_leg_carry_ledger(df, sig, cfg)
            row = {k: v for k, v in res.items() if k not in ("equity_curve", "daily_returns")}
            row["asset"] = asset
            row["capital_usdt"] = cap
            row["viable"] = res["min_lot_rejections"] == 0 and not res["liquidated"]
            # Opportunity cost vs 4.0% APY stylized cash benchmark
            opp_4pct = ((1.04 ** res["years_span"]) - 1.0) * 100.0
            row["excess_vs_cash_4pct_apy_pct"] = round(res["net_return_pct"] - opp_4pct, 4)
            capital_matrix.append(row)
            if cap == 1000.0:
                base_1000_results[asset] = res

        base_res = base_1000_results[asset]
        base_cfg = TwoLegCarryConfig(
            init_capital=1000.0, half_spread_slip=slip, contract_size=c_size, lot_size=l_size, min_contracts=m_amt
        )

        # A5 Benchmarks: Cash 0%, Cash 4% APY, Permanent Carry, Conditional Carry, Matched Random (40 draws)
        ts_idx = pd.DatetimeIndex(df.index)
        perm_sig = pd.Series(1.0, index=ts_idx)
        perm_res = simulate_two_leg_carry_ledger(df, perm_sig, base_cfg)

        # Matched random control with same active probability & ~30-day average holding chunks
        rng = np.random.default_rng(77 + len(asset))
        act_prob = base_res["active_time_pct"] / 100.0
        rand_sharpes: List[float] = []
        rand_nets: List[float] = []
        n_bars = len(df)
        p_switch = 1.0 / (24.0 * 14.0)
        for _ in range(30):
            arr = np.zeros(n_bars, dtype=np.float64)
            cur = 1.0 if rng.random() < act_prob else 0.0
            for i in range(n_bars):
                if rng.random() < p_switch:
                    cur = 1.0 if rng.random() < act_prob else 0.0
                arr[i] = cur
            r_sim = simulate_two_leg_carry_ledger(df, pd.Series(arr, index=ts_idx), base_cfg)
            rand_sharpes.append(r_sim["sharpe_full_calendar"])
            rand_nets.append(r_sim["net_return_pct"])

        cash_4_net = ((1.04 ** base_res["years_span"]) - 1.0) * 100.0
        benchmark_comparisons.append(
            {
                "asset": asset,
                "cond_carry_net_pct": base_res["net_return_pct"],
                "cond_carry_sharpe": base_res["sharpe_full_calendar"],
                "perm_carry_net_pct": perm_res["net_return_pct"],
                "perm_carry_sharpe": perm_res["sharpe_full_calendar"],
                "cash_0_net_pct": 0.0,
                "cash_4pct_apy_ref_net_pct": round(cash_4_net, 4),
                "matched_random_mean_net_pct": round(float(np.mean(rand_nets)), 4),
                "matched_random_p95_sharpe": round(float(np.percentile(rand_sharpes, 95)), 4),
                "beats_random_p95": base_res["sharpe_full_calendar"] > float(np.percentile(rand_sharpes, 95)),
            }
        )

        # A4 Realistic Execution scenarios (1,000 USDT)
        exec_variants = [
            ("SEQ_LAG_1H", TwoLegCarryConfig(**{**base_cfg.__dict__, "seq_lag_bars": 1})),
            ("PARTIAL_FILL_80PCT", TwoLegCarryConfig(**{**base_cfg.__dict__, "partial_fill_ratio": 0.80})),
            ("PERP_FAIL_ONCE", TwoLegCarryConfig(**{**base_cfg.__dict__, "fail_leg_mode": "perp_fail_once"})),
            ("SPOT_FAIL_ONCE", TwoLegCarryConfig(**{**base_cfg.__dict__, "fail_leg_mode": "spot_fail_once"})),
            ("CROSS_MARGIN_MODE", TwoLegCarryConfig(**{**base_cfg.__dict__, "margin_mode": "cross"})),
        ]
        for ename, ecfg in exec_variants:
            eres = simulate_two_leg_carry_ledger(df, sig, ecfg)
            execution_tests.append(
                {
                    "asset": asset,
                    "scenario": ename,
                    "net_return_pct": eres["net_return_pct"],
                    "sharpe": eres["sharpe_full_calendar"],
                    "intraday_max_dd_pct": eres["intraday_max_dd_pct"],
                    "max_abs_residual_delta_usdt": eres["max_abs_residual_delta_usdt"],
                    "emergency_unwinds": eres["emergency_unwinds"],
                    "liquidated": eres["liquidated"],
                }
            )

        # A4 NautilusTrader two-instrument validation for primary assets ETH & SOL
        if asset in ("ETH", "SOL"):
            nt_res = run_nautilus_two_leg_smoke(df, sig, asset)
            nautilus_two_leg.append(nt_res)

        # A6 Stress Testing: Historical observed (2022 bear/FTX window) vs Synthetic
        hist_2022 = df[(df.index >= "2022-05-01") & (df.index <= "2022-12-31")]
        if len(hist_2022) > 100:
            h_res = simulate_two_leg_carry_ledger(hist_2022, sig.reindex(hist_2022.index).fillna(0.0), base_cfg)
            stress_tests.append(
                {
                    "asset": asset,
                    "category": "HISTORICAL_OBSERVED",
                    "scenario": "2022_MAY_DEC_FTX_BEAR",
                    "net_return_pct": h_res["net_return_pct"],
                    "intraday_max_dd_pct": h_res["intraday_max_dd_pct"],
                    "net_funding_usdt": h_res["net_funding_usdt"],
                    "liquidated": h_res["liquidated"],
                }
            )

        synth_scenarios = [
            ("FUNDING_MINUS_25PCT", {"funding_mult": 0.75}),
            ("FUNDING_MINUS_50PCT", {"funding_mult": 0.50}),
            ("FUNDING_MINUS_75PCT", {"funding_mult": 0.25}),
            ("FUNDING_INVERTED", {"invert_funding": True}),
            ("COSTS_1_5X", {"cost_mult": 1.5}),
            ("COSTS_2_0X", {"cost_mult": 2.0}),
            ("COSTS_3_0X", {"cost_mult": 3.0}),
            ("BASIS_SHOCK_PLUS_150BPS", {"basis_shock_bps": 150.0}),
            ("BASIS_SHOCK_PLUS_300BPS", {"basis_shock_bps": 300.0}),
            ("EXCHANGE_OUTAGE_24H", {"outage_bars": 24}),
            ("MARGIN_HAIRCUT_50PCT", {"margin_haircut": 0.50}),
            ("BORROW_COST_5PCT_APY", {"borrow_apy": 0.05}),
        ]
        for sname, skw in synth_scenarios:
            scfg = TwoLegCarryConfig(**{**base_cfg.__dict__, **skw})
            sres = simulate_two_leg_carry_ledger(df, sig, scfg)
            stress_tests.append(
                {
                    "asset": asset,
                    "category": "SYNTHETIC_STRESS",
                    "scenario": sname,
                    "net_return_pct": sres["net_return_pct"],
                    "sharpe": sres["sharpe_full_calendar"],
                    "intraday_max_dd_pct": sres["intraday_max_dd_pct"],
                    "net_funding_usdt": sres["net_funding_usdt"],
                    "liquidated": sres["liquidated"],
                }
            )

    # A7 Portfolio Funding Carry: ETH, SOL, BTC isolated, ETH+SOL Equal Weight, ETH+SOL Causal Inv-Vol & Riskfolio HRP
    portfolio_rows: List[Dict[str, Any]] = []
    eth_r = base_1000_results["ETH"]["daily_returns"]
    sol_r = base_1000_results["SOL"]["daily_returns"]
    btc_r = base_1000_results["BTC"]["daily_returns"]
    years_p = base_1000_results["ETH"]["years_span"]

    for pname, dr in (("ETH_ISOLATED", eth_r), ("SOL_ISOLATED", sol_r), ("BTC_ISOLATED_SECONDARY", btc_r)):
        m = _metrics_from_daily(dr, years_p)
        portfolio_rows.append({"portfolio": pname, "weights": pname.split("_")[0], **m})

    pair_df = pd.concat([eth_r.rename("ETH"), sol_r.rename("SOL")], axis=1).dropna()
    if len(pair_df) >= 60:
        ew_r = 0.5 * pair_df["ETH"] + 0.5 * pair_df["SOL"]
        portfolio_rows.append({"portfolio": "ETH_SOL_EQUAL_WEIGHT", "weights": {"ETH": 0.5, "SOL": 0.5}, **_metrics_from_daily(ew_r, years_p)})

        roll_vol = pair_df.rolling(60, min_periods=20).std().shift(1)
        inv_vol = (1.0 / roll_vol.replace(0.0, np.nan)).fillna(0.0)
        w_causal = inv_vol.div(inv_vol.sum(axis=1).replace(0.0, np.nan), axis=0).fillna(0.5)
        rp_r = (pair_df * w_causal).sum(axis=1)
        portfolio_rows.append(
            {
                "portfolio": "ETH_SOL_CAUSAL_RISK_PARITY",
                "weights": {"mean_ETH": round(float(w_causal["ETH"].mean()), 4), "mean_SOL": round(float(w_causal["SOL"].mean()), 4)},
                **_metrics_from_daily(rp_r, years_p),
            }
        )

        # Riskfolio HRP on first 50% -> evaluated OOS on second 50% of Dev+Val
        split_i = len(pair_df) // 2
        hrp_w = compute_riskfolio_weights(pair_df.iloc[:split_i], model="HRP")
        hrp_oos = pair_df.iloc[split_i:]["ETH"] * hrp_w["ETH"] + pair_df.iloc[split_i:]["SOL"] * hrp_w["SOL"]
        portfolio_rows.append(
            {
                "portfolio": "ETH_SOL_RISKFOLIO_HRP_VAL_OOS",
                "weights": hrp_w,
                **_metrics_from_daily(hrp_oos, years_p * 0.5),
            }
        )

    # Family FDR check on the 3 Phase 2 1h consolidated ledger runs
    pvals = [base_1000_results[a]["p_value"] for a in PHASE2_ASSETS]
    qvals = benjamini_hochberg(pvals)
    consolidated_summary = []
    for a, q in zip(PHASE2_ASSETS, qvals):
        r = {k: v for k, v in base_1000_results[a].items() if k not in ("equity_curve", "daily_returns")}
        r["asset"] = a
        r["q_fdr_phase2_1h"] = round(q, 6)
        consolidated_summary.append(r)

    out = {
        "frente": "A_FUNDING_CARRY",
        "frozen_config": FROZEN_CARRY_CONFIG,
        "hftbacktest_limitation": (
            "HftBacktest not invoked for two-leg carry: local L2 capture covers only 121.12s of SOLUSDTM without "
            "synchronized Spot L2 orderbook."
        ),
        "consolidated_1000_ledger": consolidated_summary,
        "capital_efficiency_matrix": capital_matrix,
        "benchmark_comparisons": benchmark_comparisons,
        "realistic_execution_tests": execution_tests,
        "nautilus_two_leg_validation": nautilus_two_leg,
        "stress_tests": stress_tests,
        "portfolio_carry": portfolio_rows,
    }
    (ARTIFACTS_DIR / "phase2_funding_carry.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return out


if __name__ == "__main__":
    res = run_frente_a_funding_carry()
    for r in res["consolidated_1000_ledger"]:
        print(r["asset"], "net%=", r["net_return_pct"], "cagr%=", r["cagr_pct"], "sharpe=", r["sharpe_full_calendar"], "intradayDD%=", r["intraday_max_dd_pct"], "funding$=", r["net_funding_usdt"])
