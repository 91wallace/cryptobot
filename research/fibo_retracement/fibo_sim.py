"""Event-driven simulator for the Fibonacci retracement study.

The simulator is deliberately conservative: whenever the intrabar path is
ambiguous the worst outcome for the strategy is assumed (stop before target,
no target on the entry bar, no price improvement on limit fills).

One instance runs a single ``(pair, timeframe, variant, scenario)``
combination.  Variants and pairs are fully independent.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP
from typing import Dict, List, Optional, Tuple

import numpy as np

from fibo_data import Bars, ContractMeta, FundingSeries
from fibo_spec import (
    ENTRY_DELAY,
    LIQUIDATION_FEE,
    MAKER_FEE,
    MAX_LEVERAGE,
    MAX_NOTIONAL_USDT,
    ORDER_TTL_BARS,
    RISK_PER_TRADE_USDT,
    SCENARIOS,
    TAKER_FEE,
    TARGET_B_EXTENSION,
    VariantSpec,
)
from fibo_swings import PivotSet, Signal, detect_pivots, signals_by_confirmation

EPS = 1e-9


# ---------------------------------------------------------------------------
# Numeric helpers (tick-aware comparisons)
# ---------------------------------------------------------------------------
def _tol(x: float) -> float:
    return EPS * max(1.0, abs(x))


def le(a: float, b: float) -> bool:
    return a <= b + _tol(b)


def ge(a: float, b: float) -> bool:
    return a >= b - _tol(b)


def lt(a: float, b: float) -> bool:
    return a < b - _tol(b)


def gt(a: float, b: float) -> bool:
    return a > b + _tol(b)


def _dec(x: float) -> Decimal:
    return Decimal(str(x))


def _snap(q: Decimal) -> Decimal:
    """Snap a quotient to its nearest integer when float noise is < 1e-9."""
    nearest = q.to_integral_value(rounding=ROUND_HALF_UP)
    return nearest if abs(q - nearest) < Decimal("1e-9") else q


def round_tick(price: float, tick: float, mode: str) -> float:
    """Round ``price`` to a multiple of ``tick`` (floor/ceil)."""
    if not math.isfinite(price) or tick <= 0:
        return float("nan")
    d, t = _dec(price), _dec(tick)
    q = _snap(d / t)
    rounding = ROUND_FLOOR if mode == "floor" else ROUND_CEILING
    return float(q.to_integral_value(rounding=rounding) * t)


def floor_to_step(value: float, step: float) -> float:
    if step <= 0:
        return value
    d, s = _dec(value), _dec(step)
    q = _snap(d / s)
    return float(q.to_integral_value(rounding=ROUND_FLOOR) * s)


# ---------------------------------------------------------------------------
# Context shared by all variants of one pair/timeframe
# ---------------------------------------------------------------------------
@dataclass
class MarketContext:
    bars: Bars
    meta: ContractMeta
    funding: FundingSeries
    signals: List[Signal]
    atr: np.ndarray
    pivots: PivotSet
    valid_by_c: Dict[int, List[Signal]]
    conf_indices: np.ndarray
    n_valid_signals: int


def build_context(
    bars: Bars,
    meta: ContractMeta,
    funding: FundingSeries,
    signals: List[Signal],
    atr: np.ndarray,
    pivots: Optional[PivotSet] = None,
) -> MarketContext:
    if pivots is None:
        pivots = detect_pivots(bars)
    valid = [s for s in signals if s.valid]
    by_c = signals_by_confirmation(valid)
    conf = np.array(sorted(by_c.keys()), dtype=np.int64)
    return MarketContext(bars, meta, funding, signals, atr, pivots, by_c, conf, len(valid))


@dataclass(frozen=True)
class ScenarioParams:
    name: str
    slippage: float
    target_taker: bool

    @classmethod
    def get(cls, name: str) -> "ScenarioParams":
        raw = SCENARIOS[name]
        return cls(name=name, slippage=float(raw["slippage"]), target_taker=bool(raw["target_taker"]))


# ---------------------------------------------------------------------------
# Order / position state
# ---------------------------------------------------------------------------
@dataclass
class Pending:
    signal: Signal
    direction: int
    entry_price: float
    stop: float
    target: float
    p0786: float
    start_idx: int
    expiry_idx: int
    qty: float
    contracts: float
    effective_risk: float
    notional: float
    capped: bool
    p_liq: float
    placed_at: int


@dataclass
class Position:
    signal: Signal
    direction: int
    entry_idx: int
    entry_bar_open: int
    entry_price: float
    entry_exec: float
    stop: float
    target: float
    p0786: float
    qty: float
    contracts: float
    effective_risk: float
    notional: float
    margin: float
    p_liq: float
    capped: bool
    entry_fee: float
    entry_slip: float
    entry_fee_is_maker: bool
    gap_entry: bool
    target_taker: bool
    slippage: float
    gap_during_position: bool = False


@dataclass
class VariantResult:
    variant: str
    scenario: str
    pair: str
    timeframe: str
    trades: List[Dict[str, object]] = field(default_factory=list)
    counters: Counter = field(default_factory=Counter)
    n_valid_signals: int = 0


# ---------------------------------------------------------------------------
# Setup prices / sizing / liquidation
# ---------------------------------------------------------------------------
def setup_prices(sig: Signal, variant: VariantSpec, meta: ContractMeta) -> Dict[str, float]:
    long = sig.direction == 1
    tick = meta.tick_size
    level = variant.level
    if long:
        p_l = round_tick(sig.E - level * sig.S, tick, "floor") if level is not None else float("nan")
        stop = sig.origin_price
        target = sig.E if variant.target == "A" else round_tick(
            sig.origin_price + TARGET_B_EXTENSION * sig.S, tick, "ceil"
        )
    else:
        p_l = round_tick(sig.E + level * sig.S, tick, "ceil") if level is not None else float("nan")
        stop = sig.origin_price
        target = sig.E if variant.target == "A" else round_tick(
            sig.origin_price - TARGET_B_EXTENSION * sig.S, tick, "floor"
        )
    return {"entry": p_l, "stop": stop, "target": target, "p0786": sig.p0786}


def compute_sizing(meta: ContractMeta, entry: float, stop: float) -> Optional[Dict[str, float]]:
    """Risk-based sizing, 5x notional cap and lot rounding (downwards)."""
    dist = abs(entry - stop)
    if dist <= 0 or entry <= 0:
        return None
    qty = RISK_PER_TRADE_USDT / dist
    notional = qty * entry
    capped = False
    if notional > MAX_NOTIONAL_USDT:
        qty = MAX_NOTIONAL_USDT / entry
        capped = True
    contracts = floor_to_step(qty / meta.multiplier, meta.lot_size)
    min_contracts = max(meta.min_contracts, meta.lot_size)
    if contracts < min_contracts - 1e-12:
        return None
    qty_eff = contracts * meta.multiplier
    effective_risk = qty_eff * dist
    notional_eff = qty_eff * entry
    if effective_risk <= 0:
        return None
    return {
        "qty": qty_eff,
        "contracts": contracts,
        "effective_risk": effective_risk,
        "notional": notional_eff,
        "capped": capped,
    }


def liquidation_price(entry: float, direction: int, mmr: float, taker_fee: float) -> float:
    if direction == 1:
        return entry * (1.0 - 1.0 / MAX_LEVERAGE + mmr + taker_fee)
    return entry * (1.0 + 1.0 / MAX_LEVERAGE - mmr - taker_fee)


def liquidation_eligible(entry: float, stop: float, p_liq: float) -> bool:
    dist_stop = abs(entry - stop)
    dist_liq = abs(entry - p_liq)
    if dist_liq <= 0:
        return False
    return dist_stop <= 0.80 * dist_liq


def _prepare_risk(
    ctx: MarketContext, entry: float, stop: float, direction: int
) -> Tuple[Optional[Dict[str, float]], Optional[float], str]:
    meta = ctx.meta
    if entry <= 0 or stop <= 0:
        return None, None, "invalid_price"
    if direction == 1 and not lt(stop, entry):
        return None, None, "invalid_price"
    if direction == -1 and not gt(stop, entry):
        return None, None, "invalid_price"
    sizing = compute_sizing(meta, entry, stop)
    if sizing is None:
        return None, None, "min_lot"
    mmr = meta.mmr_for_notional(sizing["notional"])
    p_liq = liquidation_price(entry, direction, mmr, meta.taker_fee)
    if not liquidation_eligible(entry, stop, p_liq):
        return sizing, p_liq, "liq_ineligible"
    return sizing, p_liq, ""


# ---------------------------------------------------------------------------
# Funding
# ---------------------------------------------------------------------------
def funding_cost(
    ctx: MarketContext,
    entry_bar_open: int,
    exit_bar_open: int,
    direction: int,
    qty: float,
    counters: Counter,
) -> float:
    """Funding paid (positive) or received (negative) in USDT.

    Real settlement timestamps from the downloaded file are applied over
    ``(entry_bar_open, exit_bar_open]``.  Grid cuts absent from the file are
    assumed to have rate 0 and are counted.
    """
    fs = ctx.funding
    bars = ctx.bars
    if exit_bar_open <= entry_bar_open:
        return 0.0
    cost = 0.0
    lo = int(np.searchsorted(fs.ts, entry_bar_open, side="right"))
    hi = int(np.searchsorted(fs.ts, exit_bar_open, side="right"))
    for j in range(lo, hi):
        T = int(fs.ts[j])
        rate = float(fs.rate[j])
        ref_idx = bars.ts_to_index(T - bars.tf_ms)
        if ref_idx is None or not bars.present[ref_idx]:
            idx = int(np.searchsorted(bars.ts, T, side="left")) - 1
            while idx >= 0 and not bars.present[idx]:
                idx -= 1
            if idx < 0:
                counters["funding_ref_missing"] += 1
                continue
            counters["funding_ref_fallback"] += 1
            ref_idx = idx
        ref_price = float(bars.close[ref_idx])
        flow = -direction * qty * ref_price * rate
        cost += -flow
    missing = fs.missing_in_window(entry_bar_open, exit_bar_open)
    counters["funding_cuts_touched"] += (hi - lo) + len(missing)
    if missing:
        counters["funding_cuts_missing"] += len(missing)
    return cost


# ---------------------------------------------------------------------------
# Trade construction
# ---------------------------------------------------------------------------
def _trade_dict(
    ctx: MarketContext,
    pos: Position,
    k: int,
    exit_reason: str,
    exit_ideal: float,
    exit_exec: float,
    gross: float,
    maker_fee: float,
    taker_fee: float,
    slippage: float,
    funding: float,
    counters: Counter,
    *,
    fill_stop_same_bar: bool = False,
    stop_target_same_bar: bool = False,
    gap_stop: bool = False,
    zero_vol_exit: bool = False,
    liquidated: bool = False,
) -> Dict[str, object]:
    bars = ctx.bars
    fees = maker_fee + taker_fee
    net = gross - fees - slippage - funding
    risk = pos.effective_risk
    ambiguous = bool(fill_stop_same_bar or stop_target_same_bar)
    if fill_stop_same_bar:
        counters["fill_stop_same_bar"] += 1
    if stop_target_same_bar:
        counters["stop_target_same_bar"] += 1
    return {
        "pair": bars.pair,
        "timeframe": bars.timeframe,
        "variant": "",  # filled by the caller
        "scenario": "",  # filled by the caller
        "direction": pos.direction,
        "signal_t": pos.signal.t,
        "signal_c": pos.signal.c,
        "signal_confirm_ts": pos.signal.confirm_ts,
        "origin_idx": pos.signal.o_idx,
        "entry_idx": pos.entry_idx,
        "entry_ts": pos.entry_bar_open,
        "entry_price": pos.entry_price,
        "entry_exec": pos.entry_exec,
        "stop_price": pos.stop,
        "target_price": pos.target,
        "p_liq": pos.p_liq,
        "exit_idx": k,
        "exit_ts": int(bars.ts[k]),
        "exit_reason": exit_reason,
        "exit_price_ideal": exit_ideal,
        "exit_price_exec": exit_exec,
        "qty": pos.qty,
        "contracts": pos.contracts,
        "effective_risk": risk,
        "notional": pos.notional,
        "capped_5x": int(pos.capped),
        "gross_pnl": gross,
        "maker_fee": maker_fee,
        "taker_fee": taker_fee,
        "slippage_cost": slippage,
        "funding_cost": funding,
        "net_pnl": net,
        "R_gross": gross / risk if risk else float("nan"),
        "fees_R": fees / risk if risk else float("nan"),
        "slippage_R": slippage / risk if risk else float("nan"),
        "funding_R": funding / risk if risk else float("nan"),
        "R_net": net / risk if risk else float("nan"),
        "gap_entry": int(pos.gap_entry),
        "gap_stop": int(gap_stop),
        "gap": int(pos.gap_entry or gap_stop),
        "gap_during_position": int(pos.gap_during_position),
        "ambiguous": int(ambiguous),
        "liquidated": int(liquidated),
        "zero_vol": int(zero_vol_exit),
        "zero_vol_exit": int(zero_vol_exit),
        "fill_stop_same_bar": int(fill_stop_same_bar),
        "stop_target_same_bar": int(stop_target_same_bar),
    }


def _close_stop(
    ctx: MarketContext,
    pos: Position,
    k: int,
    counters: Counter,
    *,
    same_bar_fill: bool = False,
    stop_target_same_bar: bool = False,
) -> Dict[str, object]:
    bars = ctx.bars
    o, l, h, v = bars.open[k], bars.low[k], bars.high[k], bars.volume[k]
    flat = o == h == l == bars.close[k]
    illiquid = v == 0 or flat
    long = pos.direction == 1
    if long:
        gap = lt(o, pos.stop)
        ideal = float(o) if gap else pos.stop
        slip_mult = 2.0 if illiquid else 1.0
        exec_price = ideal * (1.0 - pos.slippage * slip_mult)
    else:
        gap = gt(o, pos.stop)
        ideal = float(o) if gap else pos.stop
        slip_mult = 2.0 if illiquid else 1.0
        exec_price = ideal * (1.0 + pos.slippage * slip_mult)
    slip_cost = pos.qty * abs(exec_price - ideal) + pos.entry_slip
    exit_fee = pos.qty * exec_price * TAKER_FEE
    funding = funding_cost(ctx, pos.entry_bar_open, int(bars.ts[k]), pos.direction, pos.qty, counters)
    gross = pos.direction * (ideal - pos.entry_price) * pos.qty
    if gap:
        counters["gap_exec"] += 1
    if illiquid:
        counters["zero_vol_exit"] += 1
    maker_fee = pos.entry_fee if pos.entry_fee_is_maker else 0.0
    taker_fee = exit_fee + (0.0 if pos.entry_fee_is_maker else pos.entry_fee)
    return _trade_dict(
        ctx, pos, k, "stop", ideal, exec_price, gross, maker_fee, taker_fee, slip_cost, funding,
        counters, fill_stop_same_bar=same_bar_fill, stop_target_same_bar=stop_target_same_bar,
        gap_stop=gap, zero_vol_exit=illiquid,
    )


def _close_target(
    ctx: MarketContext, pos: Position, k: int, counters: Counter, *, stop_target_same_bar: bool = False
) -> Dict[str, object]:
    long = pos.direction == 1
    ideal = pos.target
    if pos.target_taker:
        exec_price = ideal * (1.0 - pos.slippage) if long else ideal * (1.0 + pos.slippage)
        fee = pos.qty * exec_price * TAKER_FEE
        maker_fee = pos.entry_fee if pos.entry_fee_is_maker else 0.0
        taker_fee = fee + (0.0 if pos.entry_fee_is_maker else pos.entry_fee)
        is_maker_exit = False
    else:
        exec_price = ideal
        fee = pos.qty * exec_price * MAKER_FEE
        maker_fee = fee + (pos.entry_fee if pos.entry_fee_is_maker else 0.0)
        taker_fee = 0.0 if pos.entry_fee_is_maker else pos.entry_fee
    slip_cost = pos.qty * abs(exec_price - ideal) + pos.entry_slip
    funding = funding_cost(
        ctx, pos.entry_bar_open, int(ctx.bars.ts[k]), pos.direction, pos.qty, counters
    )
    gross = pos.direction * (ideal - pos.entry_price) * pos.qty
    return _trade_dict(
        ctx, pos, k, "target", ideal, exec_price, gross, maker_fee, taker_fee, slip_cost, funding,
        counters, stop_target_same_bar=stop_target_same_bar,
    )


def _close_liquidation(ctx: MarketContext, pos: Position, k: int, counters: Counter) -> Dict[str, object]:
    """Liquidation loss = initial margin + liquidation fee (per the spec).

    The entry fee is absorbed in this simplified loss model; funding accrued
    until the liquidation bar is still charged.
    """
    funding = funding_cost(
        ctx, pos.entry_bar_open, int(ctx.bars.ts[k]), pos.direction, pos.qty, counters
    )
    margin = pos.margin
    liq_fee = pos.notional * LIQUIDATION_FEE
    gross = -margin
    maker_fee = 0.0
    taker_fee = liq_fee
    counters["liquidated"] += 1
    return _trade_dict(
        ctx, pos, k, "liquidation", pos.p_liq, pos.p_liq, gross, maker_fee, taker_fee, 0.0,
        funding, counters, liquidated=True,
    )


# ---------------------------------------------------------------------------
# Position bar processing
# ---------------------------------------------------------------------------
def _process_position_bar(
    ctx: MarketContext, pos: Position, k: int, counters: Counter
) -> Optional[Dict[str, object]]:
    bars = ctx.bars
    o, h, l, v = bars.open[k], bars.high[k], bars.low[k], bars.volume[k]
    long = pos.direction == 1

    # Gap through the liquidation price: liquidated before the stop.
    if (long and le(o, pos.p_liq)) or (not long and ge(o, pos.p_liq)):
        return _close_liquidation(ctx, pos, k, counters)

    flat = o == h == l == bars.close[k]
    illiquid = v == 0 or flat

    # Stop has priority over the target.
    stop_hit = le(l, pos.stop) if long else ge(h, pos.stop)
    if stop_hit:
        target_hit = ge(h, pos.target) if long else le(l, pos.target)
        both = bool(target_hit and not illiquid)
        return _close_stop(ctx, pos, k, counters, stop_target_same_bar=both)

    # Target.
    if not illiquid:
        if pos.target_taker:
            target_hit = ge(h, pos.target) if long else le(l, pos.target)
        else:
            tick = ctx.meta.tick_size
            target_hit = ge(h, pos.target + tick) if long else le(l, pos.target - tick)
        if target_hit:
            return _close_target(ctx, pos, k, counters)
    return None


# ---------------------------------------------------------------------------
# Limit order placement
# ---------------------------------------------------------------------------
def _try_limit_order(
    ctx: MarketContext,
    sig: Signal,
    variant: VariantSpec,
    confirm_idx: int,
    counters: Counter,
) -> Optional[Pending]:
    bars = ctx.bars
    long = sig.direction == 1
    prices = setup_prices(sig, variant, ctx.meta)
    entry, stop, target = prices["entry"], prices["stop"], prices["target"]
    tick = ctx.meta.tick_size
    if not (math.isfinite(entry) and math.isfinite(target) and entry > 0 and target > 0):
        counters["discard_invalid_price"] += 1
        return None
    if (long and not gt(target, entry)) or (not long and not lt(target, entry)):
        counters["discard_invalid_price"] += 1
        return None

    # 1) level already touched before confirmation
    window = slice(sig.t + 1, sig.c + 1)
    touched = le(float(np.nanmin(bars.low[window])), entry) if long else ge(
        float(np.nanmax(bars.high[window])), entry
    )
    if touched:
        counters["discard_level_touched"] += 1
        return None

    # 2) degenerate 1R
    dist = (entry - stop) if long else (stop - entry)
    if dist < 3 * tick - _tol(3 * tick):
        counters["discard_degenerate"] += 1
        return None

    # 3) sizing (min lot) and liquidation eligibility
    sizing, p_liq, reason = _prepare_risk(ctx, entry, stop, sig.direction)
    if sizing is None or reason:
        counters[f"discard_{reason}"] += 1
        return None
    if sizing["capped"]:
        counters["capped_5x"] += 1

    counters["orders_placed"] += 1
    return Pending(
        signal=sig,
        direction=sig.direction,
        entry_price=entry,
        stop=stop,
        target=target,
        p0786=prices["p0786"],
        start_idx=confirm_idx + ENTRY_DELAY,
        expiry_idx=confirm_idx + ENTRY_DELAY + ORDER_TTL_BARS - 1,
        qty=sizing["qty"],
        contracts=sizing["contracts"],
        effective_risk=sizing["effective_risk"],
        notional=sizing["notional"],
        capped=sizing["capped"],
        p_liq=float(p_liq),
        placed_at=confirm_idx,
    )


# ---------------------------------------------------------------------------
# Pending order bar processing
# ---------------------------------------------------------------------------
def _process_pending_bar(
    ctx: MarketContext,
    pending: Pending,
    k: int,
    scen: ScenarioParams,
    counters: Counter,
) -> Tuple[Optional[Position], Optional[Dict[str, object]]]:
    """Returns ``(new_position, closed_trade)``."""
    if k < pending.start_idx:
        return None, None
    bars = ctx.bars
    long = pending.direction == 1
    tick = ctx.meta.tick_size
    o, h, l, v = bars.open[k], bars.high[k], bars.low[k], bars.volume[k]
    flat = o == h == l == bars.close[k]

    # 1) extreme break cancels before a fill, even on the same bar.
    if (long and gt(h, pending.signal.E)) or (not long and lt(l, pending.signal.E)):
        counters["cancel_break_extreme"] += 1
        return None, None

    # 2) limit fill: at least one tick beyond the level, on a liquid bar.
    liquid = v > 0 and not flat
    if not liquid:
        return None, None
    filled = le(l, pending.entry_price - tick) if long else ge(h, pending.entry_price + tick)
    if not filled:
        return None, None

    counters["filled"] += 1
    gap_entry = lt(o, pending.entry_price) if long else gt(o, pending.entry_price)
    if gap_entry:
        counters["gap_entry"] += 1
    entry_fee = pending.qty * pending.entry_price * MAKER_FEE
    pos = Position(
        signal=pending.signal,
        direction=pending.direction,
        entry_idx=k,
        entry_bar_open=int(bars.ts[k]),
        entry_price=pending.entry_price,
        entry_exec=pending.entry_price,
        stop=pending.stop,
        target=pending.target,
        p0786=pending.p0786,
        qty=pending.qty,
        contracts=pending.contracts,
        effective_risk=pending.effective_risk,
        notional=pending.notional,
        margin=pending.notional / MAX_LEVERAGE,
        p_liq=pending.p_liq,
        capped=pending.capped,
        entry_fee=entry_fee,
        entry_slip=0.0,
        entry_fee_is_maker=True,
        gap_entry=gap_entry,
        target_taker=scen.target_taker,
        slippage=scen.slippage,
    )

    # 3) same-bar stop (worst case); target is not eligible on the fill bar.
    if (long and le(l, pos.stop)) or (not long and ge(h, pos.stop)):
        if (long and le(o, pos.p_liq)) or (not long and ge(o, pos.p_liq)):
            return None, _close_liquidation(ctx, pos, k, counters)
        return None, _close_stop(ctx, pos, k, counters, same_bar_fill=True)
    return pos, None


# ---------------------------------------------------------------------------
# Baseline entry
# ---------------------------------------------------------------------------
def _try_baseline_entry(
    ctx: MarketContext,
    sig: Signal,
    variant: VariantSpec,
    scen: ScenarioParams,
    k: int,
    counters: Counter,
) -> Tuple[Optional[Position], Optional[Dict[str, object]]]:
    bars = ctx.bars
    if not bars.present[k]:
        counters["discard_baseline_gap"] += 1
        return None, None
    long = sig.direction == 1
    prices = setup_prices(sig, variant, ctx.meta)
    stop, target, p0786 = prices["stop"], prices["target"], prices["p0786"]
    entry = float(bars.open[k])
    if entry <= 0:
        counters["discard_invalid_price"] += 1
        return None, None
    if long:
        if le(entry, stop):
            counters["discard_baseline_reval_stop"] += 1
            return None, None
        if lt(entry, p0786):
            counters["discard_baseline_reval_0786"] += 1
            return None, None
        if ge(entry, target):
            counters["discard_baseline_reval_target"] += 1
            return None, None
        if variant.baseline_requires_1r and lt(target - entry, entry - stop):
            counters["discard_baseline_1r"] += 1
            return None, None
    else:
        if ge(entry, stop):
            counters["discard_baseline_reval_stop"] += 1
            return None, None
        if gt(entry, p0786):
            counters["discard_baseline_reval_0786"] += 1
            return None, None
        if le(entry, target):
            counters["discard_baseline_reval_target"] += 1
            return None, None
        if variant.baseline_requires_1r and lt(entry - target, stop - entry):
            counters["discard_baseline_1r"] += 1
            return None, None

    sizing, p_liq, reason = _prepare_risk(ctx, entry, stop, sig.direction)
    if sizing is None or reason:
        counters[f"discard_{reason}"] += 1
        return None, None
    if sizing["capped"]:
        counters["capped_5x"] += 1

    exec_price = entry * (1.0 + scen.slippage) if long else entry * (1.0 - scen.slippage)
    slip_cost = sizing["qty"] * abs(exec_price - entry)
    entry_fee = sizing["qty"] * exec_price * TAKER_FEE
    counters["baseline_entered"] += 1
    pos = Position(
        signal=sig,
        direction=sig.direction,
        entry_idx=k,
        entry_bar_open=int(bars.ts[k]),
        entry_price=entry,
        entry_exec=exec_price,
        stop=stop,
        target=target,
        p0786=p0786,
        qty=sizing["qty"],
        contracts=sizing["contracts"],
        effective_risk=sizing["effective_risk"],
        notional=sizing["notional"],
        margin=sizing["notional"] / MAX_LEVERAGE,
        p_liq=float(p_liq),
        capped=sizing["capped"],
        entry_fee=entry_fee,
        entry_slip=slip_cost,
        entry_fee_is_maker=False,
        gap_entry=False,
        target_taker=scen.target_taker,
        slippage=scen.slippage,
    )
    # Same-bar stop on the entry bar; target is blocked on the entry bar.
    h, l = bars.high[k], bars.low[k]
    if (long and le(l, pos.stop)) or (not long and ge(h, pos.stop)):
        trade = _close_stop(ctx, pos, k, counters, same_bar_fill=True)
        return None, trade
    return pos, None


# ---------------------------------------------------------------------------
# Simulator
# ---------------------------------------------------------------------------
def simulate_variant(
    ctx: MarketContext,
    variant: VariantSpec,
    scenario_name: str,
    collect_trades: bool = True,
) -> VariantResult:
    scen = ScenarioParams.get(scenario_name)
    bars = ctx.bars
    piv = ctx.pivots
    counters: Counter = Counter()
    trades: List[Dict[str, object]] = []
    result = VariantResult(variant.name, scenario_name, bars.pair, bars.timeframe, trades, counters, ctx.n_valid_signals)

    for sig in ctx.signals:
        if sig.valid:
            counters["signals_valid"] += 1
        else:
            counters[f"signal_invalid_{sig.reject_reason}"] += 1

    pending: Optional[Pending] = None
    position: Optional[Position] = None
    scheduled: List[Tuple[int, Signal]] = []
    k = 0
    sig_ptr = 0
    conf = ctx.conf_indices

    while k < bars.n:
        if pending is None and position is None and not scheduled:
            while sig_ptr < len(conf) and conf[sig_ptr] < k:
                sig_ptr += 1
            if sig_ptr >= len(conf):
                break
            k = int(conf[sig_ptr])

        # --- bar open: scheduled baseline entries -------------------------
        if scheduled:
            due = [item for item in scheduled if item[0] == k]
            if due:
                scheduled = [item for item in scheduled if item[0] != k]
                for _, sig in due:
                    if position is not None:
                        counters["discard_position_open"] += 1
                        counters["baseline_discard_position_open"] += 1
                        continue
                    position, closed = _try_baseline_entry(ctx, sig, variant, scen, k, counters)
                    if closed is not None:
                        closed["variant"] = variant.name
                        closed["scenario"] = scenario_name
                        counters["closed"] += 1
                        if collect_trades:
                            trades.append(closed)

        # --- missing bar ---------------------------------------------------
        if not bars.present[k]:
            if pending is not None:
                counters["cancel_gap"] += 1
                pending = None
            if position is not None:
                position.gap_during_position = True
                counters["gap_during_position_bars"] += 1
            k += 1
            continue

        # --- intrabar events ----------------------------------------------
        if pending is not None:
            new_pos, closed = _process_pending_bar(ctx, pending, k, scen, counters)
            if closed is not None:
                closed["variant"] = variant.name
                closed["scenario"] = scenario_name
                counters["closed"] += 1
                if collect_trades:
                    trades.append(closed)
            if new_pos is not None or closed is not None:
                pending = None
            if new_pos is not None:
                position = new_pos
        elif position is not None and k > position.entry_idx:
            trade = _process_position_bar(ctx, position, k, counters)
            if trade is not None:
                trade["variant"] = variant.name
                trade["scenario"] = scenario_name
                counters["closed"] += 1
                if collect_trades:
                    trades.append(trade)
                position = None

        # --- close events ---------------------------------------------------
        if pending is not None:
            long = pending.direction == 1
            close = float(bars.close[k])
            if (long and lt(close, pending.p0786)) or (not long and gt(close, pending.p0786)):
                counters["cancel_0786"] += 1
                pending = None
            elif k >= pending.expiry_idx:
                counters["cancel_expiry"] += 1
                pending = None

        for sig in ctx.valid_by_c.get(k, []):
            if position is not None:
                counters["discard_position_open"] += 1
                continue
            if variant.is_baseline:
                scheduled.append((k + 1, sig))
                counters["baseline_signals"] += 1
                continue
            if pending is not None:
                counters["cancel_new_swing"] += 1
                pending = None
            pending = _try_limit_order(ctx, sig, variant, k, counters)

        if pending is not None:
            if pending.direction == 1 and piv.bottom_confirmed_at[k]:
                counters["cancel_opposite_pivot"] += 1
                pending = None
            elif pending.direction == -1 and piv.top_confirmed_at[k]:
                counters["cancel_opposite_pivot"] += 1
                pending = None

        k += 1

    if position is not None:
        counters["open_end"] += 1
    if pending is not None:
        counters["pending_end"] += 1
    return result
