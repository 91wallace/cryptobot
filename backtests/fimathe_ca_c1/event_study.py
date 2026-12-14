"""Causal Event Study, structural benchmarks, and statistical uncertainty for Fimathe CA+C1."""

from __future__ import annotations

import math
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

_APEX_DIR = Path(__file__).resolve().parent.parent / "apex_dinamics"
if str(_APEX_DIR) not in sys.path:
    sys.path.insert(0, str(_APEX_DIR))

from event_study import _effective_sample_size, apply_bh_fdr, stationary_bootstrap_ci  # noqa: E402

from .engine import _parse_hhmm, run_fimathe_backtest, run_fx_backtest
from .markets import (
    InstrumentSpec,
    detect_non_trading_gaps,
    lot_value_per_price_unit,
    precompute_session_triggers,
)
from .state_machine import (
    Candle,
    ChannelBox,
    CycleState,
    FimatheConfig,
    FimatheCycleMachine,
    compute_causal_atr,
)


@dataclass
class BreakoutEvent:
    session_id: str
    cycle_id: int
    trigger_ts: str
    ca_start_ts: str
    ca_end_ts: str
    c1_ts: str
    breakout_ts: str
    entry_bar_idx: int
    hour_utc: int
    h: float
    h_pct: float
    h_over_atr: Optional[float]
    c1_dir: str
    entry_side: str
    is_continuity: bool
    bars_ca_to_c1: int
    bars_c1_to_entry: int
    extension_frac: float
    entry_mid_px: float
    sl_price: float
    tp1_price: float
    tp2_price: float
    cost_to_box_ratio: float
    hit_tp1_before_sl: bool
    hit_tp2_before_sl: bool
    ambiguous_tp1: bool
    returned_to_box: bool
    mae_r: float
    mfe_r: float
    bars_to_close: int
    gross_r_tp1: float
    net_r_tp1: float
    net_pct_tp1: float


def _evaluate_forward_trade_outcome(
    entry_bar_idx: int,
    side: str,
    sl_price: float,
    tp1_price: float,
    tp2_price: Optional[float],
    box_bottom: Optional[float],
    box_top: Optional[float],
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    cfg: FimatheConfig,
    max_horizon_bars: int = 2016,  # 7 days on 5m
) -> Optional[Dict[str, Any]]:
    """Measure strictly forward causal outcomes from entry_bar_idx open."""
    n = len(opens)
    if entry_bar_idx >= n:
        return None
    entry_mid = float(opens[entry_bar_idx])
    if not math.isfinite(entry_mid) or entry_mid <= 0.0:
        return None

    slip_spread = cfg.half_spread_pct + cfg.baseline_slippage_pct
    entry_exec = entry_mid * (1.0 + slip_spread) if side == "LONG" else entry_mid * (1.0 - slip_spread)
    if side == "LONG" and (entry_exec <= sl_price or tp1_price <= entry_exec):
        return None
    if side == "SHORT" and (entry_exec >= sl_price or tp1_price >= entry_exec):
        return None

    stop_dist = abs(entry_exec - sl_price)
    if stop_dist <= 0.0:
        return None
    risk_per_unit = (
        stop_dist
        + entry_exec * cfg.taker_fee_pct
        + sl_price * (cfg.taker_fee_pct + slip_spread)
    )

    hit_tp1 = False
    hit_tp2 = False
    ambig_tp1 = False
    returned_box = False
    closed_tp1 = False
    exit_mid_tp1 = float(closes[min(n - 1, entry_bar_idx + max_horizon_bars - 1)])
    bars_to_close_tp1 = 1

    mae_dist = 0.0
    mfe_dist = 0.0

    end_scan = min(n, entry_bar_idx + max_horizon_bars)
    for k in range(entry_bar_idx, end_scan):
        op = float(opens[k])
        hi = float(highs[k])
        lo = float(lows[k])
        cl = float(closes[k])

        if not closed_tp1:
            if side == "LONG":
                mae_dist = max(mae_dist, max(0.0, entry_mid - lo))
                mfe_dist = max(mfe_dist, max(0.0, hi - entry_mid))
                if box_bottom is not None and box_top is not None and (box_bottom <= cl <= box_top):
                    returned_box = True

                if op <= sl_price:
                    exit_mid_tp1 = op
                    closed_tp1 = True
                    bars_to_close_tp1 = k - entry_bar_idx + 1
                elif op >= tp1_price:
                    exit_mid_tp1 = op
                    hit_tp1 = True
                    closed_tp1 = True
                    bars_to_close_tp1 = k - entry_bar_idx + 1
                else:
                    sl_hit = lo <= sl_price
                    tp_hit = hi >= tp1_price
                    if sl_hit and tp_hit:
                        ambig_tp1 = True
                        exit_mid_tp1 = sl_price
                        closed_tp1 = True
                        bars_to_close_tp1 = k - entry_bar_idx + 1
                    elif sl_hit:
                        exit_mid_tp1 = sl_price
                        closed_tp1 = True
                        bars_to_close_tp1 = k - entry_bar_idx + 1
                    elif tp_hit:
                        exit_mid_tp1 = tp1_price
                        hit_tp1 = True
                        closed_tp1 = True
                        bars_to_close_tp1 = k - entry_bar_idx + 1
            else:
                mae_dist = max(mae_dist, max(0.0, hi - entry_mid))
                mfe_dist = max(mfe_dist, max(0.0, entry_mid - lo))
                if box_bottom is not None and box_top is not None and (box_bottom <= cl <= box_top):
                    returned_box = True

                if op >= sl_price:
                    exit_mid_tp1 = op
                    closed_tp1 = True
                    bars_to_close_tp1 = k - entry_bar_idx + 1
                elif op <= tp1_price:
                    exit_mid_tp1 = op
                    hit_tp1 = True
                    closed_tp1 = True
                    bars_to_close_tp1 = k - entry_bar_idx + 1
                else:
                    sl_hit = hi >= sl_price
                    tp_hit = lo <= tp1_price
                    if sl_hit and tp_hit:
                        ambig_tp1 = True
                        exit_mid_tp1 = sl_price
                        closed_tp1 = True
                        bars_to_close_tp1 = k - entry_bar_idx + 1
                    elif sl_hit:
                        exit_mid_tp1 = sl_price
                        closed_tp1 = True
                        bars_to_close_tp1 = k - entry_bar_idx + 1
                    elif tp_hit:
                        exit_mid_tp1 = tp1_price
                        hit_tp1 = True
                        closed_tp1 = True
                        bars_to_close_tp1 = k - entry_bar_idx + 1

        # Independent check: does price reach TP2 before initial SL?
        if tp2_price is not None:
            if side == "LONG":
                if lo <= sl_price:
                    break
                if hi >= tp2_price:
                    hit_tp2 = True
                    break
            else:
                if hi >= sl_price:
                    break
                if lo <= tp2_price:
                    hit_tp2 = True
                    break
        elif closed_tp1:
            break

    if not closed_tp1:
        bars_to_close_tp1 = end_scan - entry_bar_idx

    if side == "LONG":
        gross_pnl_unit = exit_mid_tp1 - entry_mid
        exit_exec = exit_mid_tp1 * (1.0 - slip_spread)
    else:
        gross_pnl_unit = entry_mid - exit_mid_tp1
        exit_exec = exit_mid_tp1 * (1.0 + slip_spread)

    entry_cost_unit = entry_mid * slip_spread + entry_exec * cfg.taker_fee_pct
    exit_cost_unit = exit_mid_tp1 * slip_spread + exit_exec * cfg.taker_fee_pct
    net_pnl_unit = gross_pnl_unit - entry_cost_unit - exit_cost_unit

    return {
        "entry_mid": entry_mid,
        "hit_tp1_before_sl": hit_tp1,
        "hit_tp2_before_sl": hit_tp2,
        "ambiguous_tp1": ambig_tp1,
        "returned_to_box": returned_box,
        "mae_r": mae_dist / stop_dist,
        "mfe_r": mfe_dist / stop_dist,
        "bars_to_close": bars_to_close_tp1,
        "gross_r_tp1": gross_pnl_unit / risk_per_unit,
        "net_r_tp1": net_pnl_unit / risk_per_unit,
        "net_pct_tp1": (net_pnl_unit / entry_mid) * 100.0,
    }


def _summarize_outcome_list(
    events: List[Dict[str, Any]],
    seed: int = 42,
) -> Dict[str, Any]:
    n = len(events)
    if n == 0:
        return {"n": 0}
    net_r = np.array([e["net_r_tp1"] for e in events], dtype=np.float64)
    gross_r = np.array([e["gross_r_tp1"] for e in events], dtype=np.float64)
    tp1_hits = np.array([1.0 if e["hit_tp1_before_sl"] else 0.0 for e in events], dtype=np.float64)
    tp2_hits = np.array([1.0 if e["hit_tp2_before_sl"] else 0.0 for e in events], dtype=np.float64)
    mae_r = np.array([e["mae_r"] for e in events], dtype=np.float64)
    mfe_r = np.array([e["mfe_r"] for e in events], dtype=np.float64)
    bars_c = np.array([e["bars_to_close"] for e in events], dtype=np.float64)
    ret_box = np.array([1.0 if e.get("returned_to_box") else 0.0 for e in events], dtype=np.float64)

    boot_r = stationary_bootstrap_ci(net_r, avg_block_len=12, n_boot=500, seed=seed)
    boot_wr = stationary_bootstrap_ci(tp1_hits * 100.0, avg_block_len=12, n_boot=500, seed=seed + 1)
    return {
        "n": n,
        "n_eff_r": _effective_sample_size(net_r),
        "tp1_before_sl_pct": round(float(tp1_hits.mean() * 100.0), 2),
        "tp2_before_sl_pct": round(float(tp2_hits.mean() * 100.0), 2),
        "returned_to_box_pct": round(float(ret_box.mean() * 100.0), 2),
        "gross_r_mean": round(float(gross_r.mean()), 4),
        "net_r_mean": round(float(net_r.mean()), 4),
        "net_r_median": round(float(np.median(net_r)), 4),
        "net_pct_mean": round(float(np.mean([e["net_pct_tp1"] for e in events])), 4),
        "mae_r_mean": round(float(mae_r.mean()), 4),
        "mfe_r_mean": round(float(mfe_r.mean()), 4),
        "bars_to_close_mean": round(float(bars_c.mean()), 2),
        "bars_to_close_median": round(float(np.median(bars_c)), 2),
        "bootstrap_net_r": boot_r,
        "bootstrap_tp1_win_pct": boot_wr,
    }


def _collect_ca_c1_and_ca_only_events(
    df_slice: pd.DataFrame,
    cfg: FimatheConfig,
    eval_start_idx: int,
    eval_end_idx: int,
) -> Tuple[List[BreakoutEvent], List[Dict[str, Any]]]:
    """Collect non-overlapping cycle events for CA+C1 and diagnostic CA-only breakout benchmark."""
    ts_series = pd.to_datetime(df_slice["timestamp"], utc=True)
    ts_list = ts_series.tolist()
    hours = ts_series.dt.hour.to_numpy(dtype=np.int32)
    minutes = ts_series.dt.minute.to_numpy(dtype=np.int32)

    opens = df_slice["open"].to_numpy(dtype=np.float64)
    highs = df_slice["high"].to_numpy(dtype=np.float64)
    lows = df_slice["low"].to_numpy(dtype=np.float64)
    closes = df_slice["close"].to_numpy(dtype=np.float64)
    volumes = df_slice["volume"].to_numpy(dtype=np.float64)
    atr_arr = compute_causal_atr(highs, lows, closes, period=cfg.atr_period)

    if cfg.mode == "TRES_SESSOES":
        machines = {n: FimatheCycleMachine(cfg, session_id=n) for n in cfg.session_names}
        trig_map = {n: _parse_hhmm(h) for n, h in zip(cfg.session_names, cfg.session_anchors_utc)}
    else:
        machines = {"DIA": FimatheCycleMachine(cfg, session_id="DIA")}
        trig_map = {"DIA": _parse_hhmm(cfg.daily_anchor_utc)}

    ca_c1_events: List[BreakoutEvent] = []
    ca_only_events: List[Dict[str, Any]] = []

    round_trip_cost_pct = 2.0 * (cfg.taker_fee_pct + cfg.half_spread_pct + cfg.baseline_slippage_pct)

    for t in range(eval_start_idx, eval_end_idx - 1):
        atr_prev = float(atr_arr[t - 1]) if (t > 0 and math.isfinite(atr_arr[t - 1])) else None
        candle_t = Candle(
            bar_idx=t,
            timestamp=ts_list[t],
            open=float(opens[t]),
            high=float(highs[t]),
            low=float(lows[t]),
            close=float(closes[t]),
            volume=float(volumes[t]),
        )
        hm = (int(hours[t]), int(minutes[t]))
        for sid, machine in machines.items():
            if trig_map[sid] == hm:
                machine.on_trigger(t, ts_list[t])

            prev_state = machine.state
            pending = machine.on_bar_close(candle_t, atr_prev)

            # Diagnostic CA-only breakout at the exact bar when C1 is established
            if prev_state == CycleState.AGUARDANDO_C1 and machine.state == CycleState.AGUARDANDO_ENTRADA and machine.box is not None:
                box = machine.box
                ca_side = "LONG" if box.c1_dir == "UP" else "SHORT"
                sl_buf = cfg.sl_buffer_h_fraction * box.h
                tp_shr = cfg.tp_shrink_box_fraction * box.box_height
                if ca_side == "LONG":
                    ca_sl = box.ca_low - sl_buf
                    ca_tp1 = box.ca_high + 2.0 * box.h - tp_shr
                else:
                    ca_sl = box.ca_high + sl_buf
                    ca_tp1 = box.ca_low - 2.0 * box.h + tp_shr
                out_ca = _evaluate_forward_trade_outcome(
                    entry_bar_idx=t + 1,
                    side=ca_side,
                    sl_price=ca_sl,
                    tp1_price=ca_tp1,
                    tp2_price=None,
                    box_bottom=box.ca_low,
                    box_top=box.ca_high,
                    opens=opens,
                    highs=highs,
                    lows=lows,
                    closes=closes,
                    cfg=cfg,
                )
                if out_ca is not None:
                    ca_only_events.append(out_ca)

            if pending is not None and pending.box is not None:
                box = pending.box
                out = _evaluate_forward_trade_outcome(
                    entry_bar_idx=t + 1,
                    side=pending.side,
                    sl_price=pending.sl_price,
                    tp1_price=pending.tp1_price,
                    tp2_price=pending.tp2_price,
                    box_bottom=box.box_bottom,
                    box_top=box.box_top,
                    opens=opens,
                    highs=highs,
                    lows=lows,
                    closes=closes,
                    cfg=cfg,
                )
                if out is not None:
                    entry_mid = out["entry_mid"]
                    box_pct = box.box_height / entry_mid
                    cost_ratio = (round_trip_cost_pct / box_pct) if box_pct > 0 else 999.0
                    h_pct = (box.h / (0.5 * (box.ca_high + box.ca_low))) * 100.0
                    h_over_atr = (box.h / box.atr_at_c1) if (box.atr_at_c1 and box.atr_at_c1 > 0) else None
                    ca_c1_events.append(
                        BreakoutEvent(
                            session_id=sid,
                            cycle_id=pending.cycle_id,
                            trigger_ts=str(machine.trigger_ts),
                            ca_start_ts=str(box.ca_start_ts),
                            ca_end_ts=str(box.ca_end_ts),
                            c1_ts=str(box.c1_ts),
                            breakout_ts=str(ts_list[t]),
                            entry_bar_idx=t + 1,
                            hour_utc=int(hours[t]),
                            h=round(box.h, 6),
                            h_pct=round(h_pct, 4),
                            h_over_atr=round(h_over_atr, 4) if h_over_atr is not None else None,
                            c1_dir=box.c1_dir,
                            entry_side=pending.side,
                            is_continuity=bool(pending.is_continuity),
                            bars_ca_to_c1=machine.bars_to_c1_list[-1] if machine.bars_to_c1_list else 0,
                            bars_c1_to_entry=machine.bars_to_entry_list[-1] if machine.bars_to_entry_list else 0,
                            extension_frac=round(pending.extension_frac, 4),
                            entry_mid_px=round(entry_mid, 6),
                            sl_price=round(pending.sl_price, 6),
                            tp1_price=round(pending.tp1_price, 6),
                            tp2_price=round(pending.tp2_price, 6),
                            cost_to_box_ratio=round(cost_ratio, 4),
                            hit_tp1_before_sl=out["hit_tp1_before_sl"],
                            hit_tp2_before_sl=out["hit_tp2_before_sl"],
                            ambiguous_tp1=out["ambiguous_tp1"],
                            returned_to_box=out["returned_to_box"],
                            mae_r=round(out["mae_r"], 4),
                            mfe_r=round(out["mfe_r"], 4),
                            bars_to_close=out["bars_to_close"],
                            gross_r_tp1=round(out["gross_r_tp1"], 4),
                            net_r_tp1=round(out["net_r_tp1"], 4),
                            net_pct_tp1=round(out["net_pct_tp1"], 4),
                        )
                    )
                # Reset machine to POS_ENCERRAMENTO for next cycle trigger so it doesn't freeze in ORDEM_PENDENTE
                machine.state = CycleState.POS_ENCERRAMENTO
                machine.pending_order = None

    return ca_c1_events, ca_only_events


def _run_matched_random_control(
    events: List[BreakoutEvent],
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    hours: np.ndarray,
    atr_arr: np.ndarray,
    eval_start_idx: int,
    eval_end_idx: int,
    cfg: FimatheConfig,
) -> List[Dict[str, Any]]:
    """Random control matched by UTC hour, ATR% quartile, and direction with identical geometric stop/target %."""
    if not events:
        return []
    rng = np.random.default_rng(cfg.seed)
    valid_idx = np.arange(max(eval_start_idx, cfg.atr_period + 1), eval_end_idx - 2)
    atr_pct = np.where(closes > 0, (atr_arr / closes) * 100.0, np.nan)
    valid_atr = atr_pct[valid_idx]
    valid_atr = valid_atr[np.isfinite(valid_atr)]
    if len(valid_atr) < 20:
        return []
    q_edges = np.quantile(valid_atr, [0.0, 0.25, 0.50, 0.75, 1.0])

    # Pre-index candidate bars by (hour, vol_quartile)
    pools: Dict[Tuple[int, int], np.ndarray] = {}
    for q in range(4):
        lo_q, hi_q = q_edges[q], q_edges[q + 1]
        for h in range(24):
            mask = (hours[valid_idx] == h) & (atr_pct[valid_idx] >= lo_q) & (atr_pct[valid_idx] <= hi_q)
            pools[(h, q)] = valid_idx[mask]

    controls: List[Dict[str, Any]] = []
    for ev in events:
        ev_atr_pct = atr_pct[min(len(atr_pct) - 1, ev.entry_bar_idx)]
        q_idx = int(np.clip(np.searchsorted(q_edges[1:-1], ev_atr_pct), 0, 3)) if math.isfinite(ev_atr_pct) else 1
        pool = pools.get((ev.hour_utc, q_idx))
        if pool is None or len(pool) == 0:
            pool = valid_idx
        pick = int(rng.choice(pool))
        entry_mid = float(opens[pick])
        if entry_mid <= 0:
            continue
        sl_frac = abs(ev.entry_mid_px - ev.sl_price) / ev.entry_mid_px
        tp_frac = abs(ev.tp1_price - ev.entry_mid_px) / ev.entry_mid_px
        if ev.entry_side == "LONG":
            sl = entry_mid * (1.0 - sl_frac)
            tp1 = entry_mid * (1.0 + tp_frac)
        else:
            sl = entry_mid * (1.0 + sl_frac)
            tp1 = entry_mid * (1.0 - tp_frac)
        out = _evaluate_forward_trade_outcome(
            entry_bar_idx=pick,
            side=ev.entry_side,
            sl_price=sl,
            tp1_price=tp1,
            tp2_price=None,
            box_bottom=None,
            box_top=None,
            opens=opens,
            highs=highs,
            lows=lows,
            closes=closes,
            cfg=cfg,
        )
        if out is not None:
            controls.append(out)
    return controls


def _run_donchian_control(
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    eval_start_idx: int,
    eval_end_idx: int,
    cfg: FimatheConfig,
    lookback: int = 8,
) -> List[Dict[str, Any]]:
    """Causal Donchian breakout structural benchmark with non-overlapping forward evaluation."""
    events: List[Dict[str, Any]] = []
    cooldown_until = eval_start_idx
    start = max(eval_start_idx, lookback + 1)
    for t in range(start, eval_end_idx - 2):
        if t < cooldown_until:
            continue
        d_high = float(np.max(highs[t - lookback : t]))
        d_low = float(np.min(lows[t - lookback : t]))
        h = d_high - d_low
        if h <= 0:
            continue
        cl = float(closes[t])
        side: Optional[str] = None
        if cl > d_high:
            side = "LONG"
            sl = d_low - cfg.sl_buffer_h_fraction * h
            tp1 = d_high + 2.0 * h - cfg.tp_shrink_box_fraction * 2.0 * h
        elif cl < d_low:
            side = "SHORT"
            sl = d_high + cfg.sl_buffer_h_fraction * h
            tp1 = d_low - 2.0 * h + cfg.tp_shrink_box_fraction * 2.0 * h
        if side is None:
            continue
        out = _evaluate_forward_trade_outcome(
            entry_bar_idx=t + 1,
            side=side,
            sl_price=sl,
            tp1_price=tp1,
            tp2_price=None,
            box_bottom=d_low,
            box_top=d_high,
            opens=opens,
            highs=highs,
            lows=lows,
            closes=closes,
            cfg=cfg,
        )
        if out is not None:
            events.append(out)
            cooldown_until = t + 1 + out["bars_to_close"]
    return events


def run_fimathe_event_study(
    df: pd.DataFrame,
    cfg: FimatheConfig,
    eval_start_idx: int,
    eval_end_idx: int,
    funding_map: Optional[Dict[pd.Timestamp, float]] = None,
) -> Dict[str, Any]:
    """Run causal Event Study for Fimathe CA+C1 against CA-only, random, Donchian, and sequential PCM."""
    df_slice = df.iloc[:eval_end_idx].reset_index(drop=True)
    ts_series = pd.to_datetime(df_slice["timestamp"], utc=True)
    hours = ts_series.dt.hour.to_numpy(dtype=np.int32)
    opens = df_slice["open"].to_numpy(dtype=np.float64)
    highs = df_slice["high"].to_numpy(dtype=np.float64)
    lows = df_slice["low"].to_numpy(dtype=np.float64)
    closes = df_slice["close"].to_numpy(dtype=np.float64)
    atr_arr = compute_causal_atr(highs, lows, closes, period=cfg.atr_period)

    events, ca_only_events = _collect_ca_c1_and_ca_only_events(
        df_slice=df_slice,
        cfg=cfg,
        eval_start_idx=eval_start_idx,
        eval_end_idx=eval_end_idx,
    )
    ev_dicts = [asdict(e) for e in events]
    cont_events = [d for d in ev_dicts if d["is_continuity"]]
    opp_events = [d for d in ev_dicts if not d["is_continuity"]]

    rand_events = _run_matched_random_control(
        events=events,
        opens=opens,
        highs=highs,
        lows=lows,
        closes=closes,
        hours=hours,
        atr_arr=atr_arr,
        eval_start_idx=eval_start_idx,
        eval_end_idx=eval_end_idx,
        cfg=cfg,
    )
    donchian_events = _run_donchian_control(
        opens=opens,
        highs=highs,
        lows=lows,
        closes=closes,
        eval_start_idx=eval_start_idx,
        eval_end_idx=eval_end_idx,
        cfg=cfg,
        lookback=8,
    )

    # Sequential PCM event universe (strictly causal cycle-by-cycle)
    pcm_cfg = FimatheConfig(**{**cfg.to_manifest_dict(), "mode": "PCM", "session_anchors_utc": cfg.session_anchors_utc, "session_names": cfg.session_names})
    pcm_res = run_fimathe_backtest(
        df=df_slice,
        cfg=pcm_cfg,
        funding_map=funding_map,
        eval_start_idx=eval_start_idx,
        eval_end_idx=eval_end_idx,
    )

    # Stratification by H_pct quartiles (cost drag on small channels)
    by_h_quartile: Dict[str, Any] = {}
    if len(ev_dicts) >= 8:
        h_vals = np.array([d["h_pct"] for d in ev_dicts], dtype=np.float64)
        qs = np.quantile(h_vals, [0.0, 0.25, 0.50, 0.75, 1.0])
        for qi in range(4):
            lo_q, hi_q = qs[qi], qs[qi + 1]
            sub = [
                d for d in ev_dicts
                if (d["h_pct"] >= lo_q and (d["h_pct"] < hi_q if qi < 3 else d["h_pct"] <= hi_q))
            ]
            s_sum = _summarize_outcome_list(sub, seed=cfg.seed + 10 + qi)
            s_sum["h_pct_range"] = [round(float(lo_q), 4), round(float(hi_q), 4)]
            s_sum["mean_cost_to_box_ratio"] = round(float(np.mean([x["cost_to_box_ratio"] for x in sub])), 4) if sub else None
            by_h_quartile[f"Q{qi + 1}"] = s_sum

    # Stratification by session (when TRES_SESSOES) or UTC formation hour
    by_session: Dict[str, Any] = {}
    for sid in sorted({d["session_id"] for d in ev_dicts}):
        sub = [d for d in ev_dicts if d["session_id"] == sid]
        by_session[sid] = _summarize_outcome_list(sub, seed=cfg.seed + 50)

    return {
        "window": {
            "eval_start_idx": eval_start_idx,
            "eval_end_idx": eval_end_idx,
            "bars": eval_end_idx - eval_start_idx,
            "start_utc": str(ts_series.iloc[eval_start_idx]),
            "end_utc": str(ts_series.iloc[eval_end_idx - 1]),
        },
        "mode": cfg.mode,
        "ca_c1_all": _summarize_outcome_list(ev_dicts, seed=cfg.seed),
        "ca_c1_continuity": _summarize_outcome_list(cont_events, seed=cfg.seed + 2),
        "ca_c1_opposite": _summarize_outcome_list(opp_events, seed=cfg.seed + 3),
        "ca_only_benchmark": _summarize_outcome_list(ca_only_events, seed=cfg.seed + 4),
        "random_control": _summarize_outcome_list(rand_events, seed=cfg.seed + 5),
        "donchian_8_control": _summarize_outcome_list(donchian_events, seed=cfg.seed + 6),
        "pcm_sequential_summary": {
            "trades": pcm_res["metrics"]["operational"]["trades"],
            "win_rate_pct": pcm_res["metrics"]["financial"]["win_rate_pct"],
            "expectancy_r": pcm_res["metrics"]["financial"]["expectancy_r"],
            "net_return_pct": pcm_res["metrics"]["financial"]["net_return_pct"],
            "profit_factor": pcm_res["metrics"]["financial"]["profit_factor"],
            "max_drawdown_pct": pcm_res["metrics"]["financial"]["max_drawdown_pct"],
            "bootstrap_r": stationary_bootstrap_ci(np.array(pcm_res["r_multiples"], dtype=np.float64), avg_block_len=12, n_boot=500, seed=cfg.seed + 7),
        },
        "by_h_pct_quartile": by_h_quartile,
        "by_session": by_session,
        "cost_to_box_ratio_summary": {
            "mean": round(float(np.mean([d["cost_to_box_ratio"] for d in ev_dicts])), 4) if ev_dicts else None,
            "median": round(float(np.median([d["cost_to_box_ratio"] for d in ev_dicts])), 4) if ev_dicts else None,
            "p90": round(float(np.percentile([d["cost_to_box_ratio"] for d in ev_dicts], 90)), 4) if ev_dicts else None,
        },
        "events_sample_head": ev_dicts[:5],
    }


def compute_pcm_event_diagnostics(
    res: Dict[str, Any],
    seed: int = 42,
) -> Dict[str, Any]:
    """Compute Phase 2.4 PCM diagnostics (gross/net R, breakeven WR, cost_to_box, bootstrap CI)."""
    trades = res.get("trades", [])
    m = res["metrics"]
    fin = m["financial"]
    geom = m["geometry_risk"]
    r_arr = np.array(res.get("r_multiples", []), dtype=np.float64)
    boot = stationary_bootstrap_ci(r_arr, avg_block_len=12, n_boot=500, seed=seed)

    # Cost-to-box ratio across executed trades
    cost_to_box_vals = []
    for tr in trades:
        box_h = 2.0 * float(tr.get("box_h", 0.0))
        qty = float(tr.get("qty_base", 0.0))
        if box_h > 0 and qty > 0:
            rt_price_cost = (float(tr["fees_usdt"]) + float(tr["spread_usdt"]) + float(tr["slippage_usdt"])) / qty
            cost_to_box_vals.append(rt_price_cost / box_h)

    cont_trades = [t for t in trades if t.get("is_continuity") is True]
    opp_trades = [t for t in trades if t.get("is_continuity") is False]

    return {
        "trades": len(trades),
        "n_eff_r": boot.get("n_eff"),
        "win_rate_pct": fin["win_rate_pct"],
        "breakeven_win_rate_pct": fin["breakeven_win_rate_pct"],
        "payoff": fin["payoff"],
        "gross_expectancy_r": fin["gross_expectancy_r"],
        "net_expectancy_r": fin["expectancy_r"],
        "gross_return_pct": fin["gross_return_pct"],
        "net_return_pct": fin["net_return_pct"],
        "profit_factor": fin["profit_factor"],
        "max_drawdown_pct": fin["max_drawdown_pct"],
        "sl_dist_pct_mean": geom["sl_dist_pct_mean"],
        "tp_dist_pct_mean": geom["tp_dist_pct_mean"],
        "cost_in_r_mean": geom["cost_in_r_mean"],
        "cost_to_box_mean": round(float(np.mean(cost_to_box_vals)), 4) if cost_to_box_vals else None,
        "continuity_trades": len(cont_trades),
        "continuity_net_r_mean": round(float(np.mean([t["r_multiple"] for t in cont_trades])), 4) if cont_trades else None,
        "opposite_trades": len(opp_trades),
        "opposite_net_r_mean": round(float(np.mean([t["r_multiple"] for t in opp_trades])), 4) if opp_trades else None,
        "bootstrap_net_r": boot,
    }


def run_pcm_sequential_random_control(
    df: pd.DataFrame,
    cfg: FimatheConfig,
    funding_map: Optional[Dict[pd.Timestamp, float]],
    eval_start_idx: int,
    eval_end_idx: int,
    seeds: Tuple[int, ...] = (42, 43, 44, 45, 46),
) -> Dict[str, Any]:
    """Sequential PCM random-direction control preserving identical CA, C1, 2H box, SL/TP1, Kid Bengala, and restarts."""
    if cfg.mode != "PCM":
        raise ValueError("run_pcm_sequential_random_control requires cfg.mode == 'PCM'")

    seed_summaries: List[Dict[str, Any]] = []
    for sd in seeds:
        rng = np.random.default_rng(sd)

        def _rand_side(_order: Any) -> str:
            return "LONG" if rng.random() < 0.5 else "SHORT"

        r = run_fimathe_backtest(
            df=df,
            cfg=cfg,
            funding_map=funding_map,
            eval_start_idx=eval_start_idx,
            eval_end_idx=eval_end_idx,
            side_override_fn=_rand_side,
        )
        f = r["metrics"]["financial"]
        seed_summaries.append(
            {
                "seed": sd,
                "trades": r["metrics"]["operational"]["trades"],
                "win_rate_pct": f["win_rate_pct"],
                "gross_expectancy_r": f["gross_expectancy_r"],
                "net_expectancy_r": f["expectancy_r"],
                "net_return_pct": f["net_return_pct"],
                "profit_factor": f["profit_factor"],
                "max_drawdown_pct": f["max_drawdown_pct"],
            }
        )

    return {
        "seeds": list(seeds),
        "per_seed": seed_summaries,
        "trades_mean": round(float(np.mean([x["trades"] for x in seed_summaries])), 1),
        "win_rate_pct_mean": round(float(np.mean([x["win_rate_pct"] for x in seed_summaries])), 2),
        "gross_expectancy_r_mean": round(float(np.mean([x["gross_expectancy_r"] for x in seed_summaries])), 4),
        "net_expectancy_r_mean": round(float(np.mean([x["net_expectancy_r"] for x in seed_summaries])), 4),
        "net_expectancy_r_std": round(float(np.std([x["net_expectancy_r"] for x in seed_summaries], ddof=1)), 4),
        "net_return_pct_mean": round(float(np.mean([x["net_return_pct"] for x in seed_summaries])), 4),
        "profit_factor_mean": round(float(np.mean([x["profit_factor"] for x in seed_summaries])), 4),
    }


def run_fx_pcm_sequential_random_control(
    df: pd.DataFrame,
    cfg: FimatheConfig,
    spec: InstrumentSpec,
    spread_by_hour: Optional[Dict[int, float]],
    eval_start_idx: int,
    eval_end_idx: int,
    seeds: Tuple[int, ...] = (42, 43, 44),
) -> Dict[str, Any]:
    """Sequential PCM random-direction control for FX/Metals preserving Bid/Ask, DST gaps, and restarts."""
    seed_summaries: List[Dict[str, Any]] = []
    for sd in seeds:
        rng = np.random.default_rng(sd)

        def _rand_side(_order: Any) -> str:
            return "LONG" if rng.random() < 0.5 else "SHORT"

        r = run_fx_backtest(
            df=df,
            cfg=cfg,
            spec=spec,
            spread_by_hour=spread_by_hour,
            eval_start_idx=eval_start_idx,
            eval_end_idx=eval_end_idx,
            side_override_fn=_rand_side,
        )
        f = r["metrics"]["financial"]
        seed_summaries.append(
            {
                "seed": sd,
                "trades": r["metrics"]["operational"]["trades"],
                "win_rate_pct": f["win_rate_pct"],
                "gross_expectancy_r": f["gross_expectancy_r"],
                "net_expectancy_r": f["expectancy_r"],
                "net_return_pct": f["net_return_pct"],
                "profit_factor": f["profit_factor"],
            }
        )

    return {
        "seeds": list(seeds),
        "per_seed": seed_summaries,
        "trades_mean": round(float(np.mean([x["trades"] for x in seed_summaries])), 1),
        "win_rate_pct_mean": round(float(np.mean([x["win_rate_pct"] for x in seed_summaries])), 2),
        "gross_expectancy_r_mean": round(float(np.mean([x["gross_expectancy_r"] for x in seed_summaries])), 4),
        "net_expectancy_r_mean": round(float(np.mean([x["net_expectancy_r"] for x in seed_summaries])), 4),
        "net_return_pct_mean": round(float(np.mean([x["net_return_pct"] for x in seed_summaries])), 4),
        "profit_factor_mean": round(float(np.mean([x["profit_factor"] for x in seed_summaries])), 4),
    }


def _eval_fx_forward_outcome(
    entry_bar_idx: int,
    side: str,
    sl_price: float,
    tp1_price: float,
    tp2_price: Optional[float],
    box_bottom: Optional[float],
    box_top: Optional[float],
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    spread_vec: np.ndarray,
    spec: InstrumentSpec,
    max_horizon_bars: int = 2016,
) -> Optional[Dict[str, Any]]:
    n = len(opens)
    if entry_bar_idx >= n:
        return None
    bid_open = float(opens[entry_bar_idx])
    sp_ent = float(spread_vec[entry_bar_idx])
    if not math.isfinite(bid_open) or bid_open <= 0.0:
        return None

    entry_exec = (bid_open + sp_ent) if side == "LONG" else bid_open
    if side == "LONG" and (entry_exec <= sl_price or tp1_price <= entry_exec):
        return None
    if side == "SHORT" and (entry_exec >= sl_price or tp1_price >= entry_exec):
        return None

    stop_dist = abs(entry_exec - sl_price)
    if stop_dist <= 0.0:
        return None

    # Reference 1.0 lot cost per unit for R calculation (assuming ~0.05-0.10 lot typical; scale $7/lot RT -> 7 / contract_size per price unit)
    comm_per_unit = spec.commission_per_lot_rt_usd / (spec.contract_size * spec.quote_to_account_fx)
    risk_per_unit = stop_dist + comm_per_unit

    hit_tp1 = False
    hit_tp2 = False
    returned_box = False
    closed_tp1 = False
    exit_px_tp1 = float(closes[min(n - 1, entry_bar_idx + max_horizon_bars - 1)])
    sp_exit = float(spread_vec[min(n - 1, entry_bar_idx + max_horizon_bars - 1)])
    bars_to_close = 1
    mae_dist = 0.0
    mfe_dist = 0.0

    end_scan = min(n, entry_bar_idx + max_horizon_bars)
    for k in range(entry_bar_idx, end_scan):
        bo = float(opens[k])
        bh = float(highs[k])
        bl = float(lows[k])
        bc = float(closes[k])
        sp_k = float(spread_vec[k])

        if not closed_tp1:
            if side == "LONG":
                mae_dist = max(mae_dist, max(0.0, entry_exec - bl))
                mfe_dist = max(mfe_dist, max(0.0, bh - entry_exec))
                if box_bottom is not None and box_top is not None and (box_bottom <= bc <= box_top):
                    returned_box = True
                if bo <= sl_price:
                    exit_px_tp1, closed_tp1, bars_to_close = bo, True, k - entry_bar_idx + 1
                elif bo >= tp1_price:
                    exit_px_tp1, hit_tp1, closed_tp1, bars_to_close = bo, True, True, k - entry_bar_idx + 1
                elif bl <= sl_price:
                    exit_px_tp1, closed_tp1, bars_to_close = sl_price, True, k - entry_bar_idx + 1
                elif bh >= tp1_price:
                    exit_px_tp1, hit_tp1, closed_tp1, bars_to_close = tp1_price, True, True, k - entry_bar_idx + 1
            else:
                ao, ah, al = bo + sp_k, bh + sp_k, bl + sp_k
                mae_dist = max(mae_dist, max(0.0, ah - entry_exec))
                mfe_dist = max(mfe_dist, max(0.0, entry_exec - al))
                if box_bottom is not None and box_top is not None and (box_bottom <= bc <= box_top):
                    returned_box = True
                if ao >= sl_price:
                    exit_px_tp1, sp_exit, closed_tp1, bars_to_close = ao, sp_k, True, k - entry_bar_idx + 1
                elif ao <= tp1_price:
                    exit_px_tp1, sp_exit, hit_tp1, closed_tp1, bars_to_close = ao, sp_k, True, True, k - entry_bar_idx + 1
                elif ah >= sl_price:
                    exit_px_tp1, sp_exit, closed_tp1, bars_to_close = sl_price, sp_k, True, k - entry_bar_idx + 1
                elif al <= tp1_price:
                    exit_px_tp1, sp_exit, hit_tp1, closed_tp1, bars_to_close = tp1_price, sp_k, True, True, k - entry_bar_idx + 1

        if tp2_price is not None:
            if side == "LONG":
                if bl <= sl_price:
                    break
                if bh >= tp2_price:
                    hit_tp2 = True
                    break
            else:
                if bh + sp_k >= sl_price:
                    break
                if bl + sp_k <= tp2_price:
                    hit_tp2 = True
                    break
        elif closed_tp1:
            break

    if side == "LONG":
        gross_unit = exit_px_tp1 - bid_open
        net_unit = (exit_px_tp1 - entry_exec) - comm_per_unit
    else:
        gross_unit = bid_open - (exit_px_tp1 - sp_exit)
        net_unit = (entry_exec - exit_px_tp1) - comm_per_unit

    return {
        "entry_mid": bid_open,
        "hit_tp1_before_sl": hit_tp1,
        "hit_tp2_before_sl": hit_tp2,
        "returned_to_box": returned_box,
        "mae_r": mae_dist / stop_dist,
        "mfe_r": mfe_dist / stop_dist,
        "bars_to_close": bars_to_close,
        "gross_r_tp1": gross_unit / risk_per_unit,
        "net_r_tp1": net_unit / risk_per_unit,
        "net_pct_tp1": (net_unit / bid_open) * 100.0,
    }


def run_fx_event_study(
    df: pd.DataFrame,
    cfg: FimatheConfig,
    spec: InstrumentSpec,
    spread_by_hour: Optional[Dict[int, float]],
    eval_start_idx: int,
    eval_end_idx: int,
    use_fixed_utc_anchors: bool = False,
) -> Dict[str, Any]:
    """Causal Event Study for XAUUSD / EURUSD / GBPUSD under DST-aware session calendars and Bid/Ask costs."""
    tf_min = {"1m": 1, "5m": 5, "15m": 15}.get(cfg.timeframe, 5)
    df_slice = df.iloc[:eval_end_idx].reset_index(drop=True)
    ts_series = pd.to_datetime(df_slice["timestamp"], utc=True)
    ts_list = ts_series.tolist()
    hours = ts_series.dt.hour.to_numpy(dtype=np.int32)
    opens = df_slice["open"].to_numpy(dtype=np.float64)
    highs = df_slice["high"].to_numpy(dtype=np.float64)
    lows = df_slice["low"].to_numpy(dtype=np.float64)
    closes = df_slice["close"].to_numpy(dtype=np.float64)
    volumes = df_slice["volume"].to_numpy(dtype=np.float64)

    atr_arr = compute_causal_atr(highs, lows, closes, period=cfg.atr_period)
    trig_masks = precompute_session_triggers(ts_series, spec, cfg.mode, use_fixed_utc_anchors=use_fixed_utc_anchors)
    gap_mask = detect_non_trading_gaps(ts_series, tf_min)
    spread_vec = np.array(
        [spread_by_hour.get(int(h), spec.fallback_spread_price) if spread_by_hour else spec.fallback_spread_price for h in hours],
        dtype=np.float64,
    )

    if cfg.mode == "TRES_SESSOES":
        machines = {n: FimatheCycleMachine(cfg, session_id=n) for n in cfg.session_names}
    else:
        machines = {"DIA": FimatheCycleMachine(cfg, session_id="DIA")}

    ca_c1_events: List[Dict[str, Any]] = []
    ca_only_events: List[Dict[str, Any]] = []
    comm_per_unit = spec.commission_per_lot_rt_usd / (spec.contract_size * spec.quote_to_account_fx)

    for t in range(eval_start_idx, eval_end_idx - 1):
        if gap_mask[t]:
            for m in machines.values():
                m.on_market_gap(t)
        atr_p = float(atr_arr[t - 1]) if (t > 0 and math.isfinite(atr_arr[t - 1])) else None
        c_t = Candle(t, ts_list[t], float(opens[t]), float(highs[t]), float(lows[t]), float(closes[t]), float(volumes[t]))

        for sid, m in machines.items():
            mask = trig_masks.get(sid)
            if mask is not None and bool(mask[t]):
                m.on_trigger(t, ts_list[t])
            prev_st = m.state
            pending = m.on_bar_close(c_t, atr_p)

            if prev_st == CycleState.AGUARDANDO_C1 and m.state == CycleState.AGUARDANDO_ENTRADA and m.box is not None:
                b = m.box
                ca_side = "LONG" if b.c1_dir == "UP" else "SHORT"
                sl_b = cfg.sl_buffer_h_fraction * b.h
                tp_s = cfg.tp_shrink_box_fraction * b.box_height
                ca_sl = (b.ca_low - sl_b) if ca_side == "LONG" else (b.ca_high + sl_b)
                ca_tp1 = (b.ca_high + 2.0 * b.h - tp_s) if ca_side == "LONG" else (b.ca_low - 2.0 * b.h + tp_s)
                out_ca = _eval_fx_forward_outcome(
                    t + 1, ca_side, ca_sl, ca_tp1, None, b.ca_low, b.ca_high, opens, highs, lows, closes, spread_vec, spec
                )
                if out_ca is not None:
                    ca_only_events.append(out_ca)

            if pending is not None and pending.box is not None:
                b = pending.box
                out = _eval_fx_forward_outcome(
                    t + 1, pending.side, pending.sl_price, pending.tp1_price, pending.tp2_price, b.box_bottom, b.box_top,
                    opens, highs, lows, closes, spread_vec, spec
                )
                if out is not None:
                    sp_ent = float(spread_vec[t + 1])
                    out["session_id"] = sid
                    out["is_continuity"] = bool(pending.is_continuity)
                    out["h_pips"] = b.h / spec.pip_size
                    out["spread_to_box_ratio"] = (sp_ent / b.box_height) if b.box_height > 0 else 999.0
                    out["cost_to_box_ratio"] = ((sp_ent + comm_per_unit) / b.box_height) if b.box_height > 0 else 999.0
                    out["hour_utc"] = int(hours[t])
                    out["entry_bar_idx"] = t + 1
                    out["sl_frac"] = abs(out["entry_mid"] - pending.sl_price) / out["entry_mid"]
                    out["tp_frac"] = abs(pending.tp1_price - out["entry_mid"]) / out["entry_mid"]
                    out["side"] = pending.side
                    out["extension_frac"] = pending.extension_frac
                    ca_c1_events.append(out)
                m.state = CycleState.POS_ENCERRAMENTO
                m.pending_order = None

    cont = [e for e in ca_c1_events if e["is_continuity"]]
    opp = [e for e in ca_c1_events if not e["is_continuity"]]

    # Matched random control (same hour, direction, geometric SL/TP1 % and FX costs)
    rng = np.random.default_rng(cfg.seed)
    valid_pool = np.arange(max(eval_start_idx, cfg.atr_period + 1), eval_end_idx - 2)
    by_hr = {h: valid_pool[hours[valid_pool] == h] for h in range(24)}
    rand_events: List[Dict[str, Any]] = []
    for ev in ca_c1_events:
        pool = by_hr.get(ev["hour_utc"])
        if pool is None or len(pool) == 0:
            pool = valid_pool
        pk = int(rng.choice(pool))
        bo = float(opens[pk])
        if bo <= 0:
            continue
        sl = bo * (1.0 - ev["sl_frac"]) if ev["side"] == "LONG" else bo * (1.0 + ev["sl_frac"])
        tp1 = bo * (1.0 + ev["tp_frac"]) if ev["side"] == "LONG" else bo * (1.0 - ev["tp_frac"])
        ro = _eval_fx_forward_outcome(pk, ev["side"], sl, tp1, None, None, None, opens, highs, lows, closes, spread_vec, spec)
        if ro is not None:
            rand_events.append(ro)

    # Causal Donchian-8 control
    don_events: List[Dict[str, Any]] = []
    cd = eval_start_idx
    for t in range(max(eval_start_idx, 9), eval_end_idx - 2):
        if t < cd:
            continue
        dh = float(np.max(highs[t - 8 : t]))
        dl = float(np.min(lows[t - 8 : t]))
        h_d = dh - dl
        if h_d <= 0:
            continue
        cl = float(closes[t])
        sd = "LONG" if cl > dh else ("SHORT" if cl < dl else None)
        if sd is None:
            continue
        sl = (dl - 0.05 * h_d) if sd == "LONG" else (dh + 0.05 * h_d)
        tp1 = (dh + 1.9 * h_d) if sd == "LONG" else (dl - 1.9 * h_d)
        do = _eval_fx_forward_outcome(t + 1, sd, sl, tp1, None, dl, dh, opens, highs, lows, closes, spread_vec, spec)
        if do is not None:
            don_events.append(do)
            cd = t + 1 + do["bars_to_close"]

    by_sess: Dict[str, Any] = {}
    for sid in sorted({e["session_id"] for e in ca_c1_events}):
        by_sess[sid] = _summarize_outcome_list([e for e in ca_c1_events if e["session_id"] == sid], seed=cfg.seed + 20)

    return {
        "symbol": spec.symbol,
        "timeframe": cfg.timeframe,
        "mode": cfg.mode,
        "use_fixed_utc_anchors": use_fixed_utc_anchors,
        "ca_c1_all": _summarize_outcome_list(ca_c1_events, seed=cfg.seed),
        "ca_c1_continuity": _summarize_outcome_list(cont, seed=cfg.seed + 1),
        "ca_c1_opposite": _summarize_outcome_list(opp, seed=cfg.seed + 2),
        "ca_only_benchmark": _summarize_outcome_list(ca_only_events, seed=cfg.seed + 3),
        "random_control": _summarize_outcome_list(rand_events, seed=cfg.seed + 4),
        "donchian_8_control": _summarize_outcome_list(don_events, seed=cfg.seed + 5),
        "by_session": by_sess,
        "spread_to_box_mean": round(float(np.mean([e["spread_to_box_ratio"] for e in ca_c1_events])), 4) if ca_c1_events else None,
        "cost_to_box_mean": round(float(np.mean([e["cost_to_box_ratio"] for e in ca_c1_events])), 4) if ca_c1_events else None,
        "h_pips_mean": round(float(np.mean([e["h_pips"] for e in ca_c1_events])), 2) if ca_c1_events else None,
        "extension_frac_mean": round(float(np.mean([e["extension_frac"] for e in ca_c1_events])), 4) if ca_c1_events else None,
    }


def run_tick_touch_vs_close_study(
    ticks_df: pd.DataFrame,
    df_m5: pd.DataFrame,
    cfg: FimatheConfig,
    spec: InstrumentSpec,
    spread_by_hour: Optional[Dict[int, float]] = None,
) -> Dict[str, Any]:
    """Causal tick-by-tick study comparing TOQUE_PRECO vs FECHAMENTO_CANDLE on real Bid/Ask ticks.

    CA forms strictly from 4 closed M5 BID candles. After CA completes, real ticks advance
    C1 projection and box-touch entry strictly in chronological tick order (never using OHLC bars
    to assume intrabar sequence).
    """
    # Align M5 window to tick start/end (include opening M5 bar containing first tick)
    t_start = pd.to_datetime(ticks_df["timestamp"].iloc[0], format="ISO8601", utc=True).floor("5min")
    t_end = pd.to_datetime(ticks_df["timestamp"].iloc[-1], format="ISO8601", utc=True)
    m5_sub = df_m5[
        (pd.to_datetime(df_m5["timestamp"], format="ISO8601", utc=True) >= t_start)
        & (pd.to_datetime(df_m5["timestamp"], format="ISO8601", utc=True) <= t_end)
    ].reset_index(drop=True)

    # 1. Reference FECHAMENTO_CANDLE run on exact aligned M5 subset
    res_close = run_fx_backtest(
        df=m5_sub,
        cfg=replace(cfg, breakout_criterion="FECHAMENTO_CANDLE"),
        spec=spec,
        spread_by_hour=spread_by_hour,
    )

    # 2. Causal tick-by-tick TOQUE_PRECO simulation
    m5_ts = pd.to_datetime(m5_sub["timestamp"], format="ISO8601", utc=True)
    m5_ns = pd.DatetimeIndex(m5_ts).as_unit("ns").asi8
    m5_opens = m5_sub["open"].to_numpy(np.float64)
    m5_highs = m5_sub["high"].to_numpy(np.float64)
    m5_lows = m5_sub["low"].to_numpy(np.float64)
    m5_closes = m5_sub["close"].to_numpy(np.float64)
    m5_atr = compute_causal_atr(m5_highs, m5_lows, m5_closes, cfg.atr_period)
    trig_masks = precompute_session_triggers(m5_ts, spec, cfg.mode)
    gap_mask = detect_non_trading_gaps(m5_ts, 5)
    dia_mask = trig_masks.get("DIA", np.zeros(len(m5_sub), dtype=bool))

    tk_ns = pd.DatetimeIndex(pd.to_datetime(ticks_df["timestamp"], format="ISO8601", utc=True)).as_unit("ns").asi8
    tk_bid = ticks_df["bid"].to_numpy(np.float64)
    tk_ask = ticks_df["ask"].to_numpy(np.float64)

    # Pre-index tick ranges per M5 bin [m5_ns[i], m5_ns[i] + 300s)
    bin_starts = np.searchsorted(tk_ns, m5_ns, side="left")
    bin_ends = np.searchsorted(tk_ns, m5_ns + 300_000_000_000, side="left")

    machine = FimatheCycleMachine(cfg, session_id="DIA")
    equity = float(cfg.initial_capital_usdt)
    lot_val = lot_value_per_price_unit(spec)
    comm_rt = spec.commission_per_lot_rt_usd

    pos_open: Optional[Dict[str, Any]] = None
    tick_trades: List[Dict[str, Any]] = []
    same_bar_c1_and_entry = 0

    for i in range(len(m5_sub)):
        if gap_mask[i]:
            machine.on_market_gap(i)
        atr_p = float(m5_atr[i - 1]) if (i > 0 and math.isfinite(m5_atr[i - 1])) else None

        # Process ticks inside M5 bar i strictly chronologically
        j0, j1 = int(bin_starts[i]), int(bin_ends[i])
        for j in range(j0, j1):
            b = float(tk_bid[j])
            a = float(tk_ask[j])
            if pos_open is not None:
                # Check SL/TP strictly on Bid (LONG) or Ask (SHORT)
                if pos_open["side"] == "LONG":
                    hit_sl = b <= pos_open["sl"]
                    hit_tp = b >= pos_open["tp1"]
                    exit_px = pos_open["sl"] if hit_sl else (pos_open["tp1"] if hit_tp else None)
                else:
                    hit_sl = a >= pos_open["sl"]
                    hit_tp = a <= pos_open["tp1"]
                    exit_px = pos_open["sl"] if hit_sl else (pos_open["tp1"] if hit_tp else None)
                if exit_px is not None:
                    reason = "SL" if hit_sl else "TP1"
                    gross_usd = (
                        (exit_px - pos_open["entry_bid"]) * pos_open["lots"] * lot_val
                        if pos_open["side"] == "LONG"
                        else (pos_open["entry_bid"] - (exit_px - (a - b))) * pos_open["lots"] * lot_val
                    )
                    price_pnl = (
                        (exit_px - pos_open["entry_exec"]) * pos_open["lots"] * lot_val
                        if pos_open["side"] == "LONG"
                        else (pos_open["entry_exec"] - exit_px) * pos_open["lots"] * lot_val
                    )
                    net_usd = price_pnl - pos_open["lots"] * comm_rt
                    equity += net_usd
                    tick_trades.append(
                        {
                            "side": pos_open["side"],
                            "exit_reason": reason,
                            "entry_exec": pos_open["entry_exec"],
                            "exit_px": exit_px,
                            "net_usd": net_usd,
                            "gross_usd": gross_usd,
                            "r_multiple": net_usd / pos_open["planned_risk"],
                        }
                    )
                    pos_open = None
                    machine.state = CycleState.POS_ENCERRAMENTO

            elif machine.state == CycleState.AGUARDANDO_C1:
                assert machine.ca_high is not None and machine.ca_low is not None and machine.h is not None
                c1_dir = "UP" if b > machine.ca_high else ("DOWN" if b < machine.ca_low else None)
                if c1_dir is not None:
                    bt = (machine.ca_high + machine.h) if c1_dir == "UP" else machine.ca_high
                    bb = machine.ca_low if c1_dir == "UP" else (machine.ca_low - machine.h)
                    machine.box = ChannelBox(
                        ca_high=machine.ca_high, ca_low=machine.ca_low, h=machine.h,
                        c1_dir=c1_dir, c1_bar_idx=i, c1_ts=m5_ts.iloc[i],
                        box_top=bt, box_bottom=bb, box_height=bt - bb,
                        ca_start_ts=m5_ts.iloc[i], ca_end_ts=m5_ts.iloc[i], atr_at_c1=atr_p,
                    )
                    machine.state = CycleState.AGUARDANDO_ENTRADA
                    # Continue to NEXT tick j+1 cleanly (causal!)
                    continue

            elif machine.state == CycleState.AGUARDANDO_ENTRADA and machine.box is not None:
                # Touch breakout: LONG when Ask > Box_top, SHORT when Bid < Box_bottom
                side = "LONG" if a > machine.box.box_top else ("SHORT" if b < machine.box.box_bottom else None)
                if side is not None:
                    sl, tp1, _ = machine._compute_sl_tp(side, machine.box)
                    entry_exec = a if side == "LONG" else b
                    stop_dist = abs(entry_exec - sl)
                    risk_per_lot = stop_dist * lot_val + comm_rt
                    lots = math.floor(((equity * cfg.risk_pct) / risk_per_lot) / spec.lot_step + 1e-12) * spec.lot_step
                    lots = round(lots, 6)
                    if lots >= spec.min_lot and ((side == "LONG" and tp1 > entry_exec > sl) or (side == "SHORT" and tp1 < entry_exec < sl)):
                        if i == machine.box.c1_bar_idx:
                            same_bar_c1_and_entry += 1
                        pos_open = {
                            "side": side,
                            "entry_bid": b,
                            "entry_exec": entry_exec,
                            "sl": sl,
                            "tp1": tp1,
                            "lots": lots,
                            "planned_risk": lots * risk_per_lot,
                        }
                        machine.state = CycleState.POSICIONADO
                    else:
                        machine.state = CycleState.POS_ENCERRAMENTO

        # At M5 bar i close, update triggers and CA formation on completed M5 candle
        if bool(dia_mask[i]):
            machine.on_trigger(i, m5_ts.iloc[i])
        if machine.state == CycleState.FORMANDO_CA:
            c_m5 = Candle(i, m5_ts.iloc[i], float(m5_opens[i]), float(m5_highs[i]), float(m5_lows[i]), float(m5_closes[i]), 0.0)
            machine.on_bar_close(c_m5, atr_p)

    # Summarize tick touch results
    n_tk = len(tick_trades)
    wins_tk = [t["net_usd"] for t in tick_trades if t["net_usd"] > 0]
    losses_tk = [t["net_usd"] for t in tick_trades if t["net_usd"] < 0]
    pf_tk = (sum(wins_tk) / abs(sum(losses_tk))) if losses_tk else (999.0 if wins_tk else 0.0)
    payoff_tk = (np.mean(wins_tk) / abs(np.mean(losses_tk))) if (wins_tk and losses_tk) else 0.0

    f_cl = res_close["metrics"]["financial"]
    o_cl = res_close["metrics"]["operational"]
    return {
        "tick_count": int(len(ticks_df)),
        "m5_bars": int(len(m5_sub)),
        "period_start_utc": str(t_start),
        "period_end_utc": str(t_end),
        "fechamento_candle_m5": {
            "trades": o_cl["trades"],
            "win_rate_pct": f_cl["win_rate_pct"],
            "payoff": f_cl["payoff"],
            "false_breakouts_sl_pct": round((o_cl["stops"] / max(1, o_cl["trades"])) * 100.0, 2),
            "gross_expectancy_r": f_cl["gross_expectancy_r"],
            "net_expectancy_r": f_cl["expectancy_r"],
            "net_return_pct": f_cl["net_return_pct"],
            "profit_factor": f_cl["profit_factor"],
        },
        "toque_preco_tick_causal": {
            "trades": n_tk,
            "same_m5_bar_c1_and_entry": same_bar_c1_and_entry,
            "win_rate_pct": round((len(wins_tk) / n_tk * 100.0), 2) if n_tk else 0.0,
            "payoff": round(float(payoff_tk), 4),
            "false_breakouts_sl_pct": round((sum(1 for t in tick_trades if t["exit_reason"] == "SL") / max(1, n_tk)) * 100.0, 2),
            "net_expectancy_r": round(float(np.mean([t["r_multiple"] for t in tick_trades])), 4) if n_tk else 0.0,
            "net_return_pct": round(((equity - cfg.initial_capital_usdt) / cfg.initial_capital_usdt) * 100.0, 4),
            "profit_factor": round(float(pf_tk), 4),
        },
    }
