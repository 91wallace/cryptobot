from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from tools import grid_live_runner as glr


def _make_ohlcv_rows(n: int, freq_min: int, start_px: float = 70.0, end_px: float = 60.0):
    now_ms = int(pd.Timestamp.now("UTC").timestamp() * 1000)
    step_ms = freq_min * 60 * 1000
    prices = np.linspace(start_px, end_px, n)
    rows = []
    for i, px in enumerate(prices):
        ts = now_ms - (n - i) * step_ms
        rows.append([ts, float(px + 0.2), float(px + 0.5), float(px - 0.5), float(px), 100.0])
    return rows


def test_run_live_cycle_plans_and_places_orders(tmp_path):
    state_path = tmp_path / "live_state.json"
    events_path = tmp_path / "live_events.jsonl"

    ex = MagicMock()
    ex.market.return_value = {"contractSize": 0.1}
    ex.fetch_margin_mode.return_value = {"marginMode": "cross"}
    ex.fetch_balance.return_value = {"USDT": {"total": 33.07, "free": 33.07}}
    ex.fetch_ticker.return_value = {"bid": 59.9, "ask": 60.1, "last": 60.0, "info": {"markPrice": 60.0}}
    ex.fetch_open_orders.return_value = []
    ex.fetch_positions.return_value = []
    ex.amount_to_precision.side_effect = lambda sym, amt: str(int(round(amt)))
    ex.price_to_precision.side_effect = lambda sym, px: f"{px:.3f}"
    ex.fetch_ohlcv.side_effect = [
        _make_ohlcv_rows(100, 15, 61.0, 60.0),
        _make_ohlcv_rows(260, 240, 75.0, 60.0),
    ]
    order_seq = {"n": 0}

    def _create_order(sym, otype, side, contracts, px, params):
        order_seq["n"] += 1
        return {"id": f"ord-{order_seq['n']}"}

    ex.create_order.side_effect = _create_order

    res = glr.run_live_cycle(ex, state_path=state_path, events_path=events_path, margin_mode="cross")
    assert res["status"] == "OK"
    assert res["active_dir"] == "SHORT"
    assert res["pending_orders"] > 0
    assert ex.create_order.called

    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved["shadow_id"] == "shadow_h_l10_fixed8"
    assert saved["leverage"] == 3
    assert saved["active_plan"]["num_levels"] <= 10


def test_run_live_cycle_hard_stop_closes_position(tmp_path):
    state_path = tmp_path / "live_state.json"
    events_path = tmp_path / "live_events.jsonl"
    state = glr._default_live_state("SOL/USDT:USDT", 33.07)
    state["active_dir"] = "SHORT"
    state["active_plan"] = {
        "grid_type": "arithmetic",
        "lower_price": 58.0,
        "upper_price": 62.0,
        "num_levels": 4,
        "levels": [58.0, 59.3, 60.6, 62.0],
        "notional_per_grid_usdt": 11.0,
        "hard_stop_low": 56.0,
        "hard_stop_high": 64.0,
    }
    state["open_slots"] = {"1": {"slot": 1, "entry_price": 60.6, "qty": 0.2, "entry_ts_ms": 1}}
    state_path.write_text(json.dumps(state), encoding="utf-8")

    ex = MagicMock()
    ex.market.return_value = {"contractSize": 0.1}
    ex.fetch_balance.return_value = {"USDT": {"total": 31.5, "free": 31.5}}
    ex.fetch_ticker.return_value = {"bid": 64.1, "ask": 64.2, "last": 64.15, "info": {"markPrice": 64.15}}
    ex.fetch_open_orders.return_value = []
    ex.fetch_positions.return_value = [{"side": "short", "contracts": 2.0}]
    ex.amount_to_precision.side_effect = lambda sym, amt: str(int(round(amt)))
    ex.create_order.return_value = {"id": "close-1"}
    ex.fetch_ohlcv.side_effect = [
        _make_ohlcv_rows(100, 15, 62.0, 64.1),
        _make_ohlcv_rows(260, 240, 75.0, 64.1),
    ]

    res = glr.run_live_cycle(ex, state_path=state_path, events_path=events_path, margin_mode="cross")
    assert res["status"] == "OK"
    assert res["stop_outs"] == 1
    assert res["open_slots"] == 0
    ex.cancel_all_orders.assert_called_once_with("SOL/USDT:USDT")
    ex.create_order.assert_any_call(
        "SOL/USDT:USDT",
        "market",
        "buy",
        2.0,
        None,
        ex.create_order.call_args[0][5],
    )
