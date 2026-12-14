"""Full 9-phase quantitative validation & evolution orchestrator for Grid Expert."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
PKG_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT_DIR), str(PKG_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from datasets import (
    fetch_and_cache_funding,
    fetch_and_cache_ohlcv,
    load_legacy_60d_kucoin,
    validate_ohlcv_integrity,
)
from engine import (
    GridBacktestConfig,
    align_htf_signal_to_ltf,
    run_benchmark_directional,
    run_grid_v2,
)
from tools.grid_expert import compute_ema_direction_series

RESULTS_DIR = Path(__file__).resolve().parent / "results"


def _save_json(filename: str, payload: Any) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    p = RESULTS_DIR / filename
    p.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return p


def _strip_heavy(res: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in res.items() if k not in ("stop_logs", "equity_daily")}


def _classify_window_regime(df_slice: pd.DataFrame) -> str:
    ret = ((float(df_slice["close"].iloc[-1]) / float(df_slice["close"].iloc[0])) - 1.0) * 100.0
    if ret >= 12.0:
        return "BULL"
    if ret <= -12.0:
        return "BEAR"
    return "SIDEWAYS"


def run_phase_1_audit() -> Dict[str, Any]:
    """Phase 1: Temporal integrity, intrabar sensitivity & v2.0 re-run on 60d KuCoin data."""
    df_15m, df_1h, df_4h = load_legacy_60d_kucoin()
    integrity = {
        "15m": validate_ohlcv_integrity(df_15m, "15m"),
        "1h": validate_ohlcv_integrity(df_1h, "1h"),
        "4h": validate_ohlcv_integrity(df_4h, "4h"),
        "60d_reconciliation": {
            "declared_days": 60,
            "raw_15m_bars": len(df_15m),
            "warmup_bars": 200,
            "evaluated_bars": len(df_15m) - 200,
            "evaluated_days": round((len(df_15m) - 200) / 96.0, 2),
            "eval_start_utc": str(df_15m["timestamp"].iloc[200]),
            "eval_end_utc": str(df_15m["timestamp"].iloc[-1]),
            "note": "5760 velas totais = 60 dias exatos; com warmup=200 (2.08 dias), avalia 5560 velas (~57.92 dias).",
        },
    }

    funding_60d = fetch_and_cache_funding("SOL/USDT:USDT", days=75, exchange_id="binanceusdm")
    sig_200_4h = align_htf_signal_to_ltf(df_15m, compute_ema_direction_series(df_4h, period=200, tf_minutes=240))

    modes = [
        ("optimistic_no_funding", GridBacktestConfig(intrabar_mode="optimistic", strict_fill=False, use_funding=False)),
        ("conservative_strict_no_funding", GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=False)),
        ("conservative_strict_with_funding", GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=True)),
    ]
    sensitivity = [
        _strip_heavy(run_grid_v2(df_15m, sig_200_4h, funding_60d, cfg, eval_start_idx=200, name=label))
        for label, cfg in modes
    ]

    ema_specs = [
        ("1. Grid Expert Original", None, 0, 0),
        ("2. EMA 50 (1h)", df_1h, 50, 60),
        ("3. EMA 100 (1h)", df_1h, 100, 60),
        ("4. EMA 200 (1h)", df_1h, 200, 60),
        ("5. EMA 50 (4h)", df_4h, 50, 240),
        ("6. EMA 100 (4h)", df_4h, 100, 240),
        ("7. EMA 200 (4h)", df_4h, 200, 240),
    ]
    base_cfg = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=True)
    v2_60d = []
    for label, htf, period, tf_m in ema_specs:
        sig = None if htf is None else align_htf_signal_to_ltf(df_15m, compute_ema_direction_series(htf, period=period, tf_minutes=tf_m))
        v2_60d.append(_strip_heavy(run_grid_v2(df_15m, sig, funding_60d, base_cfg, eval_start_idx=200, name=label)))

    out = {"integrity": integrity, "intrabar_sensitivity_ema200_4h": sensitivity, "v2_60d_7_scenarios": v2_60d}
    _save_json("phase_1.json", out)
    return out


def run_phase_2_benchmarks(df_15m_60d: pd.DataFrame, df_4h_60d: pd.DataFrame, funding_60d: Dict) -> Dict[str, Any]:
    """Phase 2: Directional & Grid benchmarks B01-B08 on 60d."""
    sig_200_4h = align_htf_signal_to_ltf(df_15m_60d, compute_ema_direction_series(df_4h_60d, period=200, tf_minutes=240))
    cfg_dyn = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=True)
    cfg_stat = replace(cfg_dyn, recenter_mode="static")

    b08 = run_grid_v2(df_15m_60d, sig_200_4h, funding_60d, cfg_dyn, eval_start_idx=200, name="B08_Grid_Expert_EMA200_4h")
    b05 = run_grid_v2(df_15m_60d, sig_200_4h, funding_60d, cfg_stat, eval_start_idx=200, name="B05_EMA200_4h_Grid_Static")
    b07 = run_grid_v2(df_15m_60d, None, funding_60d, cfg_dyn, eval_start_idx=200, name="B07_Grid_Expert_Original")

    b01 = run_benchmark_directional(df_15m_60d, "B01_BH_1X", None, funding_60d, eval_start_idx=200)
    b02 = run_benchmark_directional(df_15m_60d, "B02_LONG_3X", None, funding_60d, eval_start_idx=200)
    b03 = run_benchmark_directional(df_15m_60d, "B03_SHORT_3X", None, funding_60d, eval_start_idx=200)
    b04 = run_benchmark_directional(df_15m_60d, "B04_EMA_NoGrid_3X", sig_200_4h, funding_60d, eval_start_idx=200)
    b04_eq = run_benchmark_directional(
        df_15m_60d, "B04_EMA_EqNotional", sig_200_4h, funding_60d,
        target_notional_usdt=max(10.0, b08["avg_notional_usdt"]), eval_start_idx=200,
    )

    out = {"benchmarks_60d": [_strip_heavy(x) for x in [b01, b02, b03, b04, b04_eq, b05, b07, b08]]}
    _save_json("phase_2.json", out)
    return out


def run_phase_3_24m(
    df_15m: pd.DataFrame,
    df_1h: pd.DataFrame,
    df_4h: pd.DataFrame,
    funding_map: Dict,
    eval_start_idx: int,
) -> Dict[str, Any]:
    """Phase 3: 24-month historical & quarterly walk-forward validation (Dev Q1-Q4, Val Q5-Q6, Untouched Q7-Q8)."""
    cfg = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=True)
    specs = [
        ("1. Grid Expert Original", None, 0, 0),
        ("2. EMA 50 (1h)", df_1h, 50, 60),
        ("3. EMA 100 (1h)", df_1h, 100, 60),
        ("4. EMA 200 (1h)", df_1h, 200, 60),
        ("5. EMA 50 (4h)", df_4h, 50, 240),
        ("6. EMA 100 (4h)", df_4h, 100, 240),
        ("7. EMA 200 (4h)", df_4h, 200, 240),
    ]

    signals = {
        label: (None if htf is None else align_htf_signal_to_ltf(df_15m, compute_ema_direction_series(htf, period=p, tf_minutes=tfm)))
        for label, htf, p, tfm in specs
    }

    continuous_24m = []
    daily_curves = {}
    for label, _, _, _ in specs:
        res = run_grid_v2(df_15m, signals[label], funding_map, cfg, eval_start_idx=eval_start_idx, name=label)
        daily_curves[label] = res["equity_daily"]
        continuous_24m.append(_strip_heavy(res))

    # Benchmarks no mesmo horizonte de 24m
    sig_200_4h = signals["7. EMA 200 (4h)"]
    b01_24m = _strip_heavy(run_benchmark_directional(df_15m, "B01_BH_1X", None, funding_map, eval_start_idx=eval_start_idx))
    b04_24m = _strip_heavy(run_benchmark_directional(df_15m, "B04_EMA200_4h_NoGrid_3X", sig_200_4h, funding_map, eval_start_idx=eval_start_idx))

    # 8 Trimestres (~91.25 dias cada)
    eval_bars = len(df_15m) - eval_start_idx
    q_len = eval_bars // 8
    quarterly = []
    for q_idx in range(8):
        q_start = eval_start_idx + q_idx * q_len
        q_end = eval_start_idx + (q_idx + 1) * q_len if q_idx < 7 else len(df_15m)
        df_slice = df_15m.iloc[q_start - 200 : q_end].reset_index(drop=True)
        regime_tag = _classify_window_regime(df_15m.iloc[q_start:q_end])
        bh_q = round(((float(df_15m["close"].iloc[q_end - 1]) / float(df_15m["close"].iloc[q_start])) - 1.0) * 100.0, 2)
        split = "DEV" if q_idx < 4 else ("VAL" if q_idx < 6 else "TEST_UNTOUCHED")
        q_row: Dict[str, Any] = {
            "quarter": f"Q{q_idx + 1}",
            "split": split,
            "regime": regime_tag,
            "start_utc": str(df_15m["timestamp"].iloc[q_start]),
            "end_utc": str(df_15m["timestamp"].iloc[q_end - 1]),
            "buy_hold_pct": bh_q,
            "results": {},
        }
        for label, _, _, _ in specs:
            sig_slice = None if signals[label] is None else signals[label][q_start - 200 : q_end]
            r_q = run_grid_v2(df_slice, sig_slice, funding_map, cfg, eval_start_idx=200, name=label)
            q_row["results"][label] = {
                "net_return_pct": r_q["net_return_pct"],
                "max_drawdown_pct": r_q["max_drawdown_pct"],
                "sharpe": r_q["sharpe"],
                "hard_stops": r_q["hard_stops"],
                "cycles_total": r_q["cycles_total"],
            }
        quarterly.append(q_row)

    # Estatisticas de consistencia por configuracao (excluindo Q7-Q8 na selecao!)
    consistency = {}
    for label, _, _, _ in specs:
        dev_val_rets = [q["results"][label]["net_return_pct"] for q in quarterly if q["split"] in ("DEV", "VAL")]
        all_rets = [q["results"][label]["net_return_pct"] for q in quarterly]
        consistency[label] = {
            "dev_val_median_q_ret": round(float(np.median(dev_val_rets)), 2),
            "dev_val_worst_q_ret": round(float(np.min(dev_val_rets)), 2),
            "dev_val_pos_quarters": f"{sum(1 for x in dev_val_rets if x > 0)}/{len(dev_val_rets)}",
            "all_8q_median_ret": round(float(np.median(all_rets)), 2),
            "all_8q_pos_quarters": f"{sum(1 for x in all_rets if x > 0)}/{len(all_rets)}",
        }

    out = {
        "continuous_24m": continuous_24m,
        "benchmarks_24m": [b01_24m, b04_24m],
        "quarterly": quarterly,
        "consistency": consistency,
        "daily_curves_24m": daily_curves,
    }
    _save_json("phase_3.json", out)
    return out


def run_phases_4_to_9(
    df_15m: pd.DataFrame,
    df_4h: pd.DataFrame,
    funding_map: Dict,
    eval_start_idx: int,
) -> Dict[str, Any]:
    """Phases 4-9: Stop diag, cost spacing, recentering, leverage, stress, cross-asset & final ablation."""
    eval_bars = len(df_15m) - eval_start_idx
    dev_val_end = eval_start_idx + (eval_bars * 6) // 8  # Q1-Q6 (~18 meses)
    df_dev_val = df_15m.iloc[:dev_val_end].reset_index(drop=True)
    sig_full = align_htf_signal_to_ltf(df_15m, compute_ema_direction_series(df_4h, period=200, tf_minutes=240))
    sig_dv = sig_full[:dev_val_end]

    base_cfg = GridBacktestConfig(intrabar_mode="conservative", strict_fill=True, use_funding=True)

    # Fase 4: Diagnostico de Stops & Experimentos de Risco (apenas Dev+Val)
    base_dv = run_grid_v2(df_dev_val, sig_dv, funding_map, base_cfg, eval_start_idx=eval_start_idx, name="4.0_Base_Original_Stop")
    stop_experiments = [_strip_heavy(base_dv)]
    for label, kw in [
        ("4.1_Stop_ATR_1.5", {"stop_mode": "atr_1.5"}),
        ("4.2_Stop_ATR_2.0", {"stop_mode": "atr_2.0"}),
        ("4.3_Stop_GridLoss_5pct", {"stop_mode": "grid_loss_5pct"}),
        ("4.4_Inv_Block_70pct", {"stop_mode": "inv_block"}),
        ("4.5_Progressive_Cooldown", {"progressive_cooldown": True}),
    ]:
        r = run_grid_v2(df_dev_val, sig_dv, funding_map, replace(base_cfg, **kw), eval_start_idx=eval_start_idx, name=label)
        stop_experiments.append(_strip_heavy(r))

    # Fase 5: Eficiencia Economica & Espacamento (apenas Dev+Val)
    spacing_experiments = []
    for label, kw in [
        ("5.0_Base_4xATR_0.6step", {}),
        ("5.1_MinStep_0.35pct", {"min_step_pct": 0.35}),
        ("5.2_MinStep_0.50pct", {"min_step_pct": 0.50}),
        ("5.3_Range_6xATR_Step1.0", {"range_atr_mult": 6.0, "step_atr_mult": 1.0}),
        ("5.4_Range_8xATR_Step1.2", {"range_atr_mult": 8.0, "step_atr_mult": 1.2}),
        ("5.5_MaxLevels_10", {"max_levels": 10}),
    ]:
        r = run_grid_v2(df_dev_val, sig_dv, funding_map, replace(base_cfg, **kw), eval_start_idx=eval_start_idx, name=label)
        spacing_experiments.append(_strip_heavy(r))

    # Fase 6: Re-centralizacao & Inventario (apenas Dev+Val)
    recenter_experiments = []
    for label, kw in [
        ("6.0_Recenter_Original", {"recenter_mode": "original"}),
        ("6.1_Static_No_Recenter", {"recenter_mode": "static"}),
        ("6.2_Drain_Timeout_16bars_4h", {"drain_timeout_bars": 16}),
        ("6.3_Drain_Timeout_48bars_12h", {"drain_timeout_bars": 48}),
        ("6.4_GLFT_Skew", {"use_glft_skew": True}),
    ]:
        r = run_grid_v2(df_dev_val, sig_dv, funding_map, replace(base_cfg, **kw), eval_start_idx=eval_start_idx, name=label)
        recenter_experiments.append(_strip_heavy(r))

    # Fase 7: Sensibilidade a Alavancagem (1x, 2x, 3x, 5x em Dev+Val)
    leverage_experiments = []
    for lev in (1.0, 2.0, 3.0, 5.0):
        r = run_grid_v2(df_dev_val, sig_dv, funding_map, replace(base_cfg, leverage=lev), eval_start_idx=eval_start_idx, name=f"7_Leverage_{int(lev)}x")
        leverage_experiments.append(_strip_heavy(r))

    # Fase 8A: Testes de Estresse (Custos, Slippage, Execucao, Parametros, Block Bootstrap) em Dev+Val
    stress_experiments = []
    for label, kw in [
        ("8.0_Baseline_Costs", {}),
        ("8.1_Fees_1.5x", {"maker_fee": 0.0003, "taker_fee": 0.0009}),
        ("8.2_Fees_2.0x", {"maker_fee": 0.0004, "taker_fee": 0.0012}),
        ("8.3_Slippage_3x", {"slippage": 0.0003}),
        ("8.4_Slippage_5x", {"slippage": 0.0005}),
        ("8.5_Funding_2x", {"funding_mult": 2.0}),
        ("8.6_MakerToTaker_30pct", {"maker_to_taker_prob": 0.30}),
        ("8.7_FillProb_75pct", {"fill_prob": 0.75}),
        ("8.8_Param_Perturb_Range5_Step0.8", {"range_atr_mult": 5.0, "step_atr_mult": 0.8}),
    ]:
        r = run_grid_v2(df_dev_val, sig_dv, funding_map, replace(base_cfg, **kw), eval_start_idx=eval_start_idx, name=label)
        stress_experiments.append(_strip_heavy(r))

    # Block Bootstrap (200 amostras de blocos de 5 dias sobre retornos diarios de Dev+Val)
    daily_vals = pd.Series(list(base_dv["equity_daily"].values()))
    daily_rets = daily_vals.pct_change().dropna().to_numpy()
    boot_rng = np.random.default_rng(123)
    block_size = 5
    boot_totals = []
    if len(daily_rets) > block_size:
        n_blocks = max(1, len(daily_rets) // block_size)
        for _ in range(200):
            starts = boot_rng.integers(0, len(daily_rets) - block_size, size=n_blocks)
            sample = np.concatenate([daily_rets[s : s + block_size] for s in starts])
            boot_totals.append((float(np.prod(1.0 + sample)) - 1.0) * 100.0)
    bootstrap_summary = {
        "samples": len(boot_totals),
        "p05_return_pct": round(float(np.percentile(boot_totals, 5)), 2) if boot_totals else 0.0,
        "p50_return_pct": round(float(np.percentile(boot_totals, 50)), 2) if boot_totals else 0.0,
        "p95_return_pct": round(float(np.percentile(boot_totals, 95)), 2) if boot_totals else 0.0,
        "prob_positive_pct": round(float(np.mean([x > 0 for x in boot_totals]) * 100.0), 1) if boot_totals else 0.0,
    }

    # Fase 8B: Cross-Asset 12m (BTC, ETH, BNB com parametros congelados)
    cross_asset = []
    for sym, csize in [("BTC/USDT:USDT", 0.001), ("ETH/USDT:USDT", 0.01), ("BNB/USDT:USDT", 0.01)]:
        ca_15m, _ = fetch_and_cache_ohlcv(sym, "15m", 365 + 45, "binanceusdm")
        ca_4h, _ = fetch_and_cache_ohlcv(sym, "4h", 365 + 167, "binanceusdm")
        ca_fund = fetch_and_cache_funding(sym, 365 + 45, "binanceusdm")
        # Encontra inicio dos ultimos 365 dias
        cutoff_ts = ca_15m["timestamp"].iloc[-1] - pd.Timedelta(days=365)
        ca_start = max(200, int((ca_15m["timestamp"] < cutoff_ts).sum()))
        ca_sig = align_htf_signal_to_ltf(ca_15m, compute_ema_direction_series(ca_4h, period=200, tf_minutes=240))
        r_ca = run_grid_v2(
            ca_15m, ca_sig, ca_fund,
            replace(base_cfg, contract_size=csize),
            eval_start_idx=ca_start, name=f"CrossAsset_12m_{sym}",
        )
        bh_ca = round(((float(ca_15m["close"].iloc[-1]) / float(ca_15m["close"].iloc[ca_start])) - 1.0) * 100.0, 2)
        item = _strip_heavy(r_ca)
        item["buy_hold_pct"] = bh_ca
        cross_asset.append(item)

    # Fase 9: Consolidacao & Teste Final Intocado (Q7-Q8) - executado UMA UNICA VEZ
    # Seleciona melhor candidato em Dev+Val por Sharpe/Calmar mantendo simplicidade
    candidates_dv = stop_experiments + spacing_experiments + recenter_experiments
    best_dv = max(candidates_dv, key=lambda x: (x["sharpe"], x["net_return_pct"]))
    # Configuracao candidata consolidada: compara Original EMA200 4h vs Melhor Candidata em Q7-Q8
    df_test_slice = df_15m.iloc[dev_val_end - 200 :].reset_index(drop=True)
    sig_test_slice = sig_full[dev_val_end - 200 :]

    final_orig_grid = _strip_heavy(run_grid_v2(df_test_slice, None, funding_map, base_cfg, eval_start_idx=200, name="OOS_Grid_Original"))
    final_ema_base = _strip_heavy(run_grid_v2(df_test_slice, sig_test_slice, funding_map, base_cfg, eval_start_idx=200, name="OOS_EMA200_4h_Base"))
    final_ema_static = _strip_heavy(run_grid_v2(df_test_slice, sig_test_slice, funding_map, replace(base_cfg, recenter_mode="static"), eval_start_idx=200, name="OOS_EMA200_4h_Static"))
    final_ema_nogrid = _strip_heavy(run_benchmark_directional(df_test_slice, "OOS_B04_EMA200_4h_NoGrid", sig_test_slice, funding_map, eval_start_idx=200))

    # Ablacao de melhorias aprovadas em Dev+Val (ex: Range 6xATR + MinStep 0.35% + Stop ATR 2.0)
    cand_cfg = replace(base_cfg, range_atr_mult=6.0, step_atr_mult=1.0, min_step_pct=0.35, stop_mode="atr_2.0", progressive_cooldown=True)
    final_candidate = _strip_heavy(run_grid_v2(df_test_slice, sig_test_slice, funding_map, cand_cfg, eval_start_idx=200, name="OOS_Candidate_Consolidated"))

    out = {
        "phase_4_stop_diag_summary": {
            "total_stops_dev_val": base_dv["hard_stops"],
            "avg_stop_loss_usdt": round(float(np.mean([s["stop_net_loss"] for s in base_dv["stop_logs"]])), 4) if base_dv["stop_logs"] else 0.0,
            "pct_stops_recovered_4h": round(float(np.mean([abs(s["post_4h_move_pct"]) > 1.0 for s in base_dv["stop_logs"]]) * 100.0), 1) if base_dv["stop_logs"] else 0.0,
            "sample_stops": base_dv["stop_logs"][:10],
        },
        "phase_4_stop_experiments": stop_experiments,
        "phase_5_spacing_experiments": spacing_experiments,
        "phase_6_recenter_experiments": recenter_experiments,
        "phase_7_leverage_experiments": leverage_experiments,
        "phase_8_stress_experiments": stress_experiments,
        "phase_8_bootstrap": bootstrap_summary,
        "phase_8_cross_asset_12m": cross_asset,
        "phase_9_best_dev_val": best_dv["scenario"],
        "phase_9_untouched_oos_q7_q8": [final_orig_grid, final_ema_base, final_ema_static, final_ema_nogrid, final_candidate],
    }
    _save_json("phases_4_to_9.json", out)
    return out


def main() -> None:
    print("[1/4] Executando Fase 1 (Auditoria 60d KuCoin + Sensibilidade Intrabar)...")
    p1 = run_phase_1_audit()
    df_15m_60d, _, df_4h_60d = load_legacy_60d_kucoin()
    fund_60d = fetch_and_cache_funding("SOL/USDT:USDT", days=75, exchange_id="binanceusdm")

    print("[2/4] Executando Fase 2 (Benchmarks B01-B08 em 60d)...")
    run_phase_2_benchmarks(df_15m_60d, df_4h_60d, fund_60d)

    print("[3/4] Baixando/Carregando 24 meses + warmup de SOL/USDT:USDT e rodando Fase 3...")
    df_15m_24m, int_15m = fetch_and_cache_ohlcv("SOL/USDT:USDT", "15m", 730 + 30, "binanceusdm")
    df_1h_24m, int_1h = fetch_and_cache_ohlcv("SOL/USDT:USDT", "1h", 730 + 45, "binanceusdm")
    df_4h_24m, int_4h = fetch_and_cache_ohlcv("SOL/USDT:USDT", "4h", 730 + 170, "binanceusdm")
    fund_24m = fetch_and_cache_funding("SOL/USDT:USDT", days=730 + 45, exchange_id="binanceusdm")

    cutoff_24m = df_15m_24m["timestamp"].iloc[-1] - pd.Timedelta(days=730)
    eval_start_24m = max(200, int((df_15m_24m["timestamp"] < cutoff_24m).sum()))
    _save_json("dataset_24m_integrity.json", {"15m": int_15m, "1h": int_1h, "4h": int_4h, "eval_start_idx": eval_start_24m, "eval_start_utc": str(df_15m_24m["timestamp"].iloc[eval_start_24m])})

    run_phase_3_24m(df_15m_24m, df_1h_24m, df_4h_24m, fund_24m, eval_start_24m)

    print("[4/4] Executando Fases 4 a 9 (Stops, Custos, Alavancagem, Estresse, Cross-Asset, OOS)...")
    run_phases_4_to_9(df_15m_24m, df_4h_24m, fund_24m, eval_start_24m)
    print("Concluido! Resultados salvos em backtests/grid_expert/results/.")


if __name__ == "__main__":
    main()
