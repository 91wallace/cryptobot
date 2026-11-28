"""Phase 13 Comparative Forward Paper Trading Runner (8 Shadows, Execution Fidelity Engine, KuCoin Futures)."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
GE_DIR = ROOT_DIR / "backtests" / "grid_expert"
for _p in (str(ROOT_DIR), str(GE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine import GridBacktestConfig, _build_fast_grid_plan, _quantize_qty, compute_ema_direction_v2
from tools.market import fetch_ohlcv_df, fetch_ohlcv_paginated, fetch_ticker, get_exchange

STATE_PATH = ROOT_DIR / "data" / "grid_paper_shadows_state.json"
EVENTS_PATH = ROOT_DIR / "logs" / "grid_paper_shadows.jsonl"
LOCK_PATH = ROOT_DIR / "data" / "grid_paper.lock"
SHADOWS_V13_CONFIG_PATH = GE_DIR / "configs" / "shadows_v13.json"

DEFAULT_DIR_SPECS: Dict[str, Dict[str, Any]] = {
    "D0": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0005, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D1": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0005, "slope_lookback": 3, "confirm_bars": 4, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D2": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0010, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D3": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0010, "slope_lookback": 3, "confirm_bars": 4, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
}

SHADOW_DEFS: List[Tuple[str, str, str, str, Optional[GridBacktestConfig]]] = [
    ("shadow_a_base", "Shadow A: EMA Base L20", "D0", "grid", GridBacktestConfig(range_atr_mult=4.0, step_atr_mult=0.6, max_levels=20, stop_mode="original")),
    ("shadow_b_l20", "Shadow B: Consolidated L20", "D0", "grid", GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=20, stop_mode="atr_2.0", progressive_cooldown=True)),
    ("shadow_b2_l10", "Shadow B2: Consolidated L10", "D0", "grid", GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True)),
    ("shadow_c_ema_nogrid", "Shadow C: EMA 200 4h No-Grid 3x", "D0", "directional_3x", None),
    ("shadow_d_dynamic", "Shadow D: Dynamic Grid Levels", "D0", "grid", GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=20, stop_mode="atr_2.0", progressive_cooldown=True, dynamic_levels=True, margin_reserve_pct=0.10, min_econ_notional_usdt=15.0)),
    ("shadow_e1_d1_l10", "Shadow E1: L10 + D1 (4b/0.05%)", "D1", "grid", GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True)),
    ("shadow_e2_d2_l10", "Shadow E2: L10 + D2 (2b/0.10%)", "D2", "grid", GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True)),
    ("shadow_e3_d3_l10", "Shadow E3: L10 + D3 (4b/0.10%)", "D3", "grid", GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True)),
]

SHADOW_CONFIGS: Dict[str, GridBacktestConfig] = {k: cfg for k, _, _, _, cfg in SHADOW_DEFS if cfg is not None}


def _load_frozen_hashes() -> Dict[str, str]:
    if SHADOWS_V13_CONFIG_PATH.exists():
        try:
            doc = json.loads(SHADOWS_V13_CONFIG_PATH.read_text(encoding="utf-8"))
            return {v["shadow_key"]: v["shadow_hash_sha256_16"] for v in doc.get("shadows", {}).values()}
        except Exception:
            pass
    return {}


def _append_event(record: Dict[str, Any], events_path: Path = EVENTS_PATH) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"ts_utc": datetime.now(timezone.utc).isoformat(), **record}
    with events_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")


def _default_shadow(name: str, capital: float, dir_id: str, cfg_hash: str = "") -> Dict[str, Any]:
    return {
        "name": name,
        "dir_id": dir_id,
        "config_hash": cfg_hash,
        "capital_initial": capital,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "equity_mtm": capital,
        "fees_paid": 0.0,
        "active_dir": None,
        "draining": False,
        "active_plan": None,
        "open_slots": {},
        "pending_orders": {},
        "completed_cycles": 0,
        "stop_outs": 0,
        "orders_submitted": 0,
        "orders_filled_trade": 0,
        "orders_filled_candle": 0,
        "maker_fills": 0,
        "taker_fills": 0,
        "partial_fills": 0,
        "last_candle_eval_ts": None,
    }


def load_paper_state(state_path: Path = STATE_PATH, capital_usdt: float = 100.0, reset: bool = False) -> Dict[str, Any]:
    """Load persisted 8-Shadow state or initialize/upgrade cleanly."""
    hashes = _load_frozen_hashes()
    if not reset and state_path.exists():
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if "shadows" in data:
                # Ensure all 8 v13 Shadows exist cleanly
                for key, label, dir_id, _, cfg in SHADOW_DEFS:
                    cfg_hash = hashes.get(key) or (cfg.config_hash() if cfg else "directional_3x")
                    if key not in data["shadows"]:
                        data["shadows"][key] = _default_shadow(label, capital_usdt, dir_id, cfg_hash)
                    else:
                        sh = data["shadows"][key]
                        sh.setdefault("dir_id", dir_id)
                        sh["config_hash"] = cfg_hash
                        for k_num in ("orders_submitted", "orders_filled_trade", "orders_filled_candle", "maker_fills", "taker_fills", "partial_fills"):
                            sh.setdefault(k_num, 0)
                        sh.setdefault("pending_orders", {})
                        sh.setdefault("last_candle_eval_ts", None)
                data.setdefault("last_trade_ts_ms", 0)
                data.setdefault("seen_trade_ids", [])
                data.setdefault("queue_position_limitation", "Public market data only; exact limit-book FIFO queue position unavailable.")
                return data
        except Exception:
            pass

    now_iso = datetime.now(timezone.utc).isoformat()
    shadows = {}
    for key, label, dir_id, _, cfg in SHADOW_DEFS:
        cfg_hash = hashes.get(key) or (cfg.config_hash() if cfg else "directional_3x")
        shadows[key] = _default_shadow(label, capital_usdt, dir_id, cfg_hash)

    return {
        "version": "13.4.0",
        "symbol": "SOL/USDT:USDT",
        "exchange": "kucoinfutures",
        "capital_initial": capital_usdt,
        "actual_start_utc": now_iso,
        "observation_cycles": 0,
        "heartbeat_utc": None,
        "last_updated_utc": None,
        "last_trade_ts_ms": 0,
        "seen_trade_ids": [],
        "queue_position_limitation": "Public market data only; exact limit-book FIFO queue position unavailable.",
        "market_snapshot": {},
        "shadows": shadows,
    }


def save_paper_state(state: Dict[str, Any], state_path: Path = STATE_PATH) -> None:
    """Atomic transactional state persistence (.tmp + os.replace)."""
    state_path.parent.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat()
    state["heartbeat_utc"] = now_iso
    state["last_updated_utc"] = now_iso
    tmp_path = state_path.with_suffix(state_path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(state, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    os.replace(tmp_path, state_path)


def _sync_pending_orders(sh: Dict[str, Any], cfg: GridBacktestConfig, now_ts_ms: int, best_bid: Optional[float], best_ask: Optional[float], events: List[Dict[str, Any]]) -> None:
    """Maintain pending limit orders (entries & exits) with immutable creation timestamps."""
    plan = sh.get("active_plan")
    active_dir = sh.get("active_dir")
    if plan is None or active_dir is None:
        sh["pending_orders"] = {}
        return

    levels = plan["levels"]
    slots_map = sh.setdefault("open_slots", {})
    pending = sh.setdefault("pending_orders", {})
    notional_slot = float(plan["notional_per_grid_usdt"])
    desired_keys = set()

    # Exit limit orders for open slots
    for key, pos in slots_map.items():
        idx = int(key)
        okey = f"out_{idx}"
        desired_keys.add(okey)
        if okey not in pending:
            exit_px = float(levels[idx + 1]) if active_dir == "LONG" else float(levels[idx])
            qty = float(pos["qty"])
            pending[okey] = {
                "order_id": okey,
                "action": "exit",
                "slot": idx,
                "side": "sell" if active_dir == "LONG" else "buy",
                "price": exit_px,
                "qty": qty,
                "filled_qty": 0.0,
                "created_ts_ms": int(pos.get("entry_ts_ms", now_ts_ms)),
                "crossed_on_submit": bool(
                    (active_dir == "LONG" and best_bid is not None and best_bid >= exit_px)
                    or (active_dir == "SHORT" and best_ask is not None and best_ask <= exit_px)
                ),
            }
            sh["orders_submitted"] = int(sh.get("orders_submitted", 0)) + 1

    # Entry limit orders when not draining
    if not sh.get("draining", False):
        for i in range(len(levels) - 1):
            key = str(i)
            if key in slots_map:
                continue
            okey = f"in_{i}"
            in_px = float(levels[i]) if active_dir == "LONG" else float(levels[i + 1])
            qty = _quantize_qty(notional_slot, in_px, cfg.contract_size, cfg.min_contracts, cfg.min_order_notional_usdt)
            if qty <= 0.0:
                continue
            desired_keys.add(okey)
            if okey not in pending:
                pending[okey] = {
                    "order_id": okey,
                    "action": "entry",
                    "slot": i,
                    "side": "buy" if active_dir == "LONG" else "sell",
                    "price": in_px,
                    "qty": qty,
                    "filled_qty": 0.0,
                    "created_ts_ms": now_ts_ms,
                    "crossed_on_submit": bool(
                        (active_dir == "LONG" and best_ask is not None and best_ask <= in_px)
                        or (active_dir == "SHORT" and best_bid is not None and best_bid >= in_px)
                    ),
                }
                sh["orders_submitted"] = int(sh.get("orders_submitted", 0)) + 1

    for old_k in list(pending.keys()):
        if old_k not in desired_keys:
            pending.pop(old_k, None)


def process_grid_shadow_tick(
    sh: Dict[str, Any],
    cfg: GridBacktestConfig,
    desired_dir: str,
    low: float,
    high: float,
    close: float,
    atr: float,
    events: List[Dict[str, Any]],
    *,
    trades: Optional[List[Dict[str, Any]]] = None,
    now_ts_ms: Optional[int] = None,
    candle_ts: Optional[str] = None,
    best_bid: Optional[float] = None,
    best_ask: Optional[float] = None,
) -> None:
    """
    Deterministic + trade-conditioned execution lifecycle for a single grid shadow.
    - When `trades` is None: falls back to closed-candle conservative penetration (backward-compatible replay).
    - When `trades` is provided: executes limit entries/exits strictly on public trades with `t_ts_ms > created_ts_ms`
      and also tracks parallel `orders_filled_candle` on newly closed 15m bars for fidelity diagnostics.
    """
    tick_ms = int(now_ts_ms if now_ts_ms is not None else time.time() * 1000)
    plan = sh.get("active_plan")
    active_dir = sh.get("active_dir")
    slots_map: Dict[str, Dict[str, Any]] = sh.setdefault("open_slots", {})

    if plan is not None and active_dir != desired_dir:
        sh["draining"] = True

    if plan is None and desired_dir in ("LONG", "SHORT"):
        new_plan = _build_fast_grid_plan(close, atr, sh["equity_mtm"], cfg)
        if new_plan is not None:
            sh["active_plan"] = new_plan
            sh["active_dir"] = desired_dir
            sh["draining"] = False
            sh["open_slots"] = {}
            sh["pending_orders"] = {}
            _sync_pending_orders(sh, cfg, tick_ms, best_bid, best_ask, events)
            events.append({"shadow": sh["name"], "event": "grid_opened", "dir": desired_dir, "levels": new_plan["num_levels"]})
        return

    if plan is not None and active_dir is not None:
        stop_low = float(plan["hard_stop_low"])
        stop_high = float(plan["hard_stop_high"])
        # Check hard stop against closed candle extremes AND latest mark/close
        eff_low = min(low, close)
        eff_high = max(high, close)
        hit_stop = (active_dir == "LONG" and eff_low <= stop_low) or (active_dir == "SHORT" and eff_high >= stop_high)
        if hit_stop:
            exit_px = stop_low if active_dir == "LONG" else stop_high
            for _, pos in list(slots_map.items()):
                qty = float(pos["qty"])
                epx = float(pos["entry_price"])
                gross = qty * (exit_px - epx) if active_dir == "LONG" else qty * (epx - exit_px)
                fee = qty * exit_px * cfg.taker_fee
                sh["realized_pnl"] += gross - fee
                sh["fees_paid"] += fee
            sh["open_slots"] = {}
            sh["pending_orders"] = {}
            sh["active_plan"] = None
            sh["active_dir"] = None
            sh["draining"] = False
            sh["stop_outs"] += 1
            events.append({"shadow": sh["name"], "event": "hard_stop", "price": exit_px})
        else:
            levels = plan["levels"]
            notional_slot = float(plan["notional_per_grid_usdt"])

            if trades is None:
                # Backward-compatible candle mode (used by replay tests & bar-by-bar sims)
                for i in range(len(levels) - 1):
                    key = str(i)
                    if key in slots_map:
                        lvl_low, lvl_high = float(levels[i]), float(levels[i + 1])
                        hit_exit = (high > lvl_high) if active_dir == "LONG" else (low < lvl_low)
                        if hit_exit:
                            pos = slots_map.pop(key)
                            qty, epx = float(pos["qty"]), float(pos["entry_price"])
                            exit_px = lvl_high if active_dir == "LONG" else lvl_low
                            gross = qty * (exit_px - epx) if active_dir == "LONG" else qty * (epx - exit_px)
                            fee = qty * exit_px * cfg.maker_fee
                            sh["realized_pnl"] += gross - fee
                            sh["fees_paid"] += fee
                            sh["completed_cycles"] += 1
                            sh["orders_filled_candle"] = int(sh.get("orders_filled_candle", 0)) + 1
                            sh["maker_fills"] = int(sh.get("maker_fills", 0)) + 1
                            events.append({"shadow": sh["name"], "event": "cycle_closed", "pnl": round(gross - fee, 4)})
                if not sh["draining"]:
                    for i in range(len(levels) - 1):
                        key = str(i)
                        if key in slots_map:
                            continue
                        lvl_low, lvl_high = float(levels[i]), float(levels[i + 1])
                        hit_in = (low < lvl_low) if active_dir == "LONG" else (high > lvl_high)
                        in_px = lvl_low if active_dir == "LONG" else lvl_high
                        if hit_in:
                            qty = _quantize_qty(notional_slot, in_px, cfg.contract_size, cfg.min_contracts, cfg.min_order_notional_usdt)
                            if qty <= 0.0:
                                continue
                            fee = qty * in_px * cfg.maker_fee
                            sh["realized_pnl"] -= fee
                            sh["fees_paid"] += fee
                            sh["orders_submitted"] = int(sh.get("orders_submitted", 0)) + 1
                            sh["orders_filled_candle"] = int(sh.get("orders_filled_candle", 0)) + 1
                            sh["maker_fills"] = int(sh.get("maker_fills", 0)) + 1
                            slots_map[key] = {"qty": qty, "entry_price": in_px, "entry_ts_ms": tick_ms}
                            events.append({"shadow": sh["name"], "event": "slot_filled", "slot": i, "price": in_px})
            else:
                # Trade-conditioned Execution Fidelity Engine (KuCoin public trades + book diagnostics)
                _sync_pending_orders(sh, cfg, tick_ms, best_bid, best_ask, events)
                pending = sh.setdefault("pending_orders", {})

                # Parallel candle-penetration telemetry (deduplicated per closed candle)
                if candle_ts and sh.get("last_candle_eval_ts") != candle_ts:
                    for i in range(len(levels) - 1):
                        lvl_low, lvl_high = float(levels[i]), float(levels[i + 1])
                        key = str(i)
                        if key in slots_map:
                            if (high > lvl_high) if active_dir == "LONG" else (low < lvl_low):
                                sh["orders_filled_candle"] = int(sh.get("orders_filled_candle", 0)) + 1
                        elif not sh.get("draining", False):
                            if (low < lvl_low) if active_dir == "LONG" else (high > lvl_high):
                                sh["orders_filled_candle"] = int(sh.get("orders_filled_candle", 0)) + 1
                    sh["last_candle_eval_ts"] = candle_ts

                # Sort trades chronologically and enforce causal timestamp check (> order.created_ts_ms)
                sorted_trades = sorted(trades, key=lambda t: int(t.get("timestamp", 0)))
                for okey, order in list(pending.items()):
                    created_ms = int(order["created_ts_ms"])
                    opx = float(order["price"])
                    side = order["side"]
                    action = order["action"]
                    slot_key = str(order["slot"])
                    req_qty = float(order["qty"])

                    for tr in sorted_trades:
                        tr_ms = int(tr.get("timestamp", 0))
                        if tr_ms <= created_ms:
                            continue
                        tr_px = float(tr.get("price", 0.0))
                        tr_qty = float(tr.get("amount", 0.0)) * cfg.contract_size if float(tr.get("amount", 0.0)) > 0 else req_qty
                        crossed = (tr_px < opx) if side == "buy" else (tr_px > opx)
                        touched = abs(tr_px - opx) <= 1e-9
                        if not (crossed or touched):
                            continue

                        rem_qty = max(0.0, req_qty - float(order.get("filled_qty", 0.0)))
                        if rem_qty <= 1e-12:
                            break

                        fill_delta = rem_qty if crossed else min(rem_qty, max(cfg.min_contracts * cfg.contract_size, tr_qty))
                        is_partial = fill_delta < rem_qty - 1e-9
                        is_taker = bool(order.get("crossed_on_submit", False))
                        fee_rate = cfg.taker_fee if is_taker else cfg.maker_fee
                        fill_px = tr_px if is_taker else opx
                        fee = fill_delta * fill_px * fee_rate

                        order["filled_qty"] = round(float(order.get("filled_qty", 0.0)) + fill_delta, 8)
                        sh["fees_paid"] += fee
                        sh["orders_filled_trade"] = int(sh.get("orders_filled_trade", 0)) + 1
                        if is_taker:
                            sh["taker_fills"] = int(sh.get("taker_fills", 0)) + 1
                        else:
                            sh["maker_fills"] = int(sh.get("maker_fills", 0)) + 1
                        if is_partial:
                            sh["partial_fills"] = int(sh.get("partial_fills", 0)) + 1

                        if action == "entry":
                            sh["realized_pnl"] -= fee
                            if slot_key in slots_map:
                                prev_q = float(slots_map[slot_key]["qty"])
                                prev_px = float(slots_map[slot_key]["entry_price"])
                                new_q = prev_q + fill_delta
                                avg_px = ((prev_q * prev_px) + (fill_delta * fill_px)) / new_q
                                slots_map[slot_key]["qty"] = round(new_q, 8)
                                slots_map[slot_key]["entry_price"] = round(avg_px, 6)
                            else:
                                slots_map[slot_key] = {"qty": round(fill_delta, 8), "entry_price": fill_px, "entry_ts_ms": tr_ms}
                            events.append({"shadow": sh["name"], "event": "slot_filled_trade", "slot": order["slot"], "price": fill_px, "qty": round(fill_delta, 4), "partial": is_partial, "maker": not is_taker})
                        else:
                            pos = slots_map.get(slot_key)
                            if pos is not None:
                                epx = float(pos["entry_price"])
                                close_qty = min(float(pos["qty"]), fill_delta)
                                gross = close_qty * (fill_px - epx) if active_dir == "LONG" else close_qty * (epx - fill_px)
                                sh["realized_pnl"] += gross - fee
                                rem_pos = round(float(pos["qty"]) - close_qty, 8)
                                if rem_pos <= 1e-9:
                                    slots_map.pop(slot_key, None)
                                    sh["completed_cycles"] += 1
                                else:
                                    pos["qty"] = rem_pos
                                events.append({"shadow": sh["name"], "event": "cycle_closed_trade", "slot": order["slot"], "pnl": round(gross - fee, 4), "partial": is_partial, "maker": not is_taker})

                        if float(order["filled_qty"]) >= req_qty - 1e-9:
                            pending.pop(okey, None)
                            break

                # Refresh pending orders after trade updates
                _sync_pending_orders(sh, cfg, tick_ms, best_bid, best_ask, events)

            if sh["draining"] and len(slots_map) == 0:
                sh["active_plan"] = None
                sh["active_dir"] = None
                sh["draining"] = False
                sh["pending_orders"] = {}
                events.append({"shadow": sh["name"], "event": "drain_completed"})

    unr = 0.0
    if sh.get("active_dir") is not None:
        for pos in sh.get("open_slots", {}).values():
            qty, epx = float(pos["qty"]), float(pos["entry_price"])
            unr += qty * (close - epx) if sh["active_dir"] == "LONG" else qty * (epx - close)
    sh["unrealized_pnl"] = round(unr, 4)
    sh["equity_mtm"] = round(sh["capital_initial"] + sh["realized_pnl"] + unr, 4)


def _dedupe_trades(raw_trades: List[Dict[str, Any]], last_ts_ms: int, seen_ids: List[str]) -> Tuple[List[Dict[str, Any]], int, List[str]]:
    seen_set = set(seen_ids[-500:])
    fresh: List[Dict[str, Any]] = []
    max_ts = last_ts_ms
    new_ids: List[str] = list(seen_ids[-300:])
    for tr in sorted(raw_trades, key=lambda x: (int(x.get("timestamp", 0)), str(x.get("id", "")))):
        ts_ms = int(tr.get("timestamp", 0))
        tid = str(tr.get("id") or f"{ts_ms}_{tr.get('price')}_{tr.get('amount')}")
        if ts_ms < last_ts_ms:
            continue
        if tid in seen_set:
            continue
        fresh.append(tr)
        seen_set.add(tid)
        new_ids.append(tid)
        if ts_ms > max_ts:
            max_ts = ts_ms
    return fresh, max_ts, new_ids[-300:]


def _closed_candles(df: Any, tf_minutes: int, now_utc: datetime) -> Any:
    cutoff = now_utc - timedelta(minutes=tf_minutes)
    closed = df[df["timestamp"] <= cutoff]
    return closed if len(closed) >= 20 else df.iloc[:-1] if len(df) > 1 else df


def run_shadows_cycle(
    symbol: str = "SOL/USDT:USDT",
    capital_usdt: float = 100.0,
    state_path: Path = STATE_PATH,
    events_path: Path = EVENTS_PATH,
) -> Dict[str, Any]:
    """Run one causal execution-fidelity paper cycle across all 8 Shadows on KuCoin Futures public data."""
    t0 = time.perf_counter()
    now_utc = datetime.now(timezone.utc)
    now_ms = int(now_utc.timestamp() * 1000)

    ex = get_exchange("kucoinfutures")
    ticker = fetch_ticker(symbol=symbol, exchange_id="kucoinfutures")
    ob = ex.fetch_order_book(symbol, limit=20)
    raw_trades = ex.fetch_trades(symbol, limit=100)

    best_bid = float(ob["bids"][0][0]) if ob.get("bids") else float(ticker["bid"] or ticker["last"])
    best_ask = float(ob["asks"][0][0]) if ob.get("asks") else float(ticker["ask"] or ticker["last"])
    spread_pct = ((best_ask - best_bid) / best_bid) * 100.0 if best_bid > 0 else 0.0
    mark_px = float(ticker["last"])

    df_15m_raw = fetch_ohlcv_df(symbol=symbol, timeframe="15m", limit=200, exchange_id="kucoinfutures")
    df_4h_raw = fetch_ohlcv_paginated(symbol=symbol, timeframe="4h", days=45, exchange_id="kucoinfutures")
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    # Enforce strictly CLOSED candles (no open-bar look-ahead!)
    df_15m = _closed_candles(df_15m_raw, 15, now_utc)
    df_4h = _closed_candles(df_4h_raw, 240, now_utc)
    last_bar = df_15m.iloc[-1]
    candle_ts = str(last_bar["timestamp"])
    low, high = float(last_bar["low"]), float(last_bar["high"])
    atr = float((df_15m["high"] - df_15m["low"]).tail(14).mean())

    dir_map: Dict[str, str] = {}
    for did, sp in DEFAULT_DIR_SPECS.items():
        dir_map[did] = str(
            compute_ema_direction_v2(
                df_4h,
                period=sp["period"],
                min_dist_pct=sp["min_dist_pct"],
                min_slope_pct=sp["min_slope_pct"],
                slope_lookback=sp["slope_lookback"],
                confirm_bars=sp["confirm_bars"],
                hysteresis_exit_dist_pct=sp["hysteresis_exit_dist_pct"],
                tf_minutes=sp["tf_minutes"],
            ).iloc[-1]
        )

    state = load_paper_state(state_path=state_path, capital_usdt=capital_usdt)
    state["observation_cycles"] = int(state.get("observation_cycles", 0)) + 1
    fresh_trades, new_last_ts, new_seen_ids = _dedupe_trades(
        raw_trades, int(state.get("last_trade_ts_ms", 0)), list(state.get("seen_trade_ids", []))
    )
    state["last_trade_ts_ms"] = new_last_ts
    state["seen_trade_ids"] = new_seen_ids
    state["market_snapshot"] = {
        "mark_price": mark_px,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread_pct": round(spread_pct, 4),
        "latency_ms": latency_ms,
        "last_closed_15m_utc": candle_ts,
        "last_closed_4h_utc": str(df_4h["timestamp"].iloc[-1]),
        "trades_fetched": len(raw_trades),
        "trades_fresh": len(fresh_trades),
        "directions": dir_map,
    }

    ev_list: List[Dict[str, Any]] = []
    for key, _, dir_id, mode, cfg in SHADOW_DEFS:
        if mode == "grid" and cfg is not None:
            process_grid_shadow_tick(
                state["shadows"][key],
                cfg,
                dir_map[dir_id],
                low,
                high,
                mark_px,
                atr,
                ev_list,
                trades=fresh_trades,
                now_ts_ms=now_ms,
                candle_ts=candle_ts,
                best_bid=best_bid,
                best_ask=best_ask,
            )

    # Shadow C: EMA 200 4h Directional Benchmark 3x
    sh_c = state["shadows"]["shadow_c_ema_nogrid"]
    sig_c = dir_map["D0"]
    if sh_c["active_dir"] != sig_c:
        if sh_c["active_plan"] is not None:
            epx, qty = float(sh_c["active_plan"]["entry_price"]), float(sh_c["active_plan"]["qty"])
            pnl_c = qty * (mark_px - epx) if sh_c["active_dir"] == "LONG" else qty * (epx - mark_px)
            fee_c = qty * mark_px * 0.0006
            sh_c["realized_pnl"] += pnl_c - fee_c
            sh_c["fees_paid"] += fee_c
            sh_c["orders_submitted"] = int(sh_c.get("orders_submitted", 0)) + 1
            sh_c["orders_filled_trade"] = int(sh_c.get("orders_filled_trade", 0)) + 1
            sh_c["taker_fills"] = int(sh_c.get("taker_fills", 0)) + 1
            sh_c["active_plan"] = None
            sh_c["active_dir"] = None
            sh_c["completed_cycles"] += 1
        if sig_c in ("LONG", "SHORT"):
            notional_c = sh_c["equity_mtm"] * 3.0
            qty_c = notional_c / mark_px
            fee_c = notional_c * 0.0006
            sh_c["realized_pnl"] -= fee_c
            sh_c["fees_paid"] += fee_c
            sh_c["orders_submitted"] = int(sh_c.get("orders_submitted", 0)) + 1
            sh_c["orders_filled_trade"] = int(sh_c.get("orders_filled_trade", 0)) + 1
            sh_c["taker_fills"] = int(sh_c.get("taker_fills", 0)) + 1
            sh_c["active_plan"] = {"entry_price": mark_px, "qty": qty_c}
            sh_c["active_dir"] = sig_c
    elif sh_c["active_plan"] is not None:
        epx, qty = float(sh_c["active_plan"]["entry_price"]), float(sh_c["active_plan"]["qty"])
        unr_c = qty * (mark_px - epx) if sh_c["active_dir"] == "LONG" else qty * (epx - mark_px)
        sh_c["unrealized_pnl"] = round(unr_c, 4)
        sh_c["equity_mtm"] = round(sh_c["capital_initial"] + sh_c["realized_pnl"] + unr_c, 4)

    _append_event(
        {
            "event": "shadow_tick",
            "mark_price": mark_px,
            "spread_pct": round(spread_pct, 4),
            "latency_ms": latency_ms,
            "trades_fresh": len(fresh_trades),
            "directions": dir_map,
            "sub_events": ev_list,
        },
        events_path,
    )
    save_paper_state(state, state_path=state_path)
    return {
        "symbol": symbol,
        "mark_price": mark_px,
        "spread_pct": round(spread_pct, 4),
        "latency_ms": latency_ms,
        "trades_fresh": len(fresh_trades),
        "observation_cycles": state["observation_cycles"],
        "directions": dir_map,
        "shadows": {
            k: {
                "hash": v.get("config_hash"),
                "dir": v["active_dir"],
                "equity_mtm": v["equity_mtm"],
                "cycles": v["completed_cycles"],
                "orders_trade": v.get("orders_filled_trade", 0),
                "orders_candle": v.get("orders_filled_candle", 0),
            }
            for k, v in state["shadows"].items()
        },
    }


def generate_prospective_report(state_path: Path = STATE_PATH, events_path: Path = EVENTS_PATH) -> Dict[str, Any]:
    """13.10: Summarize operational telemetry and prospective windows (7d/30d/60d/90d) strictly from observed data."""
    st = load_paper_state(state_path=state_path)
    now_utc = datetime.now(timezone.utc)
    start_dt = datetime.fromisoformat(st["actual_start_utc"])
    elapsed_hours = round((now_utc - start_dt).total_seconds() / 3600.0, 3)

    ticks: List[Dict[str, Any]] = []
    if events_path.exists():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                if rec.get("event") == "shadow_tick":
                    ticks.append(rec)
            except Exception:
                continue

    windows = {}
    for w_days in (7, 30, 60, 90):
        cutoff = now_utc - timedelta(days=w_days)
        w_ticks = [t for t in ticks if datetime.fromisoformat(t["ts_utc"]) >= cutoff]
        windows[f"{w_days}d"] = {
            "window_days": w_days,
            "elapsed_days": round(elapsed_hours / 24.0, 3),
            "sufficient_window": (elapsed_hours / 24.0) >= w_days,
            "tick_count": len(w_ticks),
            "avg_spread_pct": round(sum(float(t.get("spread_pct", 0.0)) for t in w_ticks) / max(1, len(w_ticks)), 4),
            "avg_latency_ms": round(sum(float(t.get("latency_ms", 0.0)) for t in w_ticks) / max(1, len(w_ticks)), 1),
        }

    return {
        "version": st.get("version"),
        "symbol": st.get("symbol"),
        "exchange": st.get("exchange"),
        "actual_start_utc": st.get("actual_start_utc"),
        "heartbeat_utc": st.get("heartbeat_utc"),
        "elapsed_hours": elapsed_hours,
        "observation_cycles": st.get("observation_cycles", 0),
        "queue_position_limitation": st.get("queue_position_limitation"),
        "windows": windows,
        "shadows": {
            k: {
                "name": v["name"],
                "dir_id": v.get("dir_id"),
                "config_hash": v.get("config_hash"),
                "active_dir": v.get("active_dir"),
                "equity_mtm": v["equity_mtm"],
                "net_return_pct": round(((v["equity_mtm"] / max(1e-9, v["capital_initial"])) - 1.0) * 100.0, 2),
                "fees_paid": round(float(v["fees_paid"]), 4),
                "completed_cycles": v["completed_cycles"],
                "stop_outs": v["stop_outs"],
                "orders_submitted": v.get("orders_submitted", 0),
                "orders_filled_trade": v.get("orders_filled_trade", 0),
                "orders_filled_candle": v.get("orders_filled_candle", 0),
                "maker_fills": v.get("maker_fills", 0),
                "taker_fills": v.get("taker_fills", 0),
                "partial_fills": v.get("partial_fills", 0),
            }
            for k, v in st["shadows"].items()
        },
    }


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        ok = ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(handle)
        return bool(ok and code.value == 259)  # STILL_ACTIVE == 259
    try:
        os.kill(pid, 0)
        return True
    except Exception:
        return False


def _acquire_lock() -> bool:
    if LOCK_PATH.exists():
        try:
            pid = int(LOCK_PATH.read_text(encoding="utf-8").strip())
            if _is_pid_alive(pid):
                return False
        except Exception:
            pass
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCK_PATH.write_text(str(os.getpid()), encoding="utf-8")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Grid Expert Phase 13 Comparative Paper Runner (8 Shadows).")
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--capital", type=float, default=100.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()

    if args.reset:
        st = load_paper_state(capital_usdt=args.capital, reset=True)
        save_paper_state(st)
        print("Estado paper v13 reiniciado para 8 Shadows.")
        if not args.once and not args.status and not args.report:
            return

    if args.status:
        st = load_paper_state(capital_usdt=args.capital)
        lock_pid = None
        pid_alive = False
        if LOCK_PATH.exists():
            try:
                lock_pid = int(LOCK_PATH.read_text(encoding="utf-8").strip())
                pid_alive = _is_pid_alive(lock_pid)
            except Exception:
                pass
        print(
            json.dumps(
                {
                    "lock_pid": lock_pid,
                    "process_running": pid_alive,
                    "cycles": st["observation_cycles"],
                    "heartbeat": st.get("heartbeat_utc"),
                    "shadows": {
                        k: {
                            "hash": v.get("config_hash"),
                            "dir": v["active_dir"],
                            "equity": v["equity_mtm"],
                            "orders_trade": v.get("orders_filled_trade", 0),
                            "orders_candle": v.get("orders_filled_candle", 0),
                        }
                        for k, v in st["shadows"].items()
                    },
                },
                indent=2,
            )
        )
        return

    if args.report:
        print(json.dumps(generate_prospective_report(), indent=2, ensure_ascii=False))
        return

    if args.stop:
        if LOCK_PATH.exists():
            LOCK_PATH.unlink()
        print("Lock removido.")
        return

    if args.once:
        print(json.dumps(run_shadows_cycle(symbol=args.symbol, capital_usdt=args.capital), indent=2, ensure_ascii=False))
        return

    if not _acquire_lock():
        print("Ja existe um processo paper runner ativo em data/grid_paper.lock.")
        sys.exit(1)
    try:
        while LOCK_PATH.exists():
            try:
                res = run_shadows_cycle(symbol=args.symbol, capital_usdt=args.capital)
                print(json.dumps(res, ensure_ascii=False), flush=True)
            except Exception as exc:
                _append_event({"event": "cycle_error", "error": str(exc)})
                print(json.dumps({"event": "cycle_error", "error": str(exc)}), flush=True)
            time.sleep(args.interval)
    finally:
        if LOCK_PATH.exists():
            try:
                if int(LOCK_PATH.read_text(encoding="utf-8").strip()) == os.getpid():
                    LOCK_PATH.unlink()
            except Exception:
                pass


if __name__ == "__main__":
    main()
