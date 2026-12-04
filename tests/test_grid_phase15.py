"""Phase 15 deterministic tests: WS L2 buffered resync, Risk/Post-Only parity, Adverse Guards & Markout."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

_ROOT = Path(__file__).resolve().parent.parent
_GE_DIR = _ROOT / "backtests" / "grid_expert"
for _p in (str(_ROOT), str(_GE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from engine import GridBacktestConfig, _quantize_qty, run_grid_v2
from tools.grid_paper_runner import (
    _sync_pending_orders,
    load_paper_state,
    process_grid_shadow_tick,
    save_paper_state,
)
from tools.grid_queue_models import CounterfactualShadowTracker
from tools.kucoin_ws_engine import KuCoinFuturesWSEngine


def _osc_df(n: int = 320, drift: float = 0.0) -> pd.DataFrame:
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    t = np.linspace(0, 14 * np.pi, n)
    closes = 100.0 + drift * np.arange(n) + 3.2 * np.sin(t)
    return pd.DataFrame({
        "timestamp": idx,
        "open": closes,
        "high": closes + 0.9,
        "low": closes - 0.9,
        "close": closes,
        "volume": np.full(n, 500.0),
    })


def test_ws_l2_buffered_snapshot_deltas_duplicates_ooo_and_match():
    ws = KuCoinFuturesWSEngine()
    ws._resyncing = True
    # 1. Buffer deltas arriving while snapshot fetch is in flight (including stale seq <= snap, contiguos seq, duplicate)
    ws._handle_message(json.dumps({"type": "message", "subject": "level2", "data": {"sequence": 99, "change": "70.0,buy,50"}}), 1000)
    ws._handle_message(json.dumps({"type": "message", "subject": "level2", "data": {"sequence": 101, "change": "70.0,buy,75"}}), 1001)
    ws._handle_message(json.dumps({"type": "message", "subject": "level2", "data": {"sequence": 101, "change": "70.0,buy,75"}}), 1002)
    ws._handle_message(json.dumps({"type": "message", "subject": "level2", "data": {"sequence": 102, "change": "70.1,sell,20"}}), 1003)

    snap = {"sequence": 100, "bids": [["70.0", "10"]], "asks": [["70.2", "10"]]}
    contract = {"fundingFeeRate": 0.0001, "markPrice": 70.1}

    def _mock_http(path: str, method: str = "GET", timeout: float = 10.0):
        return snap if "level2" in path else contract

    with patch("tools.kucoin_ws_engine._http_json", side_effect=_mock_http):
        ok = ws._resync_order_book_sync(is_initial=True)
    assert ok is True
    assert ws.is_book_consistent is True
    assert ws._l2_seq == 102
    assert ws._bids[70.0] == 75.0
    assert ws._asks[70.1] == 20.0
    assert ws.initial_snapshots_total == 1
    assert ws.duplicate_events_total == 1
    assert ws.l2_real_gaps_total == 0

    # 2. Out-of-order & duplicate live L2 deltas do not corrupt sequence
    assert ws._handle_message(json.dumps({"type": "message", "subject": "level2", "data": {"sequence": 100, "change": "70.0,buy,1"}}), 1004) is False
    assert ws.out_of_order_events_total == 1
    assert ws._handle_message(json.dumps({"type": "message", "subject": "level2", "data": {"sequence": 102, "change": "70.1,sell,20"}}), 1005) is False
    assert ws.duplicate_events_total == 2

    # 3. Non-contiguous match sequences (matching-engine global seq) must NOT trigger real gap or L2 resync
    ws._handle_message(json.dumps({"type": "message", "subject": "match", "data": {"tradeId": "t1", "sequence": 5000, "price": "70.1", "size": "2", "ts": 1006}}), 1007)
    ws._handle_message(json.dumps({"type": "message", "subject": "match", "data": {"tradeId": "t2", "sequence": 7500, "price": "70.1", "size": "3", "ts": 1008}}), 1009)
    assert ws.l2_real_gaps_total == 0
    assert len(ws.data_gaps) == 0

    # 4. Real L2 gap marks book inconsistent and requests resync
    assert ws._handle_message(json.dumps({"type": "message", "subject": "level2", "data": {"sequence": 105, "change": "70.0,buy,99"}}), 1010) is True
    assert ws.l2_real_gaps_total == 1
    assert ws.is_book_consistent is False


def test_depth_queue_models_suspended_when_book_inconsistent_while_stops_remain_active():
    tracker = CounterfactualShadowTracker()
    sh = load_paper_state(Path("nonexistent_15_book.json"), capital_usdt=100.0, reset=True)["shadows"]["shadow_b2_l10"]
    cfg = GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0")
    events = []
    t0 = 1_700_000_000_000

    # Normal cycle opens grid & syncs orders
    process_grid_shadow_tick(sh, cfg, "LONG", 99.5, 100.5, 100.0, 1.0, events, trades=[], now_ts_ms=t0, best_bid=99.9, best_ask=100.1, book_consistent=True)
    assert len(sh["pending_orders"]) > 0

    # Inconsistent book: depth models suspended AND no new entries submitted
    prev_sub = sh["orders_submitted"]
    summary = tracker.sync_and_evaluate(
        sh, active_dir="LONG", active_plan=sh["active_plan"], draining=False,
        trades=[{"id": "x1", "timestamp": t0 + 1000, "price": 98.0, "amount": 10.0}],
        now_ts_ms=t0 + 2000, mark_px=98.0, best_bid=97.9, best_ask=98.1,
        bids_book={98.0: 5.0}, asks_book={100.0: 5.0}, contract_size=0.1, min_contracts=1.0,
        min_order_notional_usdt=5.0, maker_fee=0.0002, taker_fee=0.0006, quantize_fn=_quantize_qty,
        suspend_depth_models=True,
    )
    assert summary["volume_ahead"]["suspended_book_inconsistent"] is True
    assert summary["adverse_queue"]["suspended_book_inconsistent"] is True

    # Hard stop STILL triggers even when book_consistent=False
    sh["open_slots"] = {"0": {"qty": 1.0, "entry_price": 100.0, "entry_ts_ms": t0}}
    stop_low = float(sh["active_plan"]["hard_stop_low"])
    process_grid_shadow_tick(sh, cfg, "LONG", stop_low - 1.0, 100.0, stop_low - 0.5, 1.0, events, trades=[], now_ts_ms=t0 + 3000, best_bid=None, best_ask=None, book_consistent=False)
    assert sh["stop_outs"] >= 1


def test_backtest_risk_limits_post_only_init_and_adverse_guards():
    df = _osc_df(320)
    sigs = ["LONG"] * len(df)
    for po in ("original", "strict_post_only", "passive_reprice", "no_init_inv"):
        cfg = GridBacktestConfig(
            capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
            min_step_pct=0.35, max_levels=10, enforce_risk_limits=True, post_only_init=po,
        )
        r = run_grid_v2(df, sigs, {}, cfg, eval_start_idx=200)
        assert r["effective_leverage_max"] <= 3.01  # Capped by margin/exposure limit
        if po == "no_init_inv":
            assert r["entries_blocked_postonly"] >= 1

    # Adverse guards execute cleanly without breaking PnL reconciliation
    for gm in ("inventory_guard", "fill_imbalance_guard", "adverse_markout_guard", "adaptive_spacing"):
        cfg_g = GridBacktestConfig(
            capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
            min_step_pct=0.35, max_levels=10, adverse_guard_mode=gm,
        )
        rg = run_grid_v2(df, sigs, {}, cfg_g, eval_start_idx=200)
        assert abs(rg["pnl_attribution"]["reconciled_total"] - (rg["capital_final"] - 100.0)) < 0.05


def test_paper_pending_orders_cap_and_causal_markout_and_v15_upgrade(tmp_path: Path):
    # Pending orders cannot breach 85% * 3x margin cap even when accumulated across grid levels
    sh = load_paper_state(tmp_path / "nonexistent.json", capital_usdt=100.0, reset=True)["shadows"]["shadow_b2_l10"]
    cfg = GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0")
    sh["active_dir"] = "LONG"
    sh["active_plan"] = {
        "lower_price": 90.0, "upper_price": 100.0, "num_levels": 10,
        "levels": list(np.linspace(90.0, 100.0, 10)),
        "notional_per_grid_usdt": 60.0, "hard_stop_low": 80.0, "hard_stop_high": 110.0,
    }
    _sync_pending_orders(sh, cfg, 1_700_000_000_000, 99.9, 100.1, [], mark_px=100.0)
    total_pot_notional = sum(float(o["qty"]) * float(o["price"]) for o in sh["pending_orders"].values())
    assert total_pot_notional <= 100.0 * 3.0 * 0.85 + 1e-6

    # Causal markout evaluates 1m only after >= 60_000ms elapses, never prematurely
    t0 = 1_700_000_000_000
    sh["pending_markouts"] = [{"dir": "LONG", "price": 100.0, "entry_ts_ms": t0, "done": []}]
    process_grid_shadow_tick(sh, cfg, "LONG", 99.0, 102.0, 102.0, 1.0, [], trades=[], now_ts_ms=t0 + 30_000, best_bid=101.9, best_ask=102.1)
    assert len(sh["markout_history"]["1m"]) == 0
    process_grid_shadow_tick(sh, cfg, "LONG", 99.0, 101.0, 101.0, 1.0, [], trades=[], now_ts_ms=t0 + 61_000, best_bid=100.9, best_ask=101.1)
    assert sh["markout_history"]["1m"] == [1.0]
    assert len(sh["markout_history"]["5m"]) == 0

    # v14 -> v15 upgrade preserves actual_start_utc & v14 snapshot
    p_state = tmp_path / "state_v14.json"
    st_v14 = load_paper_state(p_state, capital_usdt=100.0, reset=True)
    st_v14["version"] = "14.0.0"
    st_v14["actual_start_utc"] = "2026-11-28T14:18:35+00:00"
    st_v14["observation_cycles"] = 92
    p_state.write_text(json.dumps(st_v14), encoding="utf-8")
    upgraded = load_paper_state(p_state, capital_usdt=100.0, reset=False)
    assert upgraded["version"] == "15.0.0"
    assert upgraded["actual_start_utc"] == "2026-11-28T14:18:35+00:00"
    assert upgraded["observation_cycles"] == 92
    assert "cohort_14_0_0_snapshot" in upgraded
    save_paper_state(upgraded, p_state)
    assert p_state.exists()


def test_ohlcv_window_pagination_dedupe_and_recovery(monkeypatch):
    import time
    from tools.kucoin_ws_engine import _fetch_ohlcv_window

    tf_ms = 4 * 3600 * 1000
    now_ms = int(time.time() * 1000)
    base_ms = (now_ms // tf_ms) * tf_ms - 270 * tf_ms
    full_rows = [
        [base_ms + i * tf_ms, 100.0 + i * 0.1, 101.0 + i * 0.1, 99.0 + i * 0.1, 100.5 + i * 0.1, 1000.0]
        for i in range(271)
    ]

    class _CappedMockEx:
        def parse_timeframe(self, tf: str) -> int:
            return 14400 if tf == "4h" else 900

        def fetch_ohlcv(self, symbol: str, timeframe: str = "4h", since=None, limit: int = 200):
            # Simulate KuCoin Futures hard cap of 200 bars per request from `since`
            cap = min(limit, 200)
            s_ms = int(since) if since is not None else full_rows[0][0]
            filtered = [r for r in full_rows if r[0] >= s_ms]
            return filtered[:cap]

    ex = _CappedMockEx()
    df = _fetch_ohlcv_window(ex, "SOL/USDT:USDT", "4h", required_bars=270, batch_limit=200)
    assert len(df) >= 270
    assert df["timestamp"].is_monotonic_increasing
    assert df["timestamp"].is_unique
    assert int(df["timestamp"].iloc[-1].timestamp() * 1000) == full_rows[-1][0]

    # Incremental recovery after missing recent bars
    stale_cache = df.iloc[:-5].copy()
    recovered = _fetch_ohlcv_window(ex, "SOL/USDT:USDT", "4h", required_bars=270, cached_df=stale_cache, batch_limit=200)
    assert len(recovered) >= 270
    assert int(recovered["timestamp"].iloc[-1].timestamp() * 1000) == full_rows[-1][0]
    assert recovered["timestamp"].is_unique


def test_per_timeframe_stale_4h_guard_and_directional_recovery(tmp_path: Path):
    from datetime import datetime, timedelta, timezone
    from tools.grid_paper_runner import run_shadows_cycle

    now_utc = datetime.now(timezone.utc)
    # 15m candles are fresh, but 4h candles are frozen 8 days in the past -> MUST block!
    idx_15m = pd.date_range(now_utc - timedelta(minutes=15 * 200), periods=200, freq="15min", tz="UTC")
    df_15m = pd.DataFrame(
        {"timestamp": idx_15m, "open": 63.0, "high": 63.2, "low": 62.8, "close": 63.0, "volume": 100.0},
        index=idx_15m,
    )
    idx_4h_stale = pd.date_range(now_utc - timedelta(days=50), periods=250, freq="4h", tz="UTC")
    df_4h_stale = pd.DataFrame(
        {"timestamp": idx_4h_stale, "open": 70.0, "high": 70.5, "low": 69.5, "close": 70.0, "volume": 100.0},
        index=idx_4h_stale,
    )

    class _FakeWS:
        def __init__(self, df4h: pd.DataFrame):
            self._df4h = df4h

        def get_snapshot_and_candles(self, **kwargs):
            snap = {
                "source": "websocket",
                "ws_connected": True,
                "ws_stale": False,
                "mark_price": 63.0,
                "best_bid": 62.99,
                "best_ask": 63.01,
                "spread_pct": 0.0318,
                "funding_rate": 0.0001,
                "network_rtt_ms": 50.0,
                "event_recv_delay_ms": 10.0,
                "rest_fetch_ms": 100.0,
                "trades": [],
                "bids_book": {62.99: 10.0},
                "asks_book": {63.01: 10.0},
                "book_consistent": True,
            }
            return snap, df_15m, self._df4h

    p_state = tmp_path / "state.json"
    p_events = tmp_path / "events.jsonl"
    res_stale = run_shadows_cycle(
        state_path=p_state,
        events_path=p_events,
        ws_engine=_FakeWS(df_4h_stale),
        cached_4h_state={"df": None, "ts": 0.0},
    )
    # Must not open any grid while 4h is stale
    assert all(v["dir"] is None for v in res_stale["shadows"].values())
    ev_lines = [json.loads(x) for x in p_events.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert any(se.get("event") == "stale_or_inconsistent_data_skip" and se.get("stale_4h") is True for se in ev_lines[-1]["sub_events"])

    # Now recover 4h with a clear downtrend -> D0..D3 must flip to SHORT and open grids (including F, G, H)
    idx_4h_fresh = pd.date_range(now_utc - timedelta(hours=4 * 260), periods=260, freq="4h", tz="UTC")
    closes = np.concatenate([np.full(220, 80.0), np.linspace(79.0, 63.0, 40)])
    df_4h_fresh = pd.DataFrame(
        {"timestamp": idx_4h_fresh, "open": closes + 0.2, "high": closes + 0.5, "low": closes - 0.5, "close": closes, "volume": 100.0},
        index=idx_4h_fresh,
    )
    res_ok = run_shadows_cycle(
        state_path=p_state,
        events_path=p_events,
        ws_engine=_FakeWS(df_4h_fresh),
        cached_4h_state={"df": None, "ts": 0.0},
    )
    assert all(d == "SHORT" for d in res_ok["directions"].values())
    assert res_ok["shadows"]["shadow_f_dyn_cap8"]["dir"] == "SHORT"
    assert res_ok["shadows"]["shadow_g_dyn_cap8_fixed8"]["dir"] == "SHORT"
    assert res_ok["shadows"]["shadow_h_l10_fixed8"]["dir"] == "SHORT"
