"""TDD tests for Shadow H V1.10 fork (tools/grid_live_runner_v1_10.py)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import ccxt
import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent
GE_DIR = ROOT_DIR / "backtests" / "grid_expert"
for _p in (str(ROOT_DIR), str(GE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine import _calc_atr  # noqa: E402
from tools import grid_live_runner_v1_10 as glr110  # noqa: E402


def _make_ohlcv_rows(n: int, freq_min: int, start_px: float = 70.0, end_px: float = 60.0):
    now_ms = int(pd.Timestamp.now("UTC").timestamp() * 1000)
    step_ms = freq_min * 60 * 1000
    prices = np.linspace(start_px, end_px, n)
    rows = []
    for i, px in enumerate(prices):
        ts = now_ms - (n - i) * step_ms
        rows.append([ts, float(px + 0.2), float(px + 0.5), float(px - 0.5), float(px), 100.0])
    return rows


def _base_mock_exchange(bid: float = 59.9, ask: float = 60.1, mark: float = 60.0, equity: float = 33.47):
    ex = MagicMock()
    ex.market.return_value = {
        "contractSize": 0.1,
        "limits": {"amount": {"min": 1.0}, "cost": {"min": 1.0}},
    }
    ex.fetch_margin_mode.return_value = {"marginMode": "cross"}
    ex.fetch_balance.return_value = {"USDT": {"total": equity, "free": equity}}
    ex.fetch_ticker.return_value = {"bid": bid, "ask": ask, "last": mark, "info": {"markPrice": mark}}
    ex.fetch_open_orders.return_value = []
    ex.fetch_positions.return_value = []
    ex.amount_to_precision.side_effect = lambda sym, amt: str(int(round(amt)))
    ex.price_to_precision.side_effect = lambda sym, px: f"{float(px):.3f}"
    seq = {"n": 0}

    def _create_order(sym, otype, side, contracts, px, params):
        seq["n"] += 1
        return {"id": f"v110-ord-{seq['n']}"}

    ex.create_order.side_effect = _create_order
    return ex


def test_v110_identity_and_isolated_paths(tmp_path):
    st = glr110.load_live_state(state_path=tmp_path / "missing.json", symbol="SOL/USDT:USDT", capital_initial=33.47)
    assert st["version"] == "1.10.0-live"
    assert st["strategy_tag"] == "V1.10"
    assert st["shadow_id"] == "shadow_h_v1_10"
    assert st["base_fork_of"] == "shadow_h_l10_fixed8"
    assert glr110.STATE_PATH.name == "grid_live_h_v1_10_state.json"
    assert glr110.EVENTS_PATH.name == "grid_live_h_v1_10.jsonl"


def test_v110_deduplicates_crossed_entry_skips_across_cycles(tmp_path):
    state_path = tmp_path / "state.json"
    events_path = tmp_path / "events.jsonl"

    # Seed an active SHORT plan where slot 0 (entry 57.49) is crossed when mark=56.80, bid=56.79, ask=56.81
    st = glr110._default_live_state("SOL/USDT:USDT", 33.47)
    st["active_dir"] = "SHORT"
    st["active_plan"] = {
        "grid_type": "arithmetic",
        "lower_price": 56.77,
        "upper_price": 63.21,
        "num_levels": 4,
        "levels": [56.77, 57.49, 61.50, 63.21],
        "notional_per_grid_usdt": 10.8,
        "hard_stop_low": 55.0,
        "hard_stop_high": 65.0,
    }
    st["last_candle_eval_ts"] = "frozen-ts"
    state_path.write_text(json.dumps(st), encoding="utf-8")

    ex = _base_mock_exchange(bid=56.79, ask=56.81, mark=56.80)
    rows_15m = _make_ohlcv_rows(40, 15, 58.0, 56.8)
    rows_4h = _make_ohlcv_rows(240, 240, 72.0, 56.8)

    # Run 5 consecutive 30s cycles with slot 0 entry level 57.49 > best_bid? Wait: for SHORT, in_0 = levels[1] = 57.49, side = sell -> crossed if 57.49 <= best_bid (e.g. market rallied above slot 0!)
    ex.fetch_ticker.return_value = {"bid": 58.00, "ask": 58.02, "last": 58.01, "info": {"markPrice": 58.01}}
    for _ in range(5):
        ex.fetch_ohlcv.side_effect = [list(rows_15m), list(rows_4h)]
        glr110.run_live_cycle(ex, state_path=state_path, events_path=events_path, margin_mode="cross")

    saved = json.loads(state_path.read_text(encoding="utf-8"))
    # Transition counted ONCE instead of 5 times; 4 cycles deduped silently
    assert saved["post_only_rejections"] == 1
    assert saved["post_only_skips_deduped"] == 4

    # Log file should contain only 1 crossed transition event for in_0, not 5
    lines = [json.loads(x) for x in events_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    crossed_evs = [
        se
        for ln in lines
        for se in ln.get("sub_events", [])
        if se.get("event") in ("post_only_skipped", "post_only_entry_crossed") and se.get("slot") == 0
    ]
    assert len(crossed_evs) == 1

    # Once market drops below 57.49, slot 0 becomes passive again and order is placed + lock cleared
    ex.fetch_ticker.return_value = {"bid": 57.00, "ask": 57.02, "last": 57.01, "info": {"markPrice": 57.01}}
    ex.fetch_ohlcv.side_effect = [list(rows_15m), list(rows_4h)]
    glr110.run_live_cycle(ex, state_path=state_path, events_path=events_path, margin_mode="cross")
    saved2 = json.loads(state_path.read_text(encoding="utf-8"))
    assert "in_0" in saved2["pending_orders"]
    assert "0" not in saved2.get("crossed_entry_slots", {})


def test_v110_reprices_crossed_exit_tp_passively_instead_of_leaving_naked_slot(tmp_path):
    state_path = tmp_path / "state.json"
    events_path = tmp_path / "events.jsonl"

    st = glr110._default_live_state("SOL/USDT:USDT", 33.47)
    st["active_dir"] = "SHORT"
    st["active_plan"] = {
        "grid_type": "arithmetic",
        "lower_price": 56.77,
        "upper_price": 63.21,
        "num_levels": 4,
        "levels": [58.0, 59.5, 61.0, 62.5],
        "notional_per_grid_usdt": 10.8,
        "hard_stop_low": 55.0,
        "hard_stop_high": 65.0,
    }
    # Slot 2 open SHORT @ 62.5 -> TP target = levels[2] = 61.0, but market already dropped to 60.20 (in deep profit!)
    st["open_slots"] = {"2": {"slot": 2, "entry_price": 62.5, "qty": 0.1, "entry_ts_ms": 1}}
    state_path.write_text(json.dumps(st), encoding="utf-8")

    ex = _base_mock_exchange(bid=60.19, ask=60.21, mark=60.20)
    ex.fetch_positions.return_value = [{"side": "short", "contracts": 1.0}]
    ex.fetch_ohlcv.side_effect = [
        _make_ohlcv_rows(40, 15, 62.0, 60.2),
        _make_ohlcv_rows(240, 240, 72.0, 60.2),
    ]

    glr110.run_live_cycle(ex, state_path=state_path, events_path=events_path, margin_mode="cross")
    saved = json.loads(state_path.read_text(encoding="utf-8"))
    assert "out_2" in saved["pending_orders"]
    assert saved["pending_orders"]["out_2"]["price"] == 60.19
    assert saved["pending_orders"]["out_2"]["purpose"] == "tp_reprice"
    assert saved["tp_reprice_count"] == 1


def test_v110_enforces_liq_distance_risk_guard_and_exchange_min_contracts(tmp_path):
    state_path = tmp_path / "state.json"
    events_path = tmp_path / "events.jsonl"

    st = glr110._default_live_state("ETH/USDT:USDT", 10.0)
    st["active_dir"] = "LONG"
    st["active_plan"] = {
        "grid_type": "arithmetic",
        "lower_price": 1500.0,
        "upper_price": 1700.0,
        "num_levels": 4,
        "levels": [1500.0, 1566.6, 1633.3, 1700.0],
        "notional_per_grid_usdt": 10.0,
        "hard_stop_low": 1450.0,
        "hard_stop_high": 1750.0,
    }
    state_path.write_text(json.dumps(st), encoding="utf-8")

    ex = _base_mock_exchange(bid=1720.0, ask=1721.0, mark=1720.5, equity=10.0)
    # Require min 2 contracts * 0.01 ETH * 1500 = $30 > $10 slot notional -> blocked cleanly by dynamic limits
    ex.market.return_value = {
        "contractSize": 0.01,
        "limits": {"amount": {"min": 2.0}, "cost": {"min": 1.0}},
    }
    ex.fetch_ohlcv.side_effect = [
        _make_ohlcv_rows(40, 15, 1680.0, 1720.0),
        _make_ohlcv_rows(240, 240, 1400.0, 1720.0),
    ]

    res = glr110.run_live_cycle(ex, symbol="ETH/USDT:USDT", state_path=state_path, events_path=events_path, margin_mode="cross")
    assert res["status"] == "OK"
    assert res["pending_orders"] == 0

    # Also test liquidation distance guard directly: equity=10, mark=60, adding $80 notional drops liq_dist < 15%
    assert glr110._passes_risk_limits(equity=10.0, open_and_pending_notional=60.0, new_notional=20.0, leverage=3.0) is False
    assert glr110._passes_risk_limits(equity=33.47, open_and_pending_notional=12.0, new_notional=6.0, leverage=3.0) is True


def test_v110_wilder_atr_parity_realized_pnl_and_order_not_found(tmp_path):
    # Wilder ATR parity vs engine._calc_atr
    df = pd.DataFrame(
        _make_ohlcv_rows(50, 15, 62.0, 58.0),
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    expected_atr = float(_calc_atr(df["high"].to_numpy(), df["low"].to_numpy(), df["close"].to_numpy(), 14)[-1])
    assert abs(glr110._calc_atr14(df) - expected_atr) < 1e-9

    # Realized PnL + OrderNotFound cleanup on reconciliation
    ex = _base_mock_exchange()
    st = glr110._default_live_state("SOL/USDT:USDT", 33.0)
    st["active_dir"] = "SHORT"
    st["open_slots"] = {"4": {"slot": 4, "entry_price": 60.352, "qty": 0.1, "entry_ts_ms": 1}}
    st["pending_orders"] = {
        "out_4": {"order_id": "filled-tp", "action": "exit", "purpose": "take_profit", "slot": 4, "side": "buy", "price": 59.636, "qty": 0.1, "filled_qty": 0.0},
        "in_8": {"order_id": "ghost-ord", "action": "entry", "purpose": "slot_entry", "slot": 8, "side": "sell", "price": 63.213, "qty": 0.1, "filled_qty": 0.0},
    }
    ex.fetch_open_orders.return_value = []

    def _fetch_order(oid, sym):
        if oid == "filled-tp":
            return {"id": "filled-tp", "status": "closed", "filled": 1.0, "average": 59.636, "fee": {"cost": 0.0012, "currency": "USDT"}}
        raise ccxt.OrderNotFound("order does not exist")

    ex.fetch_order.side_effect = _fetch_order
    events = []
    glr110._reconcile_orders(ex, st, "SOL/USDT:USDT", 0.1, events)

    assert st["completed_cycles"] == 1
    assert "out_4" not in st["pending_orders"]
    assert "in_8" not in st["pending_orders"]
    assert abs(st["fees_paid_usdt"] - 0.0012) < 1e-8
    # Gross gain = (60.352 - 59.636) * 0.1 = 0.0716 - 0.0012 fee = 0.0704
    assert abs(st["realized_pnl_usdt"] - 0.0704) < 1e-6
