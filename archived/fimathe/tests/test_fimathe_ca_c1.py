"""Unit and integration test suite for Fimathe CA+C1 (STRAT_FIMATHE_CA_C1_V1)."""

from __future__ import annotations

import math
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKTESTS_DIR = ROOT_DIR / "backtests"
if str(BACKTESTS_DIR) not in sys.path:
    sys.path.insert(0, str(BACKTESTS_DIR))

from fimathe_ca_c1.engine import (
    KUCOIN_CONTRACT_SPECS,
    config_for_asset,
    replay_fixed_trades_under_costs,
    run_fimathe_backtest,
    run_fx_backtest,
)
from fimathe_ca_c1.event_study import run_tick_touch_vs_close_study
from fimathe_ca_c1.forex_data import aggregate_fx_ohlcv_causal
from fimathe_ca_c1.markets import (
    FX_METAL_SPECS,
    lot_value_per_price_unit,
    precompute_rollover_flags,
    precompute_session_triggers,
)
from fimathe_ca_c1.state_machine import (
    Candle,
    CycleState,
    FimatheConfig,
    FimatheCycleMachine,
    compute_causal_atr,
)


def _make_df(rows: list[tuple[float, float, float, float]], start_ts: str = "2025-01-01 00:00:00+00:00") -> pd.DataFrame:
    ts = pd.date_range(start_ts, periods=len(rows), freq="5min", tz="UTC")
    return pd.DataFrame(
        {
            "timestamp": ts,
            "open": [r[0] for r in rows],
            "high": [r[1] for r in rows],
            "low": [r[2] for r in rows],
            "close": [r[3] for r in rows],
            "volume": [100.0] * len(rows),
        }
    )


def _candle(idx: int, o: float, h: float, l: float, c: float, ts: str = "2025-01-01 00:00:00+00:00") -> Candle:
    return Candle(
        bar_idx=idx,
        timestamp=pd.Timestamp(ts) + pd.Timedelta(minutes=5 * idx),
        open=o,
        high=h,
        low=l,
        close=c,
        volume=100.0,
    )


def test_ca_formation_4_candles_wicks_and_invalid_rejection():
    cfg = FimatheConfig(kid_bengala_enabled=False)
    m = FimatheCycleMachine(cfg)
    assert m.state == CycleState.AGUARDANDO_GATILHO_INICIAL
    assert m.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    assert m.state == CycleState.FORMANDO_CA

    # 4 candles with wicks defining CA_high=105.0 and CA_low=95.0 (H=10.0)
    m.on_bar_close(_candle(0, 100, 102, 98, 101), None)
    m.on_bar_close(_candle(1, 101, 105, 99, 100), None)
    m.on_bar_close(_candle(2, 100, 103, 95, 99), None)
    assert m.state == CycleState.FORMANDO_CA
    m.on_bar_close(_candle(3, 99, 101, 97, 100), None)
    assert m.state == CycleState.AGUARDANDO_C1
    assert m.ca_high == 105.0
    assert m.ca_low == 95.0
    assert m.h == 10.0

    # Reject H <= 0 (flat candles)
    m2 = FimatheCycleMachine(cfg)
    m2.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    for i in range(4):
        m2.on_bar_close(_candle(i, 100, 100, 100, 100), None)
    assert m2.canais_invalidos == 1
    assert m2.state == CycleState.POS_ENCERRAMENTO

    # Reject NaN candle
    m3 = FimatheCycleMachine(cfg)
    m3.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    m3.on_bar_close(_candle(0, 100, float("nan"), 99, 100), None)
    assert m3.canais_invalidos == 1
    assert m3.state == CycleState.POS_ENCERRAMENTO


def test_c1_projection_up_down_box_invariant_and_no_same_bar_entry():
    cfg = FimatheConfig(kid_bengala_enabled=False)

    # C1 UP: candle 4 closes ABOVE ca_high AND even above future box_top (115)!
    # Convention 5.1: this establishes C1 UP, does NOT trigger entry on the same candle.
    m = FimatheCycleMachine(cfg)
    m.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    for i in range(4):
        m.on_bar_close(_candle(i, 100, 105, 95, 100), None)
    assert m.state == CycleState.AGUARDANDO_C1

    # Equality with ca_high does NOT break out
    res_eq = m.on_bar_close(_candle(4, 100, 105, 99, 105.0), None)
    assert res_eq is None
    assert m.state == CycleState.AGUARDANDO_C1

    # Close at 120.0 > ca_high (105) AND > future box_top (115) -> only projects C1 UP!
    res_c1 = m.on_bar_close(_candle(5, 104, 121, 104, 120.0), None)
    assert res_c1 is None
    assert m.state == CycleState.AGUARDANDO_ENTRADA
    assert m.box is not None
    assert m.box.c1_dir == "UP"
    assert m.box.box_top == 115.0
    assert m.box.box_bottom == 95.0
    assert math.isclose(m.box.box_height, 2.0 * m.box.h)

    # C1 DOWN
    m_dn = FimatheCycleMachine(cfg)
    m_dn.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    for i in range(4):
        m_dn.on_bar_close(_candle(i, 100, 105, 95, 100), None)
    res_dn = m_dn.on_bar_close(_candle(4, 96, 97, 93, 94.0), None)
    assert res_dn is None
    assert m_dn.box is not None
    assert m_dn.box.c1_dir == "DOWN"
    assert m_dn.box.box_top == 105.0
    assert m_dn.box.box_bottom == 85.0
    assert math.isclose(m_dn.box.box_height, 2.0 * m_dn.box.h)


def test_long_short_opposite_breakout_no_duplicate_signals_and_sl_tp_geometry():
    cfg = FimatheConfig(kid_bengala_enabled=False, sl_buffer_h_fraction=0.05, tp_shrink_box_fraction=0.05)

    # 1) C1 UP -> LONG continuity breakout + exact SL/TP1/TP2 geometry
    m = FimatheCycleMachine(cfg)
    m.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    for i in range(4):
        m.on_bar_close(_candle(i, 100, 105, 95, 100), None)  # H=10
    m.on_bar_close(_candle(4, 104, 108, 103, 106), None)  # C1 UP -> box [95, 115], box_h=20
    # Equality with box_top does NOT enter
    assert m.on_bar_close(_candle(5, 110, 115, 109, 115.0), None) is None
    # Breakout LONG at 116
    ord_long = m.on_bar_close(_candle(6, 114, 117, 113, 116.0), None)
    assert ord_long is not None
    assert ord_long.side == "LONG"
    assert ord_long.is_continuity is True
    # sl_buffer = 0.05 * 10 = 0.5 -> SL = 95 - 0.5 = 94.5
    # tp_shrink = 0.05 * 20 = 1.0 -> TP1 = 115 + 20 - 1 = 134.0, TP2 = 115 + 40 - 1 = 154.0
    assert math.isclose(ord_long.sl_price, 94.5)
    assert math.isclose(ord_long.tp1_price, 134.0)
    assert math.isclose(ord_long.tp2_price, 154.0)

    # Consecutive bars while in ORDEM_PENDENTE_ENTRADA must not emit duplicate orders
    assert m.on_bar_close(_candle(7, 116, 119, 115, 118.0), None) is None

    # 2) C1 UP followed by OPPOSITE SHORT breakout below box_bottom (95.0)
    m_opp = FimatheCycleMachine(cfg)
    m_opp.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    for i in range(4):
        m_opp.on_bar_close(_candle(i, 100, 105, 95, 100), None)
    m_opp.on_bar_close(_candle(4, 104, 107, 103, 106), None)  # C1 UP -> box [95, 115]
    ord_short = m_opp.on_bar_close(_candle(5, 96, 97, 93, 94.0), None)  # Opposite SHORT
    assert ord_short is not None
    assert ord_short.side == "SHORT"
    assert ord_short.is_continuity is False
    # SL = 115 + 0.5 = 115.5; TP1 = 95 - 20 + 1 = 76.0; TP2 = 95 - 40 + 1 = 56.0
    assert math.isclose(ord_short.sl_price, 115.5)
    assert math.isclose(ord_short.tp1_price, 76.0)
    assert math.isclose(ord_short.tp2_price, 56.0)


def test_kid_bengala_formation_and_breakout_modes():
    # 1) Formation: anomalous candle (range > 2.5 * atr_prev) restarts CA and is excluded
    cfg_wait = FimatheConfig(kid_bengala_enabled=True, max_candle_atr_mult=2.5, max_breakout_extension=0.35, breakout_action="ESPERAR_RETORNO_CAIXA")
    m = FimatheCycleMachine(cfg_wait)
    m.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    m.on_bar_close(_candle(0, 100, 102, 100, 101), atr_prev=1.0)
    m.on_bar_close(_candle(1, 101, 103, 101, 102), atr_prev=1.0)
    # Anomalous range = 3.0 > 2.5 * 1.0 -> restart buffer, exclude candle 2
    m.on_bar_close(_candle(2, 102, 105, 102, 104), atr_prev=1.0)
    assert m.kid_bengala_formacao == 1
    assert len(m.ca_buffer) == 0
    assert m.state == CycleState.FORMANDO_CA

    # Next 4 normal candles form CA cleanly
    for i in range(3, 7):
        m.on_bar_close(_candle(i, 100, 105, 95, 100), atr_prev=5.0)
    assert m.state == CycleState.AGUARDANDO_C1

    # C1 UP -> box [95, 115], box_height=20
    m.on_bar_close(_candle(7, 104, 107, 103, 106), atr_prev=5.0)
    assert m.state == CycleState.AGUARDANDO_ENTRADA

    # Symmetric extension > 0.35 * 20 = 7.0 -> LONG close 123 (ext=8/20=0.40) rejected!
    assert m.on_bar_close(_candle(8, 114, 124, 114, 123.0), atr_prev=5.0) is None
    assert m.kid_bengala_entrada == 1
    assert m.state == CycleState.AGUARDANDO_RETORNO_CAIXA

    # Still outside box -> stays waiting for return
    assert m.on_bar_close(_candle(9, 122, 123, 117, 118.0), atr_prev=5.0) is None
    assert m.state == CycleState.AGUARDANDO_RETORNO_CAIXA

    # Closes inside box [95, 115] -> returns to AGUARDANDO_ENTRADA (without entering on return bar)
    assert m.on_bar_close(_candle(10, 117, 118, 112, 114.0), atr_prev=5.0) is None
    assert m.retornos_caixa == 1
    assert m.state == CycleState.AGUARDANDO_ENTRADA

    # Valid normal breakout after return -> enters!
    ord_ok = m.on_bar_close(_candle(11, 114, 118, 113, 117.0), atr_prev=5.0)
    assert ord_ok is not None and ord_ok.side == "LONG"

    # Symmetric SHORT extension check (> 0.35) + CRIAR_NOVO_CANAL (anomalous candle IS candle 1 of 4)
    cfg_new = FimatheConfig(kid_bengala_enabled=True, max_candle_atr_mult=2.5, max_breakout_extension=0.35, breakout_action="CRIAR_NOVO_CANAL")
    m_new = FimatheCycleMachine(cfg_new)
    m_new.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    for i in range(4):
        m_new.on_bar_close(_candle(i, 100, 105, 95, 100), atr_prev=5.0)
    m_new.on_bar_close(_candle(4, 104, 107, 103, 106), atr_prev=5.0)  # box [95, 115], H=10, box_h=20
    anom_short = _candle(5, 96, 96, 86, 87.0)  # 95 - 87 = 8 -> 8/20 = 0.40 > 0.35
    assert m_new.on_bar_close(anom_short, atr_prev=5.0) is None
    assert m_new.state == CycleState.FORMANDO_CA
    assert len(m_new.ca_buffer) == 1
    assert m_new.ca_buffer[0] == anom_short  # Section 5.4: included as candle 1 of 4!

    # ABORTAR_CICLO
    cfg_abort = FimatheConfig(kid_bengala_enabled=True, max_candle_atr_mult=2.5, max_breakout_extension=0.35, breakout_action="ABORTAR_CICLO")
    m_ab = FimatheCycleMachine(cfg_abort)
    m_ab.on_trigger(0, pd.Timestamp("2025-01-01 00:00:00+00:00"))
    for i in range(4):
        m_ab.on_bar_close(_candle(i, 100, 105, 95, 100), atr_prev=5.0)
    m_ab.on_bar_close(_candle(4, 104, 107, 103, 106), atr_prev=5.0)
    assert m_ab.on_bar_close(anom_short, atr_prev=5.0) is None
    assert m_ab.state == CycleState.POS_ENCERRAMENTO
    assert m_ab.ciclos_sem_entrada == 1


def test_sizing_quantization_min_lot_margin_costs_and_funding():
    # Build synthetic day: trigger 00:00 (bars 0..3 CA [99, 101], H=2), bar 4 C1 UP (close=102 -> box [99, 103]),
    # bar 5 breakout LONG (close=103.5), bar 6 entry at open=103.5, bar 7 holds across 00:35 (funding!), bar 8 hits TP1=106.8
    rows = [
        (100.0, 101.0, 99.0, 100.0),  # 00:00
        (100.0, 101.0, 99.0, 100.0),  # 00:05
        (100.0, 101.0, 99.0, 100.0),  # 00:10
        (100.0, 101.0, 99.0, 100.0),  # 00:15 -> CA complete
        (100.0, 102.5, 99.5, 102.0),  # 00:20 -> C1 UP -> box [99, 103], H=2, box_h=4
        (102.0, 104.0, 101.5, 103.5), # 00:25 -> LONG breakout
        (103.5, 104.0, 102.0, 103.8), # 00:30 -> Entry fill at open=103.5
        (103.8, 104.5, 103.0, 104.0), # 00:35 -> Funding settlement here!
        (104.0, 108.0, 103.5, 107.0), # 00:40 -> TP1 hit (103 + 4 - 0.2 = 106.8)
    ]
    df = _make_df(rows)
    funding_ts = pd.Timestamp("2025-01-01 00:35:00+00:00")
    funding_map = {funding_ts: 0.001}  # +0.1% positive funding -> LONG pays

    cfg = FimatheConfig(kid_bengala_enabled=False, initial_capital_usdt=1000.0, risk_pct=0.01)
    res = run_fimathe_backtest(df, cfg, funding_map=funding_map)
    assert res["metrics"]["operational"]["trades"] == 1
    tr = res["trades"][0]
    assert tr["exit_reason"] == "TP1"
    assert tr["contracts"] >= 1
    assert math.isclose(tr["qty_base"], tr["contracts"] * 0.1, rel_tol=1e-6)
    assert tr["planned_risk_usdt"] <= 10.0 + 1e-6  # never exceeds 1% risk budget
    assert tr["fees_usdt"] > 0 and tr["spread_usdt"] > 0 and tr["slippage_usdt"] > 0
    assert tr["funding_pnl_usdt"] < 0  # LONG paid positive funding

    # Min-lot rejection: tiny capital ($10 -> 1% risk = $0.10) vs huge stop distance must NOT force 1 contract above risk!
    cfg_tiny = FimatheConfig(kid_bengala_enabled=False, initial_capital_usdt=10.0, risk_pct=0.01)
    res_tiny = run_fimathe_backtest(df, cfg_tiny)
    assert res_tiny["metrics"]["operational"]["trades"] == 0
    assert res_tiny["metrics"]["operational"]["rejeicoes_lote_minimo"] == 1


def test_intrabar_ambiguity_and_no_premature_be_or_pullback_exit():
    # Setup: CA [95, 105] H=10 -> C1 UP box [95, 115], SL=94.5, TP1=134.0, TP2=154.0
    base_rows = [
        (100.0, 105.0, 95.0, 100.0),  # 00:00
        (100.0, 105.0, 95.0, 100.0),  # 00:05
        (100.0, 105.0, 95.0, 100.0),  # 00:10
        (100.0, 105.0, 95.0, 100.0),  # 00:15
        (100.0, 107.0, 99.0, 106.0),  # 00:20 C1 UP
        (106.0, 117.0, 105.0, 116.0), # 00:25 Breakout LONG
        (116.0, 125.0, 96.0, 110.0),  # 00:30 Entry 116; deep pullback to 96 (above SL 94.5) must NOT exit!
    ]

    # Case A: Simultaneous SL (94.5) and TP1 (134.0) on bar 7 -> conservative chooses SL, optimistic chooses TP1
    rows_ambig = base_rows + [(110.0, 136.0, 94.0, 120.0)]
    df_ambig = _make_df(rows_ambig)

    res_cons = run_fimathe_backtest(
        df_ambig, FimatheConfig(kid_bengala_enabled=False, intrabar_resolution="CONSERVATIVE_SL_FIRST")
    )
    assert res_cons["metrics"]["operational"]["ambiguidades_intrabar"] == 1
    assert res_cons["trades"][0]["exit_reason"] == "SL"

    res_opt = run_fimathe_backtest(
        df_ambig, FimatheConfig(kid_bengala_enabled=False, intrabar_resolution="OPTIMISTIC_TP_FIRST")
    )
    assert res_opt["metrics"]["operational"]["ambiguidades_intrabar"] == 1
    assert res_opt["trades"][0]["exit_reason"] == "TP1"

    # Case B: Target TP2 -> price goes to 130 (< TP1=134) then pulls back to 116 (entry): must NOT stop out at BE before TP1!
    # Then hits TP1=134 on bar 8, moving SL to entry_exec (~116.017), then hits BE on bar 9!
    rows_tp2 = base_rows + [
        (110.0, 130.0, 115.0, 115.5), # bar 7: below TP1 (134), crosses entry (116) -> no premature BE!
        (115.5, 135.0, 115.5, 134.5), # bar 8: hits TP1 (134.0) -> moves SL to entry_exec (~116.017), not TP2 (154)
        (134.5, 134.5, 115.0, 115.5), # bar 9: hits BE stop at entry_exec!
    ]
    res_tp2 = run_fimathe_backtest(
        _make_df(rows_tp2), FimatheConfig(kid_bengala_enabled=False, initial_target="TP_2")
    )
    assert res_tp2["metrics"]["operational"]["trades"] == 1
    assert res_tp2["trades"][0]["exit_reason"] == "BE"
    assert res_tp2["trades"][0]["net_pnl_usdt"] < 0  # price BE is slightly negative after fees/slippage!


def test_flips_on_stop_take_max_flips_and_pcm_causal_candle_1():
    # Setup: CA [95, 105] H=10 -> C1 UP box [95, 115], SL=94.5, TP1=134.0
    # Opposite SHORT levels: SL=115.5, TP1=76.0
    rows = [
        (100.0, 105.0, 95.0, 100.0),  # 0: 00:00
        (100.0, 105.0, 95.0, 100.0),  # 1: 00:05
        (100.0, 105.0, 95.0, 100.0),  # 2: 00:10
        (100.0, 105.0, 95.0, 100.0),  # 3: 00:15
        (100.0, 107.0, 99.0, 106.0),  # 4: 00:20 C1 UP
        (106.0, 117.0, 105.0, 116.0), # 5: 00:25 Breakout LONG
        (116.0, 117.0, 115.0, 116.0), # 6: 00:30 Entry LONG at 116
        (116.0, 116.0, 94.0, 94.2),   # 7: 00:35 SL hit (94.5)!
        (94.2, 95.0, 93.0, 93.5),     # 8: 00:40 Flip SHORT enters at OPEN (94.2), NOT retroactive 94.5!
        (93.5, 94.0, 75.0, 75.5),     # 9: 00:45 Flip SHORT hits TP1 (76.0)!
        (75.5, 76.0, 74.0, 75.0),     # 10: 00:50 No second flip since max_flips=1
    ]
    df = _make_df(rows)

    # At max_leverage=5.0, flip SL (115.5) vs open (94.2) is 22.6% (>19.3% liq distance), so margin guard rejects it:
    cfg_flip_5x = FimatheConfig(
        kid_bengala_enabled=False,
        initial_target="TP_2",
        flip_on_stop="ATIVO_TAKE_1_EMPATE",
        flip_on_post_take="ATIVO",
        max_flips=1,
        max_leverage=5.0,
    )
    res_flip_5x = run_fimathe_backtest(df, cfg_flip_5x)
    assert len(res_flip_5x["trades"]) == 1
    assert res_flip_5x["metrics"]["operational"]["rejeicoes_margem"] == 1

    # At max_leverage=2.0 (liq dist ~49.3%), the flip executes cleanly at bar 8 open:
    cfg_flip = FimatheConfig(
        kid_bengala_enabled=False,
        initial_target="TP_2",
        flip_on_stop="ATIVO_TAKE_1_EMPATE",
        flip_on_post_take="ATIVO",
        max_flips=1,
        max_leverage=2.0,
    )
    res_flip = run_fimathe_backtest(df, cfg_flip)
    assert len(res_flip["trades"]) == 2
    t0, t1 = res_flip["trades"]
    assert t0["side"] == "LONG" and t0["exit_reason"] == "SL" and t0["is_flip"] is False
    assert t1["side"] == "SHORT" and t1["is_flip"] is True and t1["flip_mode"] == "ATIVO_TAKE_1_EMPATE"
    assert t1["entry_mid_px"] == 94.2  # Next bar open, not SL price 94.5
    assert math.isclose(t1["active_tp"], 76.0)  # TP1 enforced by ATIVO_TAKE_1_EMPATE
    assert t1["exit_reason"] == "TP1"

    # PCM must prohibit flips and TP2
    with pytest.raises(ValueError):
        FimatheConfig(mode="PCM", flip_on_stop="ATIVO")
    with pytest.raises(ValueError):
        FimatheConfig(mode="PCM", initial_target="TP_2")

    # PCM causal inclusion of exit candle as candle 1 of 4:
    # Bar 7 closes LONG at SL (94.5), its high=116, low=94.0 -> bar 7 becomes candle 1 of new CA!
    # Bars 8, 9, 10 become candles 2, 3, 4 -> new CA high=116, low=74 -> H=42; bar 11 can establish C1!
    rows_pcm = rows + [
        (75.0, 75.0, 70.0, 72.0), # bar 11: close 72 < 74 -> C1 DOWN!
    ]
    res_pcm = run_fimathe_backtest(_make_df(rows_pcm), FimatheConfig(mode="PCM", kid_bengala_enabled=False))
    # 1st CA formed at bar 3, 2nd CA formed at bar 10 (using exit bar 7 as candle 1 of 4!), C1 at bar 11
    assert res_pcm["metrics"]["structural"]["canais_formados"] == 2
    assert res_pcm["metrics"]["operational"]["trades"] == 1  # No flip after bar 7 SL


def test_tres_sessoes_independence_and_aggregate_risk_cap():
    # 3 sessions at 00:00, 08:00, 13:00 UTC -> run 1 full day (288 bars) where all 3 enter LONG and stay open
    n_bars = 288
    ts = pd.date_range("2025-01-01 00:00:00+00:00", periods=n_bars, freq="5min", tz="UTC")
    # Flat baseline price with clean upward drift after each session's 4 candles
    opens = np.full(n_bars, 100.0)
    highs = np.full(n_bars, 101.0)
    lows = np.full(n_bars, 99.0)
    closes = np.full(n_bars, 100.0)

    # Session 1 (00:00 -> idx 0..3 CA [99, 101], idx 4 C1 UP close=101.5 -> box [99, 103], idx 5 LONG close=103.5)
    highs[4] = 102.0; closes[4] = 101.5
    highs[5] = 104.0; closes[5] = 103.5
    opens[6] = 103.5

    # Session 2 (08:00 -> idx 96..99 CA, idx 100 C1 UP, idx 101 LONG)
    highs[100] = 102.0; closes[100] = 101.5
    highs[101] = 104.0; closes[101] = 103.5
    opens[102] = 103.5

    # Session 3 (13:00 -> idx 156..159 CA, idx 160 C1 UP, idx 161 LONG)
    highs[160] = 102.0; closes[160] = 101.5
    highs[161] = 104.0; closes[161] = 103.5
    opens[162] = 103.5

    # Close all at bar 200 via TP1=106.8
    highs[200] = 108.0; closes[200] = 107.0

    df = pd.DataFrame({
        "timestamp": ts,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": np.full(n_bars, 100.0),
    })

    # With max_concurrent_risk_pct = 0.03 and risk_pct = 0.01, all 3 concurrent sessions should fill!
    res3 = run_fimathe_backtest(
        df, FimatheConfig(mode="TRES_SESSOES", kid_bengala_enabled=False, risk_pct=0.01, max_concurrent_risk_pct=0.03)
    )
    assert res3["metrics"]["operational"]["trades"] == 3
    assert res3["metrics"]["operational"]["peak_concurrent_positions"] == 3

    # With max_concurrent_risk_pct = 0.015 and risk_pct = 0.01, only 1 concurrent position allowed -> 2nd & 3rd rejected!
    res1 = run_fimathe_backtest(
        df, FimatheConfig(mode="TRES_SESSOES", kid_bengala_enabled=False, risk_pct=0.01, max_concurrent_risk_pct=0.015)
    )
    assert res1["metrics"]["operational"]["trades"] == 1
    assert res1["metrics"]["operational"]["rejeicoes_margem"] == 2


def test_strict_prefix_invariance_and_zero_lookahead():
    rng = np.random.default_rng(123)
    n = 600
    ts = pd.date_range("2025-01-01 00:00:00+00:00", periods=n, freq="5min", tz="UTC")
    closes = 100.0 + np.cumsum(rng.normal(0, 0.4, size=n))
    opens = np.roll(closes, 1); opens[0] = 100.0
    highs = np.maximum(opens, closes) + rng.uniform(0.1, 0.6, size=n)
    lows = np.minimum(opens, closes) - rng.uniform(0.1, 0.6, size=n)
    df_full = pd.DataFrame({"timestamp": ts, "open": opens, "high": highs, "low": lows, "close": closes, "volume": np.full(n, 100.0)})

    cutoff = 350
    df_corrupted_future = df_full.copy()
    df_corrupted_future.loc[cutoff:, ["open", "high", "low", "close"]] *= 50.0  # Extreme shock strictly after cutoff

    for mode in ("ABERTURA_DIA", "TRES_SESSOES", "PCM"):
        cfg = FimatheConfig(mode=mode, kid_bengala_enabled=True)
        r_short = run_fimathe_backtest(df_full.iloc[:cutoff].copy(), cfg, eval_start_idx=0, eval_end_idx=cutoff)
        r_long_corrupt = run_fimathe_backtest(df_corrupted_future, cfg, eval_start_idx=0, eval_end_idx=cutoff)
        assert r_short["metrics"] == r_long_corrupt["metrics"]
        assert r_short["trades"] == r_long_corrupt["trades"]

    # Also verify causal ATR does not leak bar t into atr[t-1]
    atr_short = compute_causal_atr(highs[:cutoff], lows[:cutoff], closes[:cutoff], period=14)
    atr_corrupt = compute_causal_atr(
        df_corrupted_future["high"].to_numpy(),
        df_corrupted_future["low"].to_numpy(),
        df_corrupted_future["close"].to_numpy(),
        period=14,
    )
    assert np.allclose(atr_short[14:], atr_corrupt[14:cutoff], equal_nan=True)


def test_phase1_baseline_hash_preserved():
    assert FimatheConfig().config_hash() == "a525ccc4dd5afe8e"


def test_pcm_deadlock_k0_and_k1_k2_k3_k4_continuity():
    # Build synthetic dataset where cycle 1 forms CA [99, 101] H=2, C1 UP [99, 103],
    # bar 5 breaks out massively to 108 (> 35% extension -> Kid Bengala!), and price keeps rising to 130
    # then stabilizes at [129, 131] for 300 bars (spanning 00:00 UTC next day for K4!)
    rows = [
        (100.0, 101.0, 99.0, 100.0),  # 0: CA1
        (100.0, 101.0, 99.0, 100.0),  # 1: CA2
        (100.0, 101.0, 99.0, 100.0),  # 2: CA3
        (100.0, 101.0, 99.0, 100.0),  # 3: CA4 -> [99, 101]
        (100.0, 102.5, 99.5, 102.0),  # 4: C1 UP -> box [99, 103]
        (102.0, 109.0, 101.5, 108.0), # 5: Kid Bengala breakout (+5 / 4 = 1.25 > 0.35), never returns!
    ]
    # Stay above box [99, 103] permanently and form new trending action later
    for i in range(6, 310):
        base = 115.0 + (0.0 if i < 20 else 5.0)
        if i == 15:
            rows.append((base, base + 3.0, base - 0.5, base + 2.5))  # breakout helper
        elif i == 16:
            rows.append((base + 2.5, base + 4.0, base + 2.0, base + 3.5))
        elif i == 25:
            rows.append((120.0, 130.0, 119.5, 128.0))
        else:
            rows.append((base, base + 1.0, base - 1.0, base))

    df = _make_df(rows, start_ts="2025-01-01 23:00:00+00:00")

    # K0 legacy stalls permanently in AGUARDANDO_RETORNO_CAIXA
    r_k0 = run_fimathe_backtest(df, FimatheConfig(mode="PCM", kid_bengala_enabled=True))
    assert r_k0["metrics"]["pcm"]["end_state"] == "AGUARDANDO_RETORNO_CAIXA"
    assert r_k0["metrics"]["pcm"]["stalled_tail_bars"] > 200
    assert r_k0["metrics"]["operational"]["trades"] == 0

    # K1 CRIAR_NOVO_CANAL includes bar 5 without infinite recursion even with low ATR
    r_k1 = run_fimathe_backtest(
        df, FimatheConfig(backtester_version="2.0.0", mode="PCM", breakout_action="CRIAR_NOVO_CANAL")
    )
    assert r_k1["metrics"]["pcm"]["stalled_tail_bars"] == 0
    assert r_k1["metrics"]["continuity"]["ciclos_reconstruidos"] >= 1
    assert r_k1["metrics"]["structural"]["canais_formados"] >= 2

    # K2 ABORTAR_CICLO + pcm_abort_restart_next_bar restarts cleanly on next bar
    r_k2 = run_fimathe_backtest(
        df,
        FimatheConfig(
            backtester_version="2.0.0",
            mode="PCM",
            breakout_action="ABORTAR_CICLO",
            pcm_abort_restart_next_bar=True,
        ),
    )
    assert r_k2["metrics"]["pcm"]["stalled_tail_bars"] == 0
    assert r_k2["metrics"]["continuity"]["ciclos_reconstruidos"] >= 1

    # K3 expiration (4 bars) expires AGUARDANDO_RETORNO_CAIXA cleanly without retroaction
    r_k3 = run_fimathe_backtest(
        df, FimatheConfig(backtester_version="2.0.0", mode="PCM", wait_return_max_bars=4)
    )
    assert r_k3["metrics"]["pcm"]["stalled_tail_bars"] == 0
    assert r_k3["metrics"]["continuity"]["expiracoes_retorno"] >= 1

    # K4 daily re-anchor (00:00 UTC) clears deadlock at next 00:00 UTC bar
    r_k4 = run_fimathe_backtest(
        df, FimatheConfig(backtester_version="2.0.0", mode="PCM", wait_return_reanchor_utc="00:00")
    )
    assert r_k4["metrics"]["pcm"]["stalled_tail_bars"] == 0
    assert r_k4["metrics"]["continuity"]["expiracoes_retorno"] >= 1


def test_c3_conservative_maker_tp_missed_touch_partial_fill_and_sl_remainder():
    # CA [99, 101] H=2 -> C1 UP box [99, 103], SL=98.9, TP1=106.8 (tick_size=0.01)
    base_rows = [
        (100.0, 101.0, 99.0, 100.0),  # 0
        (100.0, 101.0, 99.0, 100.0),  # 1
        (100.0, 101.0, 99.0, 100.0),  # 2
        (100.0, 101.0, 99.0, 100.0),  # 3
        (100.0, 102.5, 99.5, 102.0),  # 4: C1 UP
        (102.0, 104.0, 101.5, 103.5), # 5: Breakout LONG
        (103.5, 104.0, 102.0, 103.8), # 6: Entry fill at 103.5
    ]

    # Case 1: Touch exact TP1 (106.80) without penetration (0 ticks < 1 tick min) -> missed! Then SL hit at bar 8!
    rows_miss = base_rows + [
        (103.8, 106.80, 103.0, 104.0), # 7: Exact touch, 0 penetration -> NOT filled!
        (104.0, 104.0, 98.0, 98.5),    # 8: Hits SL (98.9)!
    ]
    cfg_c3 = FimatheConfig(
        backtester_version="2.0.0",
        mode="PCM",
        kid_bengala_enabled=False,
        tick_size=0.01,
        execution_cost_model="C3_MAKER_TP_CONSERVATIVE",
        maker_tp_min_penetration_ticks=1,
        maker_tp_full_penetration_ticks=2,
        maker_tp_partial_fill_frac=0.5,
    )
    r_miss = run_fimathe_backtest(_make_df(rows_miss), cfg_c3)
    assert r_miss["metrics"]["operational"]["missed_tp_touches"] == 1
    assert r_miss["metrics"]["operational"]["trades"] == 1
    assert r_miss["trades"][0]["exit_reason"] == "SL"
    assert r_miss["trades"][0]["exit_bar_idx"] == 8  # Did not exit or restart PCM on bar 7!

    # Case 2: Shallow penetration (106.81 = 1 tick, < 2 ticks full) -> 50% partial maker fill on bar 7,
    # position stays open and PCM does NOT restart until remaining 50% hits SL on bar 8!
    rows_part = base_rows + [
        (103.8, 106.81, 103.0, 104.0), # 7: Partial fill (1 tick penetration)
        (104.0, 104.0, 98.0, 98.5),    # 8: Remaining qty hits SL!
    ]
    r_part = run_fimathe_backtest(_make_df(rows_part), cfg_c3)
    assert r_part["metrics"]["operational"]["partial_fills"] == 1
    assert r_part["metrics"]["operational"]["trades"] == 1
    assert r_part["trades"][0]["partial_fills"] == 1
    assert r_part["trades"][0]["exit_reason"] == "SL"
    assert r_part["trades"][0]["exit_bar_idx"] == 8
    # Combined PnL must be strictly greater than full SL (since 50% closed at TP1!)
    assert r_part["trades"][0]["net_pnl_usdt"] > r_miss["trades"][0]["net_pnl_usdt"]


def test_c4_stress_cost_to_box_filter_multiasset_m15_and_fixed_replay():
    # Verify distinct KuCoin contract specs per asset
    base = FimatheConfig(backtester_version="2.0.0", mode="PCM")
    for sym in ("SOL/USDT:USDT", "BTC/USDT:USDT", "ETH/USDT:USDT", "BNB/USDT:USDT"):
        ac = config_for_asset(base, sym, "15m")
        assert ac.contract_size == KUCOIN_CONTRACT_SPECS[sym]["contract_size"]
        assert ac.tick_size == KUCOIN_CONTRACT_SPECS[sym]["tick_size"]
        assert ac.maintenance_margin_rate == KUCOIN_CONTRACT_SPECS[sym]["maintenance_margin_rate"]

    # Verify M15 causal aggregation drops incomplete boundary bins
    import importlib.util

    _ds_spec = importlib.util.spec_from_file_location(
        "apex_dinamics_datasets_for_fimathe_test",
        str(ROOT_DIR / "archived" / "apex_dinamics" / "backtests" / "datasets.py"),
    )
    assert _ds_spec is not None and _ds_spec.loader is not None
    _ds_mod = importlib.util.module_from_spec(_ds_spec)
    _ds_spec.loader.exec_module(_ds_mod)
    aggregate_ohlcv_causal = _ds_mod.aggregate_ohlcv_causal

    df_5m_10 = _make_df([(100.0, 101.0, 99.0, 100.5)] * 10, start_ts="2025-01-01 00:00:00+00:00")
    df_15m, rep_15m = aggregate_ohlcv_causal(df_5m_10, target_tf="15m", source_tf="5m")
    assert len(df_15m) == 3  # 00:00, 00:15, 00:30 (3 full bins); 00:45 (1 bar) dropped!
    assert rep_15m["incomplete_bins_dropped"] == 1

    # Verify cost_to_box filter + C4 stress + fixed-trade replay
    rows = [
        (100.0, 100.1, 100.0, 100.05), # 0: tiny H=0.1 -> box_h=0.2 (0.2% -> RT taker cost 0.15% = 75% of box!)
        (100.0, 100.1, 100.0, 100.05), # 1
        (100.0, 100.1, 100.0, 100.05), # 2
        (100.0, 100.1, 100.0, 100.05), # 3
        (100.05, 100.15, 100.02, 100.12), # 4: C1 UP -> box [100.0, 100.2]
        (100.12, 100.25, 100.10, 100.22), # 5: breakout LONG -> cost_to_box ~ 0.75 > 0.20!
        (100.22, 100.60, 100.20, 100.58), # 6: entry + TP1 (100.38)
    ]
    df_small = _make_df(rows)
    r_nofilt = run_fimathe_backtest(
        df_small, FimatheConfig(backtester_version="2.0.0", mode="ABERTURA_DIA", kid_bengala_enabled=False)
    )
    assert r_nofilt["metrics"]["operational"]["trades"] == 1

    r_filt = run_fimathe_backtest(
        df_small,
        FimatheConfig(backtester_version="2.0.0", mode="ABERTURA_DIA", kid_bengala_enabled=False, max_cost_to_box_ratio=0.20),
    )
    assert r_filt["metrics"]["operational"]["trades"] == 0
    assert r_filt["metrics"]["continuity"]["inviable_cost_to_box_rejected"] == 1

    # Fixed-trade replay reconciliation
    rep_c0 = replay_fixed_trades_under_costs(
        r_nofilt["trades"], FimatheConfig(backtester_version="2.0.0", execution_cost_model="C0_ZERO_COST")
    )
    rep_c4 = replay_fixed_trades_under_costs(
        r_nofilt["trades"],
        FimatheConfig(backtester_version="2.0.0", execution_cost_model="C4_EXECUTION_STRESS", stress_fee_mult=2.0, stress_slip_mult=3.0),
    )
    assert rep_c0["net_pnl_usdt"] == rep_c0["gross_pnl_usdt"]
    assert rep_c4["net_pnl_usdt"] < rep_c0["net_pnl_usdt"]

    # Prefix invariance for Phase 2 extensions (K1, K3, K4, C3)
    rng = np.random.default_rng(77)
    n = 400
    ts = pd.date_range("2025-01-01 00:00:00+00:00", periods=n, freq="5min", tz="UTC")
    cl = 100.0 + np.cumsum(rng.normal(0, 0.4, size=n))
    op = np.roll(cl, 1); op[0] = 100.0
    hi = np.maximum(op, cl) + rng.uniform(0.1, 0.5, size=n)
    lo = np.minimum(op, cl) - rng.uniform(0.1, 0.5, size=n)
    df_rand = pd.DataFrame({"timestamp": ts, "open": op, "high": hi, "low": lo, "close": cl, "volume": np.full(n, 100.0)})
    df_shock = df_rand.copy()
    cutoff = 250
    df_shock.loc[cutoff:, ["open", "high", "low", "close"]] *= 20.0
    for c_test in (
        FimatheConfig(backtester_version="2.0.0", mode="PCM", breakout_action="CRIAR_NOVO_CANAL"),
        FimatheConfig(backtester_version="2.0.0", mode="PCM", wait_return_max_bars=12, execution_cost_model="C3_MAKER_TP_CONSERVATIVE"),
        FimatheConfig(backtester_version="2.0.0", mode="PCM", wait_return_reanchor_utc="00:00"),
    ):
        a = run_fimathe_backtest(df_rand.iloc[:cutoff].copy(), c_test, eval_start_idx=0, eval_end_idx=cutoff)
        b = run_fimathe_backtest(df_shock, c_test, eval_start_idx=0, eval_end_idx=cutoff)
        assert a["metrics"] == b["metrics"]
        assert a["trades"] == b["trades"]


def test_fx_pip_tick_lot_sizing_currency_conversion_and_bid_ask_execution():
    # Specs & currency conversion check
    xau = FX_METAL_SPECS["XAUUSD"]
    eur = FX_METAL_SPECS["EURUSD"]
    assert math.isclose(lot_value_per_price_unit(xau), 100.0)
    assert math.isclose(lot_value_per_price_unit(eur), 100000.0)
    assert math.isclose(lot_value_per_price_unit(eur, quote_to_account_fx=1.2), 120000.0)

    # EURUSD M5 starting at 17:00 NY winter (22:00 UTC): CA [1.1000, 1.1020] H=0.0020 -> box [1.1000, 1.1040]
    # Variable spread = 0.0002 (2 pips) at entry hour -> LONG enters at Ask = Bid_open + 0.0002 (1x spread, no double count!)
    rows = [
        (1.1010, 1.1020, 1.1000, 1.1010), # 0: 22:00 UTC (17:00 NY) CA1
        (1.1010, 1.1020, 1.1000, 1.1010), # 1: CA2
        (1.1010, 1.1020, 1.1000, 1.1010), # 2: CA3
        (1.1010, 1.1020, 1.1000, 1.1010), # 3: CA4
        (1.1010, 1.1028, 1.1008, 1.1025), # 4: C1 UP -> box [1.1000, 1.1040], SL=1.0999, TP1=1.1078
        (1.1025, 1.1045, 1.1022, 1.1042), # 5: Breakout LONG
        (1.1042, 1.1046, 1.1038, 1.1044), # 6: Entry LONG at Ask = 1.1042 + 0.0002 = 1.1044
        (1.1044, 1.1082, 1.1040, 1.1080), # 7: Bid hits TP1 (1.1078)
    ]
    df = _make_df(rows, start_ts="2025-01-06 22:00:00+00:00")
    sp_hr = {22: 0.0002, 23: 0.0002}
    cfg = FimatheConfig(backtester_version="3.0.0", symbol="EURUSD", timeframe="5m", mode="ABERTURA_DIA", kid_bengala_enabled=False)
    res = run_fx_backtest(df, cfg, eur, spread_by_hour=sp_hr, swap_enabled=False)
    assert res["metrics"]["operational"]["trades"] == 1
    tr = res["trades"][0]
    assert math.isclose(tr["entry_exec_px"], 1.1044, abs_tol=1e-6)
    assert math.isclose(tr["exit_exec_px"], 1.1078, abs_tol=1e-6)
    # Verify exact 1x spread cost (not 2x!) and $7/lot commission
    expected_sp = 0.0002 * tr["contracts"] * 100000.0
    assert math.isclose(tr["spread_usdt"], expected_sp, rel_tol=1e-5)
    assert math.isclose(tr["fees_usdt"], 7.0 * tr["contracts"], rel_tol=1e-5)
    assert tr["planned_risk_usdt"] <= 10.0 + 1e-6

    # Min-lot rejection: tiny capital ($5 -> $0.05 risk) must NOT force 0.01 lot
    res_tiny = run_fx_backtest(df, replace(cfg, initial_capital_usdt=5.0), eur, spread_by_hour=sp_hr)
    assert res_tiny["metrics"]["operational"]["trades"] == 0
    assert res_tiny["metrics"]["operational"]["rejeicoes_lote_minimo"] == 1


def test_fx_swap_triple_wednesday_weekend_gap_and_iana_dst_sessions():
    eur = FX_METAL_SPECS["EURUSD"]
    # DST calendar check: Winter (Jan) vs Summer (Jul)
    ts_winter = pd.date_range("2025-01-15 00:00:00+00:00", periods=288, freq="5min", tz="UTC")
    ts_summer = pd.date_range("2025-07-15 00:00:00+00:00", periods=288, freq="5min", tz="UTC")
    tr_w = precompute_session_triggers(ts_winter, eur, "TRES_SESSOES")
    tr_s = precompute_session_triggers(ts_summer, eur, "TRES_SESSOES")
    # London 08:00 local = 08:00 UTC in Jan, 07:00 UTC in Jul
    lon_w = ts_winter[tr_w["LONDRES"]][0]
    lon_s = ts_summer[tr_s["LONDRES"]][0]
    assert lon_w.hour == 8 and lon_s.hour == 7
    # NY 08:00 local = 13:00 UTC in Jan, 12:00 UTC in Jul
    ny_w = ts_winter[tr_w["NOVA_YORK"]][0]
    ny_s = ts_summer[tr_s["NOVA_YORK"]][0]
    assert ny_w.hour == 13 and ny_s.hour == 12

    # Rollover triple Wednesday swap check (2025-01-15 is Wednesday -> 17:00 NY = 22:00 UTC)
    is_roll, is_trip = precompute_rollover_flags(ts_winter, eur)
    roll_ts = ts_winter[is_roll]
    assert len(roll_ts) == 1 and roll_ts[0].hour == 22
    assert bool(is_trip[is_roll][0]) is True

    # Weekend gap guard: 2 candles before weekend, 48h jump, 2 candles after -> must NOT form a 4-candle CA!
    ts_gap = list(pd.date_range("2025-01-17 21:45:00+00:00", periods=3, freq="5min", tz="UTC")) + list(
        pd.date_range("2025-01-19 22:00:00+00:00", periods=6, freq="5min", tz="UTC")
    )
    df_gap = pd.DataFrame({
        "timestamp": ts_gap,
        "open": [1.10] * 9,
        "high": [1.11] * 9,
        "low": [1.09] * 9,
        "close": [1.10] * 9,
        "volume": [10.0] * 9,
    })
    cfg_gap = FimatheConfig(backtester_version="3.0.0", symbol="EURUSD", timeframe="5m", mode="PCM", kid_bengala_enabled=False)
    r_gap = run_fx_backtest(df_gap, cfg_gap, eur)
    assert r_gap["metrics"]["structural"]["canais_invalidos_gap"] >= 1


def test_fx_flips_v1_v2_v3_max_flips_and_consolidated_risk():
    xau = FX_METAL_SPECS["XAUUSD"]
    # XAUUSD 18:00 NY winter = 23:00 UTC: CA [2000, 2010] H=10, C1 UP [2000, 2020]
    # SL_LONG=1999.5, TP1_LONG=2039.0; Opp SHORT: SL_SHORT=2020.5, TP1_SHORT=1981.0, TP2_SHORT=1961.0
    base_rows = [
        (2005, 2010, 2000, 2005), # 0: 23:00 UTC (18:00 NY)
        (2005, 2010, 2000, 2005), # 1
        (2005, 2010, 2000, 2005), # 2
        (2005, 2010, 2000, 2005), # 3
        (2005, 2014, 2004, 2012), # 4: C1 UP -> box [2000, 2020]
        (2012, 2023, 2011, 2021), # 5: Breakout LONG
        (2021, 2022, 2019, 2020), # 6: Entry LONG
    ]

    # V1_STOP_TAKE1 & V2_STOP_TAKE2 (after LONG SL hit at bar 7)
    rows_stop = base_rows + [
        (2020, 2020, 1998, 1999), # 7: LONG hits SL (1999.5)!
        (1999, 2000, 1995, 1996), # 8: Flip SHORT opens at Bid 1999
        (1996, 1997, 1980, 1980), # 9: Hits TP1_SHORT (1981.0)!
        (1980, 1999, 1979, 1998), # 10: Wait/pullback for V2 (no premature BE before TP1; BE triggered if hits 1999!)
        (1998, 1999, 1960, 1960), # 11: Hits TP2_SHORT (1961.0)
    ]
    df_stop = _make_df(rows_stop, start_ts="2025-01-05 23:00:00+00:00")
    cfg_v1 = FimatheConfig(backtester_version="3.0.0", symbol="XAUUSD", mode="ABERTURA_DIA", kid_bengala_enabled=False, flip_on_stop="ATIVO_TAKE_1_EMPATE", max_flips=1, initial_capital_usdt=5000.0)
    r_v1 = run_fx_backtest(df_stop, cfg_v1, xau, spread_by_hour={h: 0.20 for h in range(24)}, swap_enabled=False)
    assert len(r_v1["trades"]) == 2
    assert r_v1["trades"][1]["is_flip"] is True and r_v1["trades"][1]["exit_reason"] == "TP1"
    assert r_v1["metrics"]["flips"]["flip_trades"] == 1

    cfg_v2 = FimatheConfig(backtester_version="3.0.0", symbol="XAUUSD", mode="ABERTURA_DIA", kid_bengala_enabled=False, flip_on_stop="ATIVO_TAKE_2", max_flips=1, initial_capital_usdt=5000.0)
    r_v2 = run_fx_backtest(df_stop, cfg_v2, xau, spread_by_hour={h: 0.20 for h in range(24)}, swap_enabled=False)
    assert len(r_v2["trades"]) == 2
    assert r_v2["trades"][1]["exit_reason"] == "BE"  # Hit TP1 at bar 9 -> moved SL to 1999 -> hit BE at bar 10!

    # V3_POST_TAKE1 (ATIVO_ROMPIMENTO_OPOSTO): LONG hits TP1 (2039), then breaks below box_bottom (2000) -> 1 flip SHORT!
    rows_post = base_rows + [
        (2020, 2042, 2019, 2040), # 7: LONG hits TP1 (2039)
        (2040, 2045, 2035, 2042), # 8: Breaks top again -> MUST ignore (only opposite side allowed!)
        (2042, 2042, 1995, 1997), # 9: Breaks below box_bottom (2000) -> queues flip SHORT!
        (1997, 1998, 1980, 1980), # 10: Enters SHORT & hits TP1 (1981)!
        (1980, 2025, 1979, 2023), # 11: Breaks top again -> MUST ignore (max_flips=1)
    ]
    df_post = _make_df(rows_post, start_ts="2025-01-05 23:00:00+00:00")
    cfg_v3 = FimatheConfig(backtester_version="3.0.0", symbol="XAUUSD", mode="ABERTURA_DIA", kid_bengala_enabled=False, flip_on_post_take="ATIVO_ROMPIMENTO_OPOSTO", max_flips=1, initial_capital_usdt=5000.0)
    r_v3 = run_fx_backtest(df_post, cfg_v3, xau, spread_by_hour={h: 0.20 for h in range(24)}, swap_enabled=False)
    assert len(r_v3["trades"]) == 2
    assert r_v3["trades"][0]["exit_reason"] == "TP1"
    assert r_v3["trades"][1]["side"] == "SHORT" and r_v3["trades"][1]["flip_mode"] == "ATIVO_ROMPIMENTO_OPOSTO"


def test_fx_pcm_m1_aggregation_tick_touch_causality_and_prefix_invariance():
    # M1 -> M5 & M15 aggregation dropping incomplete bins
    df_m1 = _make_df([(2000.0, 2001.0, 1999.0, 2000.5)] * 17, start_ts="2025-01-06 00:00:00+00:00")
    # Fix timestamps to 1min frequency
    df_m1["timestamp"] = pd.date_range("2025-01-06 00:00:00+00:00", periods=17, freq="1min", tz="UTC")
    df_m5, rep5 = aggregate_fx_ohlcv_causal(df_m1, "5m", "XAUUSD")
    df_m15, rep15 = aggregate_fx_ohlcv_causal(df_m1, "15m", "XAUUSD")
    assert len(df_m5) == 3 and rep5["incomplete_bins_dropped"] == 1
    assert len(df_m15) == 1 and rep15["incomplete_bins_dropped"] == 1

    # Causal tick-level TOQUE_PRECO inside same M5 bar:
    # M5 bars 0..3 form CA [2000, 2010] (H=10). In M5 bar 4:
    # Tick sequence A (C1 UP first @ 2011 -> then box_top touch @ 2021) MUST trigger LONG entry inside bar 4!
    xau = FX_METAL_SPECS["XAUUSD"]
    m5_rows = [
        (2005, 2010, 2000, 2005), # 0: 23:00 UTC (18:00 NY)
        (2005, 2010, 2000, 2005), # 1
        (2005, 2010, 2000, 2005), # 2
        (2005, 2010, 2000, 2005), # 3 -> CA complete
        (2005, 2022, 2004, 2021), # 4 -> C1 + box touch inside bar 4
        (2021, 2042, 2020, 2041), # 5 -> hits TP1 (2039)
    ]
    df_m5_tk = _make_df(m5_rows, start_ts="2025-01-05 23:00:00+00:00")
    t4 = pd.Timestamp("2025-01-05 23:20:00+00:00")
    t5 = pd.Timestamp("2025-01-05 23:25:00+00:00")
    ticks_seq = pd.DataFrame({
        "timestamp": [
            pd.Timestamp("2025-01-05 23:00:10+00:00"),
            t4 + pd.Timedelta(seconds=10), # tick 1: bid=2011 > 2010 -> C1 UP -> box [2000, 2020]
            t4 + pd.Timedelta(seconds=30), # tick 2: ask=2021.2 > 2020 -> LONG entry!
            t5 + pd.Timedelta(seconds=10), # tick 3: bid=2040 >= TP1 (2039) -> TP1!
        ],
        "bid": [2005.0, 2011.0, 2021.0, 2040.0],
        "ask": [2005.2, 2011.2, 2021.2, 2040.2],
    })
    cfg_tk = FimatheConfig(backtester_version="3.0.0", symbol="XAUUSD", timeframe="5m", mode="ABERTURA_DIA", kid_bengala_enabled=False, initial_capital_usdt=5000.0)
    tk_res = run_tick_touch_vs_close_study(ticks_seq, df_m5_tk, cfg_tk, xau)
    assert tk_res["toque_preco_tick_causal"]["same_m5_bar_c1_and_entry"] == 1
    assert tk_res["toque_preco_tick_causal"]["trades"] == 1

    # Prefix invariance for run_fx_backtest + PCM M1 + preservation of crypto hashes
    assert FimatheConfig().config_hash() == "a525ccc4dd5afe8e"
    assert FimatheConfig(backtester_version="2.0.0", mode="PCM", kid_bengala_enabled=True, breakout_action="ESPERAR_RETORNO_CAIXA", wait_return_max_bars=12).config_hash() == "ad8d269f90609574"

    rng = np.random.default_rng(99)
    n = 400
    ts = pd.date_range("2025-01-06 00:00:00+00:00", periods=n, freq="1min", tz="UTC")
    cl = 2000.0 + np.cumsum(rng.normal(0, 0.8, size=n))
    op = np.roll(cl, 1); op[0] = 2000.0
    hi = np.maximum(op, cl) + rng.uniform(0.2, 1.0, size=n)
    lo = np.minimum(op, cl) - rng.uniform(0.2, 1.0, size=n)
    df_m1_fx = pd.DataFrame({"timestamp": ts, "open": op, "high": hi, "low": lo, "close": cl, "volume": np.full(n, 10.0)})
    df_m1_shock = df_m1_fx.copy()
    df_m1_shock.loc[250:, ["open", "high", "low", "close"]] *= 10.0
    cfg_pcm_m1 = FimatheConfig(backtester_version="3.0.0", symbol="XAUUSD", timeframe="1m", mode="PCM", wait_return_max_bars=12)
    r_a = run_fx_backtest(df_m1_fx.iloc[:250].copy(), cfg_pcm_m1, xau, eval_start_idx=0, eval_end_idx=250)
    r_b = run_fx_backtest(df_m1_shock, cfg_pcm_m1, xau, eval_start_idx=0, eval_end_idx=250)
    assert r_a["metrics"] == r_b["metrics"]
    assert r_a["trades"] == r_b["trades"]
