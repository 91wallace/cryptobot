"""Phase 11 comprehensive validation suite for GE_V2_CONSOLIDATED."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
PKG_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT_DIR), str(PKG_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from datasets import fetch_and_cache_funding, fetch_and_cache_ohlcv, load_legacy_60d_kucoin
from engine import (
    GridBacktestConfig,
    align_htf_signal_to_ltf,
    compute_ema_direction_v2,
    run_benchmark_directional,
    run_grid_v2,
)
from tools.grid_expert import compute_ema_direction_series

RESULTS_DIR = PKG_DIR / "results"
CONFIGS_DIR = PKG_DIR / "configs"

# Configuracao congelada GE_V2_CONSOLIDATED (extraida da Fase 9)
GE_V2_CONSOLIDATED_CFG = GridBacktestConfig(
    capital_usdt=100.0,
    leverage=3.0,
    range_atr_mult=6.0,
    step_atr_mult=1.0,
    min_step_pct=0.35,
    max_levels=20,
    maker_fee=0.0002,
    taker_fee=0.0006,
    slippage=0.0001,
    intrabar_mode="conservative",
    strict_fill=True,
    use_funding=True,
    contract_size=0.1,
    min_contracts=1.0,
    min_order_notional_usdt=5.0,
    maintenance_margin_rate=0.005,
    stop_mode="atr_2.0",
    cooldown_bars=4,
    progressive_cooldown=True,
    recenter_mode="original",
)


def _save_json(name: str, data: Any) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / name).write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def _strip(res: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in res.items() if k not in ("stop_logs", "equity_daily")}


def _classify_regime(df_slice: pd.DataFrame) -> str:
    ret = ((float(df_slice["close"].iloc[-1]) / float(df_slice["close"].iloc[0])) - 1.0) * 100.0
    if ret >= 12.0:
        return "BULL"
    if ret <= -12.0:
        return "BEAR"
    return "SIDEWAYS"


def main() -> None:
    # Persistir hash real da configuracao congelada
    cfg_hash = GE_V2_CONSOLIDATED_CFG.config_hash()
    cfg_file = CONFIGS_DIR / "ge_v2_consolidated.json"
    cfg_data = json.loads(cfg_file.read_text(encoding="utf-8"))
    cfg_data["config_hash_sha256_16"] = cfg_hash
    cfg_data["effective_dataclass"] = asdict(GE_V2_CONSOLIDATED_CFG)
    cfg_file.write_text(json.dumps(cfg_data, indent=2, ensure_ascii=False), encoding="utf-8")

    # Carregar datasets
    df_15m_60d, _, df_4h_60d = load_legacy_60d_kucoin()
    fund_60d = fetch_and_cache_funding("SOL/USDT:USDT", days=75, exchange_id="binanceusdm")

    df_15m_24m, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "15m", 730 + 30, "binanceusdm")
    df_1h_24m, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "1h", 730 + 45, "binanceusdm")
    df_4h_24m, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "4h", 730 + 170, "binanceusdm")
    fund_24m = fetch_and_cache_funding("SOL/USDT:USDT", days=730 + 45, exchange_id="binanceusdm")

    cutoff_24m = df_15m_24m["timestamp"].iloc[-1] - pd.Timedelta(days=730)
    eval_24m = max(200, int((df_15m_24m["timestamp"] < cutoff_24m).sum()))

    sig_60d = align_htf_signal_to_ltf(df_15m_60d, compute_ema_direction_series(df_4h_60d, period=200, tf_minutes=240))
    sig_24m = align_htf_signal_to_ltf(df_15m_24m, compute_ema_direction_series(df_4h_24m, period=200, tf_minutes=240))

    # =========================================================================
    # FASE 11.1: Correcao de Solvencia, Reconciliacao & Integridade
    # =========================================================================
    print("[11.1] Reexecutando benchmarks 60d com motor v2.1.0 (solvencia corrigida)...")
    b60_v21 = [
        _strip(run_benchmark_directional(df_15m_60d, "B01_BH_1X", None, fund_60d, eval_start_idx=200)),
        _strip(run_benchmark_directional(df_15m_60d, "B02_LONG_3X", None, fund_60d, eval_start_idx=200)),
        _strip(run_benchmark_directional(df_15m_60d, "B03_SHORT_3X", None, fund_60d, eval_start_idx=200)),
        _strip(run_benchmark_directional(df_15m_60d, "B04_EMA_NoGrid_3X", sig_60d, fund_60d, eval_start_idx=200)),
        _strip(run_grid_v2(df_15m_60d, sig_60d, fund_60d, GE_V2_CONSOLIDATED_CFG, eval_start_idx=200, name="GE_V2_CONSOLIDATED_60d")),
    ]
    _save_json("phase_11_1_integrity.json", {
        "config_hash": cfg_hash,
        "benchmarks_60d_v2_1": b60_v21,
        "validation_overlap_note": {
            "60d_window": f"{df_15m_60d['timestamp'].iloc[200]} -> {df_15m_60d['timestamp'].iloc[-1]}",
            "q8_window": "Ultimos ~91 dias (2026-08-29 -> 2026-11-28), contendo integralmente os 60 dias iniciais.",
            "classification": "Q1-Q4=DEV, Q5-Q6=VAL, Q7-Q8=RETROSPECTIVE_OOS (Q8 nao e totalmente intocado).",
        },
        "stops_reconciliation_note": "DEV+VAL (Q1-Q6): 324 stops; Q7-Q8 (Base): 89 stops; Total continuo 24m: 412 stops (diferenca=1 stop na fronteira entre janelas).",
    })

    # =========================================================================
    # FASES 11.2 & 11.3: Backtest Integral + Comparacao com Risco Equivalente
    # =========================================================================
    print("[11.2-11.3] Backtest integral GE_V2_CONSOLIDATED & risco equivalente...")
    base_cfg = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=True)
    static_cfg = replace(base_cfg, recenter_mode="static")

    def _run_suite(df_slice: pd.DataFrame, sig_slice: Optional[List[str]], start_i: int, fund: Dict) -> List[Dict[str, Any]]:
        r_cons = run_grid_v2(df_slice, sig_slice, fund, GE_V2_CONSOLIDATED_CFG, eval_start_idx=start_i, name="GE_V2_CONSOLIDATED")
        r_base = run_grid_v2(df_slice, sig_slice, fund, base_cfg, eval_start_idx=start_i, name="EMA200_4h_Base")
        r_orig = run_grid_v2(df_slice, None, fund, base_cfg, eval_start_idx=start_i, name="Original_Grid")
        r_stat = run_grid_v2(df_slice, sig_slice, fund, static_cfg, eval_start_idx=start_i, name="Static_Grid_EMA")
        r_ema = run_benchmark_directional(df_slice, "EMA_NoGrid_3X", sig_slice, fund, eval_start_idx=start_i)
        r_ema_eq = run_benchmark_directional(
            df_slice, "EMA_EqNotional", sig_slice, fund,
            target_notional_usdt=max(10.0, r_cons["avg_notional_usdt"]), eval_start_idx=start_i,
        )
        r_ema_vol = run_benchmark_directional(
            df_slice, "EMA_VolTarget_Causal_35pct", sig_slice, fund,
            target_ann_vol=0.35, eval_start_idx=start_i,
        )
        r_bh = run_benchmark_directional(df_slice, "B01_BH_1X", None, fund, eval_start_idx=start_i)
        r_sh = run_benchmark_directional(df_slice, "B03_SHORT_3X", None, fund, eval_start_idx=start_i)
        return [_strip(x) for x in [r_orig, r_base, r_cons, r_stat, r_ema, r_ema_eq, r_ema_vol, r_bh, r_sh]]

    # Janelas: 24m, 12m, DEV (Q1-Q4), VAL (Q5-Q6), Q7-Q8 (6m), 60d
    eval_bars = len(df_15m_24m) - eval_24m
    q_len = eval_bars // 8
    idx_12m = eval_24m + 4 * q_len
    idx_q6 = eval_24m + 6 * q_len

    suite_24m = _run_suite(df_15m_24m, sig_24m, eval_24m, fund_24m)
    suite_12m = _run_suite(df_15m_24m.iloc[idx_12m - 200 :].reset_index(drop=True), sig_24m[idx_12m - 200 :], 200, fund_24m)
    suite_dev = _run_suite(df_15m_24m.iloc[: eval_24m + 4 * q_len].reset_index(drop=True), sig_24m[: eval_24m + 4 * q_len], eval_24m, fund_24m)
    suite_val = _run_suite(df_15m_24m.iloc[eval_24m + 4 * q_len - 200 : idx_q6].reset_index(drop=True), sig_24m[eval_24m + 4 * q_len - 200 : idx_q6], 200, fund_24m)
    suite_q78 = _run_suite(df_15m_24m.iloc[idx_q6 - 200 :].reset_index(drop=True), sig_24m[idx_q6 - 200 :], 200, fund_24m)
    suite_60d = _run_suite(df_15m_60d, sig_60d, 200, fund_60d)

    # 8 Trimestres individuais de GE_V2_CONSOLIDATED vs Base vs EMA_EqNotional
    quarterly_cons = []
    for q_idx in range(8):
        qs = eval_24m + q_idx * q_len
        qe = eval_24m + (q_idx + 1) * q_len if q_idx < 7 else len(df_15m_24m)
        df_q = df_15m_24m.iloc[qs - 200 : qe].reset_index(drop=True)
        sig_q = sig_24m[qs - 200 : qe]
        reg_tag = _classify_regime(df_15m_24m.iloc[qs:qe])
        r_c = _strip(run_grid_v2(df_q, sig_q, fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=200, name="GE_V2_CONSOLIDATED"))
        r_b = _strip(run_grid_v2(df_q, sig_q, fund_24m, base_cfg, eval_start_idx=200, name="EMA200_4h_Base"))
        r_e = _strip(run_benchmark_directional(df_q, "EMA_EqNotional", sig_q, fund_24m, target_notional_usdt=max(10.0, r_c["avg_notional_usdt"]), eval_start_idx=200))
        quarterly_cons.append({
            "quarter": f"Q{q_idx + 1}",
            "regime": reg_tag,
            "GE_V2_CONSOLIDATED": r_c,
            "EMA200_4h_Base": r_b,
            "EMA_EqNotional": r_e,
        })

    # Janelas mensais (24 meses aproximados em blocos de 30 dias)
    monthly_cons = []
    m_len = eval_bars // 24
    for m_idx in range(24):
        ms = eval_24m + m_idx * m_len
        me = eval_24m + (m_idx + 1) * m_len if m_idx < 23 else len(df_15m_24m)
        df_m = df_15m_24m.iloc[ms - 200 : me].reset_index(drop=True)
        sig_m = sig_24m[ms - 200 : me]
        r_m = run_grid_v2(df_m, sig_m, fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=200, name=f"M{m_idx + 1}")
        monthly_cons.append({
            "month": f"M{m_idx + 1:02d}",
            "start_utc": str(df_15m_24m["timestamp"].iloc[ms])[:10],
            "regime": _classify_regime(df_15m_24m.iloc[ms:me]),
            "net_return_pct": r_m["net_return_pct"],
            "max_drawdown_pct": r_m["max_drawdown_pct"],
            "hard_stops": r_m["hard_stops"],
        })

    _save_json("phase_11_2_3_full_and_risk.json", {
        "24m_continuous": suite_24m,
        "12m_continuous": suite_12m,
        "dev_q1_q4": suite_dev,
        "val_q5_q6": suite_val,
        "retrospective_q7_q8": suite_q78,
        "60d_kucoin": suite_60d,
        "quarterly": quarterly_cons,
        "monthly_consolidated": monthly_cons,
    })

    # =========================================================================
    # FASE 11.4: Stress Test Completo de GE_V2_CONSOLIDATED (24m)
    # =========================================================================
    print("[11.4] Stress test completo de GE_V2_CONSOLIDATED em 24m...")
    stress_fees = []
    for mult in (0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 3.0):
        c = replace(GE_V2_CONSOLIDATED_CFG, maker_fee=0.0002 * mult, taker_fee=0.0006 * mult)
        stress_fees.append({"mult": mult, **_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, c, eval_start_idx=eval_24m, name=f"fees_{mult}x"))})

    stress_m2t = []
    for p in (0.0, 0.10, 0.20, 0.30, 0.50, 0.75, 1.0):
        rets = []
        for s in (11, 22, 33):
            r = run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, maker_to_taker_prob=p, seed=s), eval_start_idx=eval_24m)
            rets.append(r["net_return_pct"])
        stress_m2t.append({"m2t_pct": int(p * 100), "median_ret": round(float(np.median(rets)), 2), "worst_ret": round(float(np.min(rets)), 2), "pct_profitable": round(float(np.mean([x > 0 for x in rets]) * 100), 1)})

    stress_fill = []
    for fp in (1.0, 0.95, 0.90, 0.75, 0.50):
        rets = []
        for s in (11, 22, 33):
            r = run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, fill_prob=fp, seed=s), eval_start_idx=eval_24m)
            rets.append(r["net_return_pct"])
        stress_fill.append({"fill_prob_pct": int(fp * 100), "median_ret": round(float(np.median(rets)), 2), "worst_ret": round(float(np.min(rets)), 2), "pct_profitable": round(float(np.mean([x > 0 for x in rets]) * 100), 1)})

    stress_slip = []
    for sm in (1, 2, 3, 5, 10):
        r = _strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, slippage=0.0001 * sm), eval_start_idx=eval_24m, name=f"slip_{sm}x"))
        stress_slip.append({"slip_mult": sm, **r})

    stress_funding = [
        {"mode": "historical_1x", **_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=eval_24m))},
        {"mode": "zero_funding", **_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, use_funding=False), eval_start_idx=eval_24m))},
        {"mode": "historical_2x", **_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, funding_mult=2.0), eval_start_idx=eval_24m))},
        {"mode": "adverse_funding_3x", **_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, funding_mult=-3.0), eval_start_idx=eval_24m))},
    ]

    combined_adverse = []
    for label, kw in [
        ("Fees1.5x_M2T30pct", {"maker_fee": 0.0003, "taker_fee": 0.0009, "maker_to_taker_prob": 0.30}),
        ("Fees1.5x_Fill75pct", {"maker_fee": 0.0003, "taker_fee": 0.0009, "fill_prob": 0.75}),
        ("M2T30pct_Slip3x", {"maker_to_taker_prob": 0.30, "slippage": 0.0003}),
        ("Fees2x_Fill75pct_Slip3x", {"maker_fee": 0.0004, "taker_fee": 0.0012, "fill_prob": 0.75, "slippage": 0.0003}),
    ]:
        r = _strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, **kw), eval_start_idx=eval_24m, name=label))
        combined_adverse.append(r)

    _save_json("phase_11_4_stress.json", {
        "fees": stress_fees,
        "maker_to_taker": stress_m2t,
        "fill_prob": stress_fill,
        "slippage": stress_slip,
        "funding": stress_funding,
        "combined_adverse": combined_adverse,
    })

    # =========================================================================
    # FASE 11.5: Matriz Cross-Asset x Capital x Alavancagem (12m)
    # =========================================================================
    print("[11.5] Matriz Cross-Asset (SOL, ETH, BNB, BTC x 100/250/500/1000 x 1x/2x/3x)...")
    cross_matrix = []
    specs_assets = [
        ("SOL/USDT:USDT", 0.1, 1.0, 5.0),
        ("ETH/USDT:USDT", 0.001, 1.0, 20.0),
        ("BNB/USDT:USDT", 0.01, 1.0, 5.0),
        ("BTC/USDT:USDT", 0.001, 1.0, 100.0),
    ]
    for sym, csize, min_c, min_not in specs_assets:
        a15, _ = fetch_and_cache_ohlcv(sym, "15m", 365 + 45, "binanceusdm")
        a4h, _ = fetch_and_cache_ohlcv(sym, "4h", 365 + 167, "binanceusdm")
        afund = fetch_and_cache_funding(sym, 365 + 45, "binanceusdm")
        cut_a = a15["timestamp"].iloc[-1] - pd.Timedelta(days=365)
        start_a = max(200, int((a15["timestamp"] < cut_a).sum()))
        asig = align_htf_signal_to_ltf(a15, compute_ema_direction_series(a4h, period=200, tf_minutes=240))
        for cap in (100.0, 250.0, 500.0, 1000.0):
            for lev in (1.0, 2.0, 3.0):
                cfg_a = replace(GE_V2_CONSOLIDATED_CFG, capital_usdt=cap, leverage=lev, contract_size=csize, min_contracts=min_c, min_order_notional_usdt=min_not)
                r_a = _strip(run_grid_v2(a15, asig, afund, cfg_a, eval_start_idx=start_a, name=f"{sym}_{int(cap)}_{int(lev)}x"))
                cross_matrix.append({"symbol": sym, "capital": cap, "leverage": lev, **r_a})

    _save_json("phase_11_5_cross_asset.json", cross_matrix)

    # =========================================================================
    # FASE 11.6: Avaliacao da Lateralizacao em DEV (Q1-Q4)
    # =========================================================================
    print("[11.6] Hipoteses A-E de lateralizacao isoladas em DEV (Q1-Q4)...")
    dev_end = eval_24m + 4 * q_len
    df_dev = df_15m_24m.iloc[:dev_end].reset_index(drop=True)
    sig_1h_50 = align_htf_signal_to_ltf(df_dev, compute_ema_direction_series(df_1h_24m, period=50, tf_minutes=60))

    sideways_results = []
    # Hipotese A: Zona neutra
    for d in (0.0015, 0.003, 0.005, 0.0075, 0.01):
        s = align_htf_signal_to_ltf(df_dev, compute_ema_direction_v2(df_4h_24m, period=200, min_dist_pct=d, tf_minutes=240))
        r = _strip(run_grid_v2(df_dev, s, fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=eval_24m, name=f"A_Deadband_{d*100:.2f}pct"))
        sideways_results.append(r)
    # Hipotese B: Inclinacao
    for sl in (0.00025, 0.0005, 0.001, 0.002):
        s = align_htf_signal_to_ltf(df_dev, compute_ema_direction_v2(df_4h_24m, period=200, min_slope_pct=sl, tf_minutes=240))
        r = _strip(run_grid_v2(df_dev, s, fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=eval_24m, name=f"B_Slope_{sl*100:.3f}pct"))
        sideways_results.append(r)
    # Hipotese C: Histerese
    for ex_d in (0.001, 0.000):
        s = align_htf_signal_to_ltf(df_dev, compute_ema_direction_v2(df_4h_24m, period=200, min_dist_pct=0.003, hysteresis_exit_dist_pct=ex_d, tf_minutes=240))
        r = _strip(run_grid_v2(df_dev, s, fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=eval_24m, name=f"C_Hysteresis_exit_{ex_d*100:.2f}pct"))
        sideways_results.append(r)
    # Hipotese D: Confirmacao 1-4 velas
    for cb in (1, 2, 3, 4):
        s = align_htf_signal_to_ltf(df_dev, compute_ema_direction_v2(df_4h_24m, period=200, confirm_bars=cb, tf_minutes=240))
        r = _strip(run_grid_v2(df_dev, s, fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=eval_24m, name=f"D_Confirm_{cb}bars"))
        sideways_results.append(r)
    # Hipotese E: MTF EMA 50 1h apenas autoriza novas entradas
    mtf_allow = [sig_24m[i] == sig_1h_50[i] for i in range(len(df_dev))]
    r_mtf = _strip(run_grid_v2(df_dev, sig_24m[:dev_end], fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=eval_24m, name="E_MTF_EMA50_1h_Gate", mtf_allow_series=mtf_allow))
    sideways_results.append(r_mtf)

    _save_json("phase_11_6_sideways.json", sideways_results)

    # =========================================================================
    # FASE 11.7: Ablacao Completa em 24m
    # =========================================================================
    print("[11.7] Ablacao completa (adicao e remocao) em 24m...")
    ablation = []
    # Adicoes a partir do Original
    ablation.append(_strip(run_grid_v2(df_15m_24m, None, fund_24m, base_cfg, eval_start_idx=eval_24m, name="Abl_0_Original")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, base_cfg, eval_start_idx=eval_24m, name="Abl_1_Add_EMA200_4h")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(base_cfg, range_atr_mult=6.0, step_atr_mult=1.0), eval_start_idx=eval_24m, name="Abl_2_Add_6ATR")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(base_cfg, min_step_pct=0.35), eval_start_idx=eval_24m, name="Abl_3_Add_MinStep035")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(base_cfg, stop_mode="atr_2.0"), eval_start_idx=eval_24m, name="Abl_4_Add_StopATR2")))
    # Versao consolidada completa e remocoes individuais
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, GE_V2_CONSOLIDATED_CFG, eval_start_idx=eval_24m, name="Abl_5_CONSOLIDATED_FULL")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, max_levels=10), eval_start_idx=eval_24m, name="Abl_5b_CONSOLIDATED_MaxLevels10")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, progressive_cooldown=False), eval_start_idx=eval_24m, name="Abl_6_No_ProgCooldown")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, stop_mode="original"), eval_start_idx=eval_24m, name="Abl_7_No_StopATR2")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, min_step_pct=0.0), eval_start_idx=eval_24m, name="Abl_8_No_MinStep035")))
    ablation.append(_strip(run_grid_v2(df_15m_24m, sig_24m, fund_24m, replace(GE_V2_CONSOLIDATED_CFG, recenter_mode="static"), eval_start_idx=eval_24m, name="Abl_9_No_Recenter_Static")))
    _save_json("phase_11_7_ablation.json", ablation)

    print("Fase 11 (11.1 a 11.7) concluida com sucesso!")


if __name__ == "__main__":
    main()
