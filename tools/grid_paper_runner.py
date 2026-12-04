"""Phase 14 Comparative Forward Paper Trading Runner (11 Shadows, WS+REST Engine, Post-Only, Queue Models & Ops Protections)."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
GE_DIR = ROOT_DIR / "backtests" / "grid_expert"
for _p in (str(ROOT_DIR), str(GE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine import GridBacktestConfig, _build_fast_grid_plan, _quantize_qty, compute_ema_direction_v2
from tools.grid_queue_models import CounterfactualShadowTracker
from tools.kucoin_ws_engine import KuCoinFuturesWSEngine
from tools.market import fetch_ohlcv_df, fetch_ohlcv_paginated, fetch_ticker, get_exchange

STATE_PATH = ROOT_DIR / "data" / "grid_paper_shadows_state.json"
EVENTS_PATH = ROOT_DIR / "logs" / "grid_paper_shadows.jsonl"
LOCK_PATH = ROOT_DIR / "data" / "grid_paper.lock"
KILL_PATH = ROOT_DIR / "data" / "grid_paper.kill"
WS_CURSOR_PATH = ROOT_DIR / "data" / "grid_ws_cursor.json"
SHADOWS_V13_CONFIG_PATH = GE_DIR / "configs" / "shadows_v13.json"
SHADOWS_V14_CONFIG_PATH = GE_DIR / "configs" / "shadows_v14.json"

MAX_LOG_BYTES = 10 * 1024 * 1024
MAX_LOG_BACKUPS = 5
STALE_DATA_MAX_SEC = 90.0
CIRCUIT_BREAKER_DD_PCT = 25.0
CIRCUIT_BREAKER_ERR_LIMIT = 10

DEFAULT_DIR_SPECS: Dict[str, Dict[str, Any]] = {
    "D0": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0005, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D1": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0005, "slope_lookback": 3, "confirm_bars": 4, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D2": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0010, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D3": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0010, "slope_lookback": 3, "confirm_bars": 4, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
}

_BASE_L10_CFG = GridBacktestConfig(
    range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10,
    stop_mode="atr_2.0", progressive_cooldown=True, cooldown_bars=4,
)
_DYN_BASE_CFG = GridBacktestConfig(
    range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=20,
    stop_mode="atr_2.0", progressive_cooldown=True, dynamic_levels=True,
    margin_reserve_pct=0.10, min_econ_notional_usdt=15.0,
)

SHADOW_DEFS: List[Tuple[str, str, str, str, Optional[GridBacktestConfig]]] = [
    ("shadow_a_base", "Shadow A: EMA Base L20", "D0", "grid", GridBacktestConfig(range_atr_mult=4.0, step_atr_mult=0.6, max_levels=20, stop_mode="original")),
    ("shadow_b_l20", "Shadow B: Consolidated L20", "D0", "grid", GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=20, stop_mode="atr_2.0", progressive_cooldown=True)),
    ("shadow_b2_l10", "Shadow B2: Consolidated L10", "D0", "grid", _BASE_L10_CFG),
    ("shadow_c_ema_nogrid", "Shadow C: EMA 200 4h No-Grid 3x", "D0", "directional_3x", None),
    ("shadow_d_dynamic", "Shadow D: Dynamic Grid Levels", "D0", "grid", _DYN_BASE_CFG),
    ("shadow_e1_d1_l10", "Shadow E1: L10 + D1 (4b/0.05%)", "D1", "grid", _BASE_L10_CFG),
    ("shadow_e2_d2_l10", "Shadow E2: L10 + D2 (2b/0.10%)", "D2", "grid", _BASE_L10_CFG),
    ("shadow_e3_d3_l10", "Shadow E3: L10 + D3 (4b/0.10%)", "D3", "grid", _BASE_L10_CFG),
    ("shadow_f_dyn_cap8", "Shadow F: Dynamic Cap 8", "D0", "grid", replace(_DYN_BASE_CFG, dynamic_cap_levels=8)),
    ("shadow_g_dyn_cap8_fixed8", "Shadow G: Dynamic Cap 8 + Fixed_8", "D0", "grid", replace(_DYN_BASE_CFG, dynamic_cap_levels=8, progressive_cooldown=False, cooldown_bars=8)),
    ("shadow_h_l10_fixed8", "Shadow H: L10 + Fixed_8", "D0", "grid", replace(_BASE_L10_CFG, progressive_cooldown=False, cooldown_bars=8)),
]

SHADOW_CONFIGS: Dict[str, GridBacktestConfig] = {k: cfg for k, _, _, _, cfg in SHADOW_DEFS if cfg is not None}
PROFILE_MAP: Dict[str, str] = {
    "STANDARD": "shadow_b2_l10",
    "ADAPTIVE": "shadow_f_dyn_cap8",
    "STANDARD_FIXED": "shadow_h_l10_fixed8",
    "DIRECTIONAL": "shadow_e2_d2_l10",
}
_MARKOUT_HORIZONS_MS: Tuple[Tuple[str, int], ...] = (
    ("1m", 60_000),
    ("5m", 300_000),
    ("15m", 900_000),
    ("60m", 3_600_000),
)
_PURPOSE_KEYS = (
    "grid_initialization",
    "slot_entry",
    "take_profit",
    "hard_stop",
    "drain",
    "recenter",
    "inversion",
    "position_close",
)


def _empty_purposes() -> Dict[str, Dict[str, int]]:
    return {k: {"maker": 0, "taker": 0} for k in _PURPOSE_KEYS}


def _load_frozen_hashes() -> Dict[str, str]:
    for path in (SHADOWS_V14_CONFIG_PATH, SHADOWS_V13_CONFIG_PATH):
        if path.exists():
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
                return {v["shadow_key"]: v["shadow_hash_sha256_16"] for v in doc.get("shadows", {}).values()}
            except Exception:
                pass
    return {}


def _rotate_log_if_needed(events_path: Path) -> None:
    if not events_path.exists():
        return
    try:
        if events_path.stat().st_size <= MAX_LOG_BYTES:
            return
        for idx in range(MAX_LOG_BACKUPS, 0, -1):
            src = events_path.with_name(f"{events_path.name}.{idx}")
            dst = events_path.with_name(f"{events_path.name}.{idx + 1}")
            if idx == MAX_LOG_BACKUPS and src.exists():
                src.unlink()
            elif src.exists():
                src.replace(dst)
        events_path.replace(events_path.with_name(f"{events_path.name}.1"))
    except Exception:
        pass


def _append_event(record: Dict[str, Any], events_path: Path = EVENTS_PATH) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    _rotate_log_if_needed(events_path)
    payload = {"ts_utc": datetime.now(timezone.utc).isoformat(), **record}
    with events_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")


def _default_shadow(
    name: str,
    capital: float,
    dir_id: str,
    cfg_hash: str = "",
    started_at_utc: Optional[str] = None,
    cohort: str = "v14.0.0",
) -> Dict[str, Any]:
    now_iso = started_at_utc or datetime.now(timezone.utc).isoformat()
    return {
        "name": name,
        "dir_id": dir_id,
        "config_hash": cfg_hash,
        "started_at_utc": now_iso,
        "execution_cohort": cohort,
        "capital_initial": capital,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "equity_mtm": capital,
        "peak_equity_mtm": capital,
        "max_drawdown_pct": 0.0,
        "fees_paid": 0.0,
        "funding_net": 0.0,
        "active_dir": None,
        "last_grid_dir": None,
        "draining": False,
        "active_plan": None,
        "open_slots": {},
        "pending_orders": {},
        "completed_cycles": 0,
        "stop_outs": 0,
        "liquidations": 0,
        "inversions": 0,
        "recenters": 0,
        "orders_submitted": 0,
        "orders_canceled": 0,
        "post_only_rejections": 0,
        "orders_filled_trade": 0,
        "orders_filled_candle": 0,
        "maker_fills": 0,
        "taker_fills": 0,
        "partial_fills": 0,
        "fills_by_purpose": _empty_purposes(),
        "entries_blocked_risk": 0,
        "entries_blocked_exec_quality": 0,
        "pending_markouts": [],
        "markout_history": {"1m": [], "5m": [], "15m": [], "60m": []},
        "fill_latencies_ms": [],
        "processed_client_order_ids": [],
        "circuit_breaker_tripped": False,
        "circuit_breaker_reason": None,
        "last_candle_eval_ts": None,
        "counterfactual_models": {},
    }


def _ensure_shadow_fields(sh: Dict[str, Any], label: str, dir_id: str, cfg_hash: str, default_start: str) -> None:
    sh.setdefault("name", label)
    sh.setdefault("dir_id", dir_id)
    sh["config_hash"] = cfg_hash
    sh.setdefault("started_at_utc", default_start)
    sh.setdefault("execution_cohort", "v13.4.0+v14.0.0")
    sh.setdefault("peak_equity_mtm", max(float(sh.get("capital_initial", 100.0)), float(sh.get("equity_mtm", 100.0))))
    sh.setdefault("max_drawdown_pct", 0.0)
    sh.setdefault("funding_net", 0.0)
    sh.setdefault("last_grid_dir", sh.get("active_dir"))
    sh.setdefault("liquidations", 0)
    sh.setdefault("inversions", 0)
    sh.setdefault("recenters", 0)
    for k_num in (
        "orders_submitted", "orders_canceled", "post_only_rejections",
        "orders_filled_trade", "orders_filled_candle", "maker_fills", "taker_fills", "partial_fills",
    ):
        sh.setdefault(k_num, 0)
    sh.setdefault("pending_orders", {})
    sh.setdefault("last_candle_eval_ts", None)
    sh.setdefault("fill_latencies_ms", [])
    sh.setdefault("processed_client_order_ids", [])
    sh.setdefault("circuit_breaker_tripped", False)
    sh.setdefault("circuit_breaker_reason", None)
    sh.setdefault("entries_blocked_risk", 0)
    sh.setdefault("entries_blocked_exec_quality", 0)
    sh.setdefault("pending_markouts", [])
    mh = sh.setdefault("markout_history", {"1m": [], "5m": [], "15m": [], "60m": []})
    for hk, _ in _MARKOUT_HORIZONS_MS:
        mh.setdefault(hk, [])
    sh.setdefault("counterfactual_models", {})
    fbp = sh.setdefault("fills_by_purpose", _empty_purposes())
    for pk in _PURPOSE_KEYS:
        fbp.setdefault(pk, {"maker": 0, "taker": 0})


def load_paper_state(state_path: Path = STATE_PATH, capital_usdt: float = 100.0, reset: bool = False) -> Dict[str, Any]:
    """Load persisted multi-Shadow state or initialize/upgrade cleanly without losing v13 history."""
    hashes = _load_frozen_hashes()
    now_iso = datetime.now(timezone.utc).isoformat()

    if not reset and state_path.exists():
        try:
            data = json.loads(state_path.read_text(encoding="utf-8"))
            if "shadows" in data:
                # Snapshot previous cohort metrics before upgrading to v15.0.0 (never resetting start clock)
                prev_ver = str(data.get("version", ""))
                if prev_ver != "15.0.0":
                    snap_key = f"cohort_{prev_ver.replace('.', '_') or 'legacy'}_snapshot"
                    if snap_key not in data:
                        data[snap_key] = {
                            "archived_at_utc": now_iso,
                            "previous_version": prev_ver,
                            "observation_cycles": data.get("observation_cycles", 0),
                            "shadows": {
                                sk: {
                                    "equity_mtm": sv.get("equity_mtm"),
                                    "maker_fills": sv.get("maker_fills", 0),
                                    "taker_fills": sv.get("taker_fills", 0),
                                    "orders_filled_trade": sv.get("orders_filled_trade", 0),
                                }
                                for sk, sv in data["shadows"].items()
                            },
                        }
                data["version"] = "15.0.0"
                data["execution_model_version"] = "15.0.0"
                base_start = data.get("actual_start_utc", now_iso)

                for key, label, dir_id, _, cfg in SHADOW_DEFS:
                    cfg_hash = hashes.get(key) or (cfg.config_hash() if cfg else "directional_3x")
                    if key not in data["shadows"]:
                        data["shadows"][key] = _default_shadow(label, capital_usdt, dir_id, cfg_hash, started_at_utc=now_iso, cohort="v15.0.0")
                    else:
                        _ensure_shadow_fields(data["shadows"][key], label, dir_id, cfg_hash, base_start)

                data.setdefault("last_trade_ts_ms", 0)
                data.setdefault("seen_trade_ids", [])
                data.setdefault("consecutive_errors", 0)
                data.setdefault("circuit_breaker_active", False)
                data.setdefault("last_funding_bucket", None)
                data.setdefault("integrity_incidents", [])
                data.setdefault("ws_telemetry", {})
                data.setdefault("queue_position_limitation", "Public market data only; exact limit-book FIFO queue position unavailable.")
                return data
        except Exception:
            pass

    shadows = {}
    for key, label, dir_id, _, cfg in SHADOW_DEFS:
        cfg_hash = hashes.get(key) or (cfg.config_hash() if cfg else "directional_3x")
        shadows[key] = _default_shadow(label, capital_usdt, dir_id, cfg_hash, started_at_utc=now_iso, cohort="v14.0.0")

    return {
        "version": "14.0.0",
        "execution_model_version": "14.0.0",
        "symbol": "SOL/USDT:USDT",
        "exchange": "kucoinfutures",
        "capital_initial": capital_usdt,
        "actual_start_utc": now_iso,
        "observation_cycles": 0,
        "heartbeat_utc": None,
        "last_updated_utc": None,
        "last_trade_ts_ms": 0,
        "seen_trade_ids": [],
        "consecutive_errors": 0,
        "circuit_breaker_active": False,
        "last_funding_bucket": None,
        "ws_telemetry": {},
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


def _record_fill_purpose(sh: Dict[str, Any], purpose: str, is_maker: bool) -> None:
    fbp = sh.setdefault("fills_by_purpose", _empty_purposes())
    bucket = fbp.setdefault(purpose, {"maker": 0, "taker": 0})
    bucket["maker" if is_maker else "taker"] += 1


def _sync_pending_orders(
    sh: Dict[str, Any],
    cfg: GridBacktestConfig,
    now_ts_ms: int,
    best_bid: Optional[float],
    best_ask: Optional[float],
    events: List[Dict[str, Any]],
    *,
    post_only: bool = True,
    just_opened: bool = False,
    mark_px: Optional[float] = None,
    book_consistent: bool = True,
    allow_new_entries: bool = True,
) -> None:
    """Maintain pending passive limit orders with post-only policy, potential-exposure risk limits, and idempotent IDs."""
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
    plan_tag = f"{active_dir}_{plan.get('lower_price')}_{plan.get('upper_price')}"

    # Exit limit orders (TP or drain)
    for key, pos in slots_map.items():
        idx = int(key)
        okey = f"out_{idx}"
        exit_px = float(levels[idx + 1]) if active_dir == "LONG" else float(levels[idx])
        side = "sell" if active_dir == "LONG" else "buy"
        crossed = bool(
            (side == "sell" and best_bid is not None and exit_px <= best_bid)
            or (side == "buy" and best_ask is not None and exit_px >= best_ask)
        )
        if okey not in pending:
            if post_only and crossed:
                sh["post_only_rejections"] = int(sh.get("post_only_rejections", 0)) + 1
                events.append({"shadow": sh["name"], "event": "post_only_rejected", "action": "exit", "slot": idx, "price": exit_px})
                continue
            desired_keys.add(okey)
            purpose = "drain" if sh.get("draining", False) else "take_profit"
            cid = f"{sh['dir_id']}_{plan_tag}_{okey}_{pos.get('entry_ts_ms', now_ts_ms)}"
            pending[okey] = {
                "order_id": okey,
                "client_order_id": cid,
                "action": "exit",
                "purpose": purpose,
                "slot": idx,
                "side": side,
                "price": exit_px,
                "qty": float(pos["qty"]),
                "filled_qty": 0.0,
                "created_ts_ms": int(pos.get("entry_ts_ms", now_ts_ms)),
                "crossed_on_submit": crossed,
            }
            sh["orders_submitted"] = int(sh.get("orders_submitted", 0)) + 1
        else:
            desired_keys.add(okey)

    # Entry limit orders when not draining, circuit breaker not tripped, and book/execution quality OK
    if not sh.get("draining", False) and not sh.get("circuit_breaker_tripped", False):
        if not book_consistent or not allow_new_entries:
            sh["entries_blocked_exec_quality"] = int(sh.get("entries_blocked_exec_quality", 0)) + 1
            for old_k in list(pending.keys()):
                if old_k not in desired_keys:
                    pending.pop(old_k, None)
                    sh["orders_canceled"] = int(sh.get("orders_canceled", 0)) + 1
            return

        ref_mid = float(mark_px) if (mark_px and mark_px > 0) else float(levels[len(levels) // 2])
        cur_open_notional = sum(float(p["qty"]) for p in slots_map.values()) * ref_mid
        cur_pending_entry_notional = sum(
            max(0.0, float(o["qty"]) - float(o.get("filled_qty", 0.0))) * float(o["price"])
            for o in pending.values()
            if o.get("action") == "entry"
        )
        eq_now = max(0.0, float(sh["equity_mtm"]))
        max_notional = min(eq_now * cfg.leverage, eq_now * cfg.leverage * 0.85)
        reserved_pot_notional = cur_open_notional + cur_pending_entry_notional

        for i in range(len(levels) - 1):
            key = str(i)
            if key in slots_map:
                continue
            okey = f"in_{i}"
            in_px = float(levels[i]) if active_dir == "LONG" else float(levels[i + 1])
            side = "buy" if active_dir == "LONG" else "sell"
            qty = _quantize_qty(notional_slot, in_px, cfg.contract_size, cfg.min_contracts, cfg.min_order_notional_usdt)
            if qty <= 0.0:
                continue
            crossed = bool(
                (side == "buy" and best_ask is not None and in_px >= best_ask)
                or (side == "sell" and best_bid is not None and in_px <= best_bid)
            )
            if okey not in pending:
                if post_only and crossed:
                    sh["post_only_rejections"] = int(sh.get("post_only_rejections", 0)) + 1
                    events.append({
                        "shadow": sh["name"],
                        "event": "post_only_rejected",
                        "action": "grid_initialization" if just_opened else "slot_entry",
                        "slot": i,
                        "price": in_px,
                    })
                    continue
                new_pot = reserved_pot_notional + (qty * in_px)
                liq_dist = (eq_now - new_pot * cfg.maintenance_margin_rate) / max(1e-9, new_pot) if new_pot > 0 else 1.0
                if new_pot > max_notional or liq_dist < 0.15:
                    sh["entries_blocked_risk"] = int(sh.get("entries_blocked_risk", 0)) + 1
                    continue
                reserved_pot_notional = new_pot
                desired_keys.add(okey)
                cid = f"{sh['dir_id']}_{plan_tag}_{okey}_{now_ts_ms}"
                pending[okey] = {
                    "order_id": okey,
                    "client_order_id": cid,
                    "action": "entry",
                    "purpose": "grid_initialization" if just_opened else "slot_entry",
                    "slot": i,
                    "side": side,
                    "price": in_px,
                    "qty": qty,
                    "filled_qty": 0.0,
                    "created_ts_ms": now_ts_ms,
                    "crossed_on_submit": crossed,
                }
                sh["orders_submitted"] = int(sh.get("orders_submitted", 0)) + 1
            else:
                desired_keys.add(okey)

    for old_k in list(pending.keys()):
        if old_k not in desired_keys:
            pending.pop(old_k, None)
            sh["orders_canceled"] = int(sh.get("orders_canceled", 0)) + 1


_QUEUE_TRACKER = CounterfactualShadowTracker(adverse_mult=1.5)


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
    bids_book: Optional[Dict[float, float]] = None,
    asks_book: Optional[Dict[float, float]] = None,
    post_only: bool = True,
    eval_queue_models: bool = True,
    book_consistent: bool = True,
    allow_new_entries: bool = True,
) -> None:
    """
    Causal execution-fidelity lifecycle for a single grid shadow:
    - Enforces simulated post-only policy on passive grid orders (`post_only=True`).
    - Tags fills by order purpose (`grid_initialization`, `slot_entry`, `take_profit`, `hard_stop`, `drain`, `position_close`).
    - Evaluates 4 isolated counterfactual queue models when `trades` is provided.
    """
    tick_ms = int(now_ts_ms if now_ts_ms is not None else time.time() * 1000)
    plan = sh.get("active_plan")
    active_dir = sh.get("active_dir")
    slots_map: Dict[str, Dict[str, Any]] = sh.setdefault("open_slots", {})
    hard_stop_triggered = False
    hard_stop_px: Optional[float] = None

    # Enforce minimum solvency / margin check
    if float(sh.get("equity_mtm", 0.0)) <= cfg.min_order_notional_usdt / max(1e-6, cfg.leverage):
        sh["circuit_breaker_tripped"] = True
        sh["circuit_breaker_reason"] = "insufficient_margin_equity"

    if plan is not None and active_dir != desired_dir:
        sh["draining"] = True

    if plan is None and desired_dir in ("LONG", "SHORT") and not sh.get("circuit_breaker_tripped", False):
        new_plan = _build_fast_grid_plan(close, atr, sh["equity_mtm"], cfg)
        if new_plan is not None:
            prev_dir = sh.get("last_grid_dir")
            if prev_dir is not None and prev_dir != desired_dir:
                sh["inversions"] = int(sh.get("inversions", 0)) + 1
            elif prev_dir == desired_dir:
                sh["recenters"] = int(sh.get("recenters", 0)) + 1
            sh["last_grid_dir"] = desired_dir
            sh["active_plan"] = new_plan
            sh["active_dir"] = desired_dir
            sh["draining"] = False
            sh["open_slots"] = {}
            sh["pending_orders"] = {}
            _sync_pending_orders(
                sh, cfg, tick_ms, best_bid, best_ask, events,
                post_only=post_only, just_opened=True, mark_px=close,
                book_consistent=book_consistent, allow_new_entries=allow_new_entries,
            )
            events.append({"shadow": sh["name"], "event": "grid_opened", "dir": desired_dir, "levels": new_plan["num_levels"]})
        return

    if plan is not None and active_dir is not None:
        stop_low = float(plan["hard_stop_low"])
        stop_high = float(plan["hard_stop_high"])
        eff_low = min(low, close)
        eff_high = max(high, close)

        # Maintenance margin liquidation check
        open_qty = sum(float(p["qty"]) for p in slots_map.values())
        worst_px = eff_low if active_dir == "LONG" else eff_high
        unr_worst = sum(
            float(p["qty"]) * (worst_px - float(p["entry_price"]))
            if active_dir == "LONG"
            else float(p["qty"]) * (float(p["entry_price"]) - worst_px)
            for p in slots_map.values()
        )
        eq_worst = float(sh["capital_initial"]) + float(sh["realized_pnl"]) + unr_worst
        hit_liq = open_qty > 0.0 and eq_worst <= open_qty * worst_px * cfg.maintenance_margin_rate
        hit_stop = (active_dir == "LONG" and eff_low <= stop_low) or (active_dir == "SHORT" and eff_high >= stop_high)

        if hit_liq or hit_stop:
            exit_px = worst_px if hit_liq else (stop_low if active_dir == "LONG" else stop_high)
            hard_stop_triggered = True
            hard_stop_px = exit_px
            purpose = "position_close" if hit_liq else "hard_stop"
            for _, pos in list(slots_map.items()):
                qty = float(pos["qty"])
                epx = float(pos["entry_price"])
                gross = qty * (exit_px - epx) if active_dir == "LONG" else qty * (epx - exit_px)
                fee = qty * exit_px * cfg.taker_fee
                sh["realized_pnl"] += gross - fee
                sh["fees_paid"] += fee
                sh["taker_fills"] = int(sh.get("taker_fills", 0)) + 1
                sh["orders_filled_trade"] = int(sh.get("orders_filled_trade", 0)) + 1
                _record_fill_purpose(sh, purpose, is_maker=False)
            if hit_liq:
                sh["liquidations"] = int(sh.get("liquidations", 0)) + 1
                sh["realized_pnl"] = -float(sh["capital_initial"])
                sh["circuit_breaker_tripped"] = True
                sh["circuit_breaker_reason"] = "simulated_liquidation"
            else:
                sh["stop_outs"] = int(sh.get("stop_outs", 0)) + 1
            sh["open_slots"] = {}
            sh["pending_orders"] = {}
            sh["active_plan"] = None
            sh["active_dir"] = None
            sh["draining"] = False
            events.append({"shadow": sh["name"], "event": "liquidation" if hit_liq else "hard_stop", "price": exit_px, "purpose": purpose})
        else:
            levels = plan["levels"]
            notional_slot = float(plan["notional_per_grid_usdt"])

            if trades is None:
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
                            _record_fill_purpose(sh, "drain" if sh["draining"] else "take_profit", is_maker=True)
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
                            _record_fill_purpose(sh, "slot_entry", is_maker=True)
                            slots_map[key] = {"qty": qty, "entry_price": in_px, "entry_ts_ms": tick_ms}
                            events.append({"shadow": sh["name"], "event": "slot_filled", "slot": i, "price": in_px})
            else:
                _sync_pending_orders(
                    sh, cfg, tick_ms, best_bid, best_ask, events,
                    post_only=post_only, mark_px=close,
                    book_consistent=book_consistent, allow_new_entries=allow_new_entries,
                )
                pending = sh.setdefault("pending_orders", {})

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

                sorted_trades = sorted(trades, key=lambda t: (int(t.get("timestamp", 0)), str(t.get("id", ""))))
                # Single-consumption pool per trade within this shadow
                trade_rem = [
                    max(cfg.min_contracts * cfg.contract_size, float(tr.get("amount", 0.0)) * cfg.contract_size)
                    if float(tr.get("amount", 0.0)) > 0 else 1e9
                    for tr in sorted_trades
                ]

                for okey, order in list(pending.items()):
                    created_ms = int(order["created_ts_ms"])
                    opx = float(order["price"])
                    side = order["side"]
                    action = order["action"]
                    purpose = order.get("purpose", "slot_entry" if action == "entry" else "take_profit")
                    slot_key = str(order["slot"])
                    req_qty = float(order["qty"])

                    for t_idx, tr in enumerate(sorted_trades):
                        avail_qty = trade_rem[t_idx]
                        if avail_qty <= 1e-12:
                            continue
                        tr_ms = int(tr.get("timestamp", 0))
                        if tr_ms <= created_ms:
                            continue
                        tr_px = float(tr.get("price", 0.0))
                        crossed = (tr_px < opx) if side == "buy" else (tr_px > opx)
                        touched = abs(tr_px - opx) <= 1e-9
                        if not (crossed or touched):
                            continue

                        rem_qty = max(0.0, req_qty - float(order.get("filled_qty", 0.0)))
                        if rem_qty <= 1e-12:
                            break

                        fill_delta = min(rem_qty, avail_qty)
                        if fill_delta < cfg.min_contracts * cfg.contract_size - 1e-12:
                            continue
                        fill_contracts = int(fill_delta / cfg.contract_size + 1e-9)
                        if fill_contracts <= 0:
                            continue
                        fill_delta = min(rem_qty, round(fill_contracts * cfg.contract_size, 8))

                        trade_rem[t_idx] = max(0.0, avail_qty - fill_delta)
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
                        _record_fill_purpose(sh, purpose, is_maker=not is_taker)

                        lats = sh.setdefault("fill_latencies_ms", [])
                        lats.append(max(0, tr_ms - created_ms))
                        if len(lats) > 500:
                            sh["fill_latencies_ms"] = lats[-500:]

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
                                slots_map[slot_key] = {"qty": round(fill_delta, 8), "entry_price": fill_px, "entry_ts_ms": tr_ms, "mae_pct": 0.0, "mfe_pct": 0.0}
                            sh.setdefault("pending_markouts", []).append({"dir": active_dir, "price": fill_px, "entry_ts_ms": tr_ms, "done": []})
                            events.append({
                                "shadow": sh["name"], "event": "slot_filled_trade", "purpose": purpose,
                                "slot": order["slot"], "price": fill_px, "qty": round(fill_delta, 4),
                                "partial": is_partial, "maker": not is_taker,
                            })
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
                                events.append({
                                    "shadow": sh["name"], "event": "cycle_closed_trade", "purpose": purpose,
                                    "slot": order["slot"], "pnl": round(gross - fee, 4),
                                    "partial": is_partial, "maker": not is_taker,
                                })

                        if float(order["filled_qty"]) >= req_qty - 1e-9:
                            pending.pop(okey, None)
                            break

                _sync_pending_orders(
                    sh, cfg, tick_ms, best_bid, best_ask, events,
                    post_only=post_only, mark_px=close,
                    book_consistent=book_consistent, allow_new_entries=allow_new_entries,
                )

            if sh["draining"] and len(slots_map) == 0:
                sh["active_plan"] = None
                sh["active_dir"] = None
                sh["draining"] = False
                sh["pending_orders"] = {}
                events.append({"shadow": sh["name"], "event": "drain_completed"})

    if trades is not None and eval_queue_models:
        _QUEUE_TRACKER.sync_and_evaluate(
            sh,
            active_dir=sh.get("active_dir"),
            active_plan=sh.get("active_plan"),
            draining=bool(sh.get("draining", False)),
            trades=trades,
            now_ts_ms=tick_ms,
            mark_px=close,
            best_bid=best_bid,
            best_ask=best_ask,
            bids_book=bids_book,
            asks_book=asks_book,
            contract_size=cfg.contract_size,
            min_contracts=cfg.min_contracts,
            min_order_notional_usdt=cfg.min_order_notional_usdt,
            maker_fee=cfg.maker_fee,
            taker_fee=cfg.taker_fee,
            quantize_fn=_quantize_qty,
            hard_stop_triggered=hard_stop_triggered,
            hard_stop_px=hard_stop_px,
            suspend_depth_models=(not book_consistent),
        )

    # Update MAE / MFE per open slot & evaluate strictly causal elapsed markouts (1m, 5m, 15m, 60m)
    mh = sh.setdefault("markout_history", {hk: [] for hk, _ in _MARKOUT_HORIZONS_MS})
    rem_mo: List[Dict[str, Any]] = []
    for mo in sh.get("pending_markouts", []):
        done = set(mo.get("done", []))
        ep = float(mo["price"])
        ets = int(mo["entry_ts_ms"])
        for h_label, h_ms in _MARKOUT_HORIZONS_MS:
            if h_label not in done and tick_ms >= ets + h_ms and ep > 0 and close > 0:
                ret_pct = ((close - ep) / ep * 100.0) if mo["dir"] == "LONG" else ((ep - close) / ep * 100.0)
                hist = mh.setdefault(h_label, [])
                hist.append(round(ret_pct, 4))
                if len(hist) > 200:
                    mh[h_label] = hist[-200:]
                done.add(h_label)
        mo["done"] = list(done)
        if len(done) < len(_MARKOUT_HORIZONS_MS):
            rem_mo.append(mo)
    sh["pending_markouts"] = rem_mo[-200:]

    unr = 0.0
    if sh.get("active_dir") is not None:
        for pos in sh.get("open_slots", {}).values():
            qty, epx = float(pos["qty"]), float(pos["entry_price"])
            unr += qty * (close - epx) if sh["active_dir"] == "LONG" else qty * (epx - close)
            if epx > 0 and close > 0:
                slot_ret = ((close - epx) / epx * 100.0) if sh["active_dir"] == "LONG" else ((epx - close) / epx * 100.0)
                pos["mae_pct"] = round(min(float(pos.get("mae_pct", 0.0)), slot_ret), 4)
                pos["mfe_pct"] = round(max(float(pos.get("mfe_pct", 0.0)), slot_ret), 4)
    sh["unrealized_pnl"] = round(unr, 4)
    eq_mtm = round(max(0.0, float(sh["capital_initial"]) + float(sh["realized_pnl"]) + unr), 4)
    sh["equity_mtm"] = eq_mtm
    peak = max(float(sh.get("peak_equity_mtm", eq_mtm)), eq_mtm)
    sh["peak_equity_mtm"] = peak
    dd_pct = round(((eq_mtm - peak) / peak) * 100.0, 2) if peak > 0 else 0.0
    sh["max_drawdown_pct"] = min(float(sh.get("max_drawdown_pct", 0.0)), dd_pct)
    if abs(float(sh["max_drawdown_pct"])) >= CIRCUIT_BREAKER_DD_PCT and not sh.get("circuit_breaker_tripped"):
        sh["circuit_breaker_tripped"] = True
        sh["circuit_breaker_reason"] = f"drawdown_limit_{CIRCUIT_BREAKER_DD_PCT}pct"


def apply_funding_to_shadows(
    state: Dict[str, Any],
    funding_rate: Optional[float],
    mark_px: float,
    now_utc: datetime,
    events: List[Dict[str, Any]],
) -> None:
    """Apply 8h KuCoin Futures funding cashflow when crossing 00:00/08:00/16:00 UTC bucket."""
    if funding_rate is None or mark_px <= 0:
        return
    bucket = f"{now_utc.date()}_{(now_utc.hour // 8) * 8:02d}"
    if state.get("last_funding_bucket") is None:
        state["last_funding_bucket"] = bucket
        return
    if state["last_funding_bucket"] == bucket:
        return
    state["last_funding_bucket"] = bucket
    for sh in state["shadows"].values():
        adir = sh.get("active_dir")
        if adir not in ("LONG", "SHORT"):
            continue
        if "open_slots" in sh and sh["open_slots"]:
            qty = sum(float(p["qty"]) for p in sh["open_slots"].values())
        elif sh.get("active_plan") and "qty" in sh["active_plan"]:
            qty = float(sh["active_plan"]["qty"])
        else:
            qty = 0.0
        if qty <= 0.0:
            continue
        signed_notional = qty * mark_px * (1.0 if adir == "LONG" else -1.0)
        cash = -signed_notional * float(funding_rate)
        sh["realized_pnl"] = float(sh.get("realized_pnl", 0.0)) + cash
        sh["funding_net"] = round(float(sh.get("funding_net", 0.0)) + cash, 6)
        events.append({"shadow": sh["name"], "event": "funding_applied", "rate": funding_rate, "cash": round(cash, 5)})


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
    *,
    ws_engine: Optional[KuCoinFuturesWSEngine] = None,
    cached_4h_state: Optional[Dict[str, Any]] = None,
    shared_ex: Any = None,
) -> Dict[str, Any]:
    """Run one causal execution-fidelity paper cycle across all 11 Shadows."""
    t_cycle_start = time.perf_counter()
    now_utc = datetime.now(timezone.utc)
    now_ms = int(now_utc.timestamp() * 1000)

    state = load_paper_state(state_path=state_path, capital_usdt=capital_usdt)

    # Kill switch protection
    if KILL_PATH.exists():
        ev_kill: List[Dict[str, Any]] = []
        mark_k = float((state.get("market_snapshot") or {}).get("mark_price") or 0.0)
        for sh in state["shadows"].values():
            adir = sh.get("active_dir")
            if adir and sh.get("open_slots") and mark_k > 0:
                for pos in list(sh["open_slots"].values()):
                    q, epx = float(pos["qty"]), float(pos["entry_price"])
                    g = q * (mark_k - epx) if adir == "LONG" else q * (epx - mark_k)
                    f = q * mark_k * 0.0006
                    sh["realized_pnl"] += g - f
                    sh["fees_paid"] += f
                    sh["taker_fills"] = int(sh.get("taker_fills", 0)) + 1
                    _record_fill_purpose(sh, "position_close", is_maker=False)
                sh["open_slots"] = {}
                sh["pending_orders"] = {}
                sh["active_plan"] = None
                sh["active_dir"] = None
                sh["unrealized_pnl"] = 0.0
                sh["equity_mtm"] = round(sh["capital_initial"] + sh["realized_pnl"], 4)
            sh["circuit_breaker_tripped"] = True
            sh["circuit_breaker_reason"] = "kill_switch_file"
        state["circuit_breaker_active"] = True
        ev_kill.append({"event": "kill_switch_triggered"})
        _append_event({"event": "kill_switch_triggered", "sub_events": ev_kill}, events_path)
        save_paper_state(state, state_path=state_path)
        return {"status": "KILLED", "reason": "data/grid_paper.kill detected"}

    # Acquire market snapshot & candles (WS preferred, cached REST fallback)
    bids_book: Optional[Dict[float, float]] = None
    asks_book: Optional[Dict[float, float]] = None
    if ws_engine is not None:
        c4h_df = cached_4h_state.get("df") if cached_4h_state else None
        c4h_ts = cached_4h_state.get("ts", 0.0) if cached_4h_state else 0.0
        snap, df_15m_raw, df_4h_raw = ws_engine.get_snapshot_and_candles(
            last_4h_refresh_ts=c4h_ts, cached_4h_df=c4h_df
        )
        if cached_4h_state is not None and df_4h_raw is not None and not df_4h_raw.empty:
            latest_4h_ts = pd.to_datetime(df_4h_raw["timestamp"].iloc[-1], utc=True)
            if (now_utc - latest_4h_ts).total_seconds() <= (4 * 3600.0 + 1800.0):
                if c4h_df is None or (time.time() - c4h_ts) >= 600.0 or len(df_4h_raw) > len(c4h_df):
                    cached_4h_state["df"] = df_4h_raw
                    cached_4h_state["ts"] = time.time()
        raw_trades = snap["trades"]
        best_bid = float(snap["best_bid"])
        best_ask = float(snap["best_ask"])
        spread_pct = float(snap["spread_pct"])
        mark_px = float(snap["mark_price"])
        funding_rate = snap.get("funding_rate")
        bids_book = snap.get("bids_book")
        asks_book = snap.get("asks_book")
        network_rtt_ms = snap.get("network_rtt_ms")
        event_recv_delay_ms = snap.get("event_recv_delay_ms")
        rest_fetch_ms = float(snap.get("rest_fetch_ms", 0.0))
        data_source = snap["source"]
        ws_stale = bool(snap.get("ws_stale", False))
        book_consistent = bool(snap.get("book_consistent", True)) if data_source == "websocket" else True
        state["ws_telemetry"] = {
            "ws_connected": snap.get("ws_connected"),
            "ws_stale": ws_stale,
            "book_consistent": book_consistent,
            "trades_received_total": snap.get("trades_received_total", 0),
            "events_dropped_total": snap.get("events_dropped_total", 0),
            "reconnect_count": snap.get("reconnect_count", 0),
            "initial_snapshots_total": snap.get("initial_snapshots_total", 0),
            "l2_real_gaps_total": snap.get("l2_real_gaps_total", 0),
            "l2_preventive_resyncs_total": snap.get("l2_preventive_resyncs_total", 0),
            "l2_book_resets_total": snap.get("l2_book_resets_total", 0),
            "duplicate_events_total": snap.get("duplicate_events_total", 0),
            "out_of_order_events_total": snap.get("out_of_order_events_total", 0),
            "delayed_events_total": snap.get("delayed_events_total", 0),
            "data_gaps_count": snap.get("data_gaps_count", 0),
        }
    else:
        t_rest0 = time.perf_counter()
        ex = shared_ex if shared_ex is not None else get_exchange("kucoinfutures")
        ticker = ex.fetch_ticker(symbol)
        ob = ex.fetch_order_book(symbol, limit=20)
        raw_trades = ex.fetch_trades(symbol, limit=100)
        best_bid = float(ob["bids"][0][0]) if ob.get("bids") else float(ticker["bid"] or ticker["last"])
        best_ask = float(ob["asks"][0][0]) if ob.get("asks") else float(ticker["ask"] or ticker["last"])
        bids_book = {float(p): float(q) for p, q in ob.get("bids", [])}
        asks_book = {float(p): float(q) for p, q in ob.get("asks", [])}
        spread_pct = ((best_ask - best_bid) / best_bid) * 100.0 if best_bid > 0 else 0.0
        mark_px = float(ticker["last"])
        funding_rate = None
        rows_15m = ex.fetch_ohlcv(symbol, timeframe="15m", limit=200)
        df_15m_raw = _ohlcv_rows_to_df(rows_15m)
        if cached_4h_state is not None and cached_4h_state.get("df") is not None and (time.time() - cached_4h_state.get("ts", 0.0)) < 600.0:
            df_4h_raw = cached_4h_state["df"]
        else:
            df_4h_raw = fetch_ohlcv_paginated(symbol=symbol, timeframe="4h", days=45, exchange_id="kucoinfutures")
            if cached_4h_state is not None:
                cached_4h_state["df"] = df_4h_raw
                cached_4h_state["ts"] = time.time()
        rest_fetch_ms = round((time.perf_counter() - t_rest0) * 1000.0, 1)
        network_rtt_ms = None
        event_recv_delay_ms = None
        data_source = "rest_single_client"
        ws_stale = False
        book_consistent = bool(best_bid > 0 and best_ask > best_bid)

    t_proc0 = time.perf_counter()

    # Stale data, book inconsistency & execution quality guards (AS5) — per-timeframe validation
    if df_15m_raw is None or df_15m_raw.empty:
        candle_age_sec = 1e9
        stale_15m = True
    else:
        last_15m_ts = pd.to_datetime(df_15m_raw["timestamp"].iloc[-1], utc=True)
        candle_age_sec = (now_utc - last_15m_ts).total_seconds()
        stale_15m = candle_age_sec > 1800.0

    if df_4h_raw is None or df_4h_raw.empty:
        age_4h_sec = 1e9
        stale_4h = True
    else:
        last_4h_ts = pd.to_datetime(df_4h_raw["timestamp"].iloc[-1], utc=True)
        age_4h_sec = (now_utc - last_4h_ts).total_seconds()
        stale_4h = age_4h_sec > (4 * 3600.0 + 1800.0)

    inconsistent_data = (best_bid <= 0 or best_ask <= best_bid or mark_px <= 0)
    stale_blocked = (data_source == "websocket" and ws_stale) or stale_15m or stale_4h or inconsistent_data

    df_15m = _closed_candles(df_15m_raw, 15, now_utc)
    df_4h = _closed_candles(df_4h_raw, 240, now_utc)
    has_4h_ema_history = len(df_4h) >= 200
    allow_new_entries = bool((not stale_blocked) and has_4h_ema_history and book_consistent and rest_fetch_ms <= 8000.0)
    last_bar = df_15m.iloc[-1]
    candle_ts = str(last_bar["timestamp"])
    low, high = float(last_bar["low"]), float(last_bar["high"])
    atr = float((df_15m["high"] - df_15m["low"]).tail(14).mean())

    t_dec0 = time.perf_counter()
    dir_map: Dict[str, str] = {}
    dir_diag: Dict[str, Any] = {}
    ema200_series = df_4h["close"].astype(float).ewm(span=200, adjust=False).mean() if not df_4h.empty else None
    last_4h_close = float(df_4h["close"].iloc[-1]) if not df_4h.empty else None
    last_4h_ema = float(ema200_series.iloc[-1]) if ema200_series is not None and len(ema200_series) > 0 else None
    for did, sp in DEFAULT_DIR_SPECS.items():
        dir_val = str(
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
        dir_map[did] = dir_val
        lb = int(sp["slope_lookback"])
        slope_pct = None
        if ema200_series is not None and len(ema200_series) > lb and float(ema200_series.iloc[-1 - lb]) > 0:
            prev_ema = float(ema200_series.iloc[-1 - lb])
            slope_pct = round(((last_4h_ema - prev_ema) / prev_ema) * 100.0, 4)
        dist_pct = (
            round(((last_4h_close - last_4h_ema) / last_4h_ema) * 100.0, 4)
            if (last_4h_close is not None and last_4h_ema)
            else None
        )
        dir_diag[did] = {
            "direction": dir_val,
            "close": last_4h_close,
            "ema200": round(last_4h_ema, 4) if last_4h_ema is not None else None,
            "dist_pct": dist_pct,
            "slope_pct": slope_pct,
            "confirm_bars": sp["confirm_bars"],
            "bars_4h": len(df_4h),
        }
    decision_ms = round((time.perf_counter() - t_dec0) * 1000.0, 2)

    state["observation_cycles"] = int(state.get("observation_cycles", 0)) + 1
    state["consecutive_errors"] = 0
    fresh_trades, new_last_ts, new_seen_ids = _dedupe_trades(
        raw_trades, int(state.get("last_trade_ts_ms", 0)), list(state.get("seen_trade_ids", []))
    )
    state["last_trade_ts_ms"] = new_last_ts
    state["seen_trade_ids"] = new_seen_ids

    t_sim0 = time.perf_counter()
    ev_list: List[Dict[str, Any]] = []
    if stale_blocked:
        ev_list.append({
            "event": "stale_or_inconsistent_data_skip",
            "ws_stale": ws_stale,
            "stale_15m": stale_15m,
            "stale_4h": stale_4h,
            "inconsistent": inconsistent_data,
            "candle_age_sec": round(candle_age_sec, 1),
            "age_4h_sec": round(age_4h_sec, 1),
        })
    else:
        apply_funding_to_shadows(state, funding_rate, mark_px, now_utc, ev_list)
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
                    bids_book=bids_book,
                    asks_book=asks_book,
                    post_only=True,
                    eval_queue_models=True,
                    book_consistent=book_consistent,
                    allow_new_entries=allow_new_entries,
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
                _record_fill_purpose(sh_c, "position_close", is_maker=False)
                sh_c["active_plan"] = None
                sh_c["active_dir"] = None
                sh_c["completed_cycles"] += 1
            if sig_c in ("LONG", "SHORT") and not sh_c.get("circuit_breaker_tripped", False):
                notional_c = sh_c["equity_mtm"] * 3.0
                qty_c = notional_c / mark_px
                fee_c = notional_c * 0.0006
                sh_c["realized_pnl"] -= fee_c
                sh_c["fees_paid"] += fee_c
                sh_c["orders_submitted"] = int(sh_c.get("orders_submitted", 0)) + 1
                sh_c["orders_filled_trade"] = int(sh_c.get("orders_filled_trade", 0)) + 1
                sh_c["taker_fills"] = int(sh_c.get("taker_fills", 0)) + 1
                _record_fill_purpose(sh_c, "slot_entry", is_maker=False)
                sh_c["active_plan"] = {"entry_price": mark_px, "qty": qty_c}
                sh_c["active_dir"] = sig_c
        elif sh_c["active_plan"] is not None:
            epx, qty = float(sh_c["active_plan"]["entry_price"]), float(sh_c["active_plan"]["qty"])
            unr_c = qty * (mark_px - epx) if sh_c["active_dir"] == "LONG" else qty * (epx - mark_px)
            sh_c["unrealized_pnl"] = round(unr_c, 4)
            sh_c["equity_mtm"] = round(sh_c["capital_initial"] + sh_c["realized_pnl"] + unr_c, 4)

    sim_submit_ms = round((time.perf_counter() - t_sim0) * 1000.0, 2)
    processing_ms = round((time.perf_counter() - t_proc0) * 1000.0, 2)
    total_cycle_ms = round((time.perf_counter() - t_cycle_start) * 1000.0, 1)

    state["market_snapshot"] = {
        "source": data_source,
        "mark_price": mark_px,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread_pct": round(spread_pct, 4),
        "funding_rate": funding_rate,
        "latency_ms": total_cycle_ms,
        "latency_breakdown": {
            "network_rtt_ms": network_rtt_ms,
            "event_recv_delay_ms": event_recv_delay_ms,
            "rest_fetch_ms": rest_fetch_ms,
            "processing_ms": processing_ms,
            "decision_ms": decision_ms,
            "sim_submit_ms": sim_submit_ms,
            "total_cycle_ms": total_cycle_ms,
        },
        "last_closed_15m_utc": candle_ts,
        "last_closed_4h_utc": str(df_4h["timestamp"].iloc[-1]) if not df_4h.empty else None,
        "bars_15m": len(df_15m),
        "bars_4h": len(df_4h),
        "age_15m_sec": round(candle_age_sec, 1),
        "age_4h_sec": round(age_4h_sec, 1),
        "stale_15m": stale_15m,
        "stale_4h": stale_4h,
        "has_4h_ema_history": has_4h_ema_history,
        "allow_new_entries": allow_new_entries,
        "trades_fetched": len(raw_trades),
        "trades_fresh": len(fresh_trades),
        "directions": dir_map,
        "direction_diagnostics": dir_diag,
    }

    _append_event(
        {
            "event": "shadow_tick",
            "execution_model_version": "15.0.0",
            "source": data_source,
            "book_consistent": book_consistent,
            "mark_price": mark_px,
            "spread_pct": round(spread_pct, 4),
            "latency_ms": total_cycle_ms,
            "latency_breakdown": state["market_snapshot"]["latency_breakdown"],
            "trades_fresh": len(fresh_trades),
            "directions": dir_map,
            "sub_events": ev_list,
        },
        events_path,
    )
    save_paper_state(state, state_path=state_path)
    return {
        "version": "15.0.0",
        "source": data_source,
        "book_consistent": book_consistent,
        "symbol": symbol,
        "mark_price": mark_px,
        "spread_pct": round(spread_pct, 4),
        "latency_ms": total_cycle_ms,
        "trades_fresh": len(fresh_trades),
        "observation_cycles": state["observation_cycles"],
        "directions": dir_map,
        "shadows": {
            k: {
                "hash": v.get("config_hash"),
                "dir": v["active_dir"],
                "equity_mtm": v["equity_mtm"],
                "cycles": v["completed_cycles"],
                "maker": v.get("maker_fills", 0),
                "taker": v.get("taker_fills", 0),
                "po_rej": v.get("post_only_rejections", 0),
            }
            for k, v in state["shadows"].items()
        },
    }


def _ohlcv_rows_to_df(rows: List[list]) -> Any:
    import pandas as pd
    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df.set_index("timestamp", drop=False)


def _fill_prob_horizons(latencies_ms: List[float]) -> Dict[str, Optional[float]]:
    if not latencies_ms:
        return {"1m": None, "5m": None, "15m": None, "60m": None}
    n = len(latencies_ms)
    return {
        "1m": round(sum(1 for x in latencies_ms if x <= 60_000) / n, 3),
        "5m": round(sum(1 for x in latencies_ms if x <= 300_000) / n, 3),
        "15m": round(sum(1 for x in latencies_ms if x <= 900_000) / n, 3),
        "60m": round(sum(1 for x in latencies_ms if x <= 3_600_000) / n, 3),
    }


def generate_prospective_report(state_path: Path = STATE_PATH, events_path: Path = EVENTS_PATH) -> Dict[str, Any]:
    """14.11: Summarize 24h/7d/30d/60d/90d windows strictly from elapsed observations."""
    st = load_paper_state(state_path=state_path)
    now_utc = datetime.now(timezone.utc)
    start_dt = datetime.fromisoformat(st["actual_start_utc"])
    elapsed_hours = round((now_utc - start_dt).total_seconds() / 3600.0, 3)

    ticks: List[Dict[str, Any]] = []
    errors_count = 0
    for path in sorted(events_path.parent.glob(f"{events_path.name}*")):
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("event") == "shadow_tick":
                    ticks.append(rec)
                elif rec.get("event") == "cycle_error":
                    errors_count += 1
        except Exception:
            continue

    total_events_attempted = len(ticks) + errors_count
    uptime_pct = round((len(ticks) / total_events_attempted) * 100.0, 2) if total_events_attempted > 0 else 0.0

    windows = {}
    for label, w_hours in (("24h", 24.0), ("7d", 168.0), ("30d", 720.0), ("60d", 1440.0), ("90d", 2160.0)):
        cutoff = now_utc - timedelta(hours=w_hours)
        w_ticks = [t for t in ticks if datetime.fromisoformat(t["ts_utc"]) >= cutoff]
        rtts = [
            float((t.get("latency_breakdown") or {}).get("network_rtt_ms"))
            for t in w_ticks
            if (t.get("latency_breakdown") or {}).get("network_rtt_ms") is not None
        ]
        windows[label] = {
            "window_hours": w_hours,
            "elapsed_hours": elapsed_hours,
            "elapsed_days": round(elapsed_hours / 24.0, 3),
            "sufficient_window": elapsed_hours >= w_hours,
            "n_observations": len(w_ticks),
            "avg_spread_pct": round(sum(float(t.get("spread_pct", 0.0)) for t in w_ticks) / max(1, len(w_ticks)), 4),
            "avg_cycle_ms": round(sum(float(t.get("latency_ms", 0.0)) for t in w_ticks) / max(1, len(w_ticks)), 1),
            "avg_network_rtt_ms": round(sum(rtts) / len(rtts), 2) if rtts else None,
            "sharpe_annualized": None if elapsed_hours < 720.0 else "eligible_for_evaluation",
        }

    mark_px = float((st.get("market_snapshot") or {}).get("mark_price") or 0.0)
    shadows_out = {}
    for k, v in st["shadows"].items():
        open_qty = sum(float(p["qty"]) for p in (v.get("open_slots") or {}).values())
        open_notional = round(open_qty * mark_px, 2) if mark_px > 0 else 0.0
        lats = v.get("fill_latencies_ms", [])
        shadows_out[k] = {
            "name": v["name"],
            "dir_id": v.get("dir_id"),
            "config_hash": v.get("config_hash"),
            "started_at_utc": v.get("started_at_utc"),
            "execution_cohort": v.get("execution_cohort"),
            "active_dir": v.get("active_dir"),
            "draining": v.get("draining", False),
            "equity_mtm": v["equity_mtm"],
            "net_return_pct": round(((v["equity_mtm"] / max(1e-9, v["capital_initial"])) - 1.0) * 100.0, 2),
            "max_drawdown_pct": v.get("max_drawdown_pct", 0.0),
            "fees_paid": round(float(v.get("fees_paid", 0.0)), 4),
            "funding_net": round(float(v.get("funding_net", 0.0)), 4),
            "open_notional_usdt": open_notional,
            "completed_cycles": v["completed_cycles"],
            "stop_outs": v["stop_outs"],
            "liquidations": v.get("liquidations", 0),
            "inversions": v.get("inversions", 0),
            "recenters": v.get("recenters", 0),
            "orders_submitted": v.get("orders_submitted", 0),
            "orders_canceled": v.get("orders_canceled", 0),
            "post_only_rejections": v.get("post_only_rejections", 0),
            "orders_filled_trade": v.get("orders_filled_trade", 0),
            "orders_filled_candle": v.get("orders_filled_candle", 0),
            "maker_fills": v.get("maker_fills", 0),
            "taker_fills": v.get("taker_fills", 0),
            "partial_fills": v.get("partial_fills", 0),
            "fills_by_purpose": v.get("fills_by_purpose", {}),
            "avg_time_to_fill_ms": round(sum(lats) / len(lats), 1) if lats else None,
            "fill_prob_by_horizon": _fill_prob_horizons(lats),
            "markout_mean_pct": {
                hk: round(sum(hv) / len(hv), 4) if hv else None
                for hk, hv in (v.get("markout_history") or {}).items()
            },
            "entries_blocked_risk": v.get("entries_blocked_risk", 0),
            "entries_blocked_exec_quality": v.get("entries_blocked_exec_quality", 0),
            "counterfactual_models": (v.get("counterfactual_models") or {}),
            "circuit_breaker_tripped": v.get("circuit_breaker_tripped", False),
        }

    incidents = list(st.get("integrity_incidents") or [])
    invalid_hours = 0.0
    for inc in incidents:
        try:
            i_start = datetime.fromisoformat(inc["start_utc"])
            i_end = datetime.fromisoformat(inc["end_utc"])
            invalid_hours += max(0.0, (i_end - i_start).total_seconds() / 3600.0)
        except Exception:
            pass
    invalid_hours = round(invalid_hours, 3)
    valid_hours = round(max(0.0, elapsed_hours - invalid_hours), 3)

    return {
        "version": st.get("version"),
        "execution_model_version": st.get("execution_model_version"),
        "symbol": st.get("symbol"),
        "exchange": st.get("exchange"),
        "actual_start_utc": st.get("actual_start_utc"),
        "heartbeat_utc": st.get("heartbeat_utc"),
        "elapsed_hours": elapsed_hours,
        "valid_prospective_hours": valid_hours,
        "invalid_prospective_hours": invalid_hours,
        "integrity_incidents": incidents,
        "uptime_pct": uptime_pct,
        "observation_cycles": st.get("observation_cycles", 0),
        "cycle_errors_total": errors_count,
        "ws_telemetry": st.get("ws_telemetry", {}),
        "latest_latency_breakdown": (st.get("market_snapshot") or {}).get("latency_breakdown", {}),
        "queue_position_limitation": st.get("queue_position_limitation"),
        "windows": windows,
        "shadows": shadows_out,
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
        return bool(ok and code.value == 259)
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


def _print_dashboard(rep: Dict[str, Any], profile_filter: Optional[str] = None) -> None:
    print("=== GRID EXPERT PROSPECTIVE PAPER TRADING DASHBOARD (NO REAL ORDERS) ===")
    print(f"Engine: {rep.get('version')} | Exchange: {rep.get('exchange')} | Symbol: {rep.get('symbol')}")
    print(f"Start UTC: {rep.get('actual_start_utc')} | Heartbeat: {rep.get('heartbeat_utc')} | Elapsed: {rep.get('elapsed_hours')}h | Cycles: {rep.get('observation_cycles')}")
    ws = rep.get("ws_telemetry") or {}
    print(
        f"[WebSocket/L2 State] connected={ws.get('ws_connected')} | consistent={ws.get('book_consistent')} | "
        f"stale={ws.get('ws_stale')} | trades={ws.get('trades_received_total')} | real_gaps={ws.get('l2_real_gaps_total')} | "
        f"dups={ws.get('duplicate_events_total')} | ooo={ws.get('out_of_order_events_total')} | drops={ws.get('events_dropped_total')}"
    )
    print(f"[Limitation] {rep.get('queue_position_limitation')}")
    target_key = PROFILE_MAP.get(profile_filter) if profile_filter else None
    print("\n--- Comparative Paper Trading Shadows (Simulated Fills, Separate from Backtest) ---")
    for sk, sv in rep.get("shadows", {}).items():
        if target_key and sk != target_key:
            continue
        print(
            f"- {sk} ({sv.get('config_hash')}): dir={sv.get('active_dir')} drain={sv.get('draining')} "
            f"eq=${sv.get('equity_mtm')} ret={sv.get('net_return_pct')}% dd={sv.get('max_drawdown_pct')}% "
            f"fees=${sv.get('fees_paid')} fund=${sv.get('funding_net')} notional=${sv.get('open_notional_usdt')} "
            f"cyc={sv.get('completed_cycles')} stops={sv.get('stop_outs')} maker={sv.get('maker_fills')} "
            f"taker={sv.get('taker_fills')} po_rej={sv.get('post_only_rejections')} risk_blk={sv.get('entries_blocked_risk')}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Grid Expert Phase 15 Comparative Paper Runner (11 Shadows).")
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--capital", type=float, default=100.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--dashboard", action="store_true")
    parser.add_argument("--profile", choices=list(PROFILE_MAP.keys()), default=None)
    parser.add_argument("--reset", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--ws", action="store_true", help="Enable continuous KuCoin Futures WebSocket engine.")
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()

    if args.dashboard:
        _print_dashboard(generate_prospective_report(), profile_filter=args.profile)
        return

    if args.reset:
        st = load_paper_state(capital_usdt=args.capital, reset=True)
        save_paper_state(st)
        print("Estado paper v14 reiniciado para 11 Shadows.")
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
                    "version": st.get("version"),
                    "lock_pid": lock_pid,
                    "process_running": pid_alive,
                    "cycles": st["observation_cycles"],
                    "heartbeat": st.get("heartbeat_utc"),
                    "ws_telemetry": st.get("ws_telemetry"),
                    "shadows": {
                        k: {
                            "hash": v.get("config_hash"),
                            "dir": v["active_dir"],
                            "equity": v["equity_mtm"],
                            "maker": v.get("maker_fills", 0),
                            "taker": v.get("taker_fills", 0),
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

    cached_4h: Dict[str, Any] = {"df": None, "ts": 0.0}
    shared_ex = get_exchange("kucoinfutures")

    if args.once:
        print(
            json.dumps(
                run_shadows_cycle(
                    symbol=args.symbol,
                    capital_usdt=args.capital,
                    cached_4h_state=cached_4h,
                    shared_ex=shared_ex,
                ),
                indent=2,
                ensure_ascii=False,
            )
        )
        return

    if not _acquire_lock():
        print("Ja existe um processo paper runner ativo em data/grid_paper.lock.")
        sys.exit(1)

    shutdown_flag = {"stop": False}

    def _on_signal(_signum: int, _frame: Any) -> None:
        shutdown_flag["stop"] = True

    signal.signal(signal.SIGINT, _on_signal)
    signal.signal(signal.SIGTERM, _on_signal)

    ws_eng: Optional[KuCoinFuturesWSEngine] = None
    if args.ws:
        ws_eng = KuCoinFuturesWSEngine(symbol=args.symbol, cursor_path=WS_CURSOR_PATH)
        ws_eng.start()
        time.sleep(3.0)

    consec_errors = 0
    try:
        while LOCK_PATH.exists() and not shutdown_flag["stop"]:
            try:
                res = run_shadows_cycle(
                    symbol=args.symbol,
                    capital_usdt=args.capital,
                    ws_engine=ws_eng,
                    cached_4h_state=cached_4h,
                    shared_ex=shared_ex,
                )
                consec_errors = 0
                print(json.dumps(res, ensure_ascii=False), flush=True)
                if res.get("status") == "KILLED":
                    break
            except Exception as exc:
                consec_errors += 1
                _append_event({"event": "cycle_error", "error": str(exc), "consecutive_errors": consec_errors})
                print(json.dumps({"event": "cycle_error", "error": str(exc)}), flush=True)
                if consec_errors >= CIRCUIT_BREAKER_ERR_LIMIT:
                    st = load_paper_state(capital_usdt=args.capital)
                    st["circuit_breaker_active"] = True
                    st["consecutive_errors"] = consec_errors
                    save_paper_state(st)
            for _ in range(max(1, args.interval)):
                if not LOCK_PATH.exists() or shutdown_flag["stop"]:
                    break
                time.sleep(1.0)
    finally:
        if ws_eng is not None:
            ws_eng.stop()
        if LOCK_PATH.exists():
            try:
                if int(LOCK_PATH.read_text(encoding="utf-8").strip()) == os.getpid():
                    LOCK_PATH.unlink()
            except Exception:
                pass


if __name__ == "__main__":
    main()
