"""Unit tests for Grid Expert v2.0 backtester, PnL reconciliation, funding & paper runner."""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

_GE_DIR = Path(__file__).resolve().parent.parent / "backtests" / "grid_expert"
if str(_GE_DIR) not in sys.path:
    sys.path.insert(0, str(_GE_DIR))

from engine import (
    GridBacktestConfig,
    align_htf_signal_to_ltf,
    compute_ema_direction_v2,
    run_benchmark_directional,
    run_grid_v2,
    replay_experimental_ledger,
    _build_fast_grid_plan,
)
from tools.grid_expert import compute_ema_direction_series
from tools.grid_paper_runner import _dedupe_trades, load_paper_state, process_grid_shadow_tick, save_paper_state


def _make_osc_df(n: int = 280) -> pd.DataFrame:
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    t = np.linspace(0, 12 * np.pi, n)
    closes = 100.0 + 3.0 * np.sin(t)
    highs = closes + 0.8
    lows = closes - 0.8
    opens = np.roll(closes, 1)
    opens[0] = closes[0]
    return pd.DataFrame(
        {
            "timestamp": idx,
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": np.full(n, 1000.0),
        },
        index=idx,
    )


def test_no_lookahead_htf_alignment():
    idx_15m = pd.date_range("2026-01-01 00:00", periods=40, freq="15min", tz="UTC")
    idx_1h = pd.date_range("2026-01-01 00:00", periods=10, freq="1h", tz="UTC")
    htf_sig = pd.Series(["LONG" if i >= 5 else "STANDBY" for i in range(10)], index=idx_1h + pd.Timedelta(minutes=60))
    df_15m = pd.DataFrame({"timestamp": idx_15m})
    aligned = align_htf_signal_to_ltf(df_15m, htf_sig)
    # Vela 1h das 05:00 fecha somente as 06:00 (idx 24 em 15m)
    assert aligned[23] == "STANDBY"
    assert aligned[24] == "LONG"


def test_pnl_reconciliation_and_conservative_mode():
    df = _make_osc_df(280)
    sig = ["LONG"] * len(df)
    cfg = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=False)
    res = run_grid_v2(df, sig, {}, cfg, eval_start_idx=200, name="test_reconcile")
    attr = res["pnl_attribution"]
    assert abs(attr["reconciled_total"] - res["net_pnl_usdt"]) < 1e-3
    assert res["cycles_total"] > 0


def test_experimental_ledger_replay_and_cost_monotonicity():
    df = _make_osc_df(280)
    cfg = GridBacktestConfig(use_funding=False, dynamic_levels=True, dynamic_cap_levels=8)
    plain = run_grid_v2(df, ["LONG"] * len(df), {}, cfg, eval_start_idx=200)
    ledger = []
    recorded = run_grid_v2(df, ["LONG"] * len(df), {}, cfg, eval_start_idx=200, experimental_ledger=ledger)
    assert plain["net_pnl_usdt"] == recorded["net_pnl_usdt"]
    assert any(x.get("record_type") == "bar" for x in ledger)
    assert any(x.get("event") == "open_fill" for x in ledger)
    assert any(x.get("event") == "close_fill" for x in ledger)
    replay = replay_experimental_ledger(ledger, cfg.capital_usdt, 1.0)
    assert abs(replay["final_equity"] - recorded["final_equity_unrounded"]) <= 1e-8
    r15 = replay_experimental_ledger(ledger, cfg.capital_usdt, 1.5)
    r2 = replay_experimental_ledger(ledger, cfg.capital_usdt, 2.0)
    assert r15["total_extra_cost"] >= 0
    assert r2["total_extra_cost"] >= r15["total_extra_cost"]
    assert r15["final_equity"] <= replay["final_equity"]
    assert r2["final_equity"] <= r15["final_equity"]


def test_dynamic_cap8_reports_spacing_and_effective_levels():
    df = _make_osc_df(280)
    mid, atr, eq = 100.0, 2.0, 100.0
    common = dict(dynamic_levels=True, dynamic_cap_levels=8, min_step_pct=0.35)
    p1 = _build_fast_grid_plan(mid, atr, eq, GridBacktestConfig(**common, step_atr_mult=1.0))
    p125 = _build_fast_grid_plan(mid, atr, eq, GridBacktestConfig(**common, step_atr_mult=1.25))
    assert p1 and p125
    assert p1["target_step_pct"] != p125["target_step_pct"]
    assert p1["num_levels"] <= 8 and p125["num_levels"] <= 8
    assert p1["levels"] == p125["levels"]


def test_exposure_scale_series_is_optional_and_affects_new_grid_size():
    df = _make_osc_df(280)
    cfg = GridBacktestConfig(use_funding=False)
    standard = run_grid_v2(df, ["LONG"] * len(df), {}, cfg, eval_start_idx=200)
    unit_scale = run_grid_v2(
        df, ["LONG"] * len(df), {}, cfg, eval_start_idx=200,
        exposure_scale_series=[1.0] * len(df),
    )
    half_scale = run_grid_v2(
        df, ["LONG"] * len(df), {}, cfg, eval_start_idx=200,
        exposure_scale_series=[0.5] * len(df),
    )
    assert standard["net_pnl_usdt"] == unit_scale["net_pnl_usdt"]
    assert half_scale["avg_notional_usdt"] < standard["avg_notional_usdt"]
    assert standard["cycles_total"] > 0


def test_funding_cashflow_sign():
    df = _make_osc_df(260)
    ts_target = pd.Timestamp(df["timestamp"].iloc[210])
    funding_map = {ts_target: 0.01}  # +1% funding extremo para testar sinal
    cfg = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=True)
    res_long = run_grid_v2(df, ["LONG"] * len(df), funding_map, cfg, eval_start_idx=200)
    res_short = run_grid_v2(df, ["SHORT"] * len(df), funding_map, cfg, eval_start_idx=200)
    # Long paga funding positivo (< 0) e Short recebe (> 0) quando ha inventario aberto
    assert res_long["net_funding_usdt"] <= 0.0
    assert res_short["net_funding_usdt"] >= 0.0


def test_paper_runner_state_persistence(tmp_path: Path):
    state_file = tmp_path / "grid_paper_state.json"
    st = load_paper_state(state_file, capital_usdt=150.0)
    assert st["capital_initial"] == 150.0
    st["realized_pnl"] = 12.5
    save_paper_state(st, state_file)
    reloaded = load_paper_state(state_file)
    assert reloaded["realized_pnl"] == 12.5
    assert reloaded["last_updated_utc"] is not None


def test_liquidation_stops_trading_no_negative_equity_long_and_short():
    n = 260
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    # Crash de 50% para liquidar Long 3x
    closes_crash = np.concatenate([np.full(205, 100.0), np.linspace(100.0, 45.0, n - 205)])
    df_crash = pd.DataFrame({
        "timestamp": idx, "open": closes_crash, "high": closes_crash * 1.01,
        "low": closes_crash * 0.99, "close": closes_crash, "volume": np.full(n, 500.0),
    })
    b_long = run_benchmark_directional(df_crash, "B02_LONG_3X", leverage=3.0, eval_start_idx=200)
    assert b_long["capital_final"] == 0.0
    assert b_long["net_return_pct"] == -100.0
    assert b_long["liquidations"] == 1
    assert b_long["bankrupt"] is True

    # Rally de +80% para liquidar Short 3x
    closes_pump = np.concatenate([np.full(205, 100.0), np.linspace(100.0, 180.0, n - 205)])
    df_pump = pd.DataFrame({
        "timestamp": idx, "open": closes_pump, "high": closes_pump * 1.01,
        "low": closes_pump * 0.99, "close": closes_pump, "volume": np.full(n, 500.0),
    })
    b_short = run_benchmark_directional(df_pump, "B03_SHORT_3X", leverage=3.0, eval_start_idx=200)
    assert b_short["capital_final"] == 0.0
    assert b_short["net_return_pct"] == -100.0
    assert b_short["liquidations"] == 1
    assert b_short["bankrupt"] is True


def test_infeasible_min_notional_classification():
    n = 250
    idx = pd.date_range("2026-01-01", periods=n, freq="15min", tz="UTC")
    closes = np.full(n, 90000.0) + np.sin(np.linspace(0, 10, n)) * 500.0
    df_btc = pd.DataFrame({
        "timestamp": idx, "open": closes, "high": closes + 200.0,
        "low": closes - 200.0, "close": closes, "volume": np.full(n, 100.0),
    })
    cfg = GridBacktestConfig(capital_usdt=100.0, leverage=1.0, contract_size=0.001, min_contracts=1.0, min_order_notional_usdt=5.0)
    res = run_grid_v2(df_btc, ["LONG"] * n, {}, cfg, eval_start_idx=200)
    assert res["feasibility_status"] == "INFEASIBLE_MIN_NOTIONAL"
    assert res["orders_filled"] == 0
    assert res["min_required_capital_usdt"] > 100.0


def test_dynamic_grid_levels_and_margin_reserve():
    df = _make_osc_df(280)
    cfg_dyn = GridBacktestConfig(
        capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
        min_step_pct=0.35, dynamic_levels=True, margin_reserve_pct=0.15, min_econ_notional_usdt=20.0,
    )
    res = run_grid_v2(df, ["LONG"] * len(df), {}, cfg_dyn, eval_start_idx=200)
    assert res["feasibility_status"] == "FEASIBLE"
    assert res["avg_effective_slots"] <= 13  # (100*0.85*3)/20 = 12.75 slots max
    assert res["avg_idle_capital_pct"] >= 15.0


def test_economic_order_filter_rejects_unprofitable_grid():
    df = _make_osc_df(260)
    # Taxas enormes para forcar rejeicao pelo filtro economico
    cfg_econ = GridBacktestConfig(
        capital_usdt=100.0, leverage=3.0, maker_fee=0.02, economic_filter=True, econ_safety_mult=1.5,
    )
    res = run_grid_v2(df, ["LONG"] * len(df), {}, cfg_econ, eval_start_idx=200)
    assert res["orders_rejected_econ_filter"] > 0
    assert res["orders_filled"] == 0


def test_paper_runner_deterministic_full_lifecycle_replay():
    st = load_paper_state(Path("nonexistent_replay.json"), capital_usdt=100.0)
    sh = st["shadows"]["shadow_b2_l10"]
    cfg = GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0")
    events = []
    # 1. Abre grade LONG
    process_grid_shadow_tick(sh, cfg, "LONG", 99.5, 100.5, 100.0, 1.0, events)
    assert sh["active_dir"] == "LONG"
    assert sh["active_plan"] is not None
    # 2. Queda preenche slot
    low_lvl = float(sh["active_plan"]["levels"][0])
    process_grid_shadow_tick(sh, cfg, "LONG", low_lvl - 0.1, 100.0, low_lvl, 1.0, events)
    assert len(sh["open_slots"]) >= 1
    # 3. Subida fecha ciclo com lucro
    high_lvl = float(sh["active_plan"]["levels"][-1])
    process_grid_shadow_tick(sh, cfg, "LONG", low_lvl, high_lvl + 0.5, high_lvl, 1.0, events)
    assert sh["completed_cycles"] >= 1
    # 4. Mudanca para STANDBY ativa drenagem
    process_grid_shadow_tick(sh, cfg, "STANDBY", 100.0, 100.5, 100.2, 1.0, events)
    assert any(e["event"] in ("drain_completed", "grid_opened") for e in events)


def test_ema_direction_v2_stateless_parity_with_series():
    n = 350
    idx = pd.date_range("2026-01-01", periods=n, freq="4h", tz="UTC")
    closes = 100.0 + np.linspace(0, 30, n) + 4.0 * np.sin(np.linspace(0, 6 * np.pi, n))
    df_4h = pd.DataFrame({
        "timestamp": idx, "open": closes, "high": closes + 1.0,
        "low": closes - 1.0, "close": closes, "volume": np.full(n, 500.0),
    })
    s1 = compute_ema_direction_series(df_4h, period=200, min_dist_pct=0.003, min_slope_pct=0.0005, slope_lookback=3, confirm_bars=2, tf_minutes=240)
    s2 = compute_ema_direction_v2(df_4h, period=200, min_dist_pct=0.003, min_slope_pct=0.0005, slope_lookback=3, confirm_bars=2, hysteresis_exit_dist_pct=None, tf_minutes=240)
    assert list(s1.values) == list(s2.values)


def test_smart_drain_modes_and_reduce_only():
    df = _make_osc_df(320)
    sigs = ["LONG"] * 240 + ["STANDBY"] * 80
    for dmode, kw in [
        ("timeout", {"drain_timeout_bars": 8}),
        ("progressive", {}),
        ("adaptive_tp", {}),
        ("risk_based", {"drain_risk_stop_pct": 0.02}),
        ("hybrid", {"drain_timeout_bars": 24}),
    ]:
        cfg = GridBacktestConfig(
            capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
            min_step_pct=0.35, max_levels=10, drain_mode=dmode, **kw
        )
        res = run_grid_v2(df, sigs, {}, cfg, eval_start_idx=200)
        assert res["feasibility_status"] == "FEASIBLE"
        attr = res["pnl_attribution"]
        assert abs(attr["reconciled_total"] - (res["capital_final"] - 100.0)) < 1e-2


def test_dynamic_grid_levels_v2_cap_and_fallback():
    df = _make_osc_df(280)
    cfg_cap = GridBacktestConfig(
        capital_usdt=500.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
        min_step_pct=0.35, max_levels=20, dynamic_levels=True, dynamic_cap_levels=8, min_econ_notional_usdt=15.0,
    )
    res_cap = run_grid_v2(df, ["LONG"] * len(df), {}, cfg_cap, eval_start_idx=200)
    assert res_cap["avg_effective_levels"] <= 8.0

    # Forces eff_slots < 3 without fallback -> INFEASIBLE; with fallback -> FEASIBLE
    cfg_nofb = GridBacktestConfig(capital_usdt=100.0, leverage=1.0, dynamic_levels=True, min_econ_notional_usdt=60.0, fixed_l10_fallback=False)
    res_nofb = run_grid_v2(df, ["LONG"] * len(df), {}, cfg_nofb, eval_start_idx=200)
    assert res_nofb["feasibility_status"] == "INFEASIBLE_MIN_NOTIONAL"

    cfg_fb = GridBacktestConfig(capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, dynamic_levels=True, min_econ_notional_usdt=200.0, fixed_l10_fallback=True)
    res_fb = run_grid_v2(df, ["LONG"] * len(df), {}, cfg_fb, eval_start_idx=200)
    assert res_fb["feasibility_status"] == "FEASIBLE"
    assert res_fb["orders_filled"] > 0


def test_paper_runner_trade_conditioned_causal_and_dedupe():
    st = load_paper_state(Path("nonexistent_v13.json"), capital_usdt=100.0, reset=True)
    assert len(st["shadows"]) == 11
    sh = st["shadows"]["shadow_e2_d2_l10"]
    assert sh["config_hash"]
    cfg = GridBacktestConfig(range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0")
    events = []
    t0 = 1_700_000_000_000
    process_grid_shadow_tick(sh, cfg, "LONG", 99.5, 100.5, 100.0, 1.0, events, trades=[], now_ts_ms=t0, best_bid=99.99, best_ask=100.01)
    assert sh["active_dir"] == "LONG"
    assert sh["orders_submitted"] > 0

    # Trade BEFORE created_ts_ms must be ignored
    low_lvl = float(sh["active_plan"]["levels"][0])
    old_trade = [{"id": "t1", "timestamp": t0 - 1000, "price": low_lvl - 0.5, "amount": 50.0}]
    process_grid_shadow_tick(sh, cfg, "LONG", 99.5, 100.5, 100.0, 1.0, events, trades=old_trade, now_ts_ms=t0 + 1000, candle_ts="c1", best_bid=99.99, best_ask=100.01)
    assert len(sh["open_slots"]) == 0
    assert sh["orders_filled_trade"] == 0

    # Trade AFTER created_ts_ms crossing level fills causally + dedupe rejects repeated ID
    raw = [
        {"id": "t2", "timestamp": t0 + 2000, "price": low_lvl - 0.2, "amount": 50.0},
        {"id": "t2", "timestamp": t0 + 2000, "price": low_lvl - 0.2, "amount": 50.0},
    ]
    fresh, new_ts, seen = _dedupe_trades(raw, 0, [])
    assert len(fresh) == 1
    fresh2, _, _ = _dedupe_trades(raw, new_ts, seen)
    assert len(fresh2) == 0

    process_grid_shadow_tick(sh, cfg, "LONG", 99.5, 100.5, low_lvl - 0.1, 1.0, events, trades=fresh, now_ts_ms=t0 + 3000, candle_ts="c2", best_bid=low_lvl - 0.2, best_ask=low_lvl - 0.1)
    assert len(sh["open_slots"]) >= 1
    assert sh["orders_filled_trade"] >= 1
    assert sh["maker_fills"] >= 1

