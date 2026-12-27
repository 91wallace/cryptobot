"""Live KuCoin Futures Executor for Shadow H (L10 + Fixed_8 / STANDARD_FIXED)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ccxt
import pandas as pd
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parent.parent
GE_DIR = ROOT_DIR / "backtests" / "grid_expert"
CORE_DIR = ROOT_DIR / "core"
for _p in (str(ROOT_DIR), str(GE_DIR), str(CORE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine import (  # noqa: E402
    GridBacktestConfig,
    _build_fast_grid_plan,
    _quantize_qty,
    compute_ema_direction_v2,
)

STATE_PATH = ROOT_DIR / "data" / "grid_live_h_state.json"
EVENTS_PATH = ROOT_DIR / "logs" / "grid_live_h.jsonl"
LOCK_PATH = ROOT_DIR / "data" / "grid_live.lock"
KILL_PATH = ROOT_DIR / "data" / "grid_live.kill"

SHADOW_H_CFG = GridBacktestConfig(
    capital_usdt=100.0,  # overridden dynamically by real exchange equity
    leverage=3.0,
    range_atr_mult=6.0,
    step_atr_mult=1.0,
    min_step_pct=0.35,
    max_levels=10,
    stop_mode="atr_2.0",
    progressive_cooldown=False,
    cooldown_bars=8,
    margin_reserve_pct=0.0,
)

D0_SPEC: Dict[str, Any] = {
    "period": 200,
    "min_dist_pct": 0.003,
    "min_slope_pct": 0.0005,
    "slope_lookback": 3,
    "confirm_bars": 2,
    "tf_minutes": 240,
    "hysteresis_exit_dist_pct": None,
}

CIRCUIT_BREAKER_DD_PCT = 25.0
CIRCUIT_BREAKER_ERR_LIMIT = 10
MAX_LOG_BYTES = 10 * 1024 * 1024


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _append_event(record: Dict[str, Any], events_path: Path = EVENTS_PATH) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    if events_path.exists() and events_path.stat().st_size >= MAX_LOG_BYTES:
        bak = events_path.with_suffix(".jsonl.1")
        if bak.exists():
            bak.unlink()
        events_path.rename(bak)
    rec = {"ts_utc": _utc_now().isoformat(), **record}
    with open(events_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, default=str) + "\n")


def _default_live_state(symbol: str, capital_initial: float) -> Dict[str, Any]:
    now_iso = _utc_now().isoformat()
    return {
        "version": "1.0.0-live",
        "shadow_id": "shadow_h_l10_fixed8",
        "profile": "STANDARD_FIXED",
        "symbol": symbol,
        "exchange": "kucoinfutures",
        "leverage": int(SHADOW_H_CFG.leverage),
        "started_at_utc": now_iso,
        "last_updated_utc": now_iso,
        "capital_initial": round(capital_initial, 6),
        "equity_now": round(capital_initial, 6),
        "peak_equity": round(capital_initial, 6),
        "max_drawdown_pct": 0.0,
        "active_dir": None,
        "draining": False,
        "active_plan": None,
        "open_slots": {},
        "pending_orders": {},
        "cooldown_remaining": 0,
        "last_candle_eval_ts": None,
        "completed_cycles": 0,
        "stop_outs": 0,
        "orders_submitted": 0,
        "orders_canceled": 0,
        "post_only_rejections": 0,
        "consecutive_errors": 0,
        "circuit_breaker_tripped": False,
        "circuit_breaker_reason": None,
        "last_mark_price": None,
    }


def load_live_state(state_path: Path = STATE_PATH, symbol: str = "SOL/USDT:USDT", capital_initial: float = 0.0) -> Dict[str, Any]:
    if state_path.exists():
        with open(state_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return _default_live_state(symbol=symbol, capital_initial=capital_initial)


def save_live_state(state: Dict[str, Any], state_path: Path = STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state["last_updated_utc"] = _utc_now().isoformat()
    tmp = state_path.with_suffix(".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, default=str)
    os.replace(tmp, state_path)


def _create_kucoin_client() -> ccxt.kucoinfutures:
    load_dotenv(ROOT_DIR / ".env")
    api_key = os.getenv("KUCOIN_API_KEY", "").strip()
    api_secret = os.getenv("KUCOIN_API_SECRET", "").strip()
    api_pass = os.getenv("KUCOIN_API_PASSPHRASE", "").strip()
    if not api_key or not api_secret or not api_pass:
        raise RuntimeError("Missing KUCOIN_API_KEY / KUCOIN_API_SECRET / KUCOIN_API_PASSPHRASE in .env")
    ex = ccxt.kucoinfutures({
        "apiKey": api_key,
        "secret": api_secret,
        "password": api_pass,
        "enableRateLimit": True,
    })
    ex.load_markets()
    return ex


def _fetch_ohlcv_paginated(ex: ccxt.kucoinfutures, symbol: str, timeframe: str, days: int) -> pd.DataFrame:
    tf_sec = 900 if timeframe == "15m" else 14400
    tf_ms = tf_sec * 1000
    now_ms = int(_utc_now().timestamp() * 1000)
    since = now_ms - int(days) * 86400 * 1000
    all_rows: List[list] = []
    for _ in range(10):
        batch = ex.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=200)
        if not batch:
            break
        all_rows.extend(batch)
        next_since = int(batch[-1][0]) + tf_ms
        if next_since <= since or len(batch) < 200 or next_since >= now_ms - tf_ms:
            break
        since = next_since
    df = _ohlcv_to_df(all_rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
    return df


def _ohlcv_to_df(rows: List[list]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = df[c].astype(float)
    return df


def _closed_candles(df: pd.DataFrame, tf_minutes: int, now_utc: datetime) -> pd.DataFrame:
    if df.empty:
        return df
    last_ts = pd.to_datetime(df["timestamp"].iloc[-1], utc=True)
    if (now_utc - last_ts).total_seconds() < tf_minutes * 60:
        return df.iloc[:-1].reset_index(drop=True)
    return df.reset_index(drop=True)


def _calc_atr14(df_15m: pd.DataFrame) -> float:
    if len(df_15m) < 15:
        return float((df_15m["high"] - df_15m["low"]).mean()) if not df_15m.empty else 0.5
    h = df_15m["high"]
    l = df_15m["low"]
    c_prev = df_15m["close"].shift(1)
    tr = pd.concat([(h - l).abs(), (h - c_prev).abs(), (l - c_prev).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().iloc[-1]
    return float(atr) if pd.notna(atr) and atr > 0 else float(df_15m["close"].iloc[-1] * 0.005)


def _detect_margin_mode(ex: ccxt.kucoinfutures, symbol: str) -> str:
    try:
        info = ex.fetch_margin_mode(symbol)
        mm = str(info.get("marginMode") or "").strip().lower()
        if mm in ("cross", "isolated"):
            return mm
    except Exception:
        pass
    return "cross"


def _ensure_leverage(ex: ccxt.kucoinfutures, symbol: str, leverage: int) -> None:
    try:
        ex.set_leverage(leverage, symbol)
    except Exception:
        pass


def _get_real_position(ex: ccxt.kucoinfutures, symbol: str, contract_size: float) -> Tuple[Optional[str], float]:
    positions = ex.fetch_positions([symbol])
    for p in positions:
        contracts = float(p.get("contracts") or 0.0)
        if abs(contracts) > 1e-9:
            side = str(p.get("side") or "").lower()
            qty_base = abs(contracts) * contract_size
            return ("LONG" if side == "long" else "SHORT"), qty_base
    return None, 0.0


def _emergency_flatten(ex: ccxt.kucoinfutures, symbol: str, contract_size: float, margin_mode: str, events: List[Dict[str, Any]]) -> None:
    try:
        ex.cancel_all_orders(symbol)
    except Exception as exc:
        events.append({"event": "cancel_all_error", "error": str(exc)})
    pos_dir, pos_qty = _get_real_position(ex, symbol, contract_size)
    if pos_dir and pos_qty > 0:
        contracts = float(ex.amount_to_precision(symbol, pos_qty / contract_size))
        close_side = "sell" if pos_dir == "LONG" else "buy"
        params = {
            "reduceOnly": True,
            "marginMode": margin_mode,
            "leverage": int(SHADOW_H_CFG.leverage),
            "clientOid": f"sh-flat-{uuid.uuid4().hex[:18]}",
        }
        order = ex.create_order(symbol, "market", close_side, contracts, None, params)
        events.append({"event": "emergency_market_close", "side": close_side, "contracts": contracts, "order_id": order.get("id")})


def _reconcile_orders(
    ex: ccxt.kucoinfutures,
    state: Dict[str, Any],
    symbol: str,
    contract_size: float,
    events: List[Dict[str, Any]],
) -> None:
    pending = state.setdefault("pending_orders", {})
    if not pending:
        return

    open_orders = ex.fetch_open_orders(symbol)
    open_by_id = {str(o["id"]): o for o in open_orders if o.get("id")}
    slots_map = state.setdefault("open_slots", {})
    now_ms = int(_utc_now().timestamp() * 1000)

    for okey in list(pending.keys()):
        po = pending[okey]
        oid = str(po["order_id"])
        ex_order = open_by_id.get(oid)
        status = "open"
        if ex_order is None:
            try:
                ex_order = ex.fetch_order(oid, symbol)
                status = str(ex_order.get("status") or "").lower()
            except Exception as exc:
                events.append({"event": "fetch_order_error", "okey": okey, "order_id": oid, "error": str(exc)})
                continue

        filled_contracts = float(ex_order.get("filled") or 0.0)
        new_filled_qty = round(filled_contracts * contract_size, 8)
        old_filled_qty = float(po.get("filled_qty") or 0.0)
        delta_qty = round(new_filled_qty - old_filled_qty, 8)

        if delta_qty > 1e-9:
            fill_px = float(ex_order.get("average") or ex_order.get("price") or po["price"])
            slot_key = str(po["slot"])
            if po["action"] == "entry":
                prev = slots_map.get(slot_key)
                if prev:
                    tot_q = float(prev["qty"]) + delta_qty
                    avg_px = ((float(prev["qty"]) * float(prev["entry_price"])) + (delta_qty * fill_px)) / tot_q
                    prev["qty"] = round(tot_q, 8)
                    prev["entry_price"] = round(avg_px, 6)
                else:
                    slots_map[slot_key] = {
                        "slot": po["slot"],
                        "entry_price": round(fill_px, 6),
                        "qty": delta_qty,
                        "entry_ts_ms": now_ms,
                    }
                events.append({"event": "entry_filled", "slot": po["slot"], "qty": delta_qty, "price": fill_px, "order_id": oid})
            else:
                pos = slots_map.get(slot_key)
                if pos:
                    rem_q = round(float(pos["qty"]) - delta_qty, 8)
                    if rem_q <= 1e-9:
                        slots_map.pop(slot_key, None)
                        state["completed_cycles"] = int(state.get("completed_cycles", 0)) + 1
                    else:
                        pos["qty"] = rem_q
                events.append({"event": "exit_filled", "purpose": po.get("purpose"), "slot": po["slot"], "qty": delta_qty, "price": fill_px, "order_id": oid})
            po["filled_qty"] = new_filled_qty

        if ex_order is not None and oid not in open_by_id:
            # Order is closed/canceled/expired on exchange
            if status in ("closed", "canceled", "cancelled", "expired", "rejected"):
                pending.pop(okey, None)
                if status in ("canceled", "cancelled", "expired", "rejected"):
                    events.append({"event": "order_ended", "okey": okey, "status": status, "order_id": oid})


def _sync_live_orders(
    ex: ccxt.kucoinfutures,
    state: Dict[str, Any],
    symbol: str,
    contract_size: float,
    margin_mode: str,
    best_bid: Optional[float],
    best_ask: Optional[float],
    mark_px: float,
    events: List[Dict[str, Any]],
) -> None:
    plan = state.get("active_plan")
    active_dir = state.get("active_dir")
    if plan is None or active_dir is None:
        return

    levels = plan["levels"]
    slots_map = state.setdefault("open_slots", {})
    pending = state.setdefault("pending_orders", {})
    notional_slot = float(plan["notional_per_grid_usdt"])

    # 1. Place missing exit limit orders (reduceOnly + postOnly)
    for slot_key, pos in list(slots_map.items()):
        idx = int(slot_key)
        okey = f"out_{idx}"
        if okey in pending:
            continue
        exit_px = float(levels[idx + 1]) if active_dir == "LONG" else float(levels[idx])
        side = "sell" if active_dir == "LONG" else "buy"
        crossed = (side == "sell" and best_bid is not None and exit_px <= best_bid) or (
            side == "buy" and best_ask is not None and exit_px >= best_ask
        )
        if crossed:
            state["post_only_rejections"] = int(state.get("post_only_rejections", 0)) + 1
            events.append({"event": "post_only_skipped", "action": "exit", "slot": idx, "price": exit_px})
            continue
        contracts = float(ex.amount_to_precision(symbol, float(pos["qty"]) / contract_size))
        if contracts <= 0:
            continue
        px_norm = float(ex.price_to_precision(symbol, exit_px))
        cid = f"sh-out-{idx}-{uuid.uuid4().hex[:14]}"
        params = {
            "postOnly": True,
            "reduceOnly": True,
            "marginMode": margin_mode,
            "leverage": int(SHADOW_H_CFG.leverage),
            "clientOid": cid,
        }
        try:
            order = ex.create_order(symbol, "limit", side, contracts, px_norm, params)
            purpose = "drain" if state.get("draining") else "take_profit"
            pending[okey] = {
                "order_id": str(order["id"]),
                "client_order_id": cid,
                "action": "exit",
                "purpose": purpose,
                "slot": idx,
                "side": side,
                "price": px_norm,
                "qty": round(contracts * contract_size, 8),
                "contracts": contracts,
                "filled_qty": 0.0,
                "created_ts_ms": int(_utc_now().timestamp() * 1000),
            }
            state["orders_submitted"] = int(state.get("orders_submitted", 0)) + 1
            events.append({"event": "order_placed", "okey": okey, "side": side, "contracts": contracts, "price": px_norm, "order_id": order["id"]})
        except ccxt.InvalidOrder as exc:
            state["post_only_rejections"] = int(state.get("post_only_rejections", 0)) + 1
            events.append({"event": "order_rejected", "okey": okey, "error": str(exc)})

    # 2. Entry orders when not draining and not tripped
    if state.get("draining") or state.get("circuit_breaker_tripped"):
        return

    cur_open_notional = sum(float(p["qty"]) for p in slots_map.values()) * mark_px
    cur_pending_entry_notional = sum(
        max(0.0, float(o["qty"]) - float(o.get("filled_qty", 0.0))) * float(o["price"])
        for o in pending.values()
        if o.get("action") == "entry"
    )
    eq_now = max(0.0, float(state["equity_now"]))
    max_notional = eq_now * SHADOW_H_CFG.leverage * 0.85
    reserved = cur_open_notional + cur_pending_entry_notional

    for i in range(len(levels) - 1):
        slot_key = str(i)
        okey = f"in_{i}"
        if slot_key in slots_map or okey in pending:
            continue
        in_px = float(levels[i]) if active_dir == "LONG" else float(levels[i + 1])
        side = "buy" if active_dir == "LONG" else "sell"
        qty_base = _quantize_qty(
            notional_slot, in_px, contract_size, SHADOW_H_CFG.min_contracts, SHADOW_H_CFG.min_order_notional_usdt
        )
        if qty_base <= 0.0:
            continue
        order_notional = qty_base * in_px
        if reserved + order_notional > max_notional:
            continue
        crossed = (side == "buy" and best_ask is not None and in_px >= best_ask) or (
            side == "sell" and best_bid is not None and in_px <= best_bid
        )
        if crossed:
            state["post_only_rejections"] = int(state.get("post_only_rejections", 0)) + 1
            events.append({"event": "post_only_skipped", "action": "entry", "slot": i, "price": in_px})
            continue
        contracts = float(ex.amount_to_precision(symbol, qty_base / contract_size))
        if contracts <= 0:
            continue
        px_norm = float(ex.price_to_precision(symbol, in_px))
        cid = f"sh-in-{i}-{uuid.uuid4().hex[:14]}"
        params = {
            "postOnly": True,
            "marginMode": margin_mode,
            "leverage": int(SHADOW_H_CFG.leverage),
            "clientOid": cid,
        }
        try:
            order = ex.create_order(symbol, "limit", side, contracts, px_norm, params)
            pending[okey] = {
                "order_id": str(order["id"]),
                "client_order_id": cid,
                "action": "entry",
                "purpose": "slot_entry",
                "slot": i,
                "side": side,
                "price": px_norm,
                "qty": round(contracts * contract_size, 8),
                "contracts": contracts,
                "filled_qty": 0.0,
                "created_ts_ms": int(_utc_now().timestamp() * 1000),
            }
            reserved += order_notional
            state["orders_submitted"] = int(state.get("orders_submitted", 0)) + 1
            events.append({"event": "order_placed", "okey": okey, "side": side, "contracts": contracts, "price": px_norm, "order_id": order["id"]})
        except ccxt.InvalidOrder as exc:
            state["post_only_rejections"] = int(state.get("post_only_rejections", 0)) + 1
            events.append({"event": "order_rejected", "okey": okey, "error": str(exc)})


def run_live_cycle(
    ex: ccxt.kucoinfutures,
    symbol: str = "SOL/USDT:USDT",
    state_path: Path = STATE_PATH,
    events_path: Path = EVENTS_PATH,
    margin_mode: Optional[str] = None,
) -> Dict[str, Any]:
    now_utc = _utc_now()
    mkt = ex.market(symbol)
    contract_size = float(mkt.get("contractSize") or 0.1)
    mm = margin_mode or _detect_margin_mode(ex, symbol)

    bal = ex.fetch_balance()
    usdt_bal = bal.get("USDT") or {}
    equity_now = float(usdt_bal.get("total") or usdt_bal.get("free") or 0.0)

    state = load_live_state(state_path=state_path, symbol=symbol, capital_initial=equity_now)
    state["equity_now"] = round(equity_now, 6)
    state["peak_equity"] = round(max(float(state.get("peak_equity") or equity_now), equity_now), 6)
    peak = float(state["peak_equity"])
    dd_pct = ((equity_now - peak) / peak * 100.0) if peak > 0 else 0.0
    state["max_drawdown_pct"] = round(min(float(state.get("max_drawdown_pct") or 0.0), dd_pct), 4)

    events: List[Dict[str, Any]] = []

    if KILL_PATH.exists():
        _emergency_flatten(ex, symbol, contract_size, mm, events)
        state["open_slots"] = {}
        state["pending_orders"] = {}
        state["active_plan"] = None
        state["active_dir"] = None
        state["draining"] = False
        state["circuit_breaker_tripped"] = True
        state["circuit_breaker_reason"] = "kill_switch_file"
        save_live_state(state, state_path)
        _append_event({"event": "kill_switch_triggered", "sub_events": events}, events_path)
        return {"status": "KILLED", "equity": equity_now}

    if abs(dd_pct) >= CIRCUIT_BREAKER_DD_PCT:
        _emergency_flatten(ex, symbol, contract_size, mm, events)
        state["open_slots"] = {}
        state["pending_orders"] = {}
        state["active_plan"] = None
        state["active_dir"] = None
        state["draining"] = False
        state["circuit_breaker_tripped"] = True
        state["circuit_breaker_reason"] = f"drawdown_limit_{dd_pct:.2f}pct"
        save_live_state(state, state_path)
        _append_event({"event": "circuit_breaker_dd", "dd_pct": dd_pct, "sub_events": events}, events_path)
        return {"status": "TRIPPED_DD", "equity": equity_now, "dd_pct": dd_pct}

    if state.get("circuit_breaker_tripped"):
        return {"status": "HALTED", "reason": state.get("circuit_breaker_reason")}

    ticker = ex.fetch_ticker(symbol)
    best_bid = float(ticker["bid"]) if ticker.get("bid") else None
    best_ask = float(ticker["ask"]) if ticker.get("ask") else None
    mark_px = float((ticker.get("info") or {}).get("markPrice") or ticker.get("last") or best_bid or best_ask)
    state["last_mark_price"] = round(mark_px, 6)

    # 1. Reconcile fills from exchange
    _reconcile_orders(ex, state, symbol, contract_size, events)

    # 2. Check Hard Stop on active plan
    plan = state.get("active_plan")
    if plan is not None:
        if mark_px <= float(plan["hard_stop_low"]) or mark_px >= float(plan["hard_stop_high"]):
            _emergency_flatten(ex, symbol, contract_size, mm, events)
            state["open_slots"] = {}
            state["pending_orders"] = {}
            state["active_plan"] = None
            state["draining"] = False
            state["stop_outs"] = int(state.get("stop_outs", 0)) + 1
            state["cooldown_remaining"] = int(SHADOW_H_CFG.cooldown_bars)
            events.append({"event": "hard_stop_triggered", "mark_price": mark_px, "cooldown_bars": SHADOW_H_CFG.cooldown_bars})

    # 3. Evaluate closed 15m candle + D0 4h direction
    df_15m = _closed_candles(_fetch_ohlcv_paginated(ex, symbol, "15m", days=2), 15, now_utc)
    df_4h = _closed_candles(_fetch_ohlcv_paginated(ex, symbol, "4h", days=45), 240, now_utc)

    if not df_15m.empty and not df_4h.empty:
        latest_15m_ts = str(df_15m["timestamp"].iloc[-1])
        is_new_15m = latest_15m_ts != state.get("last_candle_eval_ts")
        if is_new_15m:
            state["last_candle_eval_ts"] = latest_15m_ts
            if int(state.get("cooldown_remaining") or 0) > 0:
                state["cooldown_remaining"] = int(state["cooldown_remaining"]) - 1

            dir_series = compute_ema_direction_v2(df_4h, **D0_SPEC)
            target_dir = dir_series.iloc[-1] if not dir_series.empty else None
            if pd.isna(target_dir):
                target_dir = None

            if state.get("active_plan") is not None and target_dir in ("LONG", "SHORT") and target_dir != state.get("active_dir"):
                if state.get("open_slots"):
                    if not state.get("draining"):
                        state["draining"] = True
                        # Cancel entry orders while draining
                        for okey in list(state.get("pending_orders", {}).keys()):
                            if okey.startswith("in_"):
                                po = state["pending_orders"].pop(okey)
                                try:
                                    ex.cancel_order(po["order_id"], symbol)
                                    state["orders_canceled"] = int(state.get("orders_canceled", 0)) + 1
                                except Exception:
                                    pass
                        events.append({"event": "drain_started", "from_dir": state.get("active_dir"), "to_dir": target_dir})
                else:
                    try:
                        ex.cancel_all_orders(symbol)
                    except Exception:
                        pass
                    state["pending_orders"] = {}
                    state["active_plan"] = None
                    state["draining"] = False
                    state["active_dir"] = target_dir

            if state.get("draining") and not state.get("open_slots"):
                try:
                    ex.cancel_all_orders(symbol)
                except Exception:
                    pass
                state["pending_orders"] = {}
                state["active_plan"] = None
                state["draining"] = False
                if target_dir in ("LONG", "SHORT"):
                    state["active_dir"] = target_dir
                events.append({"event": "drain_completed"})

            if state.get("active_plan") is None and int(state.get("cooldown_remaining") or 0) == 0 and target_dir in ("LONG", "SHORT"):
                atr_14 = _calc_atr14(df_15m)
                new_plan = _build_fast_grid_plan(mid=mark_px, atr=atr_14, curr_eq=equity_now, config=SHADOW_H_CFG)
                if new_plan is not None:
                    state["active_dir"] = target_dir
                    state["active_plan"] = new_plan
                    state["draining"] = False
                    events.append({
                        "event": "grid_planned",
                        "dir": target_dir,
                        "lower": new_plan["lower_price"],
                        "upper": new_plan["upper_price"],
                        "levels": new_plan["num_levels"],
                        "notional_per_slot": new_plan["notional_per_grid_usdt"],
                    })

    # 4. Sync passive postOnly orders on KuCoin
    _sync_live_orders(ex, state, symbol, contract_size, mm, best_bid, best_ask, mark_px, events)

    state["consecutive_errors"] = 0
    save_live_state(state, state_path)
    if events:
        _append_event({"event": "cycle_events", "equity": equity_now, "mark_price": mark_px, "sub_events": events}, events_path)

    return {
        "status": "OK",
        "equity": equity_now,
        "mark_price": mark_px,
        "active_dir": state.get("active_dir"),
        "draining": state.get("draining"),
        "open_slots": len(state.get("open_slots", {})),
        "pending_orders": len(state.get("pending_orders", {})),
        "completed_cycles": state.get("completed_cycles", 0),
        "stop_outs": state.get("stop_outs", 0),
    }


def _acquire_lock() -> bool:
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    if LOCK_PATH.exists():
        try:
            pid = int(LOCK_PATH.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
            return False
        except Exception:
            pass
    LOCK_PATH.write_text(str(os.getpid()), encoding="utf-8")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Live KuCoin Futures Runner for Shadow H (L10 + Fixed_8).")
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--interval", type=int, default=30)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()

    if args.status:
        st = load_live_state(STATE_PATH, symbol=args.symbol)
        print(json.dumps(st, indent=2))
        return

    if not _acquire_lock():
        print("Another grid_live_runner instance is already running.", file=sys.stderr)
        sys.exit(1)

    running = True

    def _on_signal(_signum: int, _frame: Any) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    try:
        ex = _create_kucoin_client()
        mm = _detect_margin_mode(ex, args.symbol)
        _ensure_leverage(ex, args.symbol, int(SHADOW_H_CFG.leverage))
        _append_event({"event": "live_runner_started", "symbol": args.symbol, "margin_mode": mm, "leverage": SHADOW_H_CFG.leverage})

        while running:
            try:
                res = run_live_cycle(ex, symbol=args.symbol, margin_mode=mm)
                print(f"[{_utc_now().strftime('%H:%M:%S')}] {res}", flush=True)
                if res.get("status") in ("KILLED", "TRIPPED_DD", "HALTED"):
                    break
            except Exception as exc:
                st = load_live_state(STATE_PATH, symbol=args.symbol)
                errs = int(st.get("consecutive_errors") or 0) + 1
                st["consecutive_errors"] = errs
                save_live_state(st, STATE_PATH)
                _append_event({"event": "cycle_error", "consecutive_errors": errs, "error": str(exc)})
                print(f"[{_utc_now().strftime('%H:%M:%S')}] ERROR ({errs}): {exc}", file=sys.stderr, flush=True)
                if errs >= CIRCUIT_BREAKER_ERR_LIMIT:
                    break
            if args.once:
                break
            for _ in range(max(1, args.interval)):
                if not running:
                    break
                time.sleep(1)
    finally:
        if LOCK_PATH.exists():
            try:
                LOCK_PATH.unlink()
            except OSError:
                pass


if __name__ == "__main__":
    main()
