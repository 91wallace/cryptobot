"""Phase 10: Real-time forward-test / paper-trading runner for Grid Expert (no real orders)."""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools.grid_expert import compute_ema_direction_series, design_grid_plan
from tools.market import fetch_ohlcv_df, fetch_ohlcv_paginated, fetch_ticker

STATE_PATH = ROOT_DIR / "data" / "grid_paper_state.json"
EVENTS_PATH = ROOT_DIR / "logs" / "grid_paper_events.jsonl"


def _append_event(event_type: str, payload: Dict[str, Any], events_path: Path = EVENTS_PATH) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "ts_utc": datetime.now(timezone.utc).isoformat(),
        "event": event_type,
        **payload,
    }
    with events_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def load_paper_state(state_path: Path = STATE_PATH, capital_usdt: float = 100.0) -> Dict[str, Any]:
    if state_path.exists():
        return json.loads(state_path.read_text(encoding="utf-8"))
    return {
        "symbol": "SOL/USDT:USDT",
        "capital_initial": capital_usdt,
        "realized_pnl": 0.0,
        "fees_paid": 0.0,
        "active_dir": None,
        "draining": False,
        "active_plan": None,
        "open_slots": {},
        "completed_cycles": 0,
        "stop_outs": 0,
        "last_updated_utc": None,
    }


def save_paper_state(state: Dict[str, Any], state_path: Path = STATE_PATH) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state["last_updated_utc"] = datetime.now(timezone.utc).isoformat()
    state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def run_paper_cycle(
    symbol: str = "SOL/USDT:USDT",
    capital_usdt: float = 100.0,
    leverage: float = 3.0,
    ema_period: int = 200,
    htf: str = "4h",
    state_path: Path = STATE_PATH,
    events_path: Path = EVENTS_PATH,
) -> Dict[str, Any]:
    """Execute one forward-test paper trading cycle using public KuCoin Futures data only."""
    state = load_paper_state(state_path=state_path, capital_usdt=capital_usdt)
    df_15m = fetch_ohlcv_df(symbol=symbol, timeframe="15m", limit=200, exchange_id="kucoinfutures")
    htf_days = max(40, (ema_period * (4 if htf == "4h" else 1)) // 24 + 5)
    df_htf = fetch_ohlcv_paginated(symbol=symbol, timeframe=htf, days=htf_days, exchange_id="kucoinfutures")
    ticker = fetch_ticker(symbol=symbol, exchange_id="kucoinfutures")
    mark_px = float(ticker["last"])

    tf_min = 240 if htf == "4h" else 60
    sig_series = compute_ema_direction_series(df_htf, period=ema_period, tf_minutes=tf_min)
    desired_dir = str(sig_series.iloc[-1])

    _append_event("signal_tick", {"symbol": symbol, "price": mark_px, "desired_dir": desired_dir}, events_path)

    if state["active_plan"] is not None and state["active_dir"] != desired_dir:
        state["draining"] = True
        _append_event("direction_drain", {"from": state["active_dir"], "to": desired_dir}, events_path)

    if state["active_plan"] is None and desired_dir in ("LONG", "SHORT"):
        curr_eq = max(10.0, state["capital_initial"] + state["realized_pnl"])
        plan = design_grid_plan(df_15m, capital_usdt=curr_eq, leverage=leverage)
        state["active_plan"] = plan
        state["active_dir"] = desired_dir
        state["draining"] = False
        _append_event("grid_opened", {"dir": desired_dir, "lower": plan["lower_price"], "upper": plan["upper_price"], "levels": plan["num_levels"]}, events_path)

    save_paper_state(state, state_path=state_path)
    return {
        "symbol": symbol,
        "price": mark_px,
        "desired_dir": desired_dir,
        "active_dir": state["active_dir"],
        "draining": state["draining"],
        "realized_pnl": state["realized_pnl"],
        "state_file": str(state_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Grid Expert Phase 10 Paper Trading Runner (no real orders).")
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--capital", type=float, default=100.0)
    parser.add_argument("--leverage", type=float, default=3.0)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()

    if args.once:
        res = run_paper_cycle(symbol=args.symbol, capital_usdt=args.capital, leverage=args.leverage)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return

    while True:
        res = run_paper_cycle(symbol=args.symbol, capital_usdt=args.capital, leverage=args.leverage)
        print(json.dumps(res, ensure_ascii=False))
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
