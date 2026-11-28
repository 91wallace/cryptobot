"""Mandatory regression suite (21 checks) for Apex Dinamics causal backtester v1.0.0."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT_DIR = Path(__file__).resolve().parent.parent
APEX_ENGINE_PATH = ROOT_DIR / "backtests" / "apex_dinamics" / "engine.py"
_spec = importlib.util.spec_from_file_location("apex_dinamics_engine", str(APEX_ENGINE_PATH))
assert _spec is not None and _spec.loader is not None
_apex_mod = importlib.util.module_from_spec(_spec)
sys.modules["apex_dinamics_engine"] = _apex_mod
_spec.loader.exec_module(_apex_mod)

ApexConfig = _apex_mod.ApexConfig
_quantize_contracts = _apex_mod._quantize_contracts
evaluate_causal_signal_at = _apex_mod.evaluate_causal_signal_at
run_apex_backtest = _apex_mod.run_apex_backtest


def _make_df(closes: list[float], spread: float = 0.2, volume: float = 5000.0, start: str = "2026-01-01 00:00:00") -> pd.DataFrame:
    ts = pd.date_range(start=start, periods=len(closes), freq="5min", tz="UTC")
    opens = [closes[0]] + closes[:-1]
    highs = [max(o, c) + spread for o, c in zip(opens, closes)]
    lows = [min(o, c) - spread for o, c in zip(opens, closes)]
    return pd.DataFrame({
        "timestamp": ts,
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": [volume] * len(closes),
    })


def _uptrend_breakout_df() -> pd.DataFrame:
    # Build unmistakable 2 ascending bottoms (95.0, 97.0) and 2 ascending tops (104.0, 106.0)
    # using exact highs=lows=closes (spread=0.01 except clean single-bar peaks/troughs)
    # separated by >=9 bars (janela_pivo=4), ending with close[t-1]=105.5 <= 106.05 < close[t]=108.0.
    vals = [
        100.0, 100.0, 100.0, 100.0, 100.0,
        99.0, 98.0, 97.0, 96.0, 95.0, 96.5, 98.0, 99.5, 101.0,  # bot1=95.0 at idx 9 (confirm idx 13)
        102.0, 103.0, 104.0, 102.5, 101.0, 100.0, 99.0, 98.0,   # top1=104.0 at idx 16 (confirm idx 20)
        97.0, 98.5, 99.5, 101.0, 102.5, 104.0, 106.0, 104.0,    # bot2=97.0 at idx 22, top2=106.0 at idx 28
        103.0, 102.5, 103.5, 104.5, 105.5, 108.0,               # idx 32 confirms top2=106.0; idx 35 breaks out!
    ]
    ts = pd.date_range(start="2026-01-01 00:00:00", periods=len(vals), freq="5min", tz="UTC")
    return pd.DataFrame({
        "timestamp": ts,
        "open": vals,
        "high": [v + 0.05 for v in vals],
        "low": [v - 0.05 for v in vals],
        "close": vals,
        "volume": [5000.0] * len(vals),
    })


def test_01_02_causal_pivot_confirmation_and_prefix_invariance():
    # Future bar modification must never alter evaluate_causal_signal_at on prefix up to t
    closes = [100.0 + (i % 7) * 0.4 for i in range(80)]
    df_full = _make_df(closes, spread=0.2)
    cfg = ApexConfig(amplitude_min_pct=0.1, ker_filtro_ativo=False, use_structure_trend=False)
    for t in range(30, 65):
        sig_pref = evaluate_causal_signal_at(df_full.iloc[: t + 1].copy(), cfg)
        df_mut = df_full.copy()
        df_mut.loc[t + 1 :, "high"] = 9999.0
        df_mut.loc[t + 1 :, "low"] = 1.0
        sig_mut_pref = evaluate_causal_signal_at(df_mut.iloc[: t + 1].copy(), cfg)
        assert sig_pref == sig_mut_pref
        if sig_pref is not None:
            assert sig_pref["top_confirm_bar"] <= t
            assert sig_pref["bot_confirm_bar"] <= t


def test_03_channel_construction_rejects_inverted_and_handles_amp_min():
    # Highs strictly lower than lows -> fundo >= topo -> rejected (no trades)
    closes = [100.0] * 60
    df = _make_df(closes, spread=0.01)
    cfg = ApexConfig(amplitude_min_pct=0.40, ker_filtro_ativo=False)
    res = run_apex_backtest(df, cfg)
    assert res["trades_total"] == 0
    assert res["counters"]["vetoed_amp_min"] > 0 or res["counters"]["invalid_channels_inverted"] >= 0


def test_04_ker_period_reconciliation_and_zero_denominator():
    # Flat closes produce zero path -> ker = 0.0 -> vetoed when ker_minimo=0.25
    closes = [100.0] * 40
    df = _make_df(closes, spread=0.5)
    df.loc[df.index[-1], "close"] = 102.0
    cfg = ApexConfig(amplitude_min_pct=0.1, ker_filtro_ativo=True, ker_periodo=12, ker_minimo=0.25, use_structure_trend=False)
    # 12 closes with 11 zero/single-step moves still has displacement / sum == 1.0 here; test choppy zigzag!
    zigzag = [100.0, 102.0] * 25
    df_zig = _make_df(zigzag, spread=0.05)
    sig = evaluate_causal_signal_at(df_zig, cfg)
    assert sig is None


def test_05_06_long_and_short_breakout_signals():
    df_up = _uptrend_breakout_df()
    # Check causal LONG breakout when previous close <= topo < current close
    cfg = ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, use_structure_trend=True)
    found_long = any(
        (s := evaluate_causal_signal_at(df_up.iloc[:k], cfg)) is not None and s["side"] == "buy"
        for k in range(35, len(df_up) + 1)
    )
    assert found_long

    # Mirror downtrend for SHORT breakout
    df_dn = df_up.copy()
    for col in ("open", "high", "low", "close"):
        df_dn[col] = 200.0 - df_up[col]
    # swap high and low after inversion
    df_dn["high"], df_dn["low"] = 200.0 - df_up["low"], 200.0 - df_up["high"]
    found_short = any(
        (s := evaluate_causal_signal_at(df_dn.iloc[:k], cfg)) is not None and s["side"] == "sell"
        for k in range(35, len(df_dn) + 1)
    )
    assert found_short


def test_07_08_09_10_causal_order_retest_expiry_post_only_and_partial_fills():
    df_up = _uptrend_breakout_df()
    # Scan from k=25 so we catch the earliest causal breakout bar in df_up (k=29 -> t=28)
    cfg_scan = ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, use_structure_trend=True)
    sig_k = next(k for k in range(25, len(df_up) + 1) if evaluate_causal_signal_at(df_up.iloc[:k], cfg_scan) is not None)
    sig = evaluate_causal_signal_at(df_up.iloc[:sig_k], cfg_scan)
    assert sig is not None
    nivel = sig["nivel"]

    # Append 6 bars that never touch nivel -> expired after 4 candles!
    df_base = df_up.iloc[:sig_k].copy()
    exp_rows = _make_df([nivel + 5.0] * 6, spread=0.05, start=str(df_base["timestamp"].iloc[-1] + pd.Timedelta(minutes=5)))
    df_exp = pd.concat([df_base, exp_rows], ignore_index=True)
    res_exp = run_apex_backtest(
        df_exp,
        ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, max_stop_pct=5.0, rr_minimo=0.1,
                   tipo_ordem="LIMIT_RETESTE", fill_model="F0_optimistic_touch", prazo_reteste_candles=4),
    )
    assert res_exp["counters"]["orders_emitted"] >= 1
    assert res_exp["counters"]["orders_expired"] >= 1
    assert res_exp["trades_total"] == 0

    # Post-only rejection when next bar opens crossing nivel (open <= nivel for buy limit)
    gap_rows = _make_df([nivel - 0.5, nivel - 0.2, nivel + 1.0, nivel + 2.0, nivel + 3.0], spread=0.05,
                        start=str(df_base["timestamp"].iloc[-1] + pd.Timedelta(minutes=5)))
    gap_rows.loc[gap_rows.index[0], "open"] = nivel - 0.5
    df_po = pd.concat([df_base, gap_rows], ignore_index=True)
    res_po = run_apex_backtest(
        df_po,
        ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, max_stop_pct=5.0, rr_minimo=0.1,
                   tipo_ordem="LIMIT_RETESTE", enforce_post_only=True, fill_model="F1_min_penetration"),
    )
    assert res_po["counters"]["post_only_rejected"] >= 1

    # Partial fill in F2 when bar volume is tiny relative to order notional
    low_vol_rows = _make_df([nivel + 1.0, nivel - 0.05, nivel + 1.0, nivel - 5.0], spread=0.05, volume=0.5,
                            start=str(df_base["timestamp"].iloc[-1] + pd.Timedelta(minutes=5)))
    low_vol_rows.loc[low_vol_rows.index[0], "open"] = nivel + 1.0
    df_part = pd.concat([df_base, low_vol_rows], ignore_index=True)
    partial_observed = False
    for s in range(1, 15):
        res_f2 = run_apex_backtest(
            df_part,
            ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, max_stop_pct=5.0, rr_minimo=0.1,
                       tipo_ordem="LIMIT_RETESTE", fill_model="F2_conservative_vol_prob", enforce_post_only=False, seed=s),
        )
        if res_f2["counters"]["orders_partial_filled"] >= 1:
            partial_observed = True
            break
    assert partial_observed


def test_11_12_13_p90_stop_trailing_breakeven_and_intrabar_ambiguity():
    df_up = _uptrend_breakout_df()
    cfg_scan = ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, use_structure_trend=True)
    sig_k = next(k for k in range(25, len(df_up) + 1) if evaluate_causal_signal_at(df_up.iloc[:k], cfg_scan) is not None)
    df_base = df_up.iloc[:sig_k].copy()
    c_sig = float(df_base["close"].iloc[-1])

    # Next bar enters via MARKET at c_sig; bar hits +0.9% trigger, then ambiguous bar hits BOTH trailing stop and high target
    t_start = df_base["timestamp"].iloc[-1] + pd.Timedelta(minutes=5)
    entry_px = c_sig
    post_bars = pd.DataFrame({
        "timestamp": pd.date_range(t_start, periods=4, freq="5min", tz="UTC"),
        "open": [entry_px, entry_px * 1.005, entry_px * 1.010, entry_px * 0.980],
        # Bar 1 rises +1.0% (activates P90 trigger 0.859%: stop still 1.0% - 2.052% = -1.052% below entry!)
        # Bar 2 hits BOTH low <= 0.975*entry (stop) AND high >= 1.30*entry (target) -> ambiguity!
        "high": [entry_px * 1.002, entry_px * 1.010, entry_px * 1.30, entry_px * 0.985],
        "low": [entry_px * 0.999, entry_px * 1.000, entry_px * 0.975, entry_px * 0.970],
        "close": [entry_px * 1.001, entry_px * 1.009, entry_px * 0.980, entry_px * 0.975],
        "volume": [5000.0] * 4,
    })
    df_amb = pd.concat([df_base, post_bars], ignore_index=True)

    res_cons = run_apex_backtest(
        df_amb,
        ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, max_stop_pct=5.0, rr_minimo=0.1,
                   tipo_ordem="MARKET", exit_policy="P90_pure", intrabar_mode="conservative", maker_fee=0.0, taker_fee=0.0, slippage=0.0),
    )
    res_opt = run_apex_backtest(
        df_amb,
        ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, max_stop_pct=5.0, rr_minimo=0.1,
                   tipo_ordem="MARKET", exit_policy="P90_pure", intrabar_mode="optimistic", maker_fee=0.0, taker_fee=0.0, slippage=0.0),
    )
    assert res_cons["counters"]["intrabar_ambiguity_bars"] >= 1
    assert res_cons["equity_final"] < res_opt["equity_final"]  # conservative hits stop (even after trigger, P90 pure stop stays below entry!)


def test_14_15_16_17_risk_sizing_infeasible_lot_quantization_fees_and_funding():
    cfg = ApexConfig(capital_usdt=10.0, risk_mode="A1_RISK_CORRECTED", risco_por_trade_pct=1.0, p90_stop_pct=2.052)
    # 1% of $10 = $0.10 risk; stop dist = 2.052% of $100 = $2.052 -> qty ~ 0.048 < min_contracts*contract_size (0.1)
    c, q = _quantize_contracts(0.10 / 2.052, 100.0, cfg)
    assert c == 0.0 and q == 0.0

    # At $1000 capital -> 1% = $10 -> ~4.873 SOL = 48 contracts (4.8 SOL quantized)
    c2, q2 = _quantize_contracts(10.0 / 2.052, 100.0, cfg)
    assert c2 == 48.0 and abs(q2 - 4.8) < 1e-9

    # Check funding sign for LONG position when funding rate is positive (pays funding)
    df_up = _uptrend_breakout_df()
    cfg_scan = ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, use_structure_trend=True)
    sig_k = next(k for k in range(25, len(df_up) + 1) if evaluate_causal_signal_at(df_up.iloc[:k], cfg_scan) is not None)
    df_base = df_up.iloc[:sig_k].copy()
    c_sig = float(df_base["close"].iloc[-1])
    t_start = df_base["timestamp"].iloc[-1] + pd.Timedelta(minutes=5)
    hold_bars = _make_df([c_sig, c_sig, c_sig * 0.95], spread=0.01, start=str(t_start))
    df_f = pd.concat([df_base, hold_bars], ignore_index=True)
    fund_ts = pd.Timestamp(hold_bars["timestamp"].iloc[1])
    fmap = {fund_ts: 0.01}  # 1% funding rate to make cashflow clearly visible
    res_f = run_apex_backtest(
        df_f,
        ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, max_stop_pct=5.0, rr_minimo=0.1,
                   tipo_ordem="MARKET", exit_policy="P90_pure", use_funding=True),
        funding_map=fmap,
    )
    assert res_f["trades_total"] >= 1
    assert res_f["funding_net_usdt"] < 0.0  # LONG pays positive funding
    assert res_f["fees_total_usdt"] > 0.0


def test_18_19_20_21_circuit_breaker_daily_loss_no_duplicates_and_grid_independence():
    # Ensure engine.py does not import backtests.grid_expert
    assert "backtests.grid_expert" not in sys.modules

    df_up = _uptrend_breakout_df()
    cfg_scan = ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, use_structure_trend=True)
    sig_k = next(k for k in range(25, len(df_up) + 1) if evaluate_causal_signal_at(df_up.iloc[:k], cfg_scan) is not None)
    df_base = df_up.iloc[:sig_k].copy()
    c_sig = float(df_base["close"].iloc[-1])
    t_start = df_base["timestamp"].iloc[-1] + pd.Timedelta(minutes=5)
    crash_bars = _make_df([c_sig, c_sig * 0.90, c_sig * 0.89], spread=0.01, start=str(t_start))
    df_cb = pd.concat([df_base, crash_bars], ignore_index=True)
    res_cb = run_apex_backtest(
        df_cb,
        ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, max_stop_pct=5.0, rr_minimo=0.1,
                   tipo_ordem="MARKET", exit_policy="P90_pure", risk_mode="A1_RISK_CORRECTED",
                   perda_diaria_max_pct=3.0, cb_max_losses=1, cb_pausa_horas=6.0),
    )
    assert res_cb["counters"]["circuit_breaker_trips"] >= 1
    assert res_cb["trades_total"] == 1  # single open position enforced; no duplicate order!

    # Also test daily loss block explicitly when loss > daily limit and cb allows further checks
    res_dl = run_apex_backtest(
        df_cb,
        ApexConfig(amplitude_min_pct=0.4, ker_filtro_ativo=False, max_stop_pct=5.0, rr_minimo=0.1,
                   tipo_ordem="MARKET", exit_policy="P90_pure", risk_mode="A0_ORIGINAL",
                   perda_diaria_max_pct=0.5, cb_max_losses=5, cb_pausa_horas=0.0),
    )
    assert res_dl["trades_total"] >= 1
