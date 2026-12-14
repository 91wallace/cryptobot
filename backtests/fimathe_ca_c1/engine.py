"""Causal bar-by-bar backtest engine, portfolio risk manager, cost models (C0..C4), and metrics for Fimathe CA+C1."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from .markets import (
    InstrumentSpec,
    detect_non_trading_gaps,
    lot_value_per_price_unit,
    precompute_rollover_flags,
    precompute_session_triggers,
)
from .state_machine import (
    Candle,
    CycleState,
    FimatheConfig,
    FimatheCycleMachine,
    PendingOrder,
    compute_causal_atr,
)


KUCOIN_CONTRACT_SPECS: Dict[str, Dict[str, float]] = {
    "SOL/USDT:USDT": {
        "contract_size": 0.1,
        "tick_size": 0.001,
        "step_size_contracts": 1.0,
        "min_contracts": 1.0,
        "min_order_notional_usdt": 5.0,
        "maintenance_margin_rate": 0.007,
        "max_leverage_exchange": 75.0,
    },
    "BTC/USDT:USDT": {
        "contract_size": 0.001,
        "tick_size": 0.1,
        "step_size_contracts": 1.0,
        "min_contracts": 1.0,
        "min_order_notional_usdt": 5.0,
        "maintenance_margin_rate": 0.004,
        "max_leverage_exchange": 125.0,
    },
    "ETH/USDT:USDT": {
        "contract_size": 0.01,
        "tick_size": 0.01,
        "step_size_contracts": 1.0,
        "min_contracts": 1.0,
        "min_order_notional_usdt": 5.0,
        "maintenance_margin_rate": 0.005,
        "max_leverage_exchange": 100.0,
    },
    "BNB/USDT:USDT": {
        "contract_size": 0.01,
        "tick_size": 0.01,
        "step_size_contracts": 1.0,
        "min_contracts": 1.0,
        "min_order_notional_usdt": 5.0,
        "maintenance_margin_rate": 0.007,
        "max_leverage_exchange": 75.0,
    },
}


def config_for_asset(
    base_cfg: FimatheConfig,
    symbol: str,
    timeframe: Optional[str] = None,
) -> FimatheConfig:
    """Return a copy of base_cfg populated with verified KuCoin Futures specs for symbol."""
    if symbol not in KUCOIN_CONTRACT_SPECS:
        raise KeyError(f"Missing verified KuCoin Futures contract specs for {symbol}")
    sp = KUCOIN_CONTRACT_SPECS[symbol]
    return replace(
        base_cfg,
        symbol=symbol,
        timeframe=timeframe or base_cfg.timeframe,
        contract_size=sp["contract_size"],
        tick_size=sp["tick_size"],
        step_size_contracts=sp["step_size_contracts"],
        min_contracts=sp["min_contracts"],
        min_order_notional_usdt=sp["min_order_notional_usdt"],
        maintenance_margin_rate=sp["maintenance_margin_rate"],
    )


def _resolve_cost_params(cfg: FimatheConfig) -> Dict[str, Any]:
    m = cfg.execution_cost_model
    if m == "C0_ZERO_COST":
        return {
            "maker_fee": 0.0,
            "taker_fee": 0.0,
            "slip": 0.0,
            "half_spread": 0.0,
            "funding_mult": 0.0,
            "maker_tp": False,
            "conservative_maker": False,
        }
    fee_mult = cfg.stress_fee_mult if m == "C4_EXECUTION_STRESS" else 1.0
    slip_mult = cfg.stress_slip_mult if m == "C4_EXECUTION_STRESS" else 1.0
    spr_mult = cfg.stress_spread_mult if m == "C4_EXECUTION_STRESS" else 1.0
    fund_mult = cfg.stress_funding_mult if m == "C4_EXECUTION_STRESS" else 1.0
    maker_tp = m in ("C2_TAKER_MAKER_TP", "C3_MAKER_TP_CONSERVATIVE") or (
        cfg.tp_execution_mode == "MAKER_PENETRATION"
    )
    return {
        "maker_fee": cfg.maker_fee_pct * fee_mult,
        "taker_fee": cfg.taker_fee_pct * fee_mult,
        "slip": cfg.baseline_slippage_pct * slip_mult,
        "half_spread": cfg.half_spread_pct * spr_mult,
        "funding_mult": fund_mult if cfg.funding_enabled else 0.0,
        "maker_tp": maker_tp,
        "conservative_maker": m == "C3_MAKER_TP_CONSERVATIVE",
    }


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
    initial_contracts: float = 0.0
    initial_notional_usdt: float = 0.0
    initial_planned_risk_usdt: float = 0.0
    partial_gross_pnl_usdt: float = 0.0
    partial_fees_usdt: float = 0.0
    partial_spread_usdt: float = 0.0
    partial_slip_usdt: float = 0.0
    partial_funding_usdt: float = 0.0
    partial_net_pnl_usdt: float = 0.0
    partial_fills_count: int = 0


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
    exit_reason: str  # SL | BE | TP1 | TP2 | TP1_GAP_TAKER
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
    sl_dist_pct: float = 0.0
    tp_dist_pct: float = 0.0
    gross_rr: float = 0.0
    net_rr: float = 0.0
    cost_in_r: float = 0.0
    partial_fills: int = 0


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
    breakeven_wr_pct = (100.0 / (1.0 + payoff)) if payoff > 1e-12 else 100.0
    expectancy_usdt = (net_pnl_total / n_trades) if n_trades > 0 else 0.0
    r_vals = [t.r_multiple for t in trades]
    expectancy_r = float(np.mean(r_vals)) if r_vals else 0.0
    gross_r_vals = [(t.gross_pnl_usdt / t.planned_risk_usdt) if t.planned_risk_usdt > 0 else 0.0 for t in trades]
    gross_expectancy_r = float(np.mean(gross_r_vals)) if gross_r_vals else 0.0

    max_loss_streak = 0
    cur_streak = 0
    for t in trades:
        if t.net_pnl_usdt < 0:
            cur_streak += 1
            if cur_streak > max_loss_streak:
                max_loss_streak = cur_streak
        elif t.net_pnl_usdt > 0:
            cur_streak = 0

    sharpe = 0.0
    sortino = 0.0
    calmar = 0.0
    span_days = 1.0
    if len(equity_curve) == len(timestamps) and len(timestamps) >= 2:
        span_days = max(1.0, (timestamps[-1] - timestamps[0]).total_seconds() / 86400.0)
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

    # Continuity metrics
    ciclos_iniciados = sum(m.ciclos_iniciados for m in machines.values())
    ciclos_encerrados = sum(m.ciclos_encerrados for m in machines.values())
    ciclos_abandonados = sum(m.ciclos_abandonados for m in machines.values())
    ciclos_reconstruidos = sum(m.ciclos_reconstruidos for m in machines.values())
    expiracoes_retorno = sum(m.expiracoes_retorno for m in machines.values())
    inviable_cost_rej = sum(m.inviable_cost_to_box_rejected for m in machines.values())
    max_wait_ret = max((m.max_bars_waiting_return for m in machines.values()), default=0)
    bars_wait_ret = sum(m.bars_in_waiting_return for m in machines.values())
    bars_forming = sum(m.bars_in_forming_ca for m in machines.values())
    bars_wait_c1 = sum(m.bars_in_waiting_c1 for m in machines.values())
    bars_wait_ent = sum(m.bars_in_waiting_entry for m in machines.values())
    max_forming = max((m.max_bars_in_forming_ca for m in machines.values()), default=0)
    max_wait_c1 = max((m.max_bars_in_waiting_c1 for m in machines.values()), default=0)
    max_wait_ent = max((m.max_bars_in_waiting_entry for m in machines.values()), default=0)
    all_cyc_dur = [float(v) for m in machines.values() for v in m.cycle_durations]

    # Operational stats
    stops_cnt = sum(1 for t in trades if t.exit_reason == "SL")
    be_cnt = sum(1 for t in trades if t.exit_reason == "BE")
    tp1_cnt = sum(1 for t in trades if t.exit_reason in ("TP1", "TP1_GAP_TAKER"))
    tp2_cnt = sum(1 for t in trades if t.exit_reason == "TP2")
    bars_held_list = [float(t.bars_held) for t in trades]
    eff_lev_list = [t.effective_leverage for t in trades]
    eff_risk_list = [t.effective_risk_pct for t in trades]
    cost_in_r_list = [t.cost_in_r for t in trades]
    sl_dist_list = [t.sl_dist_pct for t in trades]
    tp_dist_list = [t.tp_dist_pct for t in trades]
    gross_rr_list = [t.gross_rr for t in trades]
    net_rr_list = [t.net_rr for t in trades]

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

    # Inactivity gaps between trades (bars)
    max_inactivity_bars = 0
    if trades:
        prev_exit = trades[0].entry_bar_idx
        for t in trades:
            gap = max(0, t.entry_bar_idx - prev_exit)
            if gap > max_inactivity_bars:
                max_inactivity_bars = gap
            prev_exit = t.exit_bar_idx

    # PCM specific & continuity
    pcm_metrics: Dict[str, Any] = {}
    if cfg.mode == "PCM":
        m_pcm = machines["PCM"]
        total_notional_turnover = sum(2.0 * t.notional_usdt for t in trades)
        cycle_durations = [float(t.bars_held) for t in trades]
        stalled_tail_bars = (
            max(0, (op_stats["last_bar_idx"] - m_pcm.wait_return_kid_candle["bar_idx"]))
            if (m_pcm.state == CycleState.AGUARDANDO_RETORNO_CAIXA and m_pcm.wait_return_kid_candle is not None)
            else 0
        )
        eligible_bars = max(0, total_eval_bars - stalled_tail_bars)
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
            "trades_per_month": round(n_trades / max(1e-6, span_days / 30.4375), 2),
            "pct_history_eligible": round((eligible_bars / max(1, total_eval_bars)) * 100.0, 2),
            "end_state": m_pcm.state.value,
            "stalled_tail_bars": stalled_tail_bars,
            "deadlock_trigger": m_pcm.wait_return_kid_candle if m_pcm.state == CycleState.AGUARDANDO_RETORNO_CAIXA else None,
            "max_inactivity_bars": max_inactivity_bars,
        }

    continuity_metrics = {
        "ciclos_iniciados": ciclos_iniciados,
        "ciclos_encerrados": ciclos_encerrados,
        "ciclos_abandonados": ciclos_abandonados,
        "ciclos_reconstruidos": ciclos_reconstruidos,
        "expiracoes_retorno": expiracoes_retorno,
        "inviable_cost_to_box_rejected": inviable_cost_rej,
        "max_bars_waiting_return": max_wait_ret,
        "bars_in_waiting_return": bars_wait_ret,
        "bars_in_forming_ca": bars_forming,
        "bars_in_waiting_c1": bars_wait_c1,
        "bars_in_waiting_entry": bars_wait_ent,
        "max_bars_in_forming_ca": max_forming,
        "max_bars_in_waiting_c1": max_wait_c1,
        "max_bars_in_waiting_entry": max_wait_ent,
        "cycle_duration_p50": round(float(np.percentile(all_cyc_dur, 50)), 2) if all_cyc_dur else None,
        "cycle_duration_p90": round(float(np.percentile(all_cyc_dur, 90)), 2) if all_cyc_dur else None,
        "cycle_duration_max": int(max(all_cyc_dur)) if all_cyc_dur else 0,
        "trades_per_month": round(n_trades / max(1e-6, span_days / 30.4375), 2),
        "max_inactivity_bars": max_inactivity_bars,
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
            "breakeven_win_rate_pct": round(breakeven_wr_pct, 2),
            "payoff": round(payoff, 4),
            "expectancy_usdt": round(expectancy_usdt, 4),
            "gross_expectancy_r": round(gross_expectancy_r, 4),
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
        "geometry_risk": {
            "sl_dist_pct_mean": _safe_mean(sl_dist_list),
            "tp_dist_pct_mean": _safe_mean(tp_dist_list),
            "gross_rr_mean": _safe_mean(gross_rr_list),
            "net_rr_mean": _safe_mean(net_rr_list),
            "cost_in_r_mean": _safe_mean(cost_in_r_list),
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
        "continuity": continuity_metrics,
        "operational": {
            "trades": n_trades,
            "fills": op_stats["fills"],
            "partial_fills": op_stats["partial_fills"],
            "missed_tp_touches": op_stats["missed_tp_touches"],
            "post_only_gap_events": op_stats["post_only_gap_events"],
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
    side_override_fn: Optional[Callable[[PendingOrder], str]] = None,
) -> Dict[str, Any]:
    """Run strictly causal bar-by-bar simulation for Fimathe CA+C1."""
    end_idx = len(df) if eval_end_idx is None else min(len(df), eval_end_idx)
    if end_idx <= 0 or eval_start_idx >= end_idx:
        raise ValueError(f"Invalid evaluation slice [{eval_start_idx}, {end_idx})")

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
    cost_p = _resolve_cost_params(cfg)
    maker_fee_rate = cost_p["maker_fee"]
    taker_fee_rate = cost_p["taker_fee"]
    slip_rate = cost_p["slip"]
    hspr_rate = cost_p["half_spread"]
    slip_spread_rate = hspr_rate + slip_rate
    funding_mult = cost_p["funding_mult"]
    use_maker_tp = cost_p["maker_tp"]
    conservative_maker = cost_p["conservative_maker"]

    if cfg.mode == "ABERTURA_DIA":
        machines = {"DIA": FimatheCycleMachine(cfg, session_id="DIA")}
        trigger_map = {"DIA": _parse_hhmm(cfg.daily_anchor_utc)}
    elif cfg.mode == "TRES_SESSOES":
        machines = {name: FimatheCycleMachine(cfg, session_id=name) for name in cfg.session_names}
        trigger_map = {
            name: _parse_hhmm(hhmm) for name, hhmm in zip(cfg.session_names, cfg.session_anchors_utc)
        }
    else:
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
        "partial_fills": 0,
        "missed_tp_touches": 0,
        "post_only_gap_events": 0,
        "ordens_rejeitadas": 0,
        "rejeicoes_margem": 0,
        "rejeicoes_lote_minimo": 0,
        "ambiguidades_intrabar": 0,
        "bars_with_position": 0,
        "peak_gross_notional": 0.0,
        "peak_concurrent_positions": 0,
        "overlap_bars": 0,
        "opposite_overlap_bars": 0,
        "last_bar_idx": end_idx - 1,
    }

    def _try_fill_pending(bar_idx: int, order: PendingOrder) -> None:
        nonlocal equity
        if bar_idx < order.executable_bar_idx:
            return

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

        if len(positions) >= cfg.max_concurrent_positions or equity <= 0.0:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_margem"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        risk_budget = equity * cfg.risk_pct
        stop_dist = abs(entry_exec - order.sl_price)
        expected_entry_fee_unit = entry_exec * taker_fee_rate
        expected_exit_cost_unit = order.sl_price * (taker_fee_rate + slip_spread_rate)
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

        entry_fee = notional * taker_fee_rate
        entry_spread = qty_base * open_px * hspr_rate
        entry_slip = qty_base * open_px * slip_rate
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
            initial_contracts=float(contracts),
            initial_notional_usdt=notional,
            initial_planned_risk_usdt=planned_risk,
        )
        positions[order.session_id] = pos
        machines[order.session_id].on_entry_filled()
        if bar_idx >= eval_start_idx:
            op_stats["fills"] += 1

    def _apply_partial_maker_tp(bar_idx: int, pos: OpenPosition, exit_mid_px: float) -> None:
        nonlocal equity
        fill_contracts = float(max(1, math.floor(pos.contracts * cfg.maker_tp_partial_fill_frac)))
        if fill_contracts >= pos.contracts:
            return
        frac = fill_contracts / pos.contracts
        fill_qty = fill_contracts * cfg.contract_size

        p_entry_fee = pos.entry_fee_usdt * frac
        p_entry_spread = pos.entry_spread_usdt * frac
        p_entry_slip = pos.entry_slip_usdt * frac
        p_funding = pos.funding_pnl_usdt * frac

        exit_fee = (fill_qty * exit_mid_px) * maker_fee_rate
        gross_pnl = (
            (exit_mid_px - pos.entry_mid_px) * fill_qty
            if pos.side == "LONG"
            else (pos.entry_mid_px - exit_mid_px) * fill_qty
        )
        total_fees = p_entry_fee + exit_fee
        net_pnl = gross_pnl - total_fees - p_entry_spread - p_entry_slip + p_funding

        equity += net_pnl
        pos.partial_gross_pnl_usdt += gross_pnl
        pos.partial_fees_usdt += total_fees
        pos.partial_spread_usdt += p_entry_spread
        pos.partial_slip_usdt += p_entry_slip
        pos.partial_funding_usdt += p_funding
        pos.partial_net_pnl_usdt += net_pnl
        pos.partial_fills_count += 1

        # Reduce remaining open position proportionally (reduce-only semantics; SL remains active!)
        rem_frac = 1.0 - frac
        pos.contracts -= fill_contracts
        pos.qty_base = pos.contracts * cfg.contract_size
        pos.notional_usdt = pos.qty_base * pos.entry_exec_px
        pos.planned_risk_usdt *= rem_frac
        pos.entry_fee_usdt *= rem_frac
        pos.entry_spread_usdt *= rem_frac
        pos.entry_slip_usdt *= rem_frac
        pos.funding_pnl_usdt *= rem_frac

        if bar_idx >= eval_start_idx:
            op_stats["partial_fills"] += 1

    def _close_position(
        bar_idx: int,
        pos: OpenPosition,
        exit_mid_px: float,
        exit_reason: str,
    ) -> None:
        nonlocal equity
        is_maker_fill = exit_reason in ("TP1", "TP2") and use_maker_tp
        if is_maker_fill:
            exit_exec_px = exit_mid_px
            exit_fee = (pos.qty_base * exit_exec_px) * maker_fee_rate
            exit_spread = 0.0
            exit_slip = 0.0
        else:
            if pos.side == "LONG":
                exit_exec_px = exit_mid_px * (1.0 - slip_spread_rate)
            else:
                exit_exec_px = exit_mid_px * (1.0 + slip_spread_rate)
            exit_fee = (pos.qty_base * exit_exec_px) * taker_fee_rate
            exit_spread = pos.qty_base * exit_mid_px * hspr_rate
            exit_slip = pos.qty_base * exit_mid_px * slip_rate

        if pos.side == "LONG":
            rem_gross = (exit_mid_px - pos.entry_mid_px) * pos.qty_base
        else:
            rem_gross = (pos.entry_mid_px - exit_mid_px) * pos.qty_base

        rem_fees = pos.entry_fee_usdt + exit_fee
        rem_spread = pos.entry_spread_usdt + exit_spread
        rem_slip = pos.entry_slip_usdt + exit_slip
        rem_net = rem_gross - rem_fees - rem_spread - rem_slip + pos.funding_pnl_usdt

        eq_before = equity
        equity += rem_net

        total_gross = rem_gross + pos.partial_gross_pnl_usdt
        total_fees = rem_fees + pos.partial_fees_usdt
        total_spread = rem_spread + pos.partial_spread_usdt
        total_slip = rem_slip + pos.partial_slip_usdt
        total_funding = pos.funding_pnl_usdt + pos.partial_funding_usdt
        total_net = rem_net + pos.partial_net_pnl_usdt
        orig_risk = pos.initial_planned_risk_usdt if pos.initial_planned_risk_usdt > 0 else pos.planned_risk_usdt
        orig_contracts = pos.initial_contracts if pos.initial_contracts > 0 else pos.contracts
        orig_notional = pos.initial_notional_usdt if pos.initial_notional_usdt > 0 else pos.notional_usdt

        r_mult = (total_net / orig_risk) if orig_risk > 0 else 0.0
        eff_lev = (orig_notional / eq_before) if eq_before > 0 else 0.0

        sl_dist = abs(pos.entry_exec_px - pos.initial_sl)
        tp_dist = abs(pos.active_tp - pos.entry_exec_px)
        sl_dist_pct = (sl_dist / pos.entry_exec_px * 100.0) if pos.entry_exec_px > 0 else 0.0
        tp_dist_pct = (tp_dist / pos.entry_exec_px * 100.0) if pos.entry_exec_px > 0 else 0.0
        gross_rr = (tp_dist / sl_dist) if sl_dist > 0 else 0.0
        total_cost = total_fees + total_spread + total_slip
        cost_in_r = (total_cost / orig_risk) if orig_risk > 0 else 0.0
        net_rr = max(0.0, gross_rr - cost_in_r)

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
                    contracts=orig_contracts,
                    qty_base=round(orig_contracts * cfg.contract_size, 4),
                    notional_usdt=round(orig_notional, 4),
                    initial_sl=round(pos.initial_sl, 6),
                    active_tp=round(pos.active_tp, 6),
                    exit_reason=exit_reason,
                    gross_pnl_usdt=round(total_gross, 6),
                    fees_usdt=round(total_fees, 6),
                    spread_usdt=round(total_spread, 6),
                    slippage_usdt=round(total_slip, 6),
                    funding_pnl_usdt=round(total_funding, 6),
                    net_pnl_usdt=round(total_net, 6),
                    planned_risk_usdt=round(orig_risk, 6),
                    r_multiple=round(r_mult, 6),
                    effective_risk_pct=round(pos.effective_risk_pct, 4),
                    effective_leverage=round(eff_lev, 4),
                    bars_held=max(1, bar_idx - pos.entry_bar_idx + 1),
                    is_continuity=pos.is_continuity,
                    is_flip=pos.is_flip,
                    flip_mode=pos.flip_mode,
                    box_h=round(pos.box_h, 6),
                    c1_dir=pos.c1_dir,
                    sl_dist_pct=round(sl_dist_pct, 4),
                    tp_dist_pct=round(tp_dist_pct, 4),
                    gross_rr=round(gross_rr, 4),
                    net_rr=round(net_rr, 4),
                    cost_in_r=round(cost_in_r, 4),
                    partial_fills=pos.partial_fills_count,
                )
            )
        del positions[pos.session_id]

    def _eval_maker_tp_fill(
        bar_idx: int,
        pos: OpenPosition,
        tp_price: float,
        open_px: float,
        high_px: float,
        low_px: float,
    ) -> str:
        """Return 'NONE', 'PARTIAL', 'FULL', or 'GAP_TAKER' for TP hit evaluation."""
        if not use_maker_tp or not conservative_maker:
            touched = (high_px >= tp_price) if pos.side == "LONG" else (low_px <= tp_price)
            return "FULL" if touched else "NONE"

        # C3 conservative maker rules:
        # Must rest strictly after entry bar; if open gaps across TP, post-only rejects passive fill -> taker close.
        if bar_idx == pos.entry_bar_idx:
            # Conservative: cannot assume resting limit order filled ahead of queue on entry bar
            pen = (high_px - tp_price) if pos.side == "LONG" else (tp_price - low_px)
            if pen >= 0:
                if bar_idx >= eval_start_idx:
                    op_stats["missed_tp_touches"] += 1
            return "NONE"

        if (pos.side == "LONG" and open_px >= tp_price) or (pos.side == "SHORT" and open_px <= tp_price):
            if bar_idx >= eval_start_idx:
                op_stats["post_only_gap_events"] += 1
            return "GAP_TAKER"

        pen = (high_px - tp_price) if pos.side == "LONG" else (tp_price - low_px)
        if pen < 0.0:
            return "NONE"

        min_pen = cfg.maker_tp_min_penetration_ticks * cfg.tick_size
        full_pen = cfg.maker_tp_full_penetration_ticks * cfg.tick_size
        if pen < min_pen - 1e-12:
            if bar_idx >= eval_start_idx:
                op_stats["missed_tp_touches"] += 1
            return "NONE"
        if pen < full_pen - 1e-12 and pos.contracts >= 2.0:
            return "PARTIAL"
        if pen >= full_pen - 1e-12:
            return "FULL"
        # Single remaining contract with shallow penetration < full_pen: wait for full penetration
        if bar_idx >= eval_start_idx:
            op_stats["missed_tp_touches"] += 1
        return "NONE"

    for t in range(sim_start, end_idx):
        # 1. Fill pending orders at bar t open
        for sid, machine in machines.items():
            if machine.state == CycleState.ORDEM_PENDENTE_ENTRADA and machine.pending_order is not None:
                _try_fill_pending(t, machine.pending_order)

        # 2. Apply 8h funding settlement for positions held across timestamp t
        if funding_mult != 0.0 and funding_map and positions:
            rate = funding_map.get(ts_floor_min[t])
            if rate is not None and rate != 0.0:
                mark_px = float(closes[t])
                for pos in positions.values():
                    if pos.entry_bar_idx < t:
                        delta_f = pos.qty_base * mark_px * rate * funding_mult
                        if pos.side == "LONG":
                            pos.funding_pnl_usdt -= delta_f
                        else:
                            pos.funding_pnl_usdt += delta_f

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
        closed_sessions: List[Tuple[str, str, str]] = []

        for sid in list(positions.keys()):
            pos = positions[sid]
            exit_px: Optional[float] = None
            exit_reason: Optional[str] = None

            if pos.side == "LONG":
                if open_px <= pos.current_sl:
                    exit_px = open_px
                    exit_reason = "BE" if pos.tp1_hit else "SL"
                elif open_px >= pos.active_tp:
                    exit_px = open_px
                    if use_maker_tp and conservative_maker and t > pos.entry_bar_idx:
                        if t >= eval_start_idx:
                            op_stats["post_only_gap_events"] += 1
                        exit_reason = "TP1_GAP_TAKER" if pos.target_mode == "TP_1" else "TP2"
                    else:
                        exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"
                else:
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
                            pos.current_sl = pos.entry_exec_px
                            tp2_state = _eval_maker_tp_fill(t, pos, pos.tp2_price, open_px, high_px, low_px)
                            be_hit_now = low_px <= pos.current_sl
                            if tp2_state != "NONE" and be_hit_now:
                                if t >= eval_start_idx:
                                    op_stats["ambiguidades_intrabar"] += 1
                                if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                    exit_px = pos.current_sl
                                    exit_reason = "BE"
                                else:
                                    exit_px = pos.tp2_price
                                    exit_reason = "TP2"
                            elif tp2_state == "PARTIAL":
                                _apply_partial_maker_tp(t, pos, pos.tp2_price)
                            elif tp2_state in ("FULL", "GAP_TAKER"):
                                exit_px = open_px if tp2_state == "GAP_TAKER" else pos.tp2_price
                                exit_reason = "TP2"
                    else:
                        sl_hit = low_px <= pos.current_sl
                        tp_state = _eval_maker_tp_fill(t, pos, pos.active_tp, open_px, high_px, low_px)
                        if sl_hit and tp_state != "NONE":
                            if t >= eval_start_idx:
                                op_stats["ambiguidades_intrabar"] += 1
                            if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                exit_px = pos.current_sl
                                exit_reason = "BE" if pos.tp1_hit else "SL"
                            else:
                                exit_px = open_px if tp_state == "GAP_TAKER" else pos.active_tp
                                exit_reason = "TP2" if pos.target_mode == "TP_2" else (
                                    "TP1_GAP_TAKER" if tp_state == "GAP_TAKER" else "TP1"
                                )
                        elif sl_hit:
                            exit_px = pos.current_sl
                            exit_reason = "BE" if pos.tp1_hit else "SL"
                        elif tp_state == "PARTIAL":
                            _apply_partial_maker_tp(t, pos, pos.active_tp)
                        elif tp_state in ("FULL", "GAP_TAKER"):
                            exit_px = open_px if tp_state == "GAP_TAKER" else pos.active_tp
                            exit_reason = "TP2" if pos.target_mode == "TP_2" else (
                                "TP1_GAP_TAKER" if tp_state == "GAP_TAKER" else "TP1"
                            )
            else:  # SHORT
                if open_px >= pos.current_sl:
                    exit_px = open_px
                    exit_reason = "BE" if pos.tp1_hit else "SL"
                elif open_px <= pos.active_tp:
                    exit_px = open_px
                    if use_maker_tp and conservative_maker and t > pos.entry_bar_idx:
                        if t >= eval_start_idx:
                            op_stats["post_only_gap_events"] += 1
                        exit_reason = "TP1_GAP_TAKER" if pos.target_mode == "TP_1" else "TP2"
                    else:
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
                            tp2_state = _eval_maker_tp_fill(t, pos, pos.tp2_price, open_px, high_px, low_px)
                            be_hit_now = high_px >= pos.current_sl
                            if tp2_state != "NONE" and be_hit_now:
                                if t >= eval_start_idx:
                                    op_stats["ambiguidades_intrabar"] += 1
                                if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                    exit_px = pos.current_sl
                                    exit_reason = "BE"
                                else:
                                    exit_px = pos.tp2_price
                                    exit_reason = "TP2"
                            elif tp2_state == "PARTIAL":
                                _apply_partial_maker_tp(t, pos, pos.tp2_price)
                            elif tp2_state in ("FULL", "GAP_TAKER"):
                                exit_px = open_px if tp2_state == "GAP_TAKER" else pos.tp2_price
                                exit_reason = "TP2"
                    else:
                        sl_hit = high_px >= pos.current_sl
                        tp_state = _eval_maker_tp_fill(t, pos, pos.active_tp, open_px, high_px, low_px)
                        if sl_hit and tp_state != "NONE":
                            if t >= eval_start_idx:
                                op_stats["ambiguidades_intrabar"] += 1
                            if cfg.intrabar_resolution == "CONSERVATIVE_SL_FIRST":
                                exit_px = pos.current_sl
                                exit_reason = "BE" if pos.tp1_hit else "SL"
                            else:
                                exit_px = open_px if tp_state == "GAP_TAKER" else pos.active_tp
                                exit_reason = "TP2" if pos.target_mode == "TP_2" else (
                                    "TP1_GAP_TAKER" if tp_state == "GAP_TAKER" else "TP1"
                                )
                        elif sl_hit:
                            exit_px = pos.current_sl
                            exit_reason = "BE" if pos.tp1_hit else "SL"
                        elif tp_state == "PARTIAL":
                            _apply_partial_maker_tp(t, pos, pos.active_tp)
                        elif tp_state in ("FULL", "GAP_TAKER"):
                            exit_px = open_px if tp_state == "GAP_TAKER" else pos.active_tp
                            exit_reason = "TP2" if pos.target_mode == "TP_2" else (
                                "TP1_GAP_TAKER" if tp_state == "GAP_TAKER" else "TP1"
                            )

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
            maybe_order = machine.on_bar_close(candle_t, atr_prev)
            if maybe_order is not None and side_override_fn is not None and maybe_order.box is not None:
                new_side = side_override_fn(maybe_order)
                if new_side != maybe_order.side:
                    sl, tp1, tp2 = machine._compute_sl_tp(new_side, maybe_order.box)
                    rebuilt = PendingOrder(
                        session_id=maybe_order.session_id,
                        cycle_id=maybe_order.cycle_id,
                        side=new_side,
                        signal_bar_idx=maybe_order.signal_bar_idx,
                        signal_ts=maybe_order.signal_ts,
                        sl_price=sl,
                        tp1_price=tp1,
                        tp2_price=tp2,
                        target_mode=maybe_order.target_mode,
                        box=maybe_order.box,
                        is_continuity=None,
                        extension_frac=maybe_order.extension_frac,
                        is_flip=maybe_order.is_flip,
                        flip_mode=maybe_order.flip_mode,
                        executable_bar_idx=maybe_order.executable_bar_idx,
                    )
                    machine.pending_order = rebuilt

        if t >= eval_start_idx:
            equity_curve.append(equity)
            eval_timestamps.append(ts_list[t])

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
                m.ciclos_iniciados = 0
                m.ciclos_encerrados = 0
                m.ciclos_abandonados = 0
                m.ciclos_reconstruidos = 0
                m.expiracoes_retorno = 0
                m.inviable_cost_to_box_rejected = 0
                m.bars_in_forming_ca = 0
                m.bars_in_waiting_c1 = 0
                m.bars_in_waiting_entry = 0
                m.bars_in_waiting_return = 0
                m.bars_to_c1_list.clear()
                m.bars_to_entry_list.clear()
                m.ca_h_list.clear()
                m.ca_h_pct_list.clear()
                m.cycle_durations.clear()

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
            "start": round(window_start_equity, 4),
            "end": round(equity_curve[-1], 4) if equity_curve else window_start_equity,
            "min": round(min(equity_curve), 4) if equity_curve else window_start_equity,
            "max": round(max(equity_curve), 4) if equity_curve else window_start_equity,
        },
        "r_multiples": [tr.r_multiple for tr in trades],
    }


def replay_fixed_trades_under_costs(
    trades: List[Dict[str, Any]],
    cost_cfg: FimatheConfig,
    use_recorded_qty: bool = True,
) -> Dict[str, Any]:
    """Evaluation A (Phase 2.2): Replay a fixed set of historical trades under an alternative cost model.

    Isolates cost drag cleanly from PCM cycle trajectory and equity-dependent position sizing.
    """
    cost_p = _resolve_cost_params(cost_cfg)
    maker_fee = cost_p["maker_fee"]
    taker_fee = cost_p["taker_fee"]
    slip = cost_p["slip"]
    hspr = cost_p["half_spread"]
    ss_rate = slip + hspr
    fund_mult = cost_p["funding_mult"]
    maker_tp = cost_p["maker_tp"]

    equity = float(cost_cfg.initial_capital_usdt)
    peak = equity
    max_dd_pct = 0.0
    gross_total = 0.0
    net_total = 0.0
    fees_total = 0.0
    spread_total = 0.0
    slip_total = 0.0
    funding_total = 0.0
    r_list: List[float] = []
    wins: List[float] = []
    losses: List[float] = []

    for tr in trades:
        qty = float(tr["qty_base"]) if use_recorded_qty else float(tr["qty_base"])
        side = str(tr["side"])
        entry_mid = float(tr["entry_mid_px"])
        exit_mid = float(tr["exit_mid_px"])
        exit_reason = str(tr["exit_reason"])
        planned_risk = float(tr["planned_risk_usdt"])

        entry_exec = entry_mid * (1.0 + ss_rate) if side == "LONG" else entry_mid * (1.0 - ss_rate)
        entry_fee = (qty * entry_exec) * taker_fee
        entry_spread = qty * entry_mid * hspr
        entry_slip = qty * entry_mid * slip

        is_maker_exit = exit_reason in ("TP1", "TP2") and maker_tp
        if is_maker_exit:
            exit_exec = exit_mid
            exit_fee = (qty * exit_exec) * maker_fee
            exit_spread = 0.0
            exit_slip = 0.0
        else:
            exit_exec = exit_mid * (1.0 - ss_rate) if side == "LONG" else exit_mid * (1.0 + ss_rate)
            exit_fee = (qty * exit_exec) * taker_fee
            exit_spread = qty * exit_mid * hspr
            exit_slip = qty * exit_mid * slip

        gross_pnl = (exit_mid - entry_mid) * qty if side == "LONG" else (entry_mid - exit_mid) * qty
        funding_pnl = float(tr["funding_pnl_usdt"]) * fund_mult
        t_fees = entry_fee + exit_fee
        t_spread = entry_spread + exit_spread
        t_slip = entry_slip + exit_slip
        net_pnl = gross_pnl - t_fees - t_spread - t_slip + funding_pnl

        gross_total += gross_pnl
        net_total += net_pnl
        fees_total += t_fees
        spread_total += t_spread
        slip_total += t_slip
        funding_total += funding_pnl

        equity += net_pnl
        if equity > peak:
            peak = equity
        dd = ((peak - equity) / peak * 100.0) if peak > 0 else 0.0
        if dd > max_dd_pct:
            max_dd_pct = dd
        r_list.append((net_pnl / planned_risk) if planned_risk > 0 else 0.0)
        if net_pnl > 0:
            wins.append(net_pnl)
        elif net_pnl < 0:
            losses.append(net_pnl)

    n = len(trades)
    sum_w = sum(wins)
    sum_l = abs(sum(losses))
    pf = (sum_w / sum_l) if sum_l > 1e-12 else (999.0 if sum_w > 0 else 0.0)
    return {
        "execution_cost_model": cost_cfg.execution_cost_model,
        "trades": n,
        "initial_capital_usdt": round(cost_cfg.initial_capital_usdt, 2),
        "final_equity_usdt": round(equity, 4),
        "gross_return_pct": round((gross_total / cost_cfg.initial_capital_usdt) * 100.0, 4),
        "net_return_pct": round((net_total / cost_cfg.initial_capital_usdt) * 100.0, 4),
        "gross_pnl_usdt": round(gross_total, 4),
        "net_pnl_usdt": round(net_total, 4),
        "fees_usdt": round(fees_total, 4),
        "spread_usdt": round(spread_total, 4),
        "slippage_usdt": round(slip_total, 4),
        "funding_pnl_usdt": round(funding_total, 4),
        "profit_factor": round(pf, 4),
        "win_rate_pct": round((len(wins) / n * 100.0), 2) if n else 0.0,
        "expectancy_r": round(float(np.mean(r_list)), 4) if r_list else 0.0,
        "max_drawdown_pct": round(max_dd_pct, 4),
    }


def _compute_flip_summary(trades: List[TradeRecord]) -> Dict[str, Any]:
    init_t = [t for t in trades if not t.is_flip]
    flip_t = [t for t in trades if t.is_flip]
    post_stop_flips = [t for t in flip_t if t.flip_mode in ("ATIVO_TAKE_1_EMPATE", "ATIVO_TAKE_2", "ATIVO")]
    post_take_flips = [t for t in flip_t if t.flip_mode == "ATIVO_ROMPIMENTO_OPOSTO"]

    # Group by (session_id, cycle_id) for consolidated cycle PnL & R
    cycles: Dict[Tuple[str, int], List[TradeRecord]] = {}
    for t in trades:
        cycles.setdefault((t.session_id, t.cycle_id), []).append(t)

    cycle_net_pnls = [sum(x.net_pnl_usdt for x in grp) for grp in cycles.values()]
    cycle_r_vals = [sum(x.net_pnl_usdt for x in grp) / grp[0].planned_risk_usdt for grp in cycles.values() if grp[0].planned_risk_usdt > 0]
    consec_stop_cycles = sum(1 for grp in cycles.values() if len(grp) >= 2 and all(x.exit_reason == "SL" for x in grp))

    return {
        "initial_trades": len(init_t),
        "flip_trades": len(flip_t),
        "post_stop_flip_trades": len(post_stop_flips),
        "post_take_flip_trades": len(post_take_flips),
        "initial_net_pnl_usd": round(sum(t.net_pnl_usdt for t in init_t), 4),
        "flip_net_pnl_usd": round(sum(t.net_pnl_usdt for t in flip_t), 4),
        "initial_expectancy_r": round(float(np.mean([t.r_multiple for t in init_t])), 4) if init_t else 0.0,
        "flip_expectancy_r": round(float(np.mean([t.r_multiple for t in flip_t])), 4) if flip_t else 0.0,
        "post_stop_flip_expectancy_r": round(float(np.mean([t.r_multiple for t in post_stop_flips])), 4) if post_stop_flips else 0.0,
        "post_take_flip_expectancy_r": round(float(np.mean([t.r_multiple for t in post_take_flips])), 4) if post_take_flips else 0.0,
        "total_cycles_traded": len(cycles),
        "cycles_with_flip": sum(1 for grp in cycles.values() if len(grp) > 1),
        "consecutive_stop_cycles": consec_stop_cycles,
        "consolidated_cycle_net_pnl_usd": round(sum(cycle_net_pnls), 4),
        "consolidated_cycle_expectancy_r": round(float(np.mean(cycle_r_vals)), 4) if cycle_r_vals else 0.0,
    }


def run_fx_backtest(
    df: pd.DataFrame,
    cfg: FimatheConfig,
    spec: InstrumentSpec,
    spread_by_hour: Optional[Dict[int, float]] = None,
    eval_start_idx: int = 0,
    eval_end_idx: Optional[int] = None,
    continuous_state: bool = False,
    use_fixed_utc_anchors: bool = False,
    spread_mult: float = 1.0,
    commission_mult: float = 1.0,
    slippage_ticks: float = 0.0,
    swap_enabled: bool = True,
    quote_to_account_fx: Optional[float] = None,
    side_override_fn: Optional[Callable[[PendingOrder], str]] = None,
    entry_delay_bars: int = 0,
) -> Dict[str, Any]:
    """Causal Forex & Metals Bid/Ask backtester reusing FimatheCycleMachine (v3.0.0)."""
    end_idx = len(df) if eval_end_idx is None else min(len(df), eval_end_idx)
    if end_idx <= 0 or eval_start_idx >= end_idx:
        raise ValueError(f"Invalid evaluation slice [{eval_start_idx}, {end_idx})")

    tf_min = {"1m": 1, "5m": 5, "15m": 15, "30m": 30, "1h": 60}.get(cfg.timeframe, 5)
    df_slice = df.iloc[:end_idx].reset_index(drop=True)
    ts_series = pd.to_datetime(df_slice["timestamp"], utc=True)
    ts_list = ts_series.tolist()
    hours = ts_series.dt.hour.to_numpy(dtype=np.int32)

    opens = df_slice["open"].to_numpy(dtype=np.float64)
    highs = df_slice["high"].to_numpy(dtype=np.float64)
    lows = df_slice["low"].to_numpy(dtype=np.float64)
    closes = df_slice["close"].to_numpy(dtype=np.float64)
    volumes = df_slice["volume"].to_numpy(dtype=np.float64)

    atr_arr = compute_causal_atr(highs, lows, closes, period=cfg.atr_period)
    trigger_masks = precompute_session_triggers(ts_series, spec, cfg.mode, use_fixed_utc_anchors=use_fixed_utc_anchors)
    is_rollover, is_triple_wed = precompute_rollover_flags(ts_series, spec)
    gap_mask = detect_non_trading_gaps(ts_series, tf_min)

    if cfg.mode == "ABERTURA_DIA":
        machines = {"DIA": FimatheCycleMachine(cfg, session_id="DIA")}
    elif cfg.mode == "TRES_SESSOES":
        machines = {name: FimatheCycleMachine(cfg, session_id=name) for name in cfg.session_names}
    else:
        machines = {"PCM": FimatheCycleMachine(cfg, session_id="PCM")}

    sim_start = 0 if continuous_state else eval_start_idx
    equity = float(cfg.initial_capital_usdt)
    window_start_equity = float(cfg.initial_capital_usdt)
    positions: Dict[str, OpenPosition] = {}
    trades: List[TradeRecord] = []
    equity_curve: List[float] = []
    eval_timestamps: List[pd.Timestamp] = []

    lot_val = lot_value_per_price_unit(spec, quote_to_account_fx=quote_to_account_fx)
    fx_conv = spec.quote_to_account_fx if quote_to_account_fx is None else quote_to_account_fx
    comm_rt_per_lot = spec.commission_per_lot_rt_usd * commission_mult
    slip_px = slippage_ticks * spec.tick_size

    # Precompute hourly spread vector for fast O(1) lookup inside loop
    spread_vec = np.array(
        [
            (spread_by_hour.get(int(h), spec.fallback_spread_price) if spread_by_hour else spec.fallback_spread_price)
            * spread_mult
            for h in hours
        ],
        dtype=np.float64,
    )

    op_stats: Dict[str, Any] = {
        "fills": 0,
        "partial_fills": 0,
        "missed_tp_touches": 0,
        "post_only_gap_events": 0,
        "ordens_rejeitadas": 0,
        "rejeicoes_margem": 0,
        "rejeicoes_lote_minimo": 0,
        "ambiguidades_intrabar": 0,
        "stop_outs": 0,
        "bars_with_position": 0,
        "peak_gross_notional": 0.0,
        "peak_concurrent_positions": 0,
        "overlap_bars": 0,
        "opposite_overlap_bars": 0,
        "last_bar_idx": end_idx - 1,
    }

    def _try_fill_fx(bar_idx: int, order: PendingOrder) -> None:
        if bar_idx < order.executable_bar_idx + entry_delay_bars:
            return
        bid_open = float(opens[bar_idx])
        sp_t = float(spread_vec[bar_idx])
        if not math.isfinite(bid_open) or bid_open <= 0.0:
            op_stats["ordens_rejeitadas"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        if order.side == "LONG":
            entry_exec = bid_open + sp_t + slip_px  # Buy at Ask + slippage
            target_px = order.tp1_price if order.target_mode == "TP_1" else order.tp2_price
            if entry_exec <= order.sl_price or target_px <= entry_exec:
                op_stats["ordens_rejeitadas"] += 1
                machines[order.session_id].on_entry_rejected()
                return
        else:
            entry_exec = bid_open - slip_px  # Sell at Bid - slippage
            target_px = order.tp1_price if order.target_mode == "TP_1" else order.tp2_price
            if entry_exec >= order.sl_price or target_px >= entry_exec:
                op_stats["ordens_rejeitadas"] += 1
                machines[order.session_id].on_entry_rejected()
                return

        stop_dist = abs(entry_exec - order.sl_price)
        if stop_dist < spec.min_stop_distance_ticks * spec.tick_size:
            op_stats["ordens_rejeitadas"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        if len(positions) >= cfg.max_concurrent_positions or equity <= 0.0:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_margem"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        risk_budget = equity * cfg.risk_pct
        risk_per_lot = stop_dist * lot_val + comm_rt_per_lot + (2.0 * slip_px * lot_val)
        if risk_per_lot <= 0.0:
            op_stats["ordens_rejeitadas"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        raw_lots = risk_budget / risk_per_lot
        lots = math.floor((raw_lots / spec.lot_step) + 1e-12) * spec.lot_step
        lots = round(lots, 6)
        if lots < spec.min_lot:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_lote_minimo"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        qty_units = lots * spec.contract_size
        notional_usd = qty_units * entry_exec * fx_conv
        req_margin = notional_usd / spec.max_leverage
        used_margin = sum(p.notional_usdt / spec.max_leverage for p in positions.values())
        if used_margin + req_margin > equity:
            op_stats["ordens_rejeitadas"] += 1
            op_stats["rejeicoes_margem"] += 1
            machines[order.session_id].on_entry_rejected()
            return

        planned_risk = lots * risk_per_lot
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

        pos = OpenPosition(
            session_id=order.session_id,
            cycle_id=order.cycle_id,
            side=order.side,
            entry_bar_idx=bar_idx,
            entry_ts=ts_list[bar_idx],
            entry_mid_px=bid_open,  # reference chart BID open at fill
            entry_exec_px=entry_exec,
            contracts=lots,
            qty_base=qty_units,
            notional_usdt=notional_usd,
            initial_sl=order.sl_price,
            current_sl=order.sl_price,
            tp1_price=order.tp1_price,
            tp2_price=order.tp2_price,
            target_mode=order.target_mode,
            active_tp=target_px,
            tp1_hit=False,
            planned_risk_usdt=planned_risk,
            effective_risk_pct=(planned_risk / equity) * 100.0,
            entry_fee_usdt=lots * comm_rt_per_lot,  # RT commission stored cleanly
            entry_spread_usdt=sp_t * lots * lot_val,  # exact 1x entry Bid/Ask spread
            entry_slip_usdt=slip_px * lots * lot_val,
            is_continuity=order.is_continuity,
            is_flip=order.is_flip,
            flip_mode=order.flip_mode,
            box_h=order.box.h if order.box else 0.0,
            c1_dir=order.box.c1_dir if order.box else "",
            trigger_ts=machines[order.session_id].trigger_ts,
            initial_contracts=lots,
            initial_notional_usdt=notional_usd,
            initial_planned_risk_usdt=planned_risk,
        )
        positions[order.session_id] = pos
        machines[order.session_id].on_entry_filled()
        if bar_idx >= eval_start_idx:
            op_stats["fills"] += 1

    def _close_fx_pos(
        bar_idx: int,
        pos: OpenPosition,
        exit_trigger_px: float,
        exit_reason: str,
        spread_at_exit: float,
    ) -> None:
        nonlocal equity
        lots = pos.contracts
        if pos.side == "LONG":
            # LONG exits on Bid: exit_trigger_px is Bid price
            exit_exec_px = exit_trigger_px - slip_px
            net_price_pnl = (exit_exec_px - pos.entry_exec_px) * lots * lot_val
            # Decompose: entry_exec = entry_bid + entry_sp + slip, exit_exec = exit_bid - slip
            # => net_price_pnl = (exit_bid - entry_bid)*lots*lot_val - entry_spread - 2*slip_usd
            gross_pnl = (exit_trigger_px - pos.entry_mid_px) * lots * lot_val
            spread_cost = pos.entry_spread_usdt
        else:
            # SHORT exits on Ask: exit_trigger_px is Ask price
            exit_exec_px = exit_trigger_px + slip_px
            net_price_pnl = (pos.entry_exec_px - exit_exec_px) * lots * lot_val
            # Decompose: entry_exec = entry_bid - slip, exit_exec = (exit_bid_equiv + spread_at_exit) + slip
            exit_bid_equiv = exit_trigger_px - spread_at_exit
            gross_pnl = (pos.entry_mid_px - exit_bid_equiv) * lots * lot_val
            spread_cost = spread_at_exit * lots * lot_val

        slip_cost = 2.0 * slip_px * lots * lot_val
        comm_cost = pos.entry_fee_usdt
        swap_pnl = pos.funding_pnl_usdt
        net_pnl = net_price_pnl - comm_cost + swap_pnl

        eq_before = equity
        equity += net_pnl
        r_mult = (net_pnl / pos.planned_risk_usdt) if pos.planned_risk_usdt > 0 else 0.0
        eff_lev = (pos.notional_usdt / eq_before) if eq_before > 0 else 0.0

        sl_dist = abs(pos.entry_exec_px - pos.initial_sl)
        tp_dist = abs(pos.active_tp - pos.entry_exec_px)
        sl_dist_pct = (sl_dist / pos.entry_exec_px * 100.0) if pos.entry_exec_px > 0 else 0.0
        tp_dist_pct = (tp_dist / pos.entry_exec_px * 100.0) if pos.entry_exec_px > 0 else 0.0
        gross_rr = (tp_dist / sl_dist) if sl_dist > 0 else 0.0
        total_cost = comm_cost + spread_cost + slip_cost
        cost_in_r = (total_cost / pos.planned_risk_usdt) if pos.planned_risk_usdt > 0 else 0.0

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
                    exit_mid_px=round(exit_trigger_px, 6),
                    exit_exec_px=round(exit_exec_px, 6),
                    contracts=lots,
                    qty_base=round(pos.qty_base, 4),
                    notional_usdt=round(pos.notional_usdt, 4),
                    initial_sl=round(pos.initial_sl, 6),
                    active_tp=round(pos.active_tp, 6),
                    exit_reason=exit_reason,
                    gross_pnl_usdt=round(gross_pnl, 6),
                    fees_usdt=round(comm_cost, 6),
                    spread_usdt=round(spread_cost, 6),
                    slippage_usdt=round(slip_cost, 6),
                    funding_pnl_usdt=round(swap_pnl, 6),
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
                    sl_dist_pct=round(sl_dist_pct, 4),
                    tp_dist_pct=round(tp_dist_pct, 4),
                    gross_rr=round(gross_rr, 4),
                    net_rr=round(max(0.0, gross_rr - cost_in_r), 4),
                    cost_in_r=round(cost_in_r, 4),
                    partial_fills=0,
                )
            )
        del positions[pos.session_id]

    for t in range(sim_start, end_idx):
        # 0. Invalidate incomplete CA across non-trading gaps
        if gap_mask[t]:
            for m in machines.values():
                m.on_market_gap(t)

        # 1. Fill pending orders at bar t open
        for sid, machine in machines.items():
            if machine.state == CycleState.ORDEM_PENDENTE_ENTRADA and machine.pending_order is not None:
                _try_fill_fx(t, machine.pending_order)

        # 2. Apply daily rollover swap at 17:00 America/New_York (3x Wednesday)
        if swap_enabled and is_rollover[t] and positions:
            mult = 3.0 if is_triple_wed[t] else 1.0
            for pos in positions.values():
                if pos.entry_bar_idx < t:
                    rate_day = spec.swap_long_usd_per_lot_day if pos.side == "LONG" else spec.swap_short_usd_per_lot_day
                    pos.funding_pnl_usdt += pos.contracts * mult * rate_day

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
                if len({p.side for p in positions.values()}) > 1:
                    op_stats["opposite_overlap_bars"] += 1

        # 3. Evaluate stops, targets, and stop-out on bar t
        bid_open = float(opens[t])
        bid_high = float(highs[t])
        bid_low = float(lows[t])
        sp_t = float(spread_vec[t])
        closed_sessions: List[Tuple[str, str, str]] = []

        # Margin stop-out check on worst intrabar floating equity
        if positions:
            used_margin = sum(p.notional_usdt / spec.max_leverage for p in positions.values())
            if used_margin > 0.0:
                worst_unreal = 0.0
                for p in positions.values():
                    if p.side == "LONG":
                        worst_unreal += (bid_low - p.entry_exec_px) * p.contracts * lot_val
                    else:
                        worst_unreal += (p.entry_exec_px - (bid_high + sp_t)) * p.contracts * lot_val
                if ((equity + worst_unreal) / used_margin) * 100.0 < spec.stop_out_level_pct:
                    for sid in list(positions.keys()):
                        pos = positions[sid]
                        c_px = bid_low if pos.side == "LONG" else (bid_high + sp_t)
                        _close_fx_pos(t, pos, c_px, "SL", sp_t)
                        closed_sessions.append((sid, pos.side, "SL"))
                    if t >= eval_start_idx:
                        op_stats["stop_outs"] += 1

        for sid in list(positions.keys()):
            pos = positions[sid]
            exit_px: Optional[float] = None
            exit_reason: Optional[str] = None

            if pos.side == "LONG":
                # Triggers strictly on BID
                if bid_open <= pos.current_sl:
                    exit_px, exit_reason = bid_open, ("BE" if pos.tp1_hit else "SL")
                elif bid_open >= pos.active_tp:
                    exit_px, exit_reason = bid_open, ("TP2" if pos.target_mode == "TP_2" else "TP1")
                elif pos.target_mode == "TP_2" and not pos.tp1_hit:
                    sl_hit = bid_low <= pos.current_sl
                    tp1_hit_now = bid_high >= pos.tp1_price
                    if tp1_hit_now and sl_hit:
                        if t >= eval_start_idx:
                            op_stats["ambiguidades_intrabar"] += 1
                        exit_px, exit_reason = pos.current_sl, "SL"
                    elif sl_hit:
                        exit_px, exit_reason = pos.current_sl, "SL"
                    elif tp1_hit_now:
                        pos.tp1_hit = True
                        pos.current_sl = pos.entry_exec_px
                        tp2_hit_now = bid_high >= pos.tp2_price
                        be_hit_now = bid_low <= pos.current_sl
                        if tp2_hit_now and be_hit_now:
                            if t >= eval_start_idx:
                                op_stats["ambiguidades_intrabar"] += 1
                            exit_px, exit_reason = pos.current_sl, "BE"
                        elif tp2_hit_now:
                            exit_px, exit_reason = pos.tp2_price, "TP2"
                else:
                    sl_hit = bid_low <= pos.current_sl
                    tp_hit = bid_high >= pos.active_tp
                    if sl_hit and tp_hit:
                        if t >= eval_start_idx:
                            op_stats["ambiguidades_intrabar"] += 1
                        exit_px = pos.current_sl
                        exit_reason = "BE" if pos.tp1_hit else "SL"
                    elif sl_hit:
                        exit_px = pos.current_sl
                        exit_reason = "BE" if pos.tp1_hit else "SL"
                    elif tp_hit:
                        exit_px = pos.active_tp
                        exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"
            else:  # SHORT triggers strictly on ASK = BID + sp_t
                ask_open = bid_open + sp_t
                ask_high = bid_high + sp_t
                ask_low = bid_low + sp_t
                if ask_open >= pos.current_sl:
                    exit_px, exit_reason = ask_open, ("BE" if pos.tp1_hit else "SL")
                elif ask_open <= pos.active_tp:
                    exit_px, exit_reason = ask_open, ("TP2" if pos.target_mode == "TP_2" else "TP1")
                elif pos.target_mode == "TP_2" and not pos.tp1_hit:
                    sl_hit = ask_high >= pos.current_sl
                    tp1_hit_now = ask_low <= pos.tp1_price
                    if tp1_hit_now and sl_hit:
                        if t >= eval_start_idx:
                            op_stats["ambiguidades_intrabar"] += 1
                        exit_px, exit_reason = pos.current_sl, "SL"
                    elif sl_hit:
                        exit_px, exit_reason = pos.current_sl, "SL"
                    elif tp1_hit_now:
                        pos.tp1_hit = True
                        pos.current_sl = pos.entry_exec_px
                        tp2_hit_now = ask_low <= pos.tp2_price
                        be_hit_now = ask_high >= pos.current_sl
                        if tp2_hit_now and be_hit_now:
                            if t >= eval_start_idx:
                                op_stats["ambiguidades_intrabar"] += 1
                            exit_px, exit_reason = pos.current_sl, "BE"
                        elif tp2_hit_now:
                            exit_px, exit_reason = pos.tp2_price, "TP2"
                else:
                    sl_hit = ask_high >= pos.current_sl
                    tp_hit = ask_low <= pos.active_tp
                    if sl_hit and tp_hit:
                        if t >= eval_start_idx:
                            op_stats["ambiguidades_intrabar"] += 1
                        exit_px = pos.current_sl
                        exit_reason = "BE" if pos.tp1_hit else "SL"
                    elif sl_hit:
                        exit_px = pos.current_sl
                        exit_reason = "BE" if pos.tp1_hit else "SL"
                    elif tp_hit:
                        exit_px = pos.active_tp
                        exit_reason = "TP2" if pos.target_mode == "TP_2" else "TP1"

            if exit_px is not None and exit_reason is not None:
                closed_side = pos.side
                _close_fx_pos(t, pos, exit_px, exit_reason, sp_t)
                closed_sessions.append((sid, closed_side, exit_reason))

        # 4. At bar t close, advance state machines
        atr_prev = float(atr_arr[t - 1]) if (t > 0 and math.isfinite(atr_arr[t - 1])) else None
        candle_t = Candle(
            bar_idx=t,
            timestamp=ts_list[t],
            open=bid_open,
            high=bid_high,
            low=bid_low,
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

        for sid, machine in machines.items():
            if sid in pcm_handled_close:
                continue
            if cfg.mode == "PCM":
                if machine.state == CycleState.AGUARDANDO_GATILHO_INICIAL:
                    machine.on_trigger(t, ts_list[t])
            else:
                mask = trigger_masks.get(sid)
                if mask is not None and bool(mask[t]):
                    machine.on_trigger(t, ts_list[t])
            maybe_order = machine.on_bar_close(candle_t, atr_prev)
            if maybe_order is not None and side_override_fn is not None and maybe_order.box is not None:
                new_side = side_override_fn(maybe_order)
                if new_side != maybe_order.side:
                    sl, tp1, tp2 = machine._compute_sl_tp(new_side, maybe_order.box)
                    machine.pending_order = PendingOrder(
                        session_id=maybe_order.session_id,
                        cycle_id=maybe_order.cycle_id,
                        side=new_side,
                        signal_bar_idx=maybe_order.signal_bar_idx,
                        signal_ts=maybe_order.signal_ts,
                        sl_price=sl,
                        tp1_price=tp1,
                        tp2_price=tp2,
                        target_mode=maybe_order.target_mode,
                        box=maybe_order.box,
                        is_continuity=None,
                        extension_frac=maybe_order.extension_frac,
                        is_flip=maybe_order.is_flip,
                        flip_mode=maybe_order.flip_mode,
                        executable_bar_idx=maybe_order.executable_bar_idx,
                    )

        if t >= eval_start_idx:
            equity_curve.append(equity)
            eval_timestamps.append(ts_list[t])

        if continuous_state and t == eval_start_idx - 1:
            window_start_equity = equity
            for m in machines.values():
                m.canais_formados = 0
                m.canais_invalidos = 0
                m.canais_invalidos_gap = 0
                m.c1_superior = 0
                m.c1_inferior = 0
                m.rompimento_continuidade = 0
                m.rompimento_contrario = 0
                m.ciclos_sem_entrada = 0
                m.retornos_caixa = 0
                m.kid_bengala_formacao = 0
                m.kid_bengala_entrada = 0
                m.ciclos_iniciados = 0
                m.ciclos_encerrados = 0
                m.ciclos_abandonados = 0
                m.ciclos_reconstruidos = 0
                m.expiracoes_retorno = 0
                m.inviable_cost_to_box_rejected = 0
                m.bars_to_c1_list.clear()
                m.bars_to_entry_list.clear()
                m.ca_h_list.clear()
                m.ca_h_pct_list.clear()
                m.cycle_durations.clear()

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
    metrics["operational"]["stop_outs"] = op_stats["stop_outs"]
    metrics["structural"]["canais_invalidos_gap"] = sum(m.canais_invalidos_gap for m in machines.values())
    metrics["flips"] = _compute_flip_summary(trades)

    return {
        "config": cfg.to_manifest_dict(),
        "config_hash": cfg.config_hash(),
        "instrument": asdict(spec),
        "eval_window": {
            "eval_start_idx": eval_start_idx,
            "eval_end_idx": end_idx,
            "bars": total_eval_bars,
            "start_utc": str(ts_list[eval_start_idx]),
            "end_utc": str(ts_list[end_idx - 1]),
            "continuous_state": continuous_state,
            "use_fixed_utc_anchors": use_fixed_utc_anchors,
        },
        "metrics": metrics,
        "trades": [asdict(tr) for tr in trades],
        "equity_curve_summary": {
            "start": round(window_start_equity, 4),
            "end": round(equity_curve[-1], 4) if equity_curve else window_start_equity,
            "min": round(min(equity_curve), 4) if equity_curve else window_start_equity,
            "max": round(max(equity_curve), 4) if equity_curve else window_start_equity,
        },
        "r_multiples": [tr.r_multiple for tr in trades],
    }
