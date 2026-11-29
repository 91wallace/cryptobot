"""Phase 6 Frente B: Execution Alpha (E0-E4 Trade-Based Bounds, Sub-Minute Markouts & HftBacktest L2 Queue Simulation)."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
from numba import njit

from hftbacktest import (
    BUY,
    GTX,
    LIMIT,
    SELL,
    BacktestAsset,
    HashMapMarketDepthBacktest,
    Recorder,
)
from hftbacktest.order import IOC

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5 import (
    BINANCE_VISION_UM_AGGTRADES_URL,
    MICROSTRUCTURE_DATASETS_DIR,
    PILOT_END_DATE,
    PILOT_START_DATE,
    PILOT_SYMBOLS,
)
from research.quant_lab.phase5.trade_flow_pipeline import _http_get_bytes, parse_aggtrades_csv_bytes
from research.quant_lab.phase5.trade_flow_research import compute_trade_flow_factors, resample_1m_trade_flow
from research.quant_lab.phase6 import EXECUTION_COSTS, REFERENCE_HYPOTHESIS_ID
from research.quant_lab.phase6.trade_flow_confirmatory import (
    extract_frozen_17_hypotheses,
    load_expanded_1m,
)


def _simulate_1m_execution_models(
    df_1m: pd.DataFrame,
    df_tf: pd.DataFrame,
    factor_ser: pd.Series,
    symbol: str,
    timeframe: str,
    horizon_bars: int,
    frozen_dir_sign: float,
    *,
    non_pilot_only: bool = True,
) -> Dict[str, Any]:
    """
    Simulate E0..E4 on causal 1-minute bars for a frozen hypothesis (strictly TRADE-BASED bounds, NOT L2 queue).
    Unfilled passive entries in E1/E3/E4 are NEVER converted to taker and count as 0.0 in expectancy_per_signal_bps.
    """
    costs = EXECUTION_COSTS[symbol]
    taker_fee = float(costs["taker_fee"])
    maker_fee = float(costs["maker_fee"])
    half_spread = float(costs["half_spread"])
    slippage = float(costs["slippage"])
    tick = float(costs["tick_size"])
    tf_mins = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}[timeframe]
    horizon_mins = int(horizon_bars) * tf_mins
    bars_per_8h = {"1m": 480.0, "5m": 96.0, "15m": 32.0, "1h": 8.0}[timeframe]
    funding_frac = float(costs["funding_per_8h"]) * (float(horizon_bars) / bars_per_8h)

    # Align 1m arrays indexed by integer minute offset from 2024-12-01 00:00Z
    m_ts = pd.to_datetime(df_1m["timestamp"], utc=True)
    m_open = df_1m["open"].to_numpy(dtype=np.float64)
    m_high = df_1m["high"].to_numpy(dtype=np.float64)
    m_low = df_1m["low"].to_numpy(dtype=np.float64)
    m_close = df_1m["close"].to_numpy(dtype=np.float64)
    ts_to_idx = {int(t.value): i for i, t in enumerate(m_ts)}

    # Build non-overlapping signal schedule matching Phase 5 evaluation cadence
    tf_ts = pd.to_datetime(df_tf["timestamp"], utc=True)
    valid_mask = factor_ser.notna().to_numpy()
    med_f = float(factor_ser.dropna().median()) if valid_mask.any() else 0.0

    pilot_start = pd.Timestamp(f"{PILOT_START_DATE}T00:00:00Z")
    pilot_end = pd.Timestamp(f"{PILOT_END_DATE}T23:59:59Z")

    # Collect signal events (signal observed at close of tf bar i, execution starts at bar i+1 open)
    step = max(1, int(horizon_bars))
    tau_mins = min(2, max(1, horizon_mins // 3))

    signal_indices = list(range(24, len(df_tf) - horizon_bars - 1, step))
    events: List[Tuple[int, float, int]] = []  # (m_entry_idx, side (+1/-1), m_exit_idx)
    for tf_i in signal_indices:
        val = factor_ser.iloc[tf_i]
        if not np.isfinite(val):
            continue
        t_sig = tf_ts.iloc[tf_i]
        if non_pilot_only and (pilot_start <= t_sig <= pilot_end):
            continue
        # Next bar open timestamp
        t_entry = t_sig + pd.Timedelta(minutes=tf_mins)
        m_entry = ts_to_idx.get(int(t_entry.value))
        if m_entry is None:
            continue
        m_exit = m_entry + horizon_mins - 1
        if m_exit >= len(m_close):
            continue
        side = frozen_dir_sign if float(val) > med_f else -frozen_dir_sign
        events.append((m_entry, side, m_exit))

    n_signals = len(events)
    if n_signals == 0:
        return {"n_signals": 0, "models": {}}

    # Compute raw frictionless signal returns for baselines & adverse selection comparison
    all_gross_bps = np.empty(n_signals, dtype=np.float64)
    e0_net_bps = np.empty(n_signals, dtype=np.float64)

    # Track per-model arrays (unfilled = 0.0 return for signal-level expectancy!)
    models_cfg = {
        "E0_TAKER_TAKER": {"mode": "E0"},
        "E1_MAKER_TAKER_OPT": {"mode": "E1", "conservative_fill": False},
        "E1_MAKER_TAKER_CONS": {"mode": "E1", "conservative_fill": True},
        "E2_TAKER_MAKER_OPT": {"mode": "E2", "conservative_fill": False},
        "E2_TAKER_MAKER_CONS": {"mode": "E2", "conservative_fill": True},
        "E3_MAKER_MAKER_OPT": {"mode": "E3", "conservative_fill": False},
        "E3_MAKER_MAKER_CONS": {"mode": "E3", "conservative_fill": True},
        "E4_MAKER_TIMEOUT_OPT": {"mode": "E4", "conservative_fill": False},
        "E4_MAKER_TIMEOUT_CONS": {"mode": "E4", "conservative_fill": True},
    }

    taker_one_way = taker_fee + half_spread + slippage
    maker_one_way = maker_fee  # Passive quote captures half-spread (zero spread/slippage cost, maker fee only)

    results: Dict[str, Any] = {}
    for m_name, cfg in models_cfg.items():
        mode = cfg["mode"]
        cons = bool(cfg.get("conservative_fill", True))
        sig_rets_bps = np.zeros(n_signals, dtype=np.float64)
        filled_flags = np.zeros(n_signals, dtype=bool)
        filled_gross_bps: List[float] = []
        missed_gross_bps: List[float] = []
        active_minutes = 0

        for idx, (m_in, side, m_out) in enumerate(events):
            p_in_ref = m_open[m_in]
            p_out_ref = m_close[m_out]
            if p_in_ref <= 0 or p_out_ref <= 0:
                continue
            raw_ret = side * np.log(p_out_ref / p_in_ref)
            raw_bps = float(raw_ret * 10_000.0)
            if m_name == "E0_TAKER_TAKER":
                all_gross_bps[idx] = raw_bps

            # Passive entry check over [m_in .. m_in + entry_window - 1]
            # For E1/E3: entry valid over full horizon-1; for E4: entry valid ONLY over tau_mins (cancel after timeout!)
            if mode in ("E0", "E2"):
                entry_filled = True
                entry_px = p_in_ref * (1.0 + side * (half_spread + slippage))
                entry_cost = taker_fee
                fill_bar = m_in
            else:
                entry_window_end = (
                    min(m_out, m_in + tau_mins - 1) if mode == "E4" else max(m_in, m_out - 1)
                )
                # Quote passively at touch (improved by 0 for opt, or requiring trade-through of 1 tick for cons)
                quote_px = p_in_ref - side * half_spread
                thresh_px = quote_px - side * tick if cons else quote_px
                entry_filled = False
                fill_bar = m_in
                for b in range(m_in, entry_window_end + 1):
                    if (side > 0 and m_low[b] <= thresh_px) or (side < 0 and m_high[b] >= thresh_px):
                        entry_filled = True
                        fill_bar = b
                        break
                entry_px = quote_px
                entry_cost = maker_fee

            if not entry_filled:
                missed_gross_bps.append(raw_bps)
                sig_rets_bps[idx] = 0.0
                continue

            filled_flags[idx] = True
            active_minutes += max(1, m_out - fill_bar + 1)

            # Exit leg
            if mode in ("E0", "E1", "E4"):
                # Aggressive taker exit at horizon close (E4 cancels unfilled entries; filled entries exit cleanly at horizon)
                exit_px = p_out_ref * (1.0 - side * (half_spread + slippage))
                exit_cost = taker_fee
            else:
                # E2 / E3 attempt passive exit near touch at final bar of horizon; if not touched, fallback to taker
                exit_quote_px = m_open[m_out] + side * half_spread
                exit_thresh = exit_quote_px + side * tick if cons else exit_quote_px
                exit_passive_ok = (side > 0 and m_high[m_out] >= exit_thresh) or (
                    side < 0 and m_low[m_out] <= exit_thresh
                )
                if exit_passive_ok:
                    exit_px = exit_quote_px
                    exit_cost = maker_fee
                else:
                    exit_px = p_out_ref * (1.0 - side * (half_spread + slippage))
                    exit_cost = taker_fee

            gross_fill_ret = side * np.log(exit_px / entry_px)
            filled_gross_bps.append(float(gross_fill_ret * 10_000.0))
            net_fill_ret = gross_fill_ret - entry_cost - exit_cost - funding_frac
            sig_rets_bps[idx] = float(net_fill_ret * 10_000.0)
            if m_name == "E0_TAKER_TAKER":
                e0_net_bps[idx] = sig_rets_bps[idx]

        fill_count = int(filled_flags.sum())
        fill_rate = float(fill_count / n_signals)
        missed_count = n_signals - fill_count
        exp_per_signal = float(np.mean(sig_rets_bps))
        exp_per_filled = float(np.mean(sig_rets_bps[filled_flags])) if fill_count > 0 else 0.0
        mean_all_gross = float(np.mean(all_gross_bps)) if len(all_gross_bps) > 0 else 0.0
        mean_filled_gross = float(np.mean(filled_gross_bps)) if filled_gross_bps else 0.0
        mean_missed_gross = float(np.mean(missed_gross_bps)) if missed_gross_bps else 0.0
        # Adverse selection = filled gross return minus unconditional signal gross return (negative => filled worse!)
        adverse_selection = (mean_filled_gross - mean_all_gross) if fill_count > 0 else 0.0

        # Compounded equity & drawdown over all signals
        eq = np.cumprod(1.0 + sig_rets_bps / 10_000.0)
        peak = np.maximum.accumulate(np.insert(eq, 0, 1.0))[1:]
        dd = (eq / peak - 1.0) * 100.0
        net_ret_pct = float((eq[-1] - 1.0) * 100.0) if len(eq) > 0 else 0.0
        max_dd_pct = float(np.min(dd)) if len(dd) > 0 else 0.0
        total_mins = max(1, len(df_1m))

        results[m_name] = {
            "fill_rate": round(fill_rate, 4),
            "filled_count": fill_count,
            "missed_opportunities_count": missed_count,
            "expectancy_per_signal_bps": round(exp_per_signal, 3),
            "expectancy_per_filled_order_bps": round(exp_per_filled, 3),
            "filled_gross_bps": round(mean_filled_gross, 3),
            "missed_opportunity_gross_bps": round(mean_missed_gross, 3),
            "adverse_selection_bps": round(adverse_selection, 3),
            "net_return_pct": round(net_ret_pct, 3),
            "max_drawdown_pct": round(max_dd_pct, 3),
            "capital_committed_pct": round((active_minutes / total_mins) * 100.0, 2),
            "turnover_fills_per_signal": round(fill_rate, 4),
        }

    # B1 Economic Feasibility Bounds
    mean_gross_signal_bps = float(np.mean(all_gross_bps))
    max_tolerable_rt_cost_bps = max(0.0, mean_gross_signal_bps)
    # Under Maker/Maker (4 bps fee) vs Maker/Taker (2+6+spread+slip):
    maker_taker_cost_bps = (maker_one_way + taker_one_way + funding_frac) * 10_000.0
    maker_maker_cost_bps = (2.0 * maker_one_way + funding_frac) * 10_000.0
    # Adverse selection sensitivity on E1 optimistic filled gross
    adv_sensitivity = {}
    base_e1 = results["E1_MAKER_TAKER_OPT"]
    for extra_as in (0.0, 0.5, 1.0, 2.0, 3.0):
        adj_exp = base_e1["expectancy_per_signal_bps"] - extra_as * base_e1["fill_rate"]
        adv_sensitivity[f"extra_as_{extra_as}bps"] = round(adj_exp, 3)

    return {
        "n_signals": n_signals,
        "unconditional_gross_bps_per_signal": round(mean_gross_signal_bps, 3),
        "max_tolerable_rt_cost_bps": round(max_tolerable_rt_cost_bps, 3),
        "e0_rt_cost_bps": round((2.0 * taker_one_way + funding_frac) * 10_000.0, 2),
        "e1_maker_taker_cost_bps": round(maker_taker_cost_bps, 2),
        "e3_maker_maker_cost_bps": round(maker_maker_cost_bps, 2),
        "min_fill_rate_for_breakeven": (
            round(min(1.0, maker_taker_cost_bps / mean_gross_signal_bps), 4)
            if mean_gross_signal_bps > maker_taker_cost_bps
            else None  # Impossible even at 100% fill rate!
        ),
        "adverse_selection_sensitivity_e1_opt": adv_sensitivity,
        "models": results,
    }


def compute_subminute_markouts_1d(
    frozen_17: List[Dict[str, Any]],
    sample_date: str = "2025-05-15",
) -> Dict[str, Any]:
    """
    Fetch 1 pre-holdout day of Binance Vision aggTrades in-memory to measure empirical 1s, 5s, 30s, 60s
    post-signal markouts, effective spread & realized spread (raw CSV never saved to disk).
    """
    out: Dict[str, Any] = {"sample_date_utc": sample_date, "per_symbol": {}}
    # Group hypotheses by symbol
    by_sym: Dict[str, List[Dict[str, Any]]] = {}
    for h in frozen_17:
        by_sym.setdefault(h["symbol"], []).append(h)

    for sym, hyps in by_sym.items():
        url = BINANCE_VISION_UM_AGGTRADES_URL.format(symbol=sym, date_str=sample_date)
        zip_bytes = _http_get_bytes(url)
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            csv_name = [n for n in zf.namelist() if n.endswith(".csv")][0]
            csv_bytes = zf.read(csv_name)
        trades_df, _ = parse_aggtrades_csv_bytes(csv_bytes)

        # Build 1-second causal last-trade price grid over the day
        day_start_ms = int(pd.Timestamp(f"{sample_date}T00:00:00Z").timestamp() * 1000)
        sec_idx = ((trades_df["timestamp_ms"].to_numpy(dtype=np.int64) - day_start_ms) // 1000).clip(0, 86399)
        sec_px = np.full(86400, np.nan, dtype=np.float64)
        # Last trade price in each second
        for s_i, px in zip(sec_idx, trades_df["price"].to_numpy(dtype=np.float64)):
            sec_px[s_i] = px
        sec_ser = pd.Series(sec_px).ffill().bfill().to_numpy(dtype=np.float64)

        # Evaluate primary or highest-ranked hypothesis for this symbol on this 1-day 1m bar slice
        df_1m_all = load_expanded_1m(sym)
        d0 = pd.Timestamp(f"{sample_date}T00:00:00Z")
        d1 = d0 + pd.Timedelta(days=1)
        df_1m_day = df_1m_all[(df_1m_all["timestamp"] >= d0 - pd.Timedelta(hours=2)) & (df_1m_all["timestamp"] < d1)].reset_index(drop=True)

        sym_results: List[Dict[str, Any]] = []
        costs = EXECUTION_COSTS[sym]
        half_spread = float(costs["half_spread"])

        for h in hyps[:2]:  # Top 2 per symbol to keep runtime tight & clean
            tf = h["timeframe"]
            tf_mins = {"1m": 1, "5m": 5, "15m": 15, "1h": 60}[tf]
            df_tf = resample_1m_trade_flow(df_1m_day, tf)
            fdf, _ = compute_trade_flow_factors(df_tf, seed=42)
            ser = fdf[h["factor_id"]]
            med_f = float(ser.dropna().median()) if ser.notna().any() else 0.0
            dir_sign = float(h["frozen_direction_sign"])

            markouts = {1: [], 5: [], 30: [], 60: []}
            eff_spreads_bps: List[float] = []
            realized_spreads_5s_bps: List[float] = []

            for i in range(24, len(df_tf) - 1):
                t_sig = pd.to_datetime(df_tf["timestamp"].iloc[i], utc=True)
                if t_sig < d0:
                    continue
                val = ser.iloc[i]
                if not np.isfinite(val):
                    continue
                side = dir_sign if float(val) > med_f else -dir_sign
                t_entry_s = int((t_sig + pd.Timedelta(minutes=tf_mins) - d0).total_seconds())
                if t_entry_s < 0 or t_entry_s + 60 >= 86400:
                    continue
                mid_0 = sec_ser[t_entry_s]
                # Passive quote sits at mid_0 - side * half_spread * mid_0; effective half-spread vs taker
                fill_px = mid_0 * (1.0 - side * half_spread)
                eff_spreads_bps.append(round(2.0 * abs(fill_px - mid_0) / mid_0 * 10_000.0, 3))
                for lag_s in (1, 5, 30, 60):
                    mid_lag = sec_ser[t_entry_s + lag_s]
                    # Markout in bps from passive fill price in trade direction
                    mk = side * (mid_lag - fill_px) / fill_px * 10_000.0
                    markouts[lag_s].append(mk)
                # Realized spread at 5s: 2 * side * (mid_5s - fill_px) / mid_0 (positive = passive capture)
                realized_spreads_5s_bps.append(2.0 * side * (sec_ser[t_entry_s + 5] - fill_px) / mid_0 * 10_000.0)

            sym_results.append(
                {
                    "hypothesis_id": h["hypothesis_id"],
                    "events_evaluated": len(markouts[1]),
                    "effective_spread_bps_mean": round(float(np.mean(eff_spreads_bps)), 3) if eff_spreads_bps else 0.0,
                    "realized_spread_5s_bps_mean": round(float(np.mean(realized_spreads_5s_bps)), 3) if realized_spreads_5s_bps else 0.0,
                    "markout_bps": {
                        f"{k}s": round(float(np.mean(v)), 3) if v else 0.0 for k, v in markouts.items()
                    },
                }
            )
        out["per_symbol"][sym] = sym_results
    return out


@njit
def _hbt_passive_timeout_probe(
    hbt: HashMapMarketDepthBacktest,
    recorder,
    tick_size: float,
    lot_size: float,
    timeout_ns: int,
    horizon_ns: int,
    step_ns: int,
) -> Tuple[int, int, int, int, int, float, float, float, float]:
    """
    Realistic L2 execution probe using GTX post-only orders, queue position, partial fills,
    timeout cancellations (NO taker conversion), and 1s/5s/30s/60s markouts.
    """
    asset_no = 0
    next_oid = np.uint64(1000)
    submitted = 0
    filled_orders = 0
    partial_fills = 0
    post_only_rejects = 0
    timeout_cancels = 0

    # Track up to 200 fill records: (fill_time_ns, side, fill_px, mid_at_fill)
    n_fills = 0
    fill_times = np.zeros(512, dtype=np.int64)
    fill_sides = np.zeros(512, dtype=np.float64)
    fill_pxs = np.zeros(512, dtype=np.float64)
    fill_mids = np.zeros(512, dtype=np.float64)
    mk_1s = np.full(512, np.nan, dtype=np.float64)
    mk_5s = np.full(512, np.nan, dtype=np.float64)
    mk_30s = np.full(512, np.nan, dtype=np.float64)
    mk_60s = np.full(512, np.nan, dtype=np.float64)

    active_oid = np.uint64(0)
    active_side = 0
    active_submit_ns = np.int64(0)
    active_target_qty = lot_size
    active_filled_recorded = False
    last_signal_ns = np.int64(-1)
    exit_due_ns = np.int64(0)

    while hbt.elapse(250_000_000) == 0:
        now_ns = hbt.current_timestamp
        depth = hbt.depth(asset_no)
        best_bid = depth.best_bid
        best_ask = depth.best_ask
        if best_bid <= 0.0 or best_ask <= 0.0 or best_bid >= best_ask:
            continue
        mid = 0.5 * (best_bid + best_ask)
        recorder.record(hbt)

        # Update sub-minute markouts for prior fills
        for k in range(n_fills):
            dt = now_ns - fill_times[k]
            if np.isnan(mk_1s[k]) and dt >= 1_000_000_000:
                mk_1s[k] = fill_sides[k] * (mid - fill_pxs[k]) / fill_pxs[k] * 10_000.0
            if np.isnan(mk_5s[k]) and dt >= 5_000_000_000:
                mk_5s[k] = fill_sides[k] * (mid - fill_pxs[k]) / fill_pxs[k] * 10_000.0
            if np.isnan(mk_30s[k]) and dt >= 30_000_000_000:
                mk_30s[k] = fill_sides[k] * (mid - fill_pxs[k]) / fill_pxs[k] * 10_000.0
            if np.isnan(mk_60s[k]) and dt >= 60_000_000_000:
                mk_60s[k] = fill_sides[k] * (mid - fill_pxs[k]) / fill_pxs[k] * 10_000.0

        # Check active order state
        if active_oid != 0:
            orders = hbt.orders(asset_no)
            order_values = orders.values()
            found_active = False
            while order_values.has_next():
                ord_obj = order_values.get()
                if ord_obj.order_id == active_oid:
                    found_active = True
                    if ord_obj.status == 4:  # EXPIRED / POST-ONLY REJECTED
                        post_only_rejects += 1
                        active_oid = np.uint64(0)
                    elif ord_obj.exec_qty > 0.0 and not active_filled_recorded:
                        active_filled_recorded = True
                        filled_orders += 1
                        if ord_obj.exec_qty < active_target_qty:
                            partial_fills += 1
                        if n_fills < 512:
                            fill_times[n_fills] = now_ns
                            fill_sides[n_fills] = float(active_side)
                            fill_pxs[n_fills] = ord_obj.price_tick * tick_size
                            fill_mids[n_fills] = mid
                            n_fills += 1
                        if ord_obj.exec_qty >= active_target_qty:
                            active_oid = np.uint64(0)
                            exit_due_ns = now_ns + horizon_ns
                    if active_oid != 0 and (now_ns - active_submit_ns) >= timeout_ns and ord_obj.cancellable:
                        hbt.cancel(asset_no, active_oid, False)
                        if not active_filled_recorded:
                            timeout_cancels += 1
                        active_oid = np.uint64(0)
                    break
            if not found_active:
                active_oid = np.uint64(0)

        hbt.clear_inactive_orders(asset_no)

        # Flatten open inventory at horizon end via IOC
        pos = hbt.position(asset_no)
        if abs(pos) > 1e-9 and exit_due_ns > 0 and now_ns >= exit_due_ns:
            next_oid += np.uint64(1)
            if pos > 0:
                hbt.submit_sell_order(asset_no, next_oid, best_bid, abs(pos), IOC, LIMIT, False)
            else:
                hbt.submit_buy_order(asset_no, next_oid, best_ask, abs(pos), IOC, LIMIT, False)
            exit_due_ns = np.int64(0)
            continue

        # Submit new passive GTX order every step_ns if flat & no active order
        if active_oid == 0 and abs(pos) < 1e-9 and (last_signal_ns < 0 or (now_ns - last_signal_ns) >= step_ns):
            last_signal_ns = now_ns
            # Alternate buy/sell based on top-of-book imbalance reversal (mean-reversion stress probe)
            bid_q = depth.bid_qty_at_tick(depth.best_bid_tick)
            ask_q = depth.ask_qty_at_tick(depth.best_ask_tick)
            obi = (bid_q - ask_q) / max(bid_q + ask_q, 1e-9)
            side = -1 if obi >= 0.0 else 1
            next_oid += np.uint64(1)
            active_oid = next_oid
            active_side = side
            active_submit_ns = now_ns
            active_target_qty = lot_size * 5.0
            active_filled_recorded = False
            submitted += 1
            if side > 0:
                hbt.submit_buy_order(asset_no, active_oid, best_bid, active_target_qty, GTX, LIMIT, False)
            else:
                hbt.submit_sell_order(asset_no, active_oid, best_ask, active_target_qty, GTX, LIMIT, False)

    m1 = float(np.nanmean(mk_1s[:n_fills])) if n_fills > 0 and np.any(~np.isnan(mk_1s[:n_fills])) else 0.0
    m5 = float(np.nanmean(mk_5s[:n_fills])) if n_fills > 0 and np.any(~np.isnan(mk_5s[:n_fills])) else 0.0
    m30 = float(np.nanmean(mk_30s[:n_fills])) if n_fills > 0 and np.any(~np.isnan(mk_30s[:n_fills])) else 0.0
    m60 = float(np.nanmean(mk_60s[:n_fills])) if n_fills > 0 and np.any(~np.isnan(mk_60s[:n_fills])) else 0.0
    return submitted, filled_orders, partial_fills, post_only_rejects, timeout_cancels, m1, m5, m30, m60


def run_hftbacktest_l2_execution_validation(
    snap_npz: Path,
    stream_npz: Path,
    *,
    tick_size: float = 0.001,
    lot_size: float = 1.0,
    contract_size: float = 0.1,
    label: str = "solusdtm_2min",
) -> Dict[str, Any]:
    """Run B2 realistic HftBacktest L2 simulation with queue position, partial fills, latency & GTX rejects."""
    if not snap_npz.exists() or not stream_npz.exists():
        return {"available": False, "label": label}

    asset = (
        BacktestAsset()
        .data([str(stream_npz)])
        .initial_snapshot(str(snap_npz))
        .linear_asset(contract_size)
        .constant_order_latency(15_000_000, 15_000_000)  # 30ms RTT
        .power_prob_queue_model(2.0)
        .partial_fill_exchange()
        .trading_value_fee_model(0.0002, 0.0006)
        .tick_size(tick_size)
        .lot_size(lot_size)
    )
    hbt = HashMapMarketDepthBacktest([asset])
    rec = Recorder(1, 50_000)
    try:
        sub, fills, partials, rejects, cancels, m1, m5, m30, m60 = _hbt_passive_timeout_probe(
            hbt,
            rec.recorder,
            tick_size,
            lot_size,
            5_000_000_000,    # 5s timeout cancel
            15_000_000_000,   # 15s hold horizon
            4_000_000_000,    # signal probe every 4s
        )
        st = hbt.state_values(0)
        final_bal = float(st.balance)
        final_fee = float(st.fee)
    finally:
        hbt.close()

    return {
        "available": True,
        "label": label,
        "queue_model": "PowerProbQueueModel(2.0) + PartialFillExchange + GTX PostOnly + 30ms RTT",
        "orders_submitted": int(sub),
        "filled_orders": int(fills),
        "partial_fills": int(partials),
        "post_only_rejections": int(rejects),
        "timeout_cancellations": int(cancels),
        "fill_rate": round(float(fills / max(1, sub)), 4),
        "markout_1s_bps": round(m1, 3),
        "markout_5s_bps": round(m5, 3),
        "markout_30s_bps": round(m30, 3),
        "markout_60s_bps": round(m60, 3),
        "net_balance_change_usdt": round(final_bal, 4),
        "total_fee_usdt": round(final_fee, 4),
        "statistically_inferential": False,
        "caveat": "Diagnostic L2 duration (<5 min) validates queue mechanics, partial fills, GTX rejects & adverse selection; insufficient for alpha claims.",
    }


def run_execution_alpha_suite() -> Dict[str, Any]:
    """Execute Frente B (B1 trade-based E0-E4 bounds, 1s-60s markouts, B2 HftBacktest L2 validation & B4 stopping check)."""
    frozen_17 = extract_frozen_17_hypotheses()
    required_tfs = sorted({h["timeframe"] for h in frozen_17})

    cache_1m: Dict[str, pd.DataFrame] = {}
    cache_tf: Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame]] = {}
    for sym in PILOT_SYMBOLS:
        df_1m = load_expanded_1m(sym)
        cache_1m[sym] = df_1m
        for tf in required_tfs:
            df_tf = resample_1m_trade_flow(df_1m, tf)
            fdf, _ = compute_trade_flow_factors(df_tf, seed=42)
            cache_tf[(sym, tf)] = (df_tf, fdf)

    evals_17: List[Dict[str, Any]] = []
    qualified_candidates: List[Dict[str, Any]] = []

    for h in frozen_17:
        sym = h["symbol"]
        tf = h["timeframe"]
        fid = h["factor_id"]
        horizon = int(h["horizon_bars"])
        dir_sign = float(h["frozen_direction_sign"])
        df_1m = cache_1m[sym]
        df_tf, fdf = cache_tf[(sym, tf)]

        sim_np = _simulate_1m_execution_models(
            df_1m, df_tf, fdf[fid], sym, tf, horizon, dir_sign, non_pilot_only=True
        )
        # Check if ANY model E0..E4 has positive expectancy_per_signal_bps on Non-Pilot 150d
        positive_models = [
            m_name for m_name, m_res in sim_np.get("models", {}).items() if m_res["expectancy_per_signal_bps"] > 0.0
        ]
        if positive_models:
            qualified_candidates.append({"hypothesis_id": h["hypothesis_id"], "positive_models": positive_models})

        evals_17.append(
            {
                "hypothesis_id": h["hypothesis_id"],
                "is_primary_reference": h["is_primary_reference"],
                "symbol": sym,
                "factor_id": fid,
                "timeframe": tf,
                "horizon_bars": horizon,
                "frozen_direction": h["frozen_direction_label"],
                "non_pilot_150d_simulation": sim_np,
                "positive_models_non_pilot": positive_models,
            }
        )

    # Sub-minute 1s/5s/30s/60s markouts on representative pre-holdout day
    subminute_markouts = compute_subminute_markouts_1d(frozen_17, sample_date="2025-05-15")

    # B2 HftBacktest L2 realistic queue validation on Phase 5 2-min capture + Phase 6 diagnostic capture (if present)
    l2_runs: List[Dict[str, Any]] = []
    l2_runs.append(
        run_hftbacktest_l2_execution_validation(
            Path("data/hft_capture/solusdtm_snapshot.npz"),
            Path("data/hft_capture/solusdtm_2min.npz"),
            tick_size=0.001,
            lot_size=1.0,
            contract_size=0.1,
            label="phase5_solusdtm_2min",
        )
    )
    p6_npz_dir = MICROSTRUCTURE_DATASETS_DIR / "l2_diagnostic_phase6" / "hft_npz"
    if (p6_npz_dir / "solusdtm_snap.npz").exists() and (p6_npz_dir / "solusdtm_stream.npz").exists():
        l2_runs.append(
            run_hftbacktest_l2_execution_validation(
                p6_npz_dir / "solusdtm_snap.npz",
                p6_npz_dir / "solusdtm_stream.npz",
                tick_size=0.001,
                lot_size=1.0,
                contract_size=0.1,
                label="phase6_solusdtm_diag",
            )
        )

    # Aggregate best/median across 17 hypotheses per model for summary reporting
    model_names = [
        "E0_TAKER_TAKER",
        "E1_MAKER_TAKER_OPT",
        "E1_MAKER_TAKER_CONS",
        "E2_TAKER_MAKER_OPT",
        "E2_TAKER_MAKER_CONS",
        "E3_MAKER_MAKER_OPT",
        "E3_MAKER_MAKER_CONS",
        "E4_MAKER_TIMEOUT_OPT",
        "E4_MAKER_TIMEOUT_CONS",
    ]
    aggregate_by_model: Dict[str, Any] = {}
    for m_name in model_names:
        exps = [
            e["non_pilot_150d_simulation"]["models"][m_name]["expectancy_per_signal_bps"]
            for e in evals_17
            if m_name in e["non_pilot_150d_simulation"].get("models", {})
        ]
        fills = [
            e["non_pilot_150d_simulation"]["models"][m_name]["fill_rate"]
            for e in evals_17
            if m_name in e["non_pilot_150d_simulation"].get("models", {})
        ]
        advs = [
            e["non_pilot_150d_simulation"]["models"][m_name]["adverse_selection_bps"]
            for e in evals_17
            if m_name in e["non_pilot_150d_simulation"].get("models", {})
        ]
        aggregate_by_model[m_name] = {
            "positive_count_of_17": sum(1 for x in exps if x > 0.0),
            "median_expectancy_per_signal_bps": round(float(np.median(exps)), 3) if exps else 0.0,
            "max_expectancy_per_signal_bps": round(float(np.max(exps)), 3) if exps else 0.0,
            "median_fill_rate": round(float(np.median(fills)), 4) if fills else 0.0,
            "median_adverse_selection_bps": round(float(np.median(advs)), 3) if advs else 0.0,
        }

    # B4 Stopping Criteria check
    q08_a_verdict = (
        "CLOSE_Q08_A_NO_ECONOMIC_EDGE"
        if len(qualified_candidates) == 0
        else "CANDIDATES_REQUIRE_L2_QUEUE_VERIFICATION"
    )
    ref_eval = next((e for e in evals_17 if e["is_primary_reference"]), evals_17[0])

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "e5493f7",
        "simulation_classification": "TRADE_BASED_BOUNDS_NOT_L2_QUEUE_VALIDATION",
        "non_pilot_window_days": 150,
        "frozen_hypotheses_evaluated": len(evals_17),
        "qualified_candidates_count": len(qualified_candidates),
        "qualified_candidates": qualified_candidates,
        "b4_stopping_criterion": {
            "verdict": q08_a_verdict,
            "reason": (
                "0 of 17 frozen Trade Flow hypotheses achieved positive expectancy_per_signal_bps on the 150-day "
                "non-pilot pre-holdout window even under optimistic passive maker assumptions."
                if len(qualified_candidates) == 0
                else f"{len(qualified_candidates)} hypotheses achieved >0 bps in optimistic trade-based simulation; require L2 verification."
            ),
        },
        "aggregate_by_execution_model": aggregate_by_model,
        "primary_reference_execution": ref_eval,
        "subminute_markouts_sample_1d": subminute_markouts,
        "b2_hftbacktest_l2_validations": l2_runs,
        "hypotheses": evals_17,
    }
    (ARTIFACTS_DIR / "phase6_execution_alpha.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = run_execution_alpha_suite()
    print("B4 Verdict:", res["b4_stopping_criterion"])
    print("Aggregate by model:", json.dumps(res["aggregate_by_execution_model"], indent=2))
