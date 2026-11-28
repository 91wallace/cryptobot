"""Phase 11.8: Comparative Paper Trading Runner (Shadows A, B, C) on KuCoin Futures public stream."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.grid_expert import compute_ema_direction_series, design_grid_plan
from tools.market import fetch_ohlcv_df, fetch_ohlcv_paginated, fetch_ticker, get_exchange

STATE_PATH = ROOT_DIR / "data" / "grid_paper_shadows_state.json"
EVENTS_PATH = ROOT_DIR / "logs" / "grid_paper_shadows.jsonl"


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
    """Load persisted comparative Shadows A/B/C state or initialize fresh accounts."""
    if state_path.exists():
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if "shadows" in data:
            return data
        return data
    return {
        "symbol": "SOL/USDT:USDT",
        "exchange": "kucoinfutures",
        "capital_initial": capital_usdt,
        "actual_start_utc": datetime.now(timezone.utc).isoformat(),
        "observation_cycles": 0,
        "last_updated_utc": None,
        "shadows": {
            "shadow_a_base": _default_shadow("Shadow A: EMA 200 4h Base", capital_usdt),
            "shadow_b_consolidated": _default_shadow("Shadow B: GE_V2_CONSOLIDATED", capital_usdt),
            "shadow_c_ema_nogrid": _default_shadow("Shadow C: EMA 200 4h No-Grid", capital_usdt),
        },
    }


def save_paper_state(state: Dict[str, Any], state_path: Path = STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state["last_updated_utc"] = datetime.now(timezone.utc).isoformat()
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def run_shadows_cycle(
    symbol: str = "SOL/USDT:USDT",
    capital_usdt: float = 100.0,
    leverage: float = 3.0,
    state_path: Path = STATE_PATH,
    events_path: Path = EVENTS_PATH,
) -> Dict[str, Any]:
    """Run one comparative forward-test cycle across Shadows A, B & C using KuCoin Futures data."""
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

    sig_series = compute_ema_direction_series(df_4h, period=200, tf_minutes=240)
    desired_dir = str(sig_series.iloc[-1])

    state = load_paper_state(state_path=state_path, capital_usdt=capital_usdt)
    state["observation_cycles"] = int(state.get("observation_cycles", 0)) + 1

    # Shadow A: Base (4xATR, 0.6x step)
    sh_a = state["shadows"]["shadow_a_base"]
    if sh_a["active_plan"] is not None and sh_a["active_dir"] != desired_dir:
        sh_a["draining"] = True
    if sh_a["active_plan"] is None and desired_dir in ("LONG", "SHORT"):
        sh_a["active_plan"] = design_grid_plan(df_15m, capital_usdt=sh_a["equity_mtm"], leverage=leverage, range_atr_mult=4.0, step_atr_mult=0.6)
        sh_a["active_dir"] = desired_dir
        sh_a["draining"] = False

    # Shadow B: GE_V2_CONSOLIDATED (6xATR, 1.0x step, min_step 0.35%, Stop ATR 2.0)
    sh_b = state["shadows"]["shadow_b_consolidated"]
    if sh_b["active_plan"] is not None and sh_b["active_dir"] != desired_dir:
        sh_b["draining"] = True
    if sh_b["active_plan"] is None and desired_dir in ("LONG", "SHORT"):
        plan_b = design_grid_plan(df_15m, capital_usdt=sh_b["equity_mtm"], leverage=leverage, range_atr_mult=6.0, step_atr_mult=1.0)
        atr_b = plan_b["regime"]["atr_14"]
        plan_b["hard_stop_low"] = round(plan_b["lower_price"] - 2.0 * atr_b, 6)
        plan_b["hard_stop_high"] = round(plan_b["upper_price"] + 2.0 * atr_b, 6)
        sh_b["active_plan"] = plan_b
        sh_b["active_dir"] = desired_dir
        sh_b["draining"] = False

    # Shadow C: EMA Direcional sem Grid (nocional comparavel)
    sh_c = state["shadows"]["shadow_c_ema_nogrid"]
    if sh_c["active_dir"] != desired_dir:
        if sh_c["active_plan"] is not None:
            entry_c = float(sh_c["active_plan"]["entry_price"])
            qty_c = float(sh_c["active_plan"]["qty"])
            pnl_c = qty_c * (mark_px - entry_c) if sh_c["active_dir"] == "LONG" else qty_c * (entry_c - mark_px)
            fee_c = qty_c * mark_px * 0.0006
            sh_c["realized_pnl"] += pnl_c - fee_c
            sh_c["fees_paid"] += fee_c
            sh_c["active_plan"] = None
            sh_c["active_dir"] = None
        if desired_dir in ("LONG", "SHORT"):
            notional_c = sh_c["equity_mtm"] * 1.0  # orcamento de risco conservador comparavel ao nocional medio do grid
            qty_c = notional_c / mark_px
            fee_c = notional_c * 0.0006
            sh_c["realized_pnl"] -= fee_c
            sh_c["fees_paid"] += fee_c
            sh_c["active_plan"] = {"entry_price": mark_px, "qty": qty_c, "notional": notional_c}
            sh_c["active_dir"] = desired_dir
    elif sh_c["active_plan"] is not None:
        entry_c = float(sh_c["active_plan"]["entry_price"])
        qty_c = float(sh_c["active_plan"]["qty"])
        sh_c["unrealized_pnl"] = round(qty_c * (mark_px - entry_c) if sh_c["active_dir"] == "LONG" else qty_c * (entry_c - mark_px), 4)
        sh_c["equity_mtm"] = round(sh_c["capital_initial"] + sh_c["realized_pnl"] + sh_c["unrealized_pnl"], 4)

    _append_event({
        "event": "shadow_tick",
        "symbol": symbol,
        "mark_price": mark_px,
        "best_bid": best_bid,
        "best_ask": best_ask,
        "spread_pct": round(spread_pct, 4),
        "latency_ms": latency_ms,
        "desired_dir": desired_dir,
        "shadow_a_equity": sh_a["equity_mtm"],
        "shadow_b_equity": sh_b["equity_mtm"],
        "shadow_c_equity": sh_c["equity_mtm"],
    }, events_path)

    save_paper_state(state, state_path=state_path)
    return {
        "symbol": symbol,
        "exchange": "kucoinfutures",
        "mark_price": mark_px,
        "spread_pct": round(spread_pct, 4),
        "latency_ms": latency_ms,
        "desired_dir": desired_dir,
        "observation_cycles": state["observation_cycles"],
        "shadows": {k: {"dir": v["active_dir"], "equity_mtm": v["equity_mtm"], "draining": v["draining"]} for k, v in state["shadows"].items()},
        "state_file": str(state_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Grid Expert Phase 11.8 Comparative Paper Runner (Shadows A/B/C).")
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--capital", type=float, default=100.0)
    parser.add_argument("--leverage", type=float, default=3.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()

    if args.once:
        res = run_shadows_cycle(symbol=args.symbol, capital_usdt=args.capital, leverage=args.leverage)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return

    while True:
        res = run_shadows_cycle(symbol=args.symbol, capital_usdt=args.capital, leverage=args.leverage)
        print(json.dumps(res, ensure_ascii=False))
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
