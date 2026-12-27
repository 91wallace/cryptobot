"""Shadow H V1.10 Live KuCoin Futures Runner (Fork of shadow_h_l10_fixed8 / v1.0.0-live).

Corrections in V1.10 over v1.0.0:
1. Post-only skip deduplication: records entry BBO-cross transitions once instead of
   flooding state/logs every 30s loop cycle.
2. Crossed TP passive recovery: reprices missing take-profit orders that crossed BBO
   (already in profit) passively inside BBO with reduceOnly + postOnly instead of
   leaving profitable open slots without exit protection.
3. Wilder ATR(14) parity with backtest engine._calc_atr and 60d 4h EMA(200) window.
4. Dynamic contract constraints (limits.amount.min, limits.cost.min) and Phase-15
   risk parity guards (exposure <= 3.0x, margin util <= 85%, min liq dist >= 15%).
5. Realized PnL / fee tracking, OrderNotFound cleanup, and exchange position drift check.
6. Supports both FIXED (L10 + Fixed_8) and DYNCAP8 (Dynamic Cap 8) sizing modes.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
import uuid
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ccxt
import numpy as np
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
    _calc_atr,
    _quantize_qty,
    compute_ema_direction_v2,
)

STRATEGY_TAG = "V1.10"
VERSION_TAG = "1.10.0-live"
SHADOW_ID = "shadow_h_v1_10"
BASE_FORK_OF = "shadow_h_l10_fixed8"

STATE_PATH = ROOT_DIR / "data" / "grid_live_h_v1_10_state.json"
EVENTS_PATH = ROOT_DIR / "logs" / "grid_live_h_v1_10.jsonl"
LOCK_PATH = ROOT_DIR / "data" / "grid_live_v1_10.lock"
KILL_PATH = ROOT_DIR / "data" / "grid_live_v1_10.kill"

SHADOW_H_V1_10_FIXED_CFG = GridBacktestConfig(
    capital_usdt=100.0,
    leverage=3.0,
    range_atr_mult=6.0,
    step_atr_mult=1.0,
    min_step_pct=0.35,
    max_levels=10,
    stop_mode="atr_2.0",
    progressive_cooldown=False,
    cooldown_bars=8,
    margin_reserve_pct=0.0,
    enforce_risk_limits=True,
    post_only_init="strict_post_only",
)

SHADOW_H_V1_10_DYNCAP8_CFG = replace(
    SHADOW_H_V1_10_FIXED_CFG,
    max_levels=20,
    dynamic_levels=True,
    dynamic_cap_levels=8,
    fixed_l10_fallback=False,
    margin_reserve_pct=0.10,
    min_econ_notional_usdt=15.0,
)

MODE_CONFIGS: Dict[str, GridBacktestConfig] = {
    "fixed": SHADOW_H_V1_10_FIXED_CFG,
    "dyncap8": SHADOW_H_V1_10_DYNCAP8_CFG,
}

# Preserve compatibility alias for callers expecting SHADOW_H_CFG
SHADOW_H_CFG = SHADOW_H_V1_10_FIXED_CFG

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
    rec = {"ts_utc": _utc_now().isoformat(), "version": VERSION_TAG, "shadow_id": SHADOW_ID, **record}
    with open(events_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, default=str) + "\n")


def _default_live_state(symbol: str, capital_initial: float, mode: str = "fixed") -> Dict[str, Any]:
    now_iso = _utc_now().isoformat()
    cfg = MODE_CONFIGS.get(mode, SHADOW_H_V1_10_FIXED_CFG)
    return {
        "version": VERSION_TAG,
        "strategy_tag": STRATEGY_TAG,
        "shadow_id": SHADOW_ID,
        "base_fork_of": BASE_FORK_OF,
        "mode": mode,
        "profile": "STANDARD_FIXED_V1_10" if mode == "fixed" else "ADAPTIVE_DYNCAP8_V1_10",
        "symbol": symbol,
        "exchange": "kucoinfutures",
        "leverage": int(cfg.leverage),
        "started_at_utc": now_iso,
        "last_updated_utc": now_iso,
        "capital_initial": round(capital_initial, 6),
        "equity_now": round(capital_initial, 6),
        "peak_equity": round(capital_initial, 6),
        "max_drawdown_pct": 0.0,
        "realized_pnl_usdt": 0.0,
        "unrealized_pnl_usdt": 0.0,
        "fees_paid_usdt": 0.0,
        "active_dir": None,
        "draining": False,
        "active_plan": None,
        "open_slots": {},
        "pending_orders": {},
        "crossed_entry_slots": {},
        "crossed_exit_slots": {},
        "cooldown_remaining": 0,
        "last_candle_eval_ts": None,
        "completed_cycles": 0,
        "stop_outs": 0,
        "orders_submitted": 0,
        "orders_canceled": 0,
        "post_only_rejections": 0,
        "post_only_skips_deduped": 0,
        "tp_reprice_count": 0,
        "consecutive_errors": 0,
        "circuit_breaker_tripped": False,
        "circuit_breaker_reason": None,
        "last_mark_price": None,
        "exchange_position_qty": 0.0,
        "position_drift_qty": 0.0,
    }


def load_live_state(
    state_path: Path = STATE_PATH,
    symbol: str = "SOL/USDT:USDT",
    capital_initial: float = 0.0,
    mode: str = "fixed",
) -> Dict[str, Any]:
    if state_path.exists():
        with open(state_path, "r", encoding="utf-8") as f:
            loaded = json.load(f)
        defaults = _default_live_state(symbol=symbol, capital_initial=capital_initial, mode=mode)
        for k, v in defaults.items():
            loaded.setdefault(k, v)
        return loaded
    return _default_live_state(symbol=symbol, capital_initial=capital_initial, mode=mode)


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


def _ohlcv_to_df(rows: List[list]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = df[c].astype(float)
    return df


def _fetch_ohlcv_paginated(ex: ccxt.kucoinfutures, symbol: str, timeframe: str, days: int) -> pd.DataFrame:
    tf_sec = 900 if timeframe == "15m" else 14400
    tf_ms = tf_sec * 1000
    now_ms = int(_utc_now().timestamp() * 1000)
    since = now_ms - int(days) * 86400 * 1000
    all_rows: List[list] = []
    for _ in range(12):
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


def _closed_candles(df: pd.DataFrame, tf_minutes: int, now_utc: datetime) -> pd.DataFrame:
    if df.empty:
        return df
    last_ts = pd.to_datetime(df["timestamp"].iloc[-1], utc=True)
    if (now_utc - last_ts).total_seconds() < tf_minutes * 60:
        return df.iloc[:-1].reset_index(drop=True)
    return df.reset_index(drop=True)


def _calc_atr14(df_15m: pd.DataFrame) -> float:
    """Wilder ATR(14) matching backtests/grid_expert/engine._calc_atr for full parity."""
    if df_15m.empty:
        return 0.5
    if len(df_15m) <= 14:
        val = float((df_15m["high"] - df_15m["low"]).mean())
        return val if val > 0 else float(df_15m["close"].iloc[-1] * 0.005)
    atr_arr = _calc_atr(
        df_15m["high"].to_numpy(dtype=np.float64),
        df_15m["low"].to_numpy(dtype=np.float64),
        df_15m["close"].to_numpy(dtype=np.float64),
        14,
    )
    atr = float(atr_arr[-1])
    if np.isfinite(atr) and atr > 0.0:
        return atr
    return float(df_15m["close"].iloc[-1] * 0.005)


def _extract_market_constraints(ex: ccxt.kucoinfutures, symbol: str, cfg: GridBacktestConfig) -> Tuple[float, float, float]:
    """Return (contract_size, min_contracts, min_order_notional_usdt) dynamically."""
    mkt = ex.market(symbol) or {}
    contract_size = float(mkt.get("contractSize") or cfg.contract_size)
    limits = mkt.get("limits") or {}
    min_amt_raw = (limits.get("amount") or {}).get("min")
    min_cost_raw = (limits.get("cost") or {}).get("min")
    min_contracts = max(float(cfg.min_contracts), float(min_amt_raw) if min_amt_raw else 0.0)
    min_notional = max(float(cfg.min_order_notional_usdt), float(min_cost_raw) if min_cost_raw else 0.0)
    return contract_size, min_contracts, min_notional


def _passes_risk_limits(
    equity: float,
    open_and_pending_notional: float,
    new_notional: float,
    leverage: float = 3.0,
    max_exposure_mult: float = 3.0,
    max_margin_util_pct: float = 0.85,
    min_liq_dist_pct: float = 0.15,
    maintenance_margin_rate: float = 0.005,
) -> bool:
    """Verify exposure ceiling, 85% margin utilization cap, and >=15% liquidation distance."""
    if equity <= 0.0 or new_notional <= 0.0:
        return False
    new_total = open_and_pending_notional + new_notional
    if new_total > equity * max_exposure_mult:
        return False
    margin_req = new_total / max(1e-9, leverage)
    if margin_req > equity * max_margin_util_pct:
        return False
    liq_dist = (equity - (new_total * maintenance_margin_rate)) / max(1e-9, new_total)
    return liq_dist >= min_liq_dist_pct


def _is_post_only_reject(exc: Exception) -> bool:
    if isinstance(exc, ccxt.InvalidOrder):
        return True
    msg = str(exc).lower()
    return isinstance(exc, ccxt.ExchangeError) and any(
        tok in msg for tok in ("postonly", "post only", "post-only", "immediately", "would match", "taker")
    )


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


def _clear_active_plan_state(state: Dict[str, Any]) -> None:
    state["open_slots"] = {}
    state["pending_orders"] = {}
    state["crossed_entry_slots"] = {}
    state["crossed_exit_slots"] = {}
    state["active_plan"] = None
    state["draining"] = False


def _emergency_flatten(
    ex: ccxt.kucoinfutures,
    symbol: str,
    contract_size: float,
    margin_mode: str,
    leverage: int,
    events: List[Dict[str, Any]],
    state: Optional[Dict[str, Any]] = None,
) -> None:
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
            "leverage": int(leverage),
            "clientOid": f"sh110-flat-{uuid.uuid4().hex[:16]}",
        }
        order = ex.create_order(symbol, "market", close_side, contracts, None, params)
        events.append({"event": "emergency_market_close", "side": close_side, "contracts": contracts, "order_id": order.get("id")})
        if state is not None:
            close_px = float(order.get("average") or state.get("last_mark_price") or 0.0)
            fee_cost = float((order.get("fee") or {}).get("cost") or 0.0)
            if close_px > 0.0:
                realized_delta = -fee_cost
                for pos in state.get("open_slots", {}).values():
                    ep = float(pos["entry_price"])
                    q = float(pos["qty"])
                    realized_delta += (close_px - ep) * q if pos_dir == "LONG" else (ep - close_px) * q
                state["realized_pnl_usdt"] = round(float(state.get("realized_pnl_usdt") or 0.0) + realized_delta, 6)
                state["fees_paid_usdt"] = round(float(state.get("fees_paid_usdt") or 0.0) + fee_cost, 6)


def _extract_order_fee_usdt(ex_order: Dict[str, Any]) -> float:
    fee = ex_order.get("fee")
    if isinstance(fee, dict):
        cur = str(fee.get("currency") or "USDT").upper()
        if cur in ("USDT", ""):
            return float(fee.get("cost") or 0.0)
    return 0.0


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
    active_dir = state.get("active_dir")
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
            except ccxt.OrderNotFound as exc:
                pending.pop(okey, None)
                events.append({"event": "order_missing_cleaned", "okey": okey, "order_id": oid, "error": str(exc)})
                continue
            except Exception as exc:
                events.append({"event": "fetch_order_error", "okey": okey, "order_id": oid, "error": str(exc)})
                continue

        filled_contracts = float(ex_order.get("filled") or 0.0)
        new_filled_qty = round(filled_contracts * contract_size, 8)
        old_filled_qty = float(po.get("filled_qty") or 0.0)
        delta_qty = round(new_filled_qty - old_filled_qty, 8)

        total_fee = _extract_order_fee_usdt(ex_order)
        prev_fee = float(po.get("recorded_fee_usdt") or 0.0)
        delta_fee = max(0.0, total_fee - prev_fee)
        if delta_fee > 0.0:
            state["fees_paid_usdt"] = round(float(state.get("fees_paid_usdt") or 0.0) + delta_fee, 6)
            po["recorded_fee_usdt"] = round(total_fee, 6)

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
                if delta_fee > 0.0:
                    state["realized_pnl_usdt"] = round(float(state.get("realized_pnl_usdt") or 0.0) - delta_fee, 6)
                events.append({"event": "entry_filled", "slot": po["slot"], "qty": delta_qty, "price": fill_px, "order_id": oid, "fee_usdt": delta_fee})
            else:
                pos = slots_map.get(slot_key)
                gross_pnl = 0.0
                if pos:
                    ep = float(pos["entry_price"])
                    eff_dir = active_dir or ("LONG" if po["side"] == "sell" else "SHORT")
                    gross_pnl = (fill_px - ep) * delta_qty if eff_dir == "LONG" else (ep - fill_px) * delta_qty
                    rem_q = round(float(pos["qty"]) - delta_qty, 8)
                    if rem_q <= 1e-9:
                        slots_map.pop(slot_key, None)
                        state["completed_cycles"] = int(state.get("completed_cycles", 0)) + 1
                    else:
                        pos["qty"] = rem_q
                state["realized_pnl_usdt"] = round(float(state.get("realized_pnl_usdt") or 0.0) + gross_pnl - delta_fee, 6)
                events.append({
                    "event": "exit_filled",
                    "purpose": po.get("purpose"),
                    "slot": po["slot"],
                    "qty": delta_qty,
                    "price": fill_px,
                    "gross_pnl_usdt": round(gross_pnl, 6),
                    "fee_usdt": delta_fee,
                    "order_id": oid,
                })
            po["filled_qty"] = new_filled_qty

        if ex_order is not None and oid not in open_by_id:
            if status in ("closed", "canceled", "cancelled", "expired", "rejected"):
                pending.pop(okey, None)
                if status in ("canceled", "cancelled", "expired", "rejected"):
                    events.append({"event": "order_ended", "okey": okey, "status": status, "order_id": oid})


def _sync_live_orders(
    ex: ccxt.kucoinfutures,
    state: Dict[str, Any],
    symbol: str,
    cfg: GridBacktestConfig,
    contract_size: float,
    min_contracts: float,
    min_order_notional: float,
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
    crossed_entries = state.setdefault("crossed_entry_slots", {})
    crossed_exits = state.setdefault("crossed_exit_slots", {})
    notional_slot = float(plan["notional_per_grid_usdt"])

    # 1. Place missing exit limit orders (reduceOnly + postOnly, passive BBO recovery if crossed)
    for slot_key, pos in list(slots_map.items()):
        idx = int(slot_key)
        okey = f"out_{idx}"
        if okey in pending:
            crossed_exits.pop(slot_key, None)
            continue

        raw_exit_px = float(levels[idx + 1]) if active_dir == "LONG" else float(levels[idx])
        side = "sell" if active_dir == "LONG" else "buy"
        crossed = (side == "sell" and best_bid is not None and raw_exit_px <= best_bid) or (
            side == "buy" and best_ask is not None and raw_exit_px >= best_ask
        )

        target_px = raw_exit_px
        purpose = "drain" if state.get("draining") else "take_profit"
        if crossed:
            passive_px = (
                best_bid if (side == "buy" and best_bid is not None and best_ask is not None and best_bid < best_ask)
                else (best_ask if (side == "sell" and best_bid is not None and best_ask is not None and best_ask > best_bid) else None)
            )
            if passive_px is None:
                px_norm_skip = float(ex.price_to_precision(symbol, raw_exit_px))
                if crossed_exits.get(slot_key) == px_norm_skip:
                    state["post_only_skips_deduped"] = int(state.get("post_only_skips_deduped", 0)) + 1
                else:
                    crossed_exits[slot_key] = px_norm_skip
                    state["post_only_rejections"] = int(state.get("post_only_rejections", 0)) + 1
                    events.append({"event": "post_only_exit_crossed", "action": "exit", "slot": idx, "price": px_norm_skip})
                continue
            target_px = float(passive_px)
            purpose = "tp_reprice"

        contracts = float(ex.amount_to_precision(symbol, float(pos["qty"]) / contract_size))
        if contracts <= 0:
            continue
        px_norm = float(ex.price_to_precision(symbol, target_px))
        cid = f"sh110-out-{idx}-{uuid.uuid4().hex[:12]}"
        params = {
            "postOnly": True,
            "reduceOnly": True,
            "marginMode": margin_mode,
            "leverage": int(cfg.leverage),
            "clientOid": cid,
        }
        try:
            order = ex.create_order(symbol, "limit", side, contracts, px_norm, params)
            crossed_exits.pop(slot_key, None)
            if purpose == "tp_reprice":
                state["tp_reprice_count"] = int(state.get("tp_reprice_count", 0)) + 1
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
                "recorded_fee_usdt": 0.0,
                "created_ts_ms": int(_utc_now().timestamp() * 1000),
            }
            state["orders_submitted"] = int(state.get("orders_submitted", 0)) + 1
            events.append({"event": "order_placed", "okey": okey, "purpose": purpose, "side": side, "contracts": contracts, "price": px_norm, "order_id": order["id"]})
        except Exception as exc:
            if not _is_post_only_reject(exc):
                raise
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
    reserved = cur_open_notional + cur_pending_entry_notional

    for i in range(len(levels) - 1):
        slot_key = str(i)
        okey = f"in_{i}"
        if slot_key in slots_map or okey in pending:
            crossed_entries.pop(slot_key, None)
            continue
        in_px = float(levels[i]) if active_dir == "LONG" else float(levels[i + 1])
        side = "buy" if active_dir == "LONG" else "sell"
        qty_base = _quantize_qty(
            notional_slot, in_px, contract_size, min_contracts, min_order_notional
        )
        if qty_base <= 0.0:
            continue
        order_notional = qty_base * in_px
        if not _passes_risk_limits(
            equity=eq_now,
            open_and_pending_notional=reserved,
            new_notional=order_notional,
            leverage=float(cfg.leverage),
            max_exposure_mult=float(cfg.max_exposure_mult),
            max_margin_util_pct=float(cfg.max_margin_util_pct),
            min_liq_dist_pct=float(cfg.min_liq_dist_pct),
            maintenance_margin_rate=float(cfg.maintenance_margin_rate),
        ):
            continue

        px_norm = float(ex.price_to_precision(symbol, in_px))
        crossed = (side == "buy" and best_ask is not None and px_norm >= best_ask) or (
            side == "sell" and best_bid is not None and px_norm <= best_bid
        )
        if crossed:
            prev_px = crossed_entries.get(slot_key)
            if prev_px is not None and abs(float(prev_px) - px_norm) <= 1e-9:
                state["post_only_skips_deduped"] = int(state.get("post_only_skips_deduped", 0)) + 1
            else:
                crossed_entries[slot_key] = px_norm
                state["post_only_rejections"] = int(state.get("post_only_rejections", 0)) + 1
                events.append({"event": "post_only_entry_crossed", "action": "entry", "slot": i, "price": px_norm})
            continue

        crossed_entries.pop(slot_key, None)
        contracts = float(ex.amount_to_precision(symbol, qty_base / contract_size))
        if contracts <= 0:
            continue
        cid = f"sh110-in-{i}-{uuid.uuid4().hex[:12]}"
        params = {
            "postOnly": True,
            "marginMode": margin_mode,
            "leverage": int(cfg.leverage),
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
                "recorded_fee_usdt": 0.0,
                "created_ts_ms": int(_utc_now().timestamp() * 1000),
            }
            reserved += order_notional
            state["orders_submitted"] = int(state.get("orders_submitted", 0)) + 1
            events.append({"event": "order_placed", "okey": okey, "side": side, "contracts": contracts, "price": px_norm, "order_id": order["id"]})
        except Exception as exc:
            if not _is_post_only_reject(exc):
                raise
            if crossed_entries.get(slot_key) != px_norm:
                crossed_entries[slot_key] = px_norm
                state["post_only_rejections"] = int(state.get("post_only_rejections", 0)) + 1
                events.append({"event": "order_rejected", "okey": okey, "error": str(exc)})
            else:
                state["post_only_skips_deduped"] = int(state.get("post_only_skips_deduped", 0)) + 1


def run_live_cycle(
    ex: ccxt.kucoinfutures,
    symbol: str = "SOL/USDT:USDT",
    state_path: Path = STATE_PATH,
    events_path: Path = EVENTS_PATH,
    margin_mode: Optional[str] = None,
    mode: str = "fixed",
) -> Dict[str, Any]:
    now_utc = _utc_now()
    cfg = MODE_CONFIGS.get(mode, SHADOW_H_V1_10_FIXED_CFG)
    contract_size, min_contracts, min_order_notional = _extract_market_constraints(ex, symbol, cfg)
    mm = margin_mode or _detect_margin_mode(ex, symbol)

    bal = ex.fetch_balance()
    usdt_bal = bal.get("USDT") or {}
    equity_now = float(usdt_bal.get("total") or usdt_bal.get("free") or 0.0)

    state = load_live_state(state_path=state_path, symbol=symbol, capital_initial=equity_now, mode=mode)
    state["version"] = VERSION_TAG
    state["strategy_tag"] = STRATEGY_TAG
    state["shadow_id"] = SHADOW_ID
    state["mode"] = mode
    state["equity_now"] = round(equity_now, 6)
    state["peak_equity"] = round(max(float(state.get("peak_equity") or equity_now), equity_now), 6)
    peak = float(state["peak_equity"])
    dd_pct = ((equity_now - peak) / peak * 100.0) if peak > 0 else 0.0
    state["max_drawdown_pct"] = round(min(float(state.get("max_drawdown_pct") or 0.0), dd_pct), 4)

    events: List[Dict[str, Any]] = []

    if KILL_PATH.exists():
        _emergency_flatten(ex, symbol, contract_size, mm, int(cfg.leverage), events, state=state)
        _clear_active_plan_state(state)
        state["active_dir"] = None
        state["circuit_breaker_tripped"] = True
        state["circuit_breaker_reason"] = "kill_switch_file"
        save_live_state(state, state_path)
        _append_event({"event": "kill_switch_triggered", "sub_events": events}, events_path)
        return {"status": "KILLED", "equity": equity_now}

    if abs(dd_pct) >= CIRCUIT_BREAKER_DD_PCT:
        _emergency_flatten(ex, symbol, contract_size, mm, int(cfg.leverage), events, state=state)
        _clear_active_plan_state(state)
        state["active_dir"] = None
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
            _emergency_flatten(ex, symbol, contract_size, mm, int(cfg.leverage), events, state=state)
            _clear_active_plan_state(state)
            state["stop_outs"] = int(state.get("stop_outs", 0)) + 1
            state["cooldown_remaining"] = int(cfg.cooldown_bars)
            events.append({"event": "hard_stop_triggered", "mark_price": mark_px, "cooldown_bars": cfg.cooldown_bars})

    # 3. Evaluate closed 15m candle + D0 4h direction (60d window for stable EMA 200)
    df_15m = _closed_candles(_fetch_ohlcv_paginated(ex, symbol, "15m", days=2), 15, now_utc)
    df_4h = _closed_candles(_fetch_ohlcv_paginated(ex, symbol, "4h", days=60), 240, now_utc)

    if not df_15m.empty and not df_4h.empty:
        latest_15m_ts = str(df_15m["timestamp"].iloc[-1])
        is_new_15m = latest_15m_ts != state.get("last_candle_eval_ts")
        if is_new_15m:
            state["last_candle_eval_ts"] = latest_15m_ts
            if int(state.get("cooldown_remaining") or 0) > 0:
                state["cooldown_remaining"] = int(state.get("cooldown_remaining") or 0) - 1

            dir_series = compute_ema_direction_v2(df_4h, **D0_SPEC)
            target_dir = dir_series.iloc[-1] if not dir_series.empty else None
            if pd.isna(target_dir):
                target_dir = None

            if state.get("active_plan") is not None and target_dir in ("LONG", "SHORT") and target_dir != state.get("active_dir"):
                if state.get("open_slots"):
                    if not state.get("draining"):
                        state["draining"] = True
                        state["crossed_entry_slots"] = {}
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
                    _clear_active_plan_state(state)
                    state["active_dir"] = target_dir

            if state.get("draining") and not state.get("open_slots"):
                try:
                    ex.cancel_all_orders(symbol)
                except Exception:
                    pass
                _clear_active_plan_state(state)
                if target_dir in ("LONG", "SHORT"):
                    state["active_dir"] = target_dir
                events.append({"event": "drain_completed"})

            if state.get("active_plan") is None and int(state.get("cooldown_remaining") or 0) == 0 and target_dir in ("LONG", "SHORT"):
                atr_14 = _calc_atr14(df_15m)
                plan_cfg = replace(cfg, contract_size=contract_size, min_contracts=min_contracts, min_order_notional_usdt=min_order_notional)
                new_plan = _build_fast_grid_plan(mid=mark_px, atr=atr_14, curr_eq=equity_now, config=plan_cfg)
                if new_plan is not None:
                    state["active_dir"] = target_dir
                    state["active_plan"] = new_plan
                    state["draining"] = False
                    state["crossed_entry_slots"] = {}
                    state["crossed_exit_slots"] = {}
                    events.append({
                        "event": "grid_planned",
                        "dir": target_dir,
                        "lower": new_plan["lower_price"],
                        "upper": new_plan["upper_price"],
                        "levels": new_plan["num_levels"],
                        "notional_per_slot": new_plan["notional_per_grid_usdt"],
                    })

    # 4. Sync passive postOnly orders on KuCoin
    _sync_live_orders(
        ex,
        state,
        symbol,
        cfg,
        contract_size,
        min_contracts,
        min_order_notional,
        mm,
        best_bid,
        best_ask,
        mark_px,
        events,
    )

    # 5. Track unrealized PnL and exchange position drift
    active_dir_now = state.get("active_dir")
    slots_map = state.get("open_slots", {})
    upnl = 0.0
    local_qty = 0.0
    for pos in slots_map.values():
        q = float(pos["qty"])
        ep = float(pos["entry_price"])
        local_qty += q
        if active_dir_now == "LONG":
            upnl += (mark_px - ep) * q
        elif active_dir_now == "SHORT":
            upnl += (ep - mark_px) * q
    state["unrealized_pnl_usdt"] = round(upnl, 6)

    try:
        ex_dir, ex_qty = _get_real_position(ex, symbol, contract_size)
        state["exchange_position_qty"] = round(ex_qty, 8)
        drift = round(ex_qty - local_qty, 8)
        state["position_drift_qty"] = drift
        if abs(drift) > contract_size * 0.5 or (ex_qty > 0 and active_dir_now and ex_dir != active_dir_now):
            events.append({"event": "position_drift_detected", "local_qty": local_qty, "exchange_qty": ex_qty, "exchange_dir": ex_dir, "local_dir": active_dir_now})
    except Exception:
        pass

    state["consecutive_errors"] = 0
    save_live_state(state, state_path)
    if events:
        _append_event({"event": "cycle_events", "equity": equity_now, "mark_price": mark_px, "sub_events": events}, events_path)

    return {
        "status": "OK",
        "version": VERSION_TAG,
        "shadow_id": SHADOW_ID,
        "equity": equity_now,
        "mark_price": mark_px,
        "active_dir": state.get("active_dir"),
        "draining": state.get("draining"),
        "open_slots": len(state.get("open_slots", {})),
        "pending_orders": len(state.get("pending_orders", {})),
        "completed_cycles": state.get("completed_cycles", 0),
        "stop_outs": state.get("stop_outs", 0),
        "post_only_rejections": state.get("post_only_rejections", 0),
        "tp_reprice_count": state.get("tp_reprice_count", 0),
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
    parser = argparse.ArgumentParser(description="Live KuCoin Futures Runner for Shadow H V1.10.")
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--mode", choices=("fixed", "dyncap8"), default="fixed")
    parser.add_argument("--interval", type=int, default=30)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--status", action="store_true")
    args = parser.parse_args()

    if args.status:
        st = load_live_state(STATE_PATH, symbol=args.symbol, mode=args.mode)
        print(json.dumps(st, indent=2))
        return

    if not _acquire_lock():
        print("Another grid_live_runner_v1_10 instance is already running.", file=sys.stderr)
        sys.exit(1)

    running = True

    def _on_signal(_signum: int, _frame: Any) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _on_signal)
    signal.signal(signal.SIGINT, _on_signal)

    cfg = MODE_CONFIGS.get(args.mode, SHADOW_H_V1_10_FIXED_CFG)
    try:
        ex = _create_kucoin_client()
        mm = _detect_margin_mode(ex, args.symbol)
        _ensure_leverage(ex, args.symbol, int(cfg.leverage))
        _append_event({"event": "live_runner_started", "symbol": args.symbol, "margin_mode": mm, "leverage": cfg.leverage, "mode": args.mode})

        while running:
            try:
                res = run_live_cycle(ex, symbol=args.symbol, margin_mode=mm, mode=args.mode)
                print(f"[{_utc_now().strftime('%H:%M:%S')}] {res}", flush=True)
                if res.get("status") in ("KILLED", "TRIPPED_DD", "HALTED"):
                    break
            except Exception as exc:
                st = load_live_state(STATE_PATH, symbol=args.symbol, mode=args.mode)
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
