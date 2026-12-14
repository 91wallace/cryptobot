"""Execution mechanics, transaction costs, lot/tick quantization, margin, funding & liquidation simulator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

from research.quant_lab import CAPITAL_INITIAL_USDT


@dataclass(frozen=True)
class CostModel:
    name: str
    market: str  # "spot" or "perp"
    taker_fee: float
    maker_fee: float
    half_spread_slippage: float
    cost_multiplier: float = 1.0
    maint_margin_rate: float = 0.005
    use_funding: bool = True

    @property
    def effective_one_way_rate(self) -> float:
        return (self.taker_fee + self.half_spread_slippage) * self.cost_multiplier


SLIPPAGE_BY_ASSET = {
    "BTC": 0.0002,
    "ETH": 0.0002,
    "BNB": 0.0003,
    "SOL": 0.0004,
}


def get_cost_model(market: str, asset: str, multiplier: float = 1.0, name_suffix: str = "") -> CostModel:
    slip = SLIPPAGE_BY_ASSET.get(asset, 0.0004)
    if market == "spot":
        return CostModel(
            name=f"spot_{asset}_m{multiplier:.1f}{name_suffix}",
            market="spot",
            taker_fee=0.0010,
            maker_fee=0.0010,
            half_spread_slippage=slip,
            cost_multiplier=multiplier,
            maint_margin_rate=0.0,
            use_funding=False,
        )
    return CostModel(
        name=f"kucoin_perp_{asset}_m{multiplier:.1f}{name_suffix}",
        market="perp",
        taker_fee=0.0006,
        maker_fee=0.0002,
        half_spread_slippage=slip,
        cost_multiplier=multiplier,
        maint_margin_rate=0.005,
        use_funding=True,
    )


def align_funding_to_bars(
    timestamps: pd.DatetimeIndex,
    funding_df: Optional[pd.DataFrame],
) -> np.ndarray:
    """Map each 8h funding settlement to the first bar whose interval contains or immediately follows it."""
    n = len(timestamps)
    out = np.zeros(n, dtype=np.float64)
    if funding_df is None or funding_df.empty or n < 2:
        return out

    t0 = timestamps[0]
    t1 = timestamps[-1]
    sub = funding_df[(funding_df["timestamp"] >= t0) & (funding_df["timestamp"] <= t1)]
    if sub.empty:
        return out

    bar_ns = timestamps.asi8
    fund_ns = pd.to_datetime(sub["timestamp"], utc=True).astype("int64").to_numpy()
    rates = sub["funding_rate"].to_numpy(dtype=np.float64)

    idxs = np.searchsorted(bar_ns, fund_ns, side="left")
    for idx, rate in zip(idxs, rates):
        if 0 <= idx < n:
            out[idx] += rate
    return out


def quantize_qty(
    target_notional: float,
    price: float,
    contract_size: float = 1.0,
    lot_size: float = 1.0,
    min_amount: float = 0.0,
) -> float:
    """Quantize target notional into executable base units respecting KuCoin lot/contract constraints."""
    if price <= 0.0 or target_notional == 0.0:
        return 0.0
    sign = 1.0 if target_notional > 0 else -1.0
    raw_base = abs(target_notional) / price
    step = max(float(contract_size) * float(lot_size), 1e-8)
    units = np.floor(raw_base / step) * step
    if min_amount > 0.0 and units < min_amount:
        return 0.0
    return sign * float(units)


def simulate_executable_strategy(
    df: pd.DataFrame,
    target_leverage_signal: pd.Series,
    cost_model: CostModel,
    *,
    init_capital: float = CAPITAL_INITIAL_USDT,
    contract_spec: Optional[Dict[str, Any]] = None,
    funding_df: Optional[pd.DataFrame] = None,
    allow_short: bool = True,
    lot_free_diagnostic: bool = False,
    atr_stop_mult: Optional[float] = None,
    vol_stop_mult: Optional[float] = None,
    max_exposure: Optional[float] = None,
    dd_circuit_breaker: Optional[float] = None,
    cooldown_bars: int = 0,
    atr_series: Optional[pd.Series] = None,
    vol_series: Optional[pd.Series] = None,
) -> Dict[str, Any]:
    """Simulate causal strategy execution strictly at open[t+1] from signal[t].

    Models fees, spread/slippage, lot quantization, margin & intra-bar liquidation,
    and signed 8h funding cashflows.
    """
    n = len(df)
    if n < 5:
        raise ValueError("DataFrame demasiado curto para simulacao.")

    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))

    sig_arr = target_leverage_signal.reindex(ts_idx).fillna(0.0).to_numpy(dtype=np.float64)
    if not allow_short:
        sig_arr = np.maximum(sig_arr, 0.0)
    if max_exposure is not None:
        sig_arr = np.clip(sig_arr, -float(max_exposure), float(max_exposure))

    atr_arr = atr_series.reindex(ts_idx).to_numpy(dtype=np.float64) if atr_series is not None else None
    vol_arr = vol_series.reindex(ts_idx).to_numpy(dtype=np.float64) if vol_series is not None else None
    funding_arr = align_funding_to_bars(ts_idx, funding_df) if (cost_model.use_funding and funding_df is not None) else np.zeros(n)

    spec = contract_spec or {}
    contract_size = float(spec.get("contract_size") or 0.001)
    lot_size = float(spec.get("lot_size") or 1.0)
    min_amount = float(spec.get("min_amount") or 0.0)
    # KuCoin contract_size * lot_size gives base step; convert min_amount if expressed in contracts
    base_step = max(contract_size * lot_size, 1e-8)
    min_base = min_amount * contract_size if min_amount >= 1.0 and contract_size < 1.0 else min_amount

    one_way_rate = cost_model.effective_one_way_rate
    maint_rate = cost_model.maint_margin_rate if cost_model.market == "perp" else 0.0

    cash = float(init_capital)
    qty = 0.0  # signed base units
    entry_price = 0.0
    peak_equity = float(init_capital)
    cooldown_left = 0
    liquidated = False
    circuit_breaker_hits = 0
    stop_hits = 0
    lot_rejections = 0

    total_fees_slip = 0.0
    total_funding = 0.0
    total_turnover_notional = 0.0
    long_pnl = 0.0
    short_pnl = 0.0
    trades = 0
    wins = 0
    trade_pnls: list[float] = []
    current_trade_pnl = 0.0

    equity_curve = np.empty(n, dtype=np.float64)
    exposure_series = np.empty(n, dtype=np.float64)
    bar_returns = np.zeros(n, dtype=np.float64)

    trailing_extreme = 0.0
    equity_curve[0] = init_capital
    exposure_series[0] = 0.0

    for t in range(1, n):
        if liquidated:
            equity_curve[t] = 0.0
            exposure_series[t] = 0.0
            continue

        # Signal decided at closed bar t-1 is executed at open[t]
        desired_lev = float(sig_arr[t - 1])
        if cooldown_left > 0:
            desired_lev = 0.0
            cooldown_left -= 1

        if dd_circuit_breaker is not None and peak_equity > 0.0:
            prev_eq = equity_curve[t - 1]
            if (peak_equity - prev_eq) / peak_equity >= float(dd_circuit_breaker):
                desired_lev = 0.0
                if qty != 0.0:
                    circuit_breaker_hits += 1
                    if cooldown_bars > 0:
                        cooldown_left = cooldown_bars

        exec_price = opens[t]
        mark_prev_eq = cash + qty * (exec_price - entry_price) if qty != 0.0 else cash
        if mark_prev_eq <= 0.0:
            cash = 0.0
            qty = 0.0
            liquidated = True
            equity_curve[t] = 0.0
            exposure_series[t] = 0.0
            continue

        # Target base qty at open[t]
        target_notional = desired_lev * mark_prev_eq
        if lot_free_diagnostic:
            target_qty = target_notional / exec_price if exec_price > 0 else 0.0
        else:
            target_qty = quantize_qty(target_notional, exec_price, contract_size=base_step, lot_size=1.0, min_amount=min_base)
            if abs(desired_lev) > 0.0 and target_qty == 0.0:
                lot_rejections += 1

        # Avoid micro-rebalances (< 1% of notional) unless crossing zero or changing sign
        rebalance = False
        if qty == 0.0 and target_qty != 0.0:
            rebalance = True
        elif qty != 0.0 and target_qty == 0.0:
            rebalance = True
        elif qty * target_qty < 0.0:
            rebalance = True
        elif qty != 0.0 and abs(target_qty - qty) / max(abs(qty), 1e-12) >= 0.05:
            rebalance = True

        if rebalance:
            # Realize closing/reducing leg first for accurate Long vs Short attribution & reversal turnover
            if qty != 0.0 and (target_qty == 0.0 or qty * target_qty < 0.0):
                realized = qty * (exec_price - entry_price)
                close_notional = abs(qty) * exec_price
                close_cost = close_notional * one_way_rate
                cash += realized - close_cost
                total_fees_slip += close_cost
                total_turnover_notional += close_notional
                pnl_leg = realized - close_cost
                if qty > 0:
                    long_pnl += pnl_leg
                else:
                    short_pnl += pnl_leg
                current_trade_pnl += pnl_leg
                trade_pnls.append(current_trade_pnl)
                trades += 1
                if current_trade_pnl > 0:
                    wins += 1
                current_trade_pnl = 0.0
                qty = 0.0
                entry_price = 0.0

                if target_qty != 0.0 and cash > 0.0:
                    open_notional = abs(target_qty) * exec_price
                    open_cost = open_notional * one_way_rate
                    cash -= open_cost
                    total_fees_slip += open_cost
                    total_turnover_notional += open_notional
                    qty = target_qty
                    entry_price = exec_price
                    trailing_extreme = exec_price
                    if qty > 0:
                        long_pnl -= open_cost
                    else:
                        short_pnl -= open_cost
                    current_trade_pnl -= open_cost
            else:
                delta_qty = target_qty - qty
                delta_notional = abs(delta_qty) * exec_price
                cost = delta_notional * one_way_rate
                if qty == 0.0:
                    entry_price = exec_price
                    trailing_extreme = exec_price
                    current_trade_pnl = -cost
                else:
                    # Partial reduction realizes PnL; addition updates VWAP entry
                    if qty * delta_qty < 0.0:
                        closed = -delta_qty
                        realized = closed * (exec_price - entry_price)
                        cash += realized
                        pnl_part = realized - cost
                        if qty > 0:
                            long_pnl += pnl_part
                        else:
                            short_pnl += pnl_part
                        current_trade_pnl += pnl_part
                    else:
                        new_abs = abs(qty + delta_qty)
                        if new_abs > 0:
                            entry_price = (abs(qty) * entry_price + abs(delta_qty) * exec_price) / new_abs
                        if qty > 0:
                            long_pnl -= cost
                        else:
                            short_pnl -= cost
                        current_trade_pnl -= cost
                cash -= cost
                total_fees_slip += cost
                total_turnover_notional += delta_notional
                qty = target_qty

        # Apply 8h funding cashflow during bar t if holding perpetual position
        if qty != 0.0 and funding_arr[t] != 0.0:
            # Long pays positive funding, Short receives positive funding
            fund_cash = -qty * opens[t] * funding_arr[t]
            cash += fund_cash
            total_funding += fund_cash
            if qty > 0:
                long_pnl += fund_cash
            else:
                short_pnl += fund_cash
            current_trade_pnl += fund_cash

        # Intra-bar liquidation check on perpetuals
        if qty != 0.0 and maint_rate > 0.0:
            worst_price = lows[t] if qty > 0 else highs[t]
            worst_eq = cash + qty * (worst_price - entry_price)
            maint_req = abs(qty) * worst_price * maint_rate
            if worst_eq <= maint_req:
                cash = 0.0
                qty = 0.0
                liquidated = True
                equity_curve[t] = 0.0
                exposure_series[t] = 0.0
                bar_returns[t] = -1.0
                continue

        # Optional operational stop extensions (checked on bar close t, executed at close[t] conservatively)
        stopped_this_bar = False
        if qty != 0.0:
            if qty > 0:
                trailing_extreme = max(trailing_extreme, highs[t])
            else:
                trailing_extreme = min(trailing_extreme, lows[t]) if trailing_extreme > 0 else lows[t]

            if atr_stop_mult is not None and atr_arr is not None and np.isfinite(atr_arr[t]):
                dist = float(atr_stop_mult) * float(atr_arr[t])
                if (qty > 0 and closes[t] <= trailing_extreme - dist) or (qty < 0 and closes[t] >= trailing_extreme + dist):
                    stopped_this_bar = True
            if not stopped_this_bar and vol_stop_mult is not None and vol_arr is not None and np.isfinite(vol_arr[t]):
                dist_pct = float(vol_stop_mult) * float(vol_arr[t])
                if (qty > 0 and closes[t] <= entry_price * (1.0 - dist_pct)) or (
                    qty < 0 and closes[t] >= entry_price * (1.0 + dist_pct)
                ):
                    stopped_this_bar = True

        if stopped_this_bar:
            stop_px = closes[t]
            realized = qty * (stop_px - entry_price)
            stop_notional = abs(qty) * stop_px
            stop_cost = stop_notional * one_way_rate
            cash += realized - stop_cost
            total_fees_slip += stop_cost
            total_turnover_notional += stop_notional
            pnl_leg = realized - stop_cost
            if qty > 0:
                long_pnl += pnl_leg
            else:
                short_pnl += pnl_leg
            current_trade_pnl += pnl_leg
            trade_pnls.append(current_trade_pnl)
            trades += 1
            if current_trade_pnl > 0:
                wins += 1
            current_trade_pnl = 0.0
            qty = 0.0
            entry_price = 0.0
            stop_hits += 1
            if cooldown_bars > 0:
                cooldown_left = cooldown_bars

        eq_t = cash + (qty * (closes[t] - entry_price) if qty != 0.0 else 0.0)
        equity_curve[t] = max(eq_t, 0.0)
        peak_equity = max(peak_equity, equity_curve[t])
        exposure_series[t] = (abs(qty) * closes[t] / equity_curve[t]) if equity_curve[t] > 0 else 0.0
        bar_returns[t] = (equity_curve[t] / equity_curve[t - 1] - 1.0) if equity_curve[t - 1] > 0 else 0.0

    # Mark open trade PnL in attribution without forcing synthetic close
    end_eq = equity_curve[-1]
    if qty != 0.0:
        unreal = qty * (closes[-1] - entry_price)
        if qty > 0:
            long_pnl += unreal
        else:
            short_pnl += unreal

    eq_series = pd.Series(equity_curve, index=ts_idx, name="equity")
    ret_series = pd.Series(bar_returns, index=ts_idx, name="returns")
    exp_series = pd.Series(exposure_series, index=ts_idx, name="exposure")

    days_span = max((ts_idx[-1] - ts_idx[0]).total_seconds() / 86400.0, 1.0)
    years_span = days_span / 365.0
    avg_eq = float(np.mean(equity_curve)) if np.mean(equity_curve) > 0 else init_capital

    return {
        "equity_curve": eq_series,
        "bar_returns": ret_series,
        "exposure_series": exp_series,
        "init_capital": float(init_capital),
        "final_equity": float(end_eq),
        "net_return_pct": float((end_eq / init_capital - 1.0) * 100.0),
        "total_fees_slip_usdt": float(total_fees_slip),
        "total_funding_usdt": float(total_funding),
        "annual_cost_drag_pct": float((total_fees_slip - min(total_funding, 0.0)) / init_capital / years_span * 100.0),
        "annual_turnover": float((total_turnover_notional / avg_eq) / years_span),
        "avg_exposure": float(np.mean(exposure_series)),
        "long_pnl_usdt": float(long_pnl),
        "short_pnl_usdt": float(short_pnl),
        "trades": int(trades),
        "win_rate_pct": float((wins / trades) * 100.0) if trades > 0 else 0.0,
        "trade_pnls": trade_pnls,
        "liquidated": bool(liquidated),
        "stop_hits": int(stop_hits),
        "circuit_breaker_hits": int(circuit_breaker_hits),
        "lot_rejections": int(lot_rejections),
        "lot_free_diagnostic": bool(lot_free_diagnostic),
        "years_span": float(years_span),
    }
