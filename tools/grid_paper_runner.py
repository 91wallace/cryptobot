"""Phase 12.10: Continuous Comparative Paper Trading Runner (Shadows A, B, B2, C, D, E) on KuCoin Futures."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
GE_DIR = ROOT_DIR / "backtests" / "grid_expert"
for _p in (str(ROOT_DIR), str(GE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine import GridBacktestConfig, _build_fast_grid_plan, compute_ema_direction_v2
from tools.grid_expert import compute_ema_direction_series
from tools.market import fetch_ohlcv_df, fetch_ohlcv_paginated, fetch_ticker, get_exchange

STATE_PATH = ROOT_DIR / "data" / "grid_paper_shadows_state.json"
EVENTS_PATH = ROOT_DIR / "logs" / "grid_paper_shadows.jsonl"
LOCK_PATH = ROOT_DIR / "data" / "grid_paper.lock"

SHADOW_CONFIGS = {
    "shadow_a_base": GridBacktestConfig(range_atr_mult=4.0, step_atr_mult=0.6, max_levels=20, stop_mode="original"),
    "shadow_b_l20": GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=20, stop_mode="atr_2.0", progressive_cooldown=True),
    "shadow_b2_l10": GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True),
    "shadow_d_dynamic": GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=20, stop_mode="atr_2.0", progressive_cooldown=True, dynamic_levels=True, margin_reserve_pct=0.10, min_econ_notional_usdt=15.0),
    "shadow_e_dir_l10": GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True),
}


def _append_event(record: Dict[str, Any], events_path: Path = EVENTS_PATH) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"ts_utc": datetime.now(timezone.utc).isoformat(), **record}
    with events_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False, default=str) + "\n")


def _default_shadow(name: str, capital: float) -> Dict[str, Any]:
    return {
        "name": name,
        "capital_initial": capital,
        "realized_pnl": 0.0,
        "unrealized_pnl": 0.0,
        "equity_mtm": capital,
        "fees_paid": 0.0,
        "active_dir": None,
        "draining": False,
        "active_plan": None,
        "open_slots": {},
        "completed_cycles": 0,
        "stop_outs": 0,
    }


def load_paper_state(state_path: Path = STATE_PATH, capital_usdt: float = 100.0) -> Dict[str, Any]:
    """Load persisted Shadows A/B/B2/C/D/E state or initialize fresh accounts."""
    if state_path.exists():
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if "shadows" in data:
            return data
    return {
        "symbol": "SOL/USDT:USDT",
        "exchange": "kucoinfutures",
        "capital_initial": capital_usdt,
        "actual_start_utc": datetime.now(timezone.utc).isoformat(),
        "observation_cycles": 0,
        "heartbeat_utc": None,
        "last_updated_utc": None,
        "shadows": {
            "shadow_a_base": _default_shadow("Shadow A: EMA Base L20", capital_usdt),
            "shadow_b_l20": _default_shadow("Shadow B: Consolidated L20", capital_usdt),
            "shadow_b2_l10": _default_shadow("Shadow B2: Consolidated L10", capital_usdt),
            "shadow_c_ema_nogrid": _default_shadow("Shadow C: EMA 200 4h No-Grid", capital_usdt),
            "shadow_d_dynamic": _default_shadow("Shadow D: Dynamic Grid Levels", capital_usdt),
            "shadow_e_dir_l10": _default_shadow("Shadow E: Directional Candidate + L10", capital_usdt),
        },
    }


def save_paper_state(state: Dict[str, Any], state_path: Path = STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now(timezone.utc).isoformat()
    state["heartbeat_utc"] = now_iso
    state["last_updated_utc"] = now_iso
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def process_grid_shadow_tick(
    sh: Dict[str, Any],
    cfg: GridBacktestConfig,
    desired_dir: str,
    low: float,
    high: float,
    close: float,
    atr: float,
    events: List[Dict[str, Any]],
) -> None:
    """Deterministic order lifecycle simulation for a single grid shadow (replay & live-safe)."""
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
            events.append({"shadow": sh["name"], "event": "grid_opened", "dir": desired_dir, "levels": new_plan["num_levels"]})
        return

    if plan is not None and active_dir is not None:
        stop_low = float(plan["hard_stop_low"])
        stop_high = float(plan["hard_stop_high"])
        hit_stop = (active_dir == "LONG" and low <= stop_low) or (active_dir == "SHORT" and high >= stop_high)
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
            sh["active_plan"] = None
            sh["active_dir"] = None
            sh["draining"] = False
            sh["stop_outs"] += 1
            events.append({"shadow": sh["name"], "event": "hard_stop", "price": exit_px})
        else:
            levels = plan["levels"]
            notional_slot = float(plan["notional_per_grid_usdt"])
            # 1. Fecha slots abertos em ticks anteriores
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
                        events.append({"shadow": sh["name"], "event": "cycle_closed", "pnl": round(gross - fee, 4)})

            # 2. Abre novos slots (preenchimento conservador estrito)
            if not sh["draining"]:
                for i in range(len(levels) - 1):
                    key = str(i)
                    if key in slots_map:
                        continue
                    lvl_low, lvl_high = float(levels[i]), float(levels[i + 1])
                    hit_in = (low < lvl_low) if active_dir == "LONG" else (high > lvl_high)
                    in_px = lvl_low if active_dir == "LONG" else lvl_high
                    if hit_in:
                        qty = round((notional_slot / in_px), 4)
                        fee = qty * in_px * cfg.maker_fee
                        sh["realized_pnl"] -= fee
                        sh["fees_paid"] += fee
                        slots_map[key] = {"qty": qty, "entry_price": in_px}
                        events.append({"shadow": sh["name"], "event": "slot_filled", "slot": i, "price": in_px})

            if sh["draining"] and len(slots_map) == 0:
                sh["active_plan"] = None
                sh["active_dir"] = None
                sh["draining"] = False
                events.append({"shadow": sh["name"], "event": "drain_completed"})

    # Atualiza MTM
    unr = 0.0
    if sh.get("active_dir") is not None:
        for pos in sh.get("open_slots", {}).values():
            qty, epx = float(pos["qty"]), float(pos["entry_price"])
            unr += qty * (close - epx) if sh["active_dir"] == "LONG" else qty * (epx - close)
    sh["unrealized_pnl"] = round(unr, 4)
    sh["equity_mtm"] = round(sh["capital_initial"] + sh["realized_pnl"] + unr, 4)


def run_shadows_cycle(
    symbol: str = "SOL/USDT:USDT",
    capital_usdt: float = 100.0,
    state_path: Path = STATE_PATH,
    events_path: Path = EVENTS_PATH,
) -> Dict[str, Any]:
    """Run one comparative forward-test cycle across all 6 Shadows on KuCoin Futures public data."""
    t0 = time.perf_counter()
    ex = get_exchange("kucoinfutures")
    ticker = fetch_ticker(symbol=symbol, exchange_id="kucoinfutures")
    ob = ex.fetch_order_book(symbol, limit=20)
    best_bid = float(ob["bids"][0][0]) if ob.get("bids") else float(ticker["bid"] or ticker["last"])
    best_ask = float(ob["asks"][0][0]) if ob.get("asks") else float(ticker["ask"] or ticker["last"])
    spread_pct = ((best_ask - best_bid) / best_bid) * 100.0 if best_bid > 0 else 0.0
    mark_px = float(ticker["last"])

    df_15m = fetch_ohlcv_df(symbol=symbol, timeframe="15m", limit=200, exchange_id="kucoinfutures")
    df_4h = fetch_ohlcv_paginated(symbol=symbol, timeframe="4h", days=40, exchange_id="kucoinfutures")
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 1)

    sig_base = str(compute_ema_direction_series(df_4h, period=200, tf_minutes=240).iloc[-1])
    sig_e = str(compute_ema_direction_v2(df_4h, period=200, min_slope_pct=0.0010, confirm_bars=4, tf_minutes=240).iloc[-1])

    last_bar = df_15m.iloc[-1]
    low, high, close = float(last_bar["low"]), float(last_bar["high"]), float(last_bar["close"])
    atr = float((df_15m["high"] - df_15m["low"]).tail(14).mean())

    state = load_paper_state(state_path=state_path, capital_usdt=capital_usdt)
    state["observation_cycles"] = int(state.get("observation_cycles", 0)) + 1

    ev_list: List[Dict[str, Any]] = []
    for key, cfg in SHADOW_CONFIGS.items():
        if key in state["shadows"]:
            d = sig_e if key == "shadow_e_dir_l10" else sig_base
            process_grid_shadow_tick(state["shadows"][key], cfg, d, low, high, close, atr, ev_list)

    # Shadow C: EMA Direcional sem Grid
    sh_c = state["shadows"]["shadow_c_ema_nogrid"]
    if sh_c["active_dir"] != sig_base:
        if sh_c["active_plan"] is not None:
            epx, qty = float(sh_c["active_plan"]["entry_price"]), float(sh_c["active_plan"]["qty"])
            pnl_c = qty * (mark_px - epx) if sh_c["active_dir"] == "LONG" else qty * (epx - mark_px)
            fee_c = qty * mark_px * 0.0006
            sh_c["realized_pnl"] += pnl_c - fee_c
            sh_c["fees_paid"] += fee_c
            sh_c["active_plan"] = None
            sh_c["active_dir"] = None
        if sig_base in ("LONG", "SHORT"):
            notional_c = sh_c["equity_mtm"] * 1.0
            qty_c = notional_c / mark_px
            fee_c = notional_c * 0.0006
            sh_c["realized_pnl"] -= fee_c
            sh_c["fees_paid"] += fee_c
            sh_c["active_plan"] = {"entry_price": mark_px, "qty": qty_c}
            sh_c["active_dir"] = sig_base
    elif sh_c["active_plan"] is not None:
        epx, qty = float(sh_c["active_plan"]["entry_price"]), float(sh_c["active_plan"]["qty"])
        unr_c = qty * (mark_px - epx) if sh_c["active_dir"] == "LONG" else qty * (epx - mark_px)
        sh_c["unrealized_pnl"] = round(unr_c, 4)
        sh_c["equity_mtm"] = round(sh_c["capital_initial"] + sh_c["realized_pnl"] + unr_c, 4)

    _append_event({"event": "shadow_tick", "mark_price": mark_px, "spread_pct": round(spread_pct, 4), "latency_ms": latency_ms, "dir_base": sig_base, "dir_e": sig_e, "sub_events": ev_list}, events_path)
    save_paper_state(state, state_path=state_path)
    return {
        "symbol": symbol,
        "mark_price": mark_px,
        "spread_pct": round(spread_pct, 4),
        "latency_ms": latency_ms,
        "observation_cycles": state["observation_cycles"],
        "shadows": {k: {"dir": v["active_dir"], "equity_mtm": v["equity_mtm"], "cycles": v["completed_cycles"]} for k, v in state["shadows"].items()},
    }


def _acquire_lock() -> bool:
    if LOCK_PATH.exists():
        try:
            pid = int(LOCK_PATH.read_text(encoding="utf-8").strip())
            os.kill(pid, 0)
            return False
        except Exception:
            pass
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOCK_PATH.write_text(str(os.getpid()), encoding="utf-8")
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="Grid Expert Phase 12.10 Comparative Paper Runner (6 Shadows).")
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--capital", type=float, default=100.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--stop", action="store_true")
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()

    if args.status:
        st = load_paper_state(capital_usdt=args.capital)
        print(json.dumps({"cycles": st["observation_cycles"], "heartbeat": st.get("heartbeat_utc"), "shadows": {k: {"dir": v["active_dir"], "equity": v["equity_mtm"]} for k, v in st["shadows"].items()}}, indent=2))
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
            print(json.dumps(run_shadows_cycle(symbol=args.symbol, capital_usdt=args.capital), ensure_ascii=False))
            time.sleep(args.interval)
    finally:
        if LOCK_PATH.exists():
            LOCK_PATH.unlink()


if __name__ == "__main__":
    main()
