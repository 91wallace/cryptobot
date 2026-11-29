"""Causal bar-by-bar backtest engine, portfolio risk manager, and metrics for Fimathe CA+C1."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .state_machine import (
    Candle,
    CycleState,
    FimatheConfig,
    FimatheCycleMachine,
    PendingOrder,
    compute_causal_atr,
)


def _parse_hhmm(hhmm: str) -> Tuple[int, int]:
    parts = hhmm.strip().split(":")
    return int(parts[0]), int(parts[1])


@dataclass
class OpenPosition:
    session_id: str
    cycle_id: int
    side: str  # LONG | SHORT
    entry_bar_idx: int
    entry_ts: pd.Timestamp
    entry_mid_px: float
    entry_exec_px: float
    contracts: float
    qty_base: float
    notional_usdt: float
    initial_sl: float
    current_sl: float
    tp1_price: float
    tp2_price: float
    target_mode: str
    active_tp: float
    tp1_hit: bool
    planned_risk_usdt: float
    effective_risk_pct: float
    entry_fee_usdt: float
    entry_spread_usdt: float
    entry_slip_usdt: float
    funding_pnl_usdt: float = 0.0
    is_continuity: Optional[bool] = None
    is_flip: bool = False
    flip_mode: str = "DESATIVADO"
    box_h: float = 0.0
    c1_dir: str = ""
    trigger_ts: Optional[pd.Timestamp] = None


@dataclass
class TradeRecord:
    session_id: str
    cycle_id: int
    side: str
    entry_bar_idx: int
    exit_bar_idx: int
    entry_ts: str
    exit_ts: str
    entry_mid_px: float
    entry_exec_px: float
    exit_mid_px: float
    exit_exec_px: float
    contracts: float
    qty_base: float
    notional_usdt: float
    initial_sl: float
    active_tp: float
    exit_reason: str  # SL | BE | TP1 | TP2
    gross_pnl_usdt: float
    fees_usdt: float
    spread_usdt: float
    slippage_usdt: float
    funding_pnl_usdt: float
    net_pnl_usdt: float
    planned_risk_usdt: float
    r_multiple: float
    effective_risk_pct: float
    effective_leverage: float
    bars_held: int
    is_continuity: Optional[bool]
    is_flip: bool
    flip_mode: str
    box_h: float
    c1_dir: str


def _safe_mean(vals: List[float]) -> Optional[float]:
    return round(float(np.mean(vals)), 6) if vals else None


def _safe_median(vals: List[float]) -> Optional[float]:
    return round(float(np.median(vals)), 6) if vals else None


def _compute_metrics(
    cfg: FimatheConfig,
    trades: List[TradeRecord],
    equity_curve: List[float],
    timestamps: List[pd.Timestamp],
    machines: Dict[str, FimatheCycleMachine],
    op_stats: Dict[str, Any],
    total_eval_bars: int,
    window_start_equity: Optional[float] = None,
) -> Dict[str, Any]:
    init_cap = window_start_equity if window_start_equity is not None else cfg.initial_capital_usdt
    final_eq = equity_curve[-1] if equity_curve else init_cap

    eq_arr = np.array(equity_curve, dtype=np.float64) if equity_curve else np.array([init_cap], dtype=np.float64)
    peaks = np.maximum.accumulate(eq_arr)
    dd_arr = (eq_arr - peaks) / np.where(peaks > 0, peaks, 1.0)
    max_dd_pct = float(abs(dd_arr.min()) * 100.0) if len(dd_arr) else 0.0

    gross_pnl_total = sum(t.gross_pnl_usdt for t in trades)
    net_pnl_total = sum(t.net_pnl_usdt for t in trades)
    fees_total = sum(t.fees_usdt for t in trades)
    spread_total = sum(t.spread_usdt for t in trades)
    slip_total = sum(t.slippage_usdt for t in trades)
    funding_total = sum(t.funding_pnl_usdt for t in trades)

    wins = [t.net_pnl_usdt for t in trades if t.net_pnl_usdt > 0]
    losses = [t.net_pnl_usdt for t in trades if t.net_pnl_usdt < 0]
    n_trades = len(trades)
    win_rate_pct = (len(wins) / n_trades * 100.0) if n_trades > 0 else 0.0
    avg_win = float(np.mean(wins)) if wins else 0.0
    avg_loss = float(np.mean(losses)) if losses else 0.0
    sum_wins = sum(wins)
    sum_losses = abs(sum(losses))
    profit_factor = (sum_wins / sum_losses) if sum_losses > 1e-12 else (999.0 if sum_wins > 0 else 0.0)
    payoff = (avg_win / abs(avg_loss)) if abs(avg_loss) > 1e-12 else (999.0 if avg_win > 0 else 0.0)
    expectancy_usdt = (net_pnl_total / n_trades) if n_trades > 0 else 0.0
    r_vals = [t.r_multiple for t in trades]
    expectancy_r = float(np.mean(r_vals)) if r_vals else 0.0

    # Max losing streak
    max_loss_streak = 0
    cur_streak = 0
    for t in trades:
        if t.net_pnl_usdt < 0:
            cur_streak += 1
            if cur_streak > max_loss_streak:
                max_loss_streak = cur_streak
        elif t.net_pnl_usdt > 0:
            cur_streak = 0

    # Daily equity returns for Sharpe / Sortino / Calmar
    sharpe = 0.0
    sortino = 0.0
    calmar = 0.0
    if len(equity_curve) == len(timestamps) and len(timestamps) >= 2:
        eq_s = pd.Series(equity_curve, index=pd.DatetimeIndex(timestamps))
        daily_eq = eq_s.resample("1D").last().dropna()
        if len(daily_eq) >= 3:
            daily_ret = daily_eq.pct_change().dropna()
            std_d = float(daily_ret.std(ddof=1))
            mean_d = float(daily_ret.mean())
            if std_d > 1e-12:
                sharpe = (mean_d / std_d) * math.sqrt(365.0)
            down = daily_ret[daily_ret < 0]
            down_std = float(np.sqrt(np.mean(np.square(down)))) if len(down) > 0 else 0.0
            if down_std > 1e-12:
                sortino = (mean_d / down_std) * math.sqrt(365.0)
            span_days = max(1.0, (timestamps[-1] - timestamps[0]).total_seconds() / 86400.0)
            cagr_pct = ((final_eq / init_cap) ** (365.0 / span_days) - 1.0) * 100.0 if final_eq > 0 else -100.0
            if max_dd_pct > 1e-9:
                calmar = cagr_pct / max_dd_pct

    # Structural metrics aggregated across machines
    canais_formados = sum(m.canais_formados for m in machines.values())
    canais_invalidos = sum(m.canais_invalidos for m in machines.values())
    c1_sup = sum(m.c1_superior for m in machines.values())
    c1_inf = sum(m.c1_inferior for m in machines.values())
    romp_cont = sum(m.rompimento_continuidade for m in machines.values())
    romp_opp = sum(m.rompimento_contrario for m in machines.values())
    ciclos_sem_entrada = sum(m.ciclos_sem_entrada for m in machines.values())
    retornos_caixa = sum(m.retornos_caixa for m in machines.values())
    kid_form = sum(m.kid_bengala_formacao for m in machines.values())
    kid_ent = sum(m.kid_bengala_entrada for m in machines.values())
    all_h = [v for m in machines.values() for v in m.ca_h_list]
    all_h_pct = [v for m in machines.values() for v in m.ca_h_pct_list]
    all_b2c1 = [float(v) for m in machines.values() for v in m.bars_to_c1_list]
    all_b2ent = [float(v) for m in machines.values() for v in m.bars_to_entry_list]

    # Operational stats
    stops_cnt = sum(1 for t in trades if t.exit_reason == "SL")
    be_cnt = sum(1 for t in trades if t.exit_reason == "BE")
    tp1_cnt = sum(1 for t in trades if t.exit_reason == "TP1")
    tp2_cnt = sum(1 for t in trades if t.exit_reason == "TP2")
    bars_held_list = [float(t.bars_held) for t in trades]
    eff_lev_list = [t.effective_leverage for t in trades]
    eff_risk_list = [t.effective_risk_pct for t in trades]

    # Per-session breakdown
    by_session: Dict[str, Any] = {}
    for sid in machines:
        st = [t for t in trades if t.session_id == sid]
        s_net = sum(t.net_pnl_usdt for t in st)
        s_costs = sum(t.fees_usdt + t.spread_usdt + t.slippage_usdt for t in st)
        s_r = [t.r_multiple for t in st]
        s_wins = sum(1 for t in st if t.net_pnl_usdt > 0)
        by_session[sid] = {
            "trades": len(st),
            "win_rate_pct": round((s_wins / len(st) * 100.0), 2) if st else 0.0,
            "net_pnl_usdt": round(s_net, 4),
            "costs_usdt": round(s_costs, 4),
            "expectancy_r": round(float(np.mean(s_r)), 4) if s_r else 0.0,
            "expectancy_usdt": round(s_net / len(st), 4) if st else 0.0,
        }

    # PCM specific
    pcm_metrics: Dict[str, Any] = {}
    if cfg.mode == "PCM":
        m_pcm = machines["PCM"]
        total_notional_turnover = sum(2.0 * t.notional_usdt for t in trades)
        cycle_durations = [float(t.bars_held) for t in trades]
        pcm_metrics = {
            "consecutive_cycles": m_pcm.cycle_id,
            "mean_bars_held_per_trade": _safe_mean(cycle_durations),
            "median_bars_held_per_trade": _safe_median(cycle_durations),
            "max_stop_streak": max_loss_streak,
            "ca_reconstruction_frequency_per_1000_bars": round(
                (m_pcm.canais_formados / max(1, total_eval_bars)) * 1000.0, 3
            ),
            "return_per_cycle_usdt": round(net_pnl_total / max(1, m_pcm.cycle_id), 4),
            "turnover_usdt": round(total_notional_turnover, 2),
            "time_in_market_pct": round((op_stats["bars_with_position"] / max(1, total_eval_bars)) * 100.0, 2),
        }

    return {
        "financial": {
            "initial_capital_usdt": round(init_cap, 2),
            "final_equity_usdt": round(final_eq, 4),
            "gross_return_pct": round((gross_pnl_total / init_cap) * 100.0, 4),
            "net_return_pct": round(((final_eq - init_cap) / init_cap) * 100.0, 4),
            "gross_pnl_usdt": round(gross_pnl_total, 4),
            "net_pnl_usdt": round(net_pnl_total, 4),
            "profit_factor": round(profit_factor, 4),
            "win_rate_pct": round(win_rate_pct, 2),
            "payoff": round(payoff, 4),
            "expectancy_usdt": round(expectancy_usdt, 4),
            "expectancy_r": round(expectancy_r, 4),
            "sharpe": round(sharpe, 4),
            "sortino": round(sortino, 4),
            "calmar": round(calmar, 4),
            "max_drawdown_pct": round(max_dd_pct, 4),
            "avg_win_usdt": round(avg_win, 4),
            "avg_loss_usdt": round(avg_loss, 4),
            "max_losing_streak": max_loss_streak,
            "fees_usdt": round(fees_total, 4),
            "spread_usdt": round(spread_total, 4),
            "slippage_usdt": round(slip_total, 4),
            "funding_pnl_usdt": round(funding_total, 4),
        },
        "structural": {
            "canais_formados": canais_formados,
            "canais_invalidos": canais_invalidos,
            "ca_h_mean_usdt": _safe_mean(all_h),
            "ca_h_median_usdt": _safe_median(all_h),
            "ca_h_pct_mean": _safe_mean(all_h_pct),
            "ca_h_pct_median": _safe_median(all_h_pct),
            "bars_to_c1_mean": _safe_mean(all_b2c1),
            "bars_to_c1_median": _safe_median(all_b2c1),
            "bars_to_entry_mean": _safe_mean(all_b2ent),
            "bars_to_entry_median": _safe_median(all_b2ent),
            "c1_superior": c1_sup,
            "c1_inferior": c1_inf,
            "rompimento_continuidade": romp_cont,
            "rompimento_contrario": romp_opp,
            "ciclos_sem_entrada": ciclos_sem_entrada,
            "retornos_caixa": retornos_caixa,
            "kid_bengala_formacao": kid_form,
            "kid_bengala_entrada": kid_ent,
        },
        "operational": {
            "trades": n_trades,
            "fills": op_stats["fills"],
            "ordens_rejeitadas": op_stats["ordens_rejeitadas"],
            "rejeicoes_margem": op_stats["rejeicoes_margem"],
            "rejeicoes_lote_minimo": op_stats["rejeicoes_lote_minimo"],
            "ambiguidades_intrabar": op_stats["ambiguidades_intrabar"],
            "stops": stops_cnt,
            "breakevens": be_cnt,
            "tp1": tp1_cnt,
            "tp2": tp2_cnt,
            "avg_bars_held": _safe_mean(bars_held_list),
            "total_bars_with_position": op_stats["bars_with_position"],
            "peak_gross_notional_usdt": round(op_stats["peak_gross_notional"], 2),
            "peak_concurrent_positions": op_stats["peak_concurrent_positions"],
            "overlap_bars": op_stats["overlap_bars"],
            "opposite_direction_overlap_bars": op_stats["opposite_overlap_bars"],
            "avg_effective_leverage": _safe_mean(eff_lev_list),
            "peak_effective_leverage": round(max(eff_lev_list), 4) if eff_lev_list else 0.0,
            "mean_effective_risk_pct": _safe_mean(eff_risk_list),
            "max_effective_risk_pct": round(max(eff_risk_list), 4) if eff_risk_list else 0.0,
        },
        "by_session": by_session,
        "pcm": pcm_metrics,
    }


def run_fimathe_backtest(
    df: pd.DataFrame,
    cfg: FimatheConfig,
    funding_map: Optional[Dict[pd.Timestamp, float]] = None,
    eval_start_idx: int = 0,
    eval_end_idx: Optional[int] = None,
    continuous_state: bool = False,
) -> Dict[str, Any]:
    """Run strictly causal bar-by-bar simulation for Fimathe CA+C1."""
    end_idx = len(df) if eval_end_idx is None else min(len(df), eval_end_idx)
    if end_idx <= 0 or eval_start_idx >= end_idx:
        raise ValueError(f"Invalid evaluation slice [{eval_start_idx}, {end_idx})")

    # Slice strictly up to end_idx BEFORE any calculation to guarantee prefix invariance
    df_slice = df.iloc[:end_idx].reset_index(drop=True)
    ts_series = pd.to_datetime(df_slice["timestamp"], utc=True)
    ts_list = ts_series.tolist()
    ts_floor_min = ts_series.dt.floor("1min").tolist()
    hours = ts_series.dt.hour.to_numpy(dtype=np.int32)
    minutes = ts_series.dt.minute.to_numpy(dtype=np.int32)

    opens = df_slice["open"].to_numpy(dtype=np.float64)
    highs = df_slice["high"].to_numpy(dtype=np.float64)
    lows = df_slice["low"].to_numpy(dtype=np.float64)
    closes = df_slice["close"].to_numpy(dtype=np.float64)
    volumes = df_slice["volume"].to_numpy(dtype=np.float64)

    atr_arr = compute_causal_atr(highs, lows, closes, period=cfg.atr_period)

    # Setup machines
    if cfg.mode == "ABERTURA_DIA":
        machines = {"DIA": FimatheCycleMachine(cfg, session_id="DIA")}
        trigger_map = {"DIA": _parse_hhmm(cfg.daily_anchor_utc)}
    elif cfg.mode == "TRES_SESSOES":
        machines = {
            name: FimatheCycleMachine(cfg, session_id=name) for name in cfg.session_names
        }
        trigger_map = {
            name: _parse_hhmm(hhmm)
            for name, hhmm in zip(cfg.session_names, cfg.session_anchors_utc)
        }
    else:  # PCM
        machines = {"PCM": FimatheCycleMachine(cfg, session_id="PCM")}
        trigger_map = {}

    sim_start = 0 if continuous_state else eval_start_idx

    equity = float(cfg.initial_capital_usdt)
    window_start_equity = float(cfg.initial_capital_usdt)
    positions: Dict[str, OpenPosition] = {}
    trades: List[TradeRecord] = []
    equity_curve: List[float] = []
    eval_timestamps: List[pd.Timestamp] = []

    op_stats: Dict[str, Any] = {
        "fills": 0,
        "ordens_rejeitadas": 0,
        "rejeicoes_margem": 0,
        "rejeicoes_lote_minimo": 0,
        "ambiguidades_intrabar": 0,
        "bars_with_position": 0,
        "peak_gross_notional": 0.0,
        "peak_concurrent_positions": 0,
        "overlap_bars": 0,
        "opposite_overlap_bars": 0,
    }

    slip_spread_rate = cfg.half_spread_pct + cfg.baseline_slippage_pct

    def _try_fill_pending(bar_idx: int, order: PendingOrder) -> None:
        nonlocal equity
        open_px = float(opens[bar_idx])
        if not math.isfinite(open_px) or open_px <= 0.0:
            op_stats["ordens_rejeitadas"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        if order.side == "LONG":
            entry_exec = open_px * (1.0 + slip_spread_rate)
            target_px = order.tp1_price if order.target_mode == "TP_1" else order.tp2_price
            if entry_exec <= order.sl_price or target_px <= entry_exec:
                op_stats["ordens_rejeitadas"] += 1
                machines[order.session_id].on_entry_rejected()
                return
        else:
            entry_exec = open_px * (1.0 - slip_spread_rate)
            target_px = order.tp1_price if order.target_mode == "TP_1" else order.tp2_price
            if entry_exec >= order.sl_price or target_px >= entry_exec:
                op_stats["ordens_rejeitadas"] += 1
                machines[order.session_id].on_entry_rejected()
                return

        if len(positions) >= cfg.max_concurrent_positions:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_margem"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        if equity <= 0.0:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_margem"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        risk_budget = equity * cfg.risk_pct
        stop_dist = abs(entry_exec - order.sl_price)
        expected_entry_fee_unit = entry_exec * cfg.taker_fee_pct
        expected_exit_cost_unit = order.sl_price * (cfg.taker_fee_pct + slip_spread_rate)
        risk_per_unit = stop_dist + expected_entry_fee_unit + expected_exit_cost_unit
        if risk_per_unit <= 0.0:
            op_stats["ordens_rejeitadas"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        raw_qty = risk_budget / risk_per_unit
        contracts = math.floor(raw_qty / cfg.contract_size)
        qty_base = contracts * cfg.contract_size
        notional = qty_base * entry_exec

        if contracts < cfg.min_contracts or notional < cfg.min_order_notional_usdt:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_lote_minimo"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        # Margin, leverage, liquidation distance, and aggregate risk checks
        req_margin = notional / cfg.max_leverage
        used_margin = sum(p.notional_usdt / cfg.max_leverage for p in positions.values())
        if used_margin + req_margin > equity:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_margem"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        mm_dist_frac = (1.0 / cfg.max_leverage) - cfg.maintenance_margin_rate
        if mm_dist_frac <= 0.0 or stop_dist >= entry_exec * mm_dist_frac:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_margem"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        planned_risk = qty_base * risk_per_unit
        open_risk = sum(p.planned_risk_usdt for p in positions.values())
        other_pending_risk = sum(
            equity * cfg.risk_pct
            for sid, m in machines.items()
            if sid != order.session_id and m.state == CycleState.ORDEM_PENDENTE_ENTRADA
        )
        if open_risk + other_pending_risk + planned_risk > equity * cfg.max_concurrent_risk_pct + 1e-9:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_margem"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        entry_fee = notional * cfg.taker_fee_pct
        entry_spread = qty_base * open_px * cfg.half_spread_pct
        entry_slip = qty_base * open_px * cfg.baseline_slippage_pct
        eff_risk_pct = (planned_risk / equity) * 100.0

        pos = OpenPosition(
            session_id=order.session_id,
            cycle_id=order.cycle_id,
            side=order.side,
            entry_bar_idx=bar_idx,
            entry_ts=ts_list[bar_idx],
            entry_mid_px=open_px,
            entry_exec_px=entry_exec,
            contracts=float(contracts),
            qty_base=qty_base,
            notional_usdt=notional,
            initial_sl=order.sl_price,
            current_sl=order.sl_price,
            tp1_price=order.tp1_price,
            tp2_price=order.tp2_price,
            target_mode=order.target_mode,
            active_tp=target_px,
            tp1_hit=False,
            planned_risk_usdt=planned_risk,
            effective_risk_pct=eff_risk_pct,
            entry_fee_usdt=entry_fee,
            entry_spread_usdt=entry_spread,
            entry_slip_usdt=entry_slip,
            is_continuity=order.is_continuity,
            is_flip=order.is_flip,
            flip_mode=order.flip_mode,
            box_h=order.box.h if order.box else 0.0,
            c1_dir=order.box.c1_dir if order.box else "",
            trigger_ts=machines[order.session_id].trigger_ts,
        )
        positions[order.session_id] = pos
        machines[order.session_id].on_entry_filled()
        if bar_idx >= eval_start_idx:
            op_stats["fills"] += 1

    def _close_position(
        bar_idx: int,
        pos: OpenPosition,
        exit_mid_px: float,
        exit_reason: str,
    ) -> None:
        nonlocal equity
        if exit_reason in ("TP1", "TP2") and cfg.tp_execution_mode == "MAKER_PENETRATION":
            exit_exec_px = exit_mid_px
            exit_fee = (pos.qty_base * exit_exec_px) * cfg.maker_fee_pct
            exit_spread = 0.0
            exit_slip = 0.0
        else:
            if pos.side == "LONG":
                exit_exec_px = exit_mid_px * (1.0 - slip_spread_rate)
            else:
                exit_exec_px = exit_mid_px * (1.0 + slip_spread_rate)
            exit_fee = (pos.qty_base * exit_exec_px) * cfg.taker_fee_pct
            exit_spread = pos.qty_base * exit_mid_px * cfg.half_spread_pct
            exit_slip = pos.qty_base * exit_mid_px * cfg.baseline_slippage_pct

        if pos.side == "LONG":
            gross_pnl = (exit_mid_px - pos.entry_mid_px) * pos.qty_base
        else:
            gross_pnl = (pos.entry_mid_px - exit_mid_px) * pos.qty_base

        total_fees = pos.entry_fee_usdt + exit_fee
        total_spread = pos.entry_spread_usdt + exit_spread
        total_slip = pos.entry_slip_usdt + exit_slip
        net_pnl = gross_pnl - total_fees - total_spread - total_slip + pos.funding_pnl_usdt

        eq_before = equity
        equity += net_pnl
        r_mult = (net_pnl / pos.planned_risk_usdt) if pos.planned_risk_usdt > 0 else 0.0
        eff_lev = (pos.notional_usdt / eq_before) if eq_before > 0 else 0.0

        if bar_idx >= eval_start_idx:
            trades.append(
                TradeRecord(
                    session_id=pos.session_id,
                    cycle_id=pos.cycle_id,
                    side=pos.side,
                    entry_bar_idx=pos.entry_bar_idx,
                    exit_bar_idx=bar_idx,
                    entry_ts=str(pos.entry_ts),
                    exit_ts=str(ts_list[bar_idx]),
                    entry_mid_px=round(pos.entry_mid_px, 6),
                    entry_exec_px=round(pos.entry_exec_px, 6),
                    exit_mid_px=round(exit_mid_px, 6),
                    exit_exec_px=round(exit_exec_px, 6),
                    contracts=pos.contracts,
                    qty_base=round(pos.qty_base, 4),
                    notional_usdt=round(pos.notional_usdt, 4),
                    initial_sl=round(pos.initial_sl, 6),
                    active_tp=round(pos.active_tp, 6),
                    exit_reason=exit_reason,
                    gross_pnl_usdt=round(gross_pnl, 6),
                    fees_usdt=round(total_fees, 6),
                    spread_usdt=round(total_spread, 6),
                    slippage_usdt=round(total_slip, 6),
                    funding_pnl_usdt=round(pos.funding_pnl_usdt, 6),
                    net_pnl_usdt=round(net_pnl, 6),
                    planned_risk_usdt=round(pos.planned_risk_usdt, 6),
                    r_multiple=round(r_mult, 6),
                    effective_risk_pct=round(pos.effective_risk_pct, 4),
                    effective_leverage=round(eff_lev, 4),
                    bars_held=max(1, bar_idx - pos.entry_bar_idx + 1),
                    is_continuity=pos.is_continuity,
                    is_flip=pos.is_flip,
                    flip_mode=pos.flip_mode,
                    box_h=round(pos.box_h, 6),
                    c1_dir=pos.c1_dir,
                )
            )
        del positions[pos.session_id]

    for t in range(sim_start, end_idx):
        # 1. Fill pending orders at bar t open
        for sid, machine in machines.items():
            if machine.state == CycleState.ORDEM_PENDENTE_ENTRADA and machine.pending_order is not None:
                _try_fill_pending(t, machine.pending_order)

        # 2. Apply 8h funding settlement for positions held across timestamp t
        if cfg.funding_enabled and funding_map and positions:
            rate = funding_map.get(ts_floor_min[t])
            if rate is not None and rate != 0.0:
                mark_px = float(closes[t])
                for pos in positions.values():
                    if pos.entry_bar_idx < t:
                        if pos.side == "LONG":
                            pos.funding_pnl_usdt -= pos.qty_base * mark_px * rate
                        else:
                            pos.funding_pnl_usdt += pos.qty_base * mark_px * rate

        # Track concurrent exposure on bar t
        if t >= eval_start_idx and positions:
            op_stats["bars_with_position"] += 1
            gross_not = sum(p.notional_usdt for p in positions.values())
            if gross_not > op_stats["peak_gross_notional"]:
                op_stats["peak_gross_notional"] = gross_not
            n_pos = len(positions)
            if n_pos > op_stats["peak_concurrent_positions"]:
                op_stats["peak_concurrent_positions"] = n_pos
            if n_pos > 1:
                op_stats["overlap_bars"] += 1
                sides = {p.side for p in positions.values()}
                if len(sides) > 1:
                    op_stats["opposite_overlap_bars"] += 1

        # 3. Evaluate stops and targets on bar t
        open_px = float(opens[t])
        high_px = float(highs[t])
        low_px = float(lows[t])
        closed_sessions: List[Tuple[str, str, str]] = []  # (sid, closed_side, exit_reason)

        for sid in list(positions.keys()):
            pos = positions[sid]
            exit_px: Optional[float] = None
            exit_reason: Optional[str] = None

            if pos.side == "LONG":
                # Check gap at open
                if open_px <= pos.current_sl:
                    exit_px = open_px
                    exit_reason = "BE" if pos.tp1_hit else "SL"
                elif open_px >= pos.active_tp:
                    exit_px = open_px
                    exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"
                else:
                    # If target is TP_2 and TP1 not yet hit: handle BE trigger after TP1
                    if pos.target_mode == "TP_2" and not pos.tp1_hit:
                        sl_hit = low_px <= pos.current_sl
                        tp1_hit_now = high_px >= pos.tp1_price
                        if tp1_hit_now and sl_hit:
                            if t >= eval_start_idx:
                                op_stats["ambiguidades_intrabar"] += 1
                            if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                exit_px = pos.current_sl
                                exit_reason = "SL"
                            else:
                                pos.tp1_hit = True
                                pos.current_sl = pos.entry_exec_px
                                if high_px >= pos.tp2_price:
                                    exit_px = pos.tp2_price
                                    exit_reason = "TP2"
                        elif sl_hit:
                            exit_px = pos.current_sl
                            exit_reason = "SL"
                        elif tp1_hit_now:
                            pos.tp1_hit = True
                            pos.current_sl = pos.entry_exec_px  # Price BE only after TP1
                            tp2_hit_now = high_px >= pos.tp2_price
                            be_hit_now = low_px <= pos.current_sl
                            if tp2_hit_now and be_hit_now:
                                if t >= eval_start_idx:
                                    op_stats["ambiguidades_intrabar"] += 1
                                if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                    exit_px = pos.current_sl
                                    exit_reason = "BE"
                                else:
                                    exit_px = pos.tp2_price
                                    exit_reason = "TP2"
                            elif tp2_hit_now:
                                exit_px = pos.tp2_price
                                exit_reason = "TP2"
                    else:
                        sl_hit = low_px <= pos.current_sl
                        tp_hit = high_px >= pos.active_tp
                        if sl_hit and tp_hit:
                            if t >= eval_start_idx:
                                op_stats["ambiguidades_intrabar"] += 1
                            if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                exit_px = pos.current_sl
                                exit_reason = "BE" if pos.tp1_hit else "SL"
                            else:
                                exit_px = pos.active_tp
                                exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"
                        elif sl_hit:
                            exit_px = pos.current_sl
                            exit_reason = "BE" if pos.tp1_hit else "SL"
                        elif tp_hit:
                            exit_px = pos.active_tp
                            exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"
            else:  # SHORT
                if open_px >= pos.current_sl:
                    exit_px = open_px
                    exit_reason = "BE" if pos.tp1_hit else "SL"
                elif open_px <= pos.active_tp:
                    exit_px = open_px
                    exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"
                else:
                    if pos.target_mode == "TP_2" and not pos.tp1_hit:
                        sl_hit = high_px >= pos.current_sl
                        tp1_hit_now = low_px <= pos.tp1_price
                        if tp1_hit_now and sl_hit:
                            if t >= eval_start_idx:
                                op_stats["ambiguidades_intrabar"] += 1
                            if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                exit_px = pos.current_sl
                                exit_reason = "SL"
                            else:
                                pos.tp1_hit = True
                                pos.current_sl = pos.entry_exec_px
                                if low_px <= pos.tp2_price:
                                    exit_px = pos.tp2_price
                                    exit_reason = "TP2"
                        elif sl_hit:
                            exit_px = pos.current_sl
                            exit_reason = "SL"
                        elif tp1_hit_now:
                            pos.tp1_hit = True
                            pos.current_sl = pos.entry_exec_px
                            tp2_hit_now = low_px <= pos.tp2_price
                            be_hit_now = high_px >= pos.current_sl
                            if tp2_hit_now and be_hit_now:
                                if t >= eval_start_idx:
                                    op_stats["ambiguidades_intrabar"] += 1
                                if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                    exit_px = pos.current_sl
                                    exit_reason = "BE"
                                else:
                                    exit_px = pos.tp2_price
                                    exit_reason = "TP2"
                            elif tp2_hit_now:
                                exit_px = pos.tp2_price
                                exit_reason = "TP2"
                    else:
                        sl_hit = high_px >= pos.current_sl
                        tp_hit = low_px <= pos.active_tp
                        if sl_hit and tp_hit:
                            if t >= eval_start_idx:
                                op_stats["ambiguidades_intrabar"] += 1
                            if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                exit_px = pos.current_sl
                                exit_reason = "BE" if pos.tp1_hit else "SL"
                            else:
                                exit_px = pos.active_tp
                                exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"
                        elif sl_hit:
                            exit_px = pos.current_sl
                            exit_reason = "BE" if pos.tp1_hit else "SL"
                        elif tp_hit:
                            exit_px = pos.active_tp
                            exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"

            if exit_px is not None and exit_reason is not None:
                closed_side = pos.side
                _close_position(t, pos, exit_px, exit_reason)
                closed_sessions.append((sid, closed_side, exit_reason))

        # 4. At bar t close, advance state machines with completed OHLCV & strictly prior ATR[t-1]
        atr_prev = float(atr_arr[t - 1]) if (t > 0 and math.isfinite(atr_arr[t - 1])) else None
        candle_t = Candle(
            bar_idx=t,
            timestamp=ts_list[t],
            open=open_px,
            high=high_px,
            low=low_px,
            close=float(closes[t]),
            volume=float(volumes[t]),
        )

        pcm_handled_close = set()
        for sid, closed_side, exit_reason in closed_sessions:
            machines[sid].on_position_closed_with_side(
                closed_side=closed_side,
                exit_candle=candle_t,
                exit_reason=exit_reason,
                atr_prev=atr_prev,
            )
            if cfg.mode == "PCM":
                pcm_handled_close.add(sid)

        hm = (int(hours[t]), int(minutes[t]))
        for sid, machine in machines.items():
            if sid in pcm_handled_close:
                continue
            if cfg.mode == "PCM":
                if machine.state == CycleState.AGUARDANDO_GATILHO_INICIAL:
                    machine.on_trigger(t, ts_list[t])
            else:
                if trigger_map.get(sid) == hm:
                    machine.on_trigger(t, ts_list[t])
            machine.on_bar_close(candle_t, atr_prev)

        if t >= eval_start_idx:
            equity_curve.append(equity)
            eval_timestamps.append(ts_list[t])

        # Reset pre-window structural counters at the boundary of eval_start_idx if continuous_state=True
        # Keep active state machine states and open positions intact for true continuous-state evaluation.
        if continuous_state and t == eval_start_idx - 1:
            window_start_equity = equity
            for m in machines.values():
                m.canais_formados = 0
                m.canais_invalidos = 0
                m.c1_superior = 0
                m.c1_inferior = 0
                m.rompimento_continuidade = 0
                m.rompimento_contrario = 0
                m.ciclos_sem_entrada = 0
                m.retornos_caixa = 0
                m.kid_bengala_formacao = 0
                m.kid_bengala_entrada = 0
                m.bars_to_c1_list.clear()
                m.bars_to_entry_list.clear()
                m.ca_h_list.clear()
                m.ca_h_pct_list.clear()

    total_eval_bars = end_idx - eval_start_idx
    metrics = _compute_metrics(
        cfg=cfg,
        trades=trades,
        equity_curve=equity_curve,
        timestamps=eval_timestamps,
        machines=machines,
        op_stats=op_stats,
        total_eval_bars=total_eval_bars,
        window_start_equity=window_start_equity,
    )

    return {
        "config": cfg.to_manifest_dict(),
        "config_hash": cfg.config_hash(),
        "eval_window": {
            "eval_start_idx": eval_start_idx,
            "eval_end_idx": end_idx,
            "bars": total_eval_bars,
            "start_utc": str(ts_list[eval_start_idx]),
            "end_utc": str(ts_list[end_idx - 1]),
            "continuous_state": continuous_state,
        },
        "metrics": metrics,
        "trades": [asdict(tr) for tr in trades],
        "equity_curve_summary": {
            "start": round(cfg.initial_capital_usdt, 4),
            "end": round(equity_curve[-1], 4) if equity_curve else cfg.initial_capital_usdt,
            "min": round(min(equity_curve), 4) if equity_curve else cfg.initial_capital_usdt,
            "max": round(max(equity_curve), 4) if equity_curve else cfg.initial_capital_usdt,
        },
        "r_multiples": [tr.r_multiple for tr in trades],
    }
