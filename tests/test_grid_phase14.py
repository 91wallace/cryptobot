"""Phase 14 deterministic tests: Engine v2.4 parity, Queue Models, Post-Only & 11 Operational Resilience Cases."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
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

import engine as ge_engine
from engine import GridBacktestConfig, _adx_numpy, _atr_numpy, _ema_numpy, _quantize_qty, run_grid_v2
from tools.grid_paper_runner import (
    _dedupe_trades,
    apply_funding_to_shadows,
    load_paper_state,
    process_grid_shadow_tick,
    save_paper_state,
)
from tools.grid_queue_models import CounterfactualShadowTracker
from tools.kucoin_ws_engine import KuCoinFuturesWSEngine


def _sample_ohlcv(n: int = 300) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    closes = 100.0 + np.cumsum(rng.normal(0.0, 0.4, n))
    highs = closes + rng.uniform(0.1, 0.8, n)
    lows = closes - rng.uniform(0.1, 0.8, n)
    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    return pd.DataFrame({"timestamp": idx, "open": opens, "high": highs, "low": lows, "close": closes, "volume": np.full(n, 500.0)})


def test_numpy_indicators_parity_with_talib():
    df = _sample_ohlcv(300)
    h = df["high"].to_numpy(dtype=np.float64)
    l = df["low"].to_numpy(dtype=np.float64)
    c = df["close"].to_numpy(dtype=np.float64)
    if ge_engine.talib is None:
        pytest.skip("talib not installed in this environment")
    assert np.nanmax(np.abs(_ema_numpy(c, 200) - ge_engine.talib.EMA(c, 200))) < 1e-6
    assert np.nanmax(np.abs(_atr_numpy(h, l, c, 14) - ge_engine.talib.ATR(h, l, c, 14))) < 1e-6
    assert np.nanmax(np.abs(_adx_numpy(h, l, c, 14) - ge_engine.talib.ADX(h, l, c, 14))) < 1e-6


def test_v13_config_hashes_preserved_in_v14():
    v13 = json.loads((_GE_DIR / "configs" / "shadows_v13.json").read_text(encoding="utf-8"))["shadows"]
    v14 = json.loads((_GE_DIR / "configs" / "shadows_v14.json").read_text(encoding="utf-8"))["shadows"]
    for code, item in v13.items():
        assert v14[code]["shadow_hash_sha256_16"] == item["shadow_hash_sha256_16"]
    assert {"F", "G", "H"}.issubset(set(v14.keys()))
    cfg_l10 = GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True)
    assert cfg_l10.config_hash() == "aa8c8067a7dd4ff5"


def test_engine_adverse_corr_and_drain_tail_telemetry():
    df = _sample_ohlcv(340)
    sigs = ["LONG"] * 250 + ["STANDBY"] * 90
    cfg = GridBacktestConfig(
        capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
        min_step_pct=0.35, max_levels=10, fill_prob=0.75, adverse_fill_corr=0.5,
    )
    res = run_grid_v2(df, sigs, {}, cfg, eval_start_idx=200)
    assert "drain_duration_stats" in res
    assert set(res["drain_duration_stats"].keys()) == {"mean", "median", "p90", "p95", "p99", "max"}
    assert "drain_mtm_pnl_usdt" in res
    assert "drain_max_adverse_exposure_usdt" in res


def test_post_only_rejects_crossing_grid_init_and_tags_purposes():
    st = load_paper_state(Path("nonexistent_po.json"), capital_usdt=100.0, reset=True)
    sh = st["shadows"]["shadow_b2_l10"]
    cfg = GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0")
    events = []
    t0 = 1_700_000_000_000
    # SHORT grid at mid=100.0: upper levels >= best_bid rest safely, lower levels <= best_bid must be post-only rejected!
    process_grid_shadow_tick(sh, cfg, "SHORT", 99.5, 100.5, 100.0, 1.0, events, trades=[], now_ts_ms=t0, best_bid=99.99, best_ask=100.01, post_only=True)
    assert sh["post_only_rejections"] > 0
    assert sh["taker_fills"] == 0
    for o in sh["pending_orders"].values():
        assert float(o["price"]) > 99.99


def test_queue_models_causality_single_consumption_and_isolation():
    tracker = CounterfactualShadowTracker(adverse_mult=1.5)
    sh = {"capital_initial": 100.0}
    plan = {
        "lower_price": 98.0, "upper_price": 102.0, "num_levels": 5,
        "levels": [98.0, 99.0, 100.0, 101.0, 102.0],
        "notional_per_grid_usdt": 50.0, "hard_stop_low": 96.0, "hard_stop_high": 104.0,
    }
    t0 = 1_700_000_000_000
    bids = {99.0: 20.0, 98.0: 20.0}
    asks = {101.0: 20.0, 102.0: 20.0}
    # Init resting orders at t0
    tracker.sync_and_evaluate(
        sh, active_dir="LONG", active_plan=plan, draining=False, trades=[],
        now_ts_ms=t0, mark_px=100.0, best_bid=99.9, best_ask=100.1,
        bids_book=bids, asks_book=asks, contract_size=0.1, min_contracts=1.0,
        min_order_notional_usdt=5.0, maker_fee=0.0002, taker_fee=0.0006, quantize_fn=_quantize_qty,
    )
    # Delayed trade <= t0 must NOT fill anything
    old_tr = [{"id": "old", "timestamp": t0, "price": 98.5, "amount": 50.0}]
    s1 = tracker.sync_and_evaluate(
        sh, active_dir="LONG", active_plan=plan, draining=False, trades=old_tr,
        now_ts_ms=t0 + 1000, mark_px=99.5, best_bid=99.4, best_ask=99.6,
        bids_book=bids, asks_book=asks, contract_size=0.1, min_contracts=1.0,
        min_order_notional_usdt=5.0, maker_fee=0.0002, taker_fee=0.0006, quantize_fn=_quantize_qty,
    )
    assert all(m["fills_total"] == 0 for m in s1.values())

    # Touch trade at 99.0 with small qty (3 contracts = 0.3 SOL < 2.0 SOL queue_ahead):
    # penetration=0, sufficient_volume=1 partial, volume_ahead=0 (behind 2.0 SOL queue), adverse_queue=0
    touch_tr = [{"id": "tr1", "timestamp": t0 + 2000, "price": 99.0, "amount": 3.0}]
    s2 = tracker.sync_and_evaluate(
        sh, active_dir="LONG", active_plan=plan, draining=False, trades=touch_tr,
        now_ts_ms=t0 + 3000, mark_px=99.0, best_bid=98.9, best_ask=99.1,
        bids_book=bids, asks_book=asks, contract_size=0.1, min_contracts=1.0,
        min_order_notional_usdt=5.0, maker_fee=0.0002, taker_fee=0.0006, quantize_fn=_quantize_qty,
    )
    assert s2["penetration"]["fills_total"] == 0
    assert s2["sufficient_volume"]["fills_total"] == 1
    assert s2["sufficient_volume"]["partial_fills"] == 1
    assert s2["volume_ahead"]["fills_total"] == 0
    assert s2["adverse_queue"]["fills_total"] == 0


def test_operational_resilience_11_failure_modes(tmp_path: Path):
    # 1) Connection loss & WS gap tracking
    ws = KuCoinFuturesWSEngine(cursor_path=tmp_path / "cursor.json")
    ws._book_synced = True
    ws._l2_seq = 100
    need_resync = ws._handle_message(json.dumps({"type": "message", "subject": "level2", "data": {"sequence": 105, "change": "70.0,buy,10", "timestamp": 1700000000000}}), 1700000000100)
    assert need_resync is True
    assert len(ws.data_gaps) == 1

    # 2) Abrupt restart recovery + 3) Persistence failure atomic rollback
    state_file = tmp_path / "state.json"
    st = load_paper_state(state_file, capital_usdt=100.0, reset=True)
    st["shadows"]["shadow_b2_l10"]["realized_pnl"] = 7.77
    save_paper_state(st, state_file)
    with patch("tools.grid_paper_runner.os.replace", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            st["shadows"]["shadow_b2_l10"]["realized_pnl"] = 999.0
            save_paper_state(st, state_file)
    recovered = load_paper_state(state_file, capital_usdt=100.0)
    assert recovered["shadows"]["shadow_b2_l10"]["realized_pnl"] == 7.77
    assert len(recovered["shadows"]) == 11

    # 4) Duplicate event & 5) Delayed event
    fresh, last_ts, seen = _dedupe_trades([{"id": "x1", "timestamp": 1000, "price": 70.0, "amount": 5.0}] * 2, 0, [])
    assert len(fresh) == 1
    fresh_dup, _, _ = _dedupe_trades([{"id": "x1", "timestamp": 1000, "price": 70.0, "amount": 5.0}], last_ts, seen)
    assert len(fresh_dup) == 0

    # 6) Partial fill + 7) Stale/inconsistent data guard
    sh = recovered["shadows"]["shadow_b2_l10"]
    cfg = GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0")
    events = []
    t0 = 1_700_000_000_000
    process_grid_shadow_tick(sh, cfg, "LONG", 99.5, 100.5, 100.0, 1.0, events, trades=[], now_ts_ms=t0, best_bid=99.99, best_ask=100.01)
    in_px = min(float(o["price"]) for o in sh["pending_orders"].values())
    # Delayed trade (< t0) ignored; partial fill (1 contract = 0.1 SOL < req_qty) accepted
    partial_tr = [
        {"id": "p0", "timestamp": t0 - 1, "price": in_px - 0.1, "amount": 10.0},
        {"id": "p1", "timestamp": t0 + 500, "price": in_px - 0.1, "amount": 1.0},
    ]
    process_grid_shadow_tick(sh, cfg, "LONG", in_px - 0.1, 100.1, in_px, 1.0, events, trades=partial_tr, now_ts_ms=t0 + 1000, best_bid=in_px - 0.1, best_ask=in_px)
    assert sh["partial_fills"] >= 1

    # 8) Funding cashflow sign check
    apply_funding_to_shadows(recovered, 0.001, in_px, datetime(2026, 1, 1, 0, 1, tzinfo=timezone.utc), events)
    apply_funding_to_shadows(recovered, 0.001, in_px, datetime(2026, 1, 1, 8, 1, tzinfo=timezone.utc), events)
    assert sh["funding_net"] < 0.0  # LONG pays positive funding

    # 9) Hard stop
    stop_low = float(sh["active_plan"]["hard_stop_low"])
    process_grid_shadow_tick(sh, cfg, "LONG", stop_low - 0.5, in_px, stop_low - 0.2, 1.0, events, trades=[], now_ts_ms=t0 + 2000, best_bid=stop_low - 0.3, best_ask=stop_low - 0.2)
    assert sh["stop_outs"] >= 1
    assert sh["fills_by_purpose"]["hard_stop"]["taker"] >= 1

    # 10) Simulated liquidation + 11) Insufficient margin
    sh_liq = recovered["shadows"]["shadow_f_dyn_cap8"]
    sh_liq["equity_mtm"] = 100.0
    sh_liq["capital_initial"] = 100.0
    sh_liq["active_dir"] = "LONG"
    sh_liq["active_plan"] = {"lower_price": 90.0, "upper_price": 110.0, "num_levels": 3, "levels": [90.0, 100.0, 110.0], "notional_per_grid_usdt": 100.0, "hard_stop_low": 50.0, "hard_stop_high": 150.0}
    sh_liq["open_slots"] = {"0": {"qty": 3.0, "entry_price": 100.0, "entry_ts_ms": t0}}
    process_grid_shadow_tick(sh_liq, cfg, "LONG", 60.0, 100.0, 60.0, 1.0, events, trades=[], now_ts_ms=t0 + 3000, best_bid=59.9, best_ask=60.1)
    assert sh_liq["liquidations"] == 1
    assert sh_liq["circuit_breaker_tripped"] is True

    # Insufficient margin trips CB cleanly
    sh_low = recovered["shadows"]["shadow_g_dyn_cap8_fixed8"]
    sh_low["equity_mtm"] = 0.5
    process_grid_shadow_tick(sh_low, cfg, "LONG", 99.0, 101.0, 100.0, 1.0, events, trades=[], now_ts_ms=t0 + 4000, best_bid=99.9, best_ask=100.1)
    assert sh_low["circuit_breaker_tripped"] is True
    assert sh_low["circuit_breaker_reason"] == "insufficient_margin_equity"
