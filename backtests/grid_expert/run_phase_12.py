"""Phase 12 validation suite: Capital Efficiency, Dynamic Grid Levels, Directional KISS & 30-seed Stress."""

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

from datasets import fetch_and_cache_funding, fetch_and_cache_ohlcv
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

GE_EMA_BASE_CFG = GridBacktestConfig(
    capital_usdt=100.0, leverage=3.0, range_atr_mult=4.0, step_atr_mult=0.6,
    min_step_pct=0.0, max_levels=20, stop_mode="original", progressive_cooldown=False,
)
GE_CONSOLIDATED_L20_CFG = GridBacktestConfig(
    capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
    min_step_pct=0.35, max_levels=20, stop_mode="atr_2.0", progressive_cooldown=True,
)
GE_CONSOLIDATED_L10_CFG = replace(GE_CONSOLIDATED_L20_CFG, max_levels=10)
GE_DYNAMIC_CFG = replace(
    GE_CONSOLIDATED_L20_CFG,
    dynamic_levels=True,
    margin_reserve_pct=0.10,
    min_econ_notional_usdt=15.0,
)


def _save_json(name: str, data: Any) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / name).write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def _strip(res: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in res.items() if k not in ("stop_logs", "equity_daily")}


def main() -> None:
    # 12.1 Atualizar hashes nos arquivos de configuracao
    for fname, cfg in [
        ("ge_ema_base.json", GE_EMA_BASE_CFG),
        ("ge_consolidated_l20.json", GE_CONSOLIDATED_L20_CFG),
        ("ge_consolidated_l10.json", GE_CONSOLIDATED_L10_CFG),
    ]:
        p = CONFIGS_DIR / fname
        d = json.loads(p.read_text(encoding="utf-8"))
        d["config_hash_sha256_16"] = cfg.config_hash()
        d["effective_dataclass"] = asdict(cfg)
        p.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")

    # Carregar dataset 24m SOL
    df_15m, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "15m", 760, "binanceusdm")
    df_1h, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "1h", 775, "binanceusdm")
    df_4h, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "4h", 900, "binanceusdm")
    fund_24m = fetch_and_cache_funding("SOL/USDT:USDT", 775, "binanceusdm")

    cutoff_24m = df_15m["timestamp"].iloc[-1] - pd.Timedelta(days=730)
    eval_24m = max(200, int((df_15m["timestamp"] < cutoff_24m).sum()))
    eval_bars = len(df_15m) - eval_24m
    q_len = eval_bars // 8
    idx_dev_end = eval_24m + 4 * q_len
    idx_val_end = eval_24m + 6 * q_len
    idx_12m_q = eval_24m + 4 * q_len

    sig_24m = align_htf_signal_to_ltf(df_15m, compute_ema_direction_series(df_4h, period=200, tf_minutes=240))

    # =========================================================================
    # 12.1 & 12.2: Diagnostico L20 vs L10 + Reconciliacao +48.26% vs +46.82%
    # =========================================================================
    print("[12.1-12.2] Diagnostico de eficiencia de capital L20 vs L10...")
    r_l20 = _strip(run_grid_v2(df_15m, sig_24m, fund_24m, GE_CONSOLIDATED_L20_CFG, eval_start_idx=eval_24m, name="GE_CONSOLIDATED_L20"))
    r_l10 = _strip(run_grid_v2(df_15m, sig_24m, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name="GE_CONSOLIDATED_L10"))
    r_base = _strip(run_grid_v2(df_15m, sig_24m, fund_24m, GE_EMA_BASE_CFG, eval_start_idx=eval_24m, name="GE_EMA_BASE"))
    r_l10_eq = _strip(run_benchmark_directional(df_15m, "EMA_EqNotional_L10", sig_24m, fund_24m, target_notional_usdt=max(10.0, r_l10["avg_notional_usdt"]), eval_start_idx=eval_24m))

    # Reconciliacao 12m: slice trimestral (Q5-Q8) vs rolling 365d
    sol_12m_ca, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "15m", 410, "binanceusdm")
    sol_4h_ca, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "4h", 532, "binanceusdm")
    sol_f_ca = fetch_and_cache_funding("SOL/USDT:USDT", 410, "binanceusdm")
    cut_ca = sol_12m_ca["timestamp"].iloc[-1] - pd.Timedelta(days=365)
    start_ca = max(200, int((sol_12m_ca["timestamp"] < cut_ca).sum()))
    sig_ca = align_htf_signal_to_ltf(sol_12m_ca, compute_ema_direction_series(sol_4h_ca, period=200, tf_minutes=240))
    r_12m_q = _strip(run_grid_v2(df_15m.iloc[idx_12m_q - 200 :].reset_index(drop=True), sig_24m[idx_12m_q - 200 :], fund_24m, GE_CONSOLIDATED_L20_CFG, eval_start_idx=200, name="12m_Q5_Q8"))
    r_12m_roll = _strip(run_grid_v2(sol_12m_ca, sig_ca, sol_f_ca, GE_CONSOLIDATED_L20_CFG, eval_start_idx=start_ca, name="12m_rolling_365d"))

    _save_json("phase_12_1_2_capital_diag.json", {
        "hashes": {
            "GE_EMA_BASE": GE_EMA_BASE_CFG.config_hash(),
            "GE_CONSOLIDATED_L20": GE_CONSOLIDATED_L20_CFG.config_hash(),
            "GE_CONSOLIDATED_L10": GE_CONSOLIDATED_L10_CFG.config_hash(),
            "GE_DYNAMIC": GE_DYNAMIC_CFG.config_hash(),
        },
        "reconciliation_48_26_vs_46_82": {
            "q5_q8_slice": {"start": r_12m_q["start_utc"], "end": r_12m_q["end_utc"], "bars": r_12m_q["bars"], "ret": r_12m_q["net_return_pct"]},
            "rolling_365d": {"start": r_12m_roll["start_utc"], "end": r_12m_roll["end_utc"], "bars": r_12m_roll["bars"], "ret": r_12m_roll["net_return_pct"]},
        },
        "capital_diag_24m": [r_base, r_l20, r_l10, r_l10_eq],
    })

    # =========================================================================
    # 12.3 & 12.4: Reserva de Margem, Niveis Fixos vs Dynamic & Cross-Asset
    # =========================================================================
    print("[12.3-12.4] Reserva de margem, niveis fixos vs Dynamic & Cross-Asset...")
    df_dev_val = df_15m.iloc[:idx_val_end].reset_index(drop=True)
    sig_dv = sig_24m[:idx_val_end]

    reserves = []
    for res_pct in (0.0, 0.05, 0.10, 0.15, 0.20):
        c = replace(GE_DYNAMIC_CFG, margin_reserve_pct=res_pct)
        reserves.append({"reserve_pct": int(res_pct * 100), **_strip(run_grid_v2(df_dev_val, sig_dv, fund_24m, c, eval_start_idx=eval_24m, name=f"Res_{int(res_pct*100)}pct"))})

    levels_cmp_dv = []
    for lv in (5, 8, 10, 12, 15, 20, 30):
        c = replace(GE_CONSOLIDATED_L20_CFG, max_levels=lv)
        levels_cmp_dv.append(_strip(run_grid_v2(df_dev_val, sig_dv, fund_24m, c, eval_start_idx=eval_24m, name=f"Fixed_L{lv}")))
    levels_cmp_dv.append(_strip(run_grid_v2(df_dev_val, sig_dv, fund_24m, GE_DYNAMIC_CFG, eval_start_idx=eval_24m, name="Dynamic_Levels")))

    r_dyn_24m = _strip(run_grid_v2(df_15m, sig_24m, fund_24m, GE_DYNAMIC_CFG, eval_start_idx=eval_24m, name="Dynamic_24m"))
    r_dyn_12m = _strip(run_grid_v2(df_15m.iloc[idx_12m_q - 200 :].reset_index(drop=True), sig_24m[idx_12m_q - 200 :], fund_24m, GE_DYNAMIC_CFG, eval_start_idx=200, name="Dynamic_12m"))

    cross_dyn = []
    for sym, csize, min_c, min_not in [
        ("SOL/USDT:USDT", 0.1, 1.0, 5.0),
        ("ETH/USDT:USDT", 0.001, 1.0, 20.0),
        ("BNB/USDT:USDT", 0.01, 1.0, 5.0),
        ("BTC/USDT:USDT", 0.001, 1.0, 100.0),
    ]:
        a15, _ = fetch_and_cache_ohlcv(sym, "15m", 410, "binanceusdm")
        a4h, _ = fetch_and_cache_ohlcv(sym, "4h", 532, "binanceusdm")
        afund = fetch_and_cache_funding(sym, 410, "binanceusdm")
        cut_a = a15["timestamp"].iloc[-1] - pd.Timedelta(days=365)
        start_a = max(200, int((a15["timestamp"] < cut_a).sum()))
        asig = align_htf_signal_to_ltf(a15, compute_ema_direction_series(a4h, period=200, tf_minutes=240))
        for cap in (50.0, 100.0, 250.0, 500.0, 1000.0, 5000.0):
            for lev in (1.0, 2.0, 3.0):
                ca = replace(GE_DYNAMIC_CFG, capital_usdt=cap, leverage=lev, contract_size=csize, min_contracts=min_c, min_order_notional_usdt=min_not)
                ra = _strip(run_grid_v2(a15, asig, afund, ca, eval_start_idx=start_a, name=f"Dyn_{sym}_{int(cap)}_{int(lev)}x"))
                cross_dyn.append({"symbol": sym, "capital": cap, "leverage": lev, **ra})

    _save_json("phase_12_3_4_dynamic_matrix.json", {
        "margin_reserves_dev_val": reserves,
        "levels_comparison_dev_val": levels_cmp_dv,
        "dynamic_24m": r_dyn_24m,
        "dynamic_12m": r_dyn_12m,
        "cross_asset_dynamic": cross_dyn,
    })

    # =========================================================================
    # 12.5: Evolucao KISS do Seletor Direcional (D0-D4)
    # =========================================================================
    print("[12.5] Evolucao KISS do seletor direcional (D0-D4)...")
    sig_1h_50 = align_htf_signal_to_ltf(df_15m, compute_ema_direction_series(df_1h, period=50, tf_minutes=60))
    dir_specs = [
        ("D0_2bars_005pct", compute_ema_direction_v2(df_4h, period=200, min_slope_pct=0.0005, confirm_bars=2, tf_minutes=240), None),
        ("D1_4bars_005pct", compute_ema_direction_v2(df_4h, period=200, min_slope_pct=0.0005, confirm_bars=4, tf_minutes=240), None),
        ("D2_2bars_010pct", compute_ema_direction_v2(df_4h, period=200, min_slope_pct=0.0010, confirm_bars=2, tf_minutes=240), None),
        ("D3_4bars_010pct", compute_ema_direction_v2(df_4h, period=200, min_slope_pct=0.0010, confirm_bars=4, tf_minutes=240), None),
        ("D4_2bars_EMA50_1h_Gate", compute_ema_direction_v2(df_4h, period=200, min_slope_pct=0.0005, confirm_bars=2, tf_minutes=240), True),
    ]

    dir_results = []
    df_dev = df_15m.iloc[:idx_dev_end].reset_index(drop=True)
    df_val = df_15m.iloc[idx_dev_end - 200 : idx_val_end].reset_index(drop=True)
    df_q78 = df_15m.iloc[idx_val_end - 200 :].reset_index(drop=True)
    q3_s, q3_e = eval_24m + 2 * q_len, eval_24m + 3 * q_len
    q6_s, q6_e = eval_24m + 5 * q_len, eval_24m + 6 * q_len

    for dlabel, htf_s, use_gate in dir_specs:
        s_full = align_htf_signal_to_ltf(df_15m, htf_s)
        gate_full = [s_full[i] == sig_1h_50[i] for i in range(len(df_15m))] if use_gate else None
        for gname, gcfg in [("L10", GE_CONSOLIDATED_L10_CFG), ("Dynamic", GE_DYNAMIC_CFG)]:
            r_dev = _strip(run_grid_v2(df_dev, s_full[:idx_dev_end], fund_24m, gcfg, eval_start_idx=eval_24m, mtf_allow_series=gate_full[:idx_dev_end] if gate_full else None))
            r_val = _strip(run_grid_v2(df_val, s_full[idx_dev_end - 200 : idx_val_end], fund_24m, gcfg, eval_start_idx=200, mtf_allow_series=gate_full[idx_dev_end - 200 : idx_val_end] if gate_full else None))
            r_q78 = _strip(run_grid_v2(df_q78, s_full[idx_val_end - 200 :], fund_24m, gcfg, eval_start_idx=200, mtf_allow_series=gate_full[idx_val_end - 200 :] if gate_full else None))
            r_24 = _strip(run_grid_v2(df_15m, s_full, fund_24m, gcfg, eval_start_idx=eval_24m, mtf_allow_series=gate_full))
            r_q3 = _strip(run_grid_v2(df_15m.iloc[q3_s - 200 : q3_e].reset_index(drop=True), s_full[q3_s - 200 : q3_e], fund_24m, gcfg, eval_start_idx=200, mtf_allow_series=gate_full[q3_s - 200 : q3_e] if gate_full else None))
            r_q6 = _strip(run_grid_v2(df_15m.iloc[q6_s - 200 : q6_e].reset_index(drop=True), s_full[q6_s - 200 : q6_e], fund_24m, gcfg, eval_start_idx=200, mtf_allow_series=gate_full[q6_s - 200 : q6_e] if gate_full else None))
            dir_results.append({
                "dir_id": dlabel, "grid": gname,
                "dev_ret": r_dev["net_return_pct"], "val_ret": r_val["net_return_pct"],
                "q78_ret": r_q78["net_return_pct"], "ret_24m": r_24["net_return_pct"],
                "dd_24m": r_24["max_drawdown_pct"], "sharpe_24m": r_24["sharpe"],
                "inversions_24m": r_24["inversions"], "avg_drain_bars": r_24["avg_drain_bars"],
                "q3_ret": r_q3["net_return_pct"], "q6_ret": r_q6["net_return_pct"],
            })

    _save_json("phase_12_5_directional.json", dir_results)

    # =========================================================================
    # 12.6: Stress Test com 30 Sementes Reproduziveis (L10 e Dynamic)
    # =========================================================================
    print("[12.6] Stress test (30 sementes) em L10 e Dynamic (24m)...")
    seeds_30 = list(range(101, 131))
    stress_out: Dict[str, Any] = {}
    for gname, gcfg in [("L10", GE_CONSOLIDATED_L10_CFG), ("Dynamic", GE_DYNAMIC_CFG)]:
        fees_res = [{"mult": m, **_strip(run_grid_v2(df_15m, sig_24m, fund_24m, replace(gcfg, maker_fee=0.0002 * m, taker_fee=0.0006 * m), eval_start_idx=eval_24m))} for m in (1.0, 1.25, 1.5, 1.75, 2.0)]
        slip_res = [{"mult": sm, **_strip(run_grid_v2(df_15m, sig_24m, fund_24m, replace(gcfg, slippage=0.0001 * sm), eval_start_idx=eval_24m))} for sm in (1, 3, 5, 10)]

        def _mc_summary(kw: Dict[str, Any]) -> Dict[str, Any]:
            rets = []
            dds = []
            for s in seeds_30:
                r = run_grid_v2(df_15m, sig_24m, fund_24m, replace(gcfg, seed=s, **kw), eval_start_idx=eval_24m)
                rets.append(r["net_return_pct"])
                dds.append(r["max_drawdown_pct"])
            return {
                "seeds": len(seeds_30),
                "median_ret": round(float(np.median(rets)), 2),
                "mean_ret": round(float(np.mean(rets)), 2),
                "p05_ret": round(float(np.percentile(rets, 5)), 2),
                "p25_ret": round(float(np.percentile(rets, 25)), 2),
                "p75_ret": round(float(np.percentile(rets, 75)), 2),
                "p95_ret": round(float(np.percentile(rets, 95)), 2),
                "worst_ret": round(float(np.min(rets)), 2),
                "median_dd": round(float(np.median(dds)), 2),
                "pct_profitable": round(float(np.mean([x > 0 for x in rets]) * 100.0), 1),
            }

        m2t_res = [{"m2t_pct": int(p * 100), **_mc_summary({"maker_to_taker_prob": p})} for p in (0.10, 0.20, 0.30, 0.50, 0.75)]
        fill_res = [{"fill_pct": int(fp * 100), **_mc_summary({"fill_prob": fp})} for fp in (0.95, 0.90, 0.85, 0.75, 0.50)]
        comb_res = [
            {"scenario": "Fees1.5x_M2T30pct", **_mc_summary({"maker_fee": 0.0003, "taker_fee": 0.0009, "maker_to_taker_prob": 0.30})},
            {"scenario": "Fees1.5x_Fill75pct", **_mc_summary({"maker_fee": 0.0003, "taker_fee": 0.0009, "fill_prob": 0.75})},
            {"scenario": "M2T30pct_Slip3x", **_mc_summary({"maker_to_taker_prob": 0.30, "slippage": 0.0003})},
            {"scenario": "Fees2x_Fill75pct_Slip3x", **_mc_summary({"maker_fee": 0.0004, "taker_fee": 0.0012, "fill_prob": 0.75, "slippage": 0.0003})},
        ]
        stress_out[gname] = {"fees": fees_res, "slippage": slip_res, "m2t": m2t_res, "fill_prob": fill_res, "combined": comb_res}

    _save_json("phase_12_6_stress_30seeds.json", stress_out)

    # =========================================================================
    # 12.7, 12.8 & 12.11: Filtro Economico, Cooldown & Benchmarks Finais (24m)
    # =========================================================================
    print("[12.7-12.11] Filtro economico, cooldown e benchmarks finais...")
    econ_res = [
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name="L10_NoEconFilter")),
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, replace(GE_CONSOLIDATED_L10_CFG, economic_filter=True), eval_start_idx=eval_24m, name="L10_WithEconFilter")),
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, GE_DYNAMIC_CFG, eval_start_idx=eval_24m, name="Dynamic_NoEconFilter")),
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, replace(GE_DYNAMIC_CFG, economic_filter=True), eval_start_idx=eval_24m, name="Dynamic_WithEconFilter")),
    ]

    cooldown_res = [
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name="L10_ProgCooldown")),
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, replace(GE_CONSOLIDATED_L10_CFG, progressive_cooldown=False, cooldown_bars=4), eval_start_idx=eval_24m, name="L10_Fixed4")),
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, replace(GE_CONSOLIDATED_L10_CFG, progressive_cooldown=False, cooldown_bars=8), eval_start_idx=eval_24m, name="L10_Fixed8")),
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, replace(GE_CONSOLIDATED_L10_CFG, progressive_cooldown=False, cooldown_bars=0), eval_start_idx=eval_24m, name="L10_Fixed0")),
    ]

    # Melhor direcional em DEV+VAL (entre D0-D4)
    best_dir_entry = max([d for d in dir_results if d["grid"] == "L10"], key=lambda x: (x["val_ret"], x["dev_ret"]))
    sig_best_dir = align_htf_signal_to_ltf(df_15m, dict((x[0], x[1]) for x in dir_specs)[best_dir_entry["dir_id"]])

    benchmarks_24m = [
        _strip(run_benchmark_directional(df_15m, "EMA_NoGrid_3X", sig_24m, fund_24m, eval_start_idx=eval_24m)),
        _strip(run_benchmark_directional(df_15m, "EMA_EqNotional_L10", sig_24m, fund_24m, target_notional_usdt=max(10.0, r_l10["avg_notional_usdt"]), eval_start_idx=eval_24m)),
        _strip(run_benchmark_directional(df_15m, "EMA_VolTarget_35pct", sig_24m, fund_24m, target_ann_vol=0.35, eval_start_idx=eval_24m)),
        _strip(run_grid_v2(df_15m, sig_24m, fund_24m, replace(GE_EMA_BASE_CFG, recenter_mode="static"), eval_start_idx=eval_24m, name="Static_Grid")),
        r_base,
        r_l20,
        r_l10,
        r_dyn_24m,
        _strip(run_grid_v2(df_15m, sig_best_dir, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name=f"BestDir_{best_dir_entry['dir_id']}_L10")),
    ]

    _save_json("phase_12_7_8_11_econ_cooldown_bench.json", {
        "economic_filter": econ_res,
        "cooldown": cooldown_res,
        "best_directional_id": best_dir_entry["dir_id"],
        "benchmarks_24m": benchmarks_24m,
    })
    print("Fase 12 (12.1 a 12.11) concluida com sucesso!")


if __name__ == "__main__":
    main()
