"""Phase 13 validation suite: Reconciliation, Shadows V13, Smart Drain, Directional Robustness, Dynamic V2 & Risk Budget."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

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

DIR_SPECS: Dict[str, Dict[str, Any]] = {
    "D0": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0005, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D1": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0005, "slope_lookback": 3, "confirm_bars": 4, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D2": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0010, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D3": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0010, "slope_lookback": 3, "confirm_bars": 4, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
}


def _strip(res: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in res.items() if k not in ("stop_logs", "equity_daily")}


def _save_json(name: str, data: Any) -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    (RESULTS_DIR / name).write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")


def _shadow_hash(payload: Dict[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def build_and_freeze_shadows_v13() -> Dict[str, Any]:
    """13.2: Build and freeze the 8 prospective Shadows (A, B, B2, C, D, E1, E2, E3)."""
    defs = [
        ("A", "shadow_a_base", "GE_EMA_BASE (D0, 4ATR, L20, orig stop)", "grid", GE_EMA_BASE_CFG, "D0"),
        ("B", "shadow_b_l20", "GE_CONSOLIDATED_L20 (D0, 6ATR, L20, ATR2)", "grid", GE_CONSOLIDATED_L20_CFG, "D0"),
        ("B2", "shadow_b2_l10", "GE_CONSOLIDATED_L10 (D0, 6ATR, L10, ATR2)", "grid", GE_CONSOLIDATED_L10_CFG, "D0"),
        ("C", "shadow_c_ema_nogrid", "EMA_NoGrid_3X (D0 benchmark 3x)", "directional_3x", None, "D0"),
        ("D", "shadow_d_dynamic", "GE_DYNAMIC (D0, dynamic levels, 10% res)", "grid", GE_DYNAMIC_CFG, "D0"),
        ("E1", "shadow_e1_d1_l10", "L10 + D1 (4-bar confirm, 0.05% slope)", "grid", GE_CONSOLIDATED_L10_CFG, "D1"),
        ("E2", "shadow_e2_d2_l10", "L10 + D2 (2-bar confirm, 0.10% slope)", "grid", GE_CONSOLIDATED_L10_CFG, "D2"),
        ("E3", "shadow_e3_d3_l10", "L10 + D3 (4-bar confirm, 0.10% slope)", "grid", GE_CONSOLIDATED_L10_CFG, "D3"),
    ]
    shadows: Dict[str, Any] = {}
    for code, sid, desc, mode, cfg, dir_id in defs:
        dir_spec = DIR_SPECS[dir_id]
        cfg_dict = asdict(cfg) if cfg is not None else {"mode": "directional_3x", "leverage": 3.0, "capital_usdt": 100.0, "taker_fee": 0.0006, "slippage": 0.0001}
        s_hash = _shadow_hash({"id": code, "mode": mode, "config": cfg_dict, "direction": dir_spec})
        shadows[code] = {
            "shadow_code": code,
            "shadow_key": sid,
            "description": desc,
            "mode": mode,
            "dir_id": dir_id,
            "direction_spec": dir_spec,
            "grid_config_hash_16": cfg.config_hash() if cfg is not None else None,
            "shadow_hash_sha256_16": s_hash,
            "config": cfg_dict,
        }
    out = {"version": "13.2.0", "engine_version": "2.3.0", "shadows": shadows}
    CONFIGS_DIR.mkdir(parents=True, exist_ok=True)
    (CONFIGS_DIR / "shadows_v13.json").write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def _sig(df_15m: pd.DataFrame, df_4h: pd.DataFrame, dir_id: str, hysteresis: Optional[float] = None) -> List[str]:
    sp = DIR_SPECS[dir_id]
    htf = compute_ema_direction_v2(
        df_4h,
        period=sp["period"],
        min_dist_pct=sp["min_dist_pct"],
        min_slope_pct=sp["min_slope_pct"],
        slope_lookback=sp["slope_lookback"],
        confirm_bars=sp["confirm_bars"],
        hysteresis_exit_dist_pct=hysteresis,
        tf_minutes=sp["tf_minutes"],
    )
    return align_htf_signal_to_ltf(df_15m, htf)


_WORKER_CTX: Dict[str, Any] = {}


def _init_worker(df_15m: pd.DataFrame, sigs: Dict[str, List[str]], fund_24m: Dict[pd.Timestamp, float], eval_24m: int) -> None:
    _WORKER_CTX["df_15m"] = df_15m
    _WORKER_CTX["sigs"] = sigs
    _WORKER_CTX["fund"] = fund_24m
    _WORKER_CTX["eval_start"] = eval_24m


def _eval_seed_task(args: Tuple[str, GridBacktestConfig, int, Dict[str, Any]]) -> Tuple[float, float, float]:
    did, cfg, seed_val, overrides = args
    r = run_grid_v2(
        _WORKER_CTX["df_15m"],
        _WORKER_CTX["sigs"][did],
        _WORKER_CTX["fund"],
        replace(cfg, seed=seed_val, **overrides),
        eval_start_idx=_WORKER_CTX["eval_start"],
    )
    return r["net_return_pct"], r["max_drawdown_pct"], r["sharpe"]


def _mc_summary(
    pool: ProcessPoolExecutor,
    dir_id: str,
    cfg: GridBacktestConfig,
    seeds: List[int],
    overrides: Dict[str, Any],
) -> Dict[str, Any]:
    tasks = [(dir_id, cfg, s, overrides) for s in seeds]
    results = list(pool.map(_eval_seed_task, tasks))
    rets = [x[0] for x in results]
    dds = [x[1] for x in results]
    sharpes = [x[2] for x in results]
    return {
        "seeds": len(seeds),
        "median_ret": round(float(np.median(rets)), 2),
        "mean_ret": round(float(np.mean(rets)), 2),
        "p05_ret": round(float(np.percentile(rets, 5)), 2),
        "p95_ret": round(float(np.percentile(rets, 95)), 2),
        "worst_ret": round(float(np.min(rets)), 2),
        "median_dd": round(float(np.median(dds)), 2),
        "median_sharpe": round(float(np.median(sharpes)), 2),
        "pct_profitable": round(float(np.mean([x > 0 for x in rets]) * 100.0), 1),
    }


def main() -> None:
    force_all = "--force" in sys.argv
    print("[13.2] Freezing 8 prospective Shadows (v13.2.0)...", flush=True)
    shadows_doc = build_and_freeze_shadows_v13()
    print("Shadow hashes:", {k: v["shadow_hash_sha256_16"] for k, v in shadows_doc["shadows"].items()}, flush=True)

    df_15m, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "15m", 760, "binanceusdm")
    df_4h, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "4h", 900, "binanceusdm")
    fund_24m = fetch_and_cache_funding("SOL/USDT:USDT", 775, "binanceusdm")

    cutoff_24m = df_15m["timestamp"].iloc[-1] - pd.Timedelta(days=730)
    eval_24m = max(200, int((df_15m["timestamp"] < cutoff_24m).sum()))
    eval_bars = len(df_15m) - eval_24m
    q_len = eval_bars // 8
    q3_s, q3_e = eval_24m + 2 * q_len, eval_24m + 3 * q_len
    q6_s, q6_e = eval_24m + 5 * q_len, eval_24m + 6 * q_len

    sigs_stateless: Dict[str, List[str]] = {
        did: _sig(df_15m, df_4h, did, hysteresis=None) for did in ("D0", "D1", "D2", "D3")
    }

    # =========================================================================
    # 13.1: Config Reconciliation & Causal Benchmarks
    # =========================================================================
    if force_all or not (RESULTS_DIR / "phase_13_1_reconciliation.json").exists():
        from tools.grid_expert import compute_ema_direction_series
        print("[13.1] Config reconciliation & causal benchmarks...", flush=True)
        sig_legacy = align_htf_signal_to_ltf(df_15m, compute_ema_direction_series(df_4h, period=200, tf_minutes=240))
        sig_d0_stateless = sigs_stateless["D0"]
        sig_d0_hyst = _sig(df_15m, df_4h, "D0", hysteresis=0.003)

        parity_matches = sum(1 for a, b in zip(sig_legacy, sig_d0_stateless) if a == b)
        r_l10_legacy = _strip(run_grid_v2(df_15m, sig_legacy, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name="GE_CONSOLIDATED_L10"))
        r_l10_d0_stateless = _strip(run_grid_v2(df_15m, sig_d0_stateless, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name="D0_L10_stateless"))
        r_l10_d0_hyst = _strip(run_grid_v2(df_15m, sig_d0_hyst, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name="D0_L10_hyst_v2_2"))

        dir_cmp_rows = []
        for did in ("D0", "D1", "D2", "D3"):
            s_stat = sigs_stateless[did]
            r_stat = _strip(run_grid_v2(df_15m, s_stat, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name=f"{did}_L10_stateless"))
            r_q3 = _strip(run_grid_v2(df_15m.iloc[q3_s - 200 : q3_e].reset_index(drop=True), s_stat[q3_s - 200 : q3_e], fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=200))
            r_q6 = _strip(run_grid_v2(df_15m.iloc[q6_s - 200 : q6_e].reset_index(drop=True), s_stat[q6_s - 200 : q6_e], fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=200))
            s_hyst = _sig(df_15m, df_4h, did, hysteresis=0.003)
            r_hyst = _strip(run_grid_v2(df_15m, s_hyst, fund_24m, GE_CONSOLIDATED_L10_CFG, eval_start_idx=eval_24m, name=f"{did}_L10_hyst"))
            dir_cmp_rows.append({
                "dir_id": did,
                "stateless_ret_24m": r_stat["net_return_pct"],
                "stateless_dd_24m": r_stat["max_drawdown_pct"],
                "stateless_sharpe_24m": r_stat["sharpe"],
                "stateless_q3_ret": r_q3["net_return_pct"],
                "stateless_q6_ret": r_q6["net_return_pct"],
                "stateless_inversions": r_stat["inversions"],
                "stateless_avg_drain_bars": r_stat["avg_drain_bars"],
                "hyst_slope0_ret_24m": r_hyst["net_return_pct"],
                "hyst_slope0_sharpe_24m": r_hyst["sharpe"],
            })

        bench_causal = [
            _strip(run_benchmark_directional(df_15m, "EMA_NoGrid_3X", sig_d0_stateless, fund_24m, eval_start_idx=eval_24m)),
            _strip(run_benchmark_directional(df_15m, "EMA_Causal_3x_15pct", sig_d0_stateless, fund_24m, leverage=0.45, eval_start_idx=eval_24m)),
            _strip(run_benchmark_directional(df_15m, "EMA_VolTarget_35pct", sig_d0_stateless, fund_24m, target_ann_vol=0.35, eval_start_idx=eval_24m)),
            r_l10_d0_stateless,
        ]
        _save_json("phase_13_1_reconciliation.json", {
            "signal_parity_bars": parity_matches,
            "total_bars": len(df_15m),
            "parity_exact": parity_matches == len(df_15m),
            "legacy_l10": r_l10_legacy,
            "d0_l10_stateless": r_l10_d0_stateless,
            "d0_l10_hyst_v2_2": r_l10_d0_hyst,
            "directional_stateless_vs_hyst": dir_cmp_rows,
            "causal_benchmarks_24m": bench_causal,
        })
    else:
        print("[13.1] Reusing existing phase_13_1_reconciliation.json", flush=True)

    # =========================================================================
    # 13.5: Smart Drain Analysis (DR0..DR5) on L10 (D0), D1+L10, D2+L10
    # =========================================================================
    if force_all or not (RESULTS_DIR / "phase_13_5_smart_drain.json").exists():
        print("[13.5] Smart Drain experiments (DR0-DR5)...", flush=True)
        drain_variants = [
            ("DR0_natural", {"drain_mode": "natural", "drain_timeout_bars": None}),
            ("DR1_timeout_4h_16b", {"drain_mode": "timeout", "drain_timeout_bars": 16}),
            ("DR1_timeout_8h_32b", {"drain_mode": "timeout", "drain_timeout_bars": 32}),
            ("DR1_timeout_12h_48b", {"drain_mode": "timeout", "drain_timeout_bars": 48}),
            ("DR1_timeout_24h_96b", {"drain_mode": "timeout", "drain_timeout_bars": 96}),
            ("DR2_progressive", {"drain_mode": "progressive", "drain_timeout_bars": None}),
            ("DR3_adaptive_tp", {"drain_mode": "adaptive_tp", "drain_timeout_bars": None}),
            ("DR4_risk_based_3pct", {"drain_mode": "risk_based", "drain_risk_stop_pct": 0.03}),
            ("DR5_hybrid", {"drain_mode": "hybrid", "drain_risk_stop_pct": 0.03, "drain_timeout_bars": 96}),
        ]
        drain_results: List[Dict[str, Any]] = []
        for base_label, sig_use in [("L10_D0", sigs_stateless["D0"]), ("D1_L10", sigs_stateless["D1"]), ("D2_L10", sigs_stateless["D2"])]:
            for dname, dkw in drain_variants:
                cfg = replace(GE_CONSOLIDATED_L10_CFG, **dkw)
                r = _strip(run_grid_v2(df_15m, sig_use, fund_24m, cfg, eval_start_idx=eval_24m, name=f"{base_label}_{dname}"))
                drain_results.append({
                    "base": base_label,
                    "drain_variant": dname,
                    "net_return_pct": r["net_return_pct"],
                    "max_drawdown_pct": r["max_drawdown_pct"],
                    "sharpe": r["sharpe"],
                    "profit_factor": r["profit_factor"],
                    "hard_stops": r["hard_stops"],
                    "inversions": r["inversions"],
                    "drain_sessions": r["drain_sessions"],
                    "drain_forced_exits": r["drain_forced_exits"],
                    "avg_drain_bars": r["avg_drain_bars"],
                    "max_drain_bars": r["max_drain_bars"],
                    "drain_forced_net_pnl_usdt": r["drain_forced_net_pnl_usdt"],
                    "drain_tp_exits_net_pnl_usdt": r["drain_tp_exits_net_pnl_usdt"],
                    "drain_total_net_pnl_usdt": r["drain_total_net_pnl_usdt"],
                    "total_fees_usdt": r["total_fees_usdt"],
                })
        _save_json("phase_13_5_smart_drain.json", {"variants": drain_results})
    else:
        print("[13.5] Reusing existing phase_13_5_smart_drain.json", flush=True)

    # =========================================================================
    # Parallel Pool for 13.6, 13.7, 13.8 (30-seed Monte Carlo loops)
    # =========================================================================
    n_workers = min(4, max(2, (os.cpu_count() or 4) - 2))
    print(f"[13.6-13.9] Launching {n_workers} parallel workers...", flush=True)
    seeds_30 = list(range(101, 131))

    with ProcessPoolExecutor(
        max_workers=n_workers,
        initializer=_init_worker,
        initargs=(df_15m, sigs_stateless, fund_24m, eval_24m),
    ) as pool:
        # 13.6
        print("[13.6] 30-seed stress & 12m cross-asset on D1+L10, D2+L10 & L10(D0)...", flush=True)
        comb_scenarios = [
            ("Fees1.5x_M2T30pct", {"maker_fee": 0.0003, "taker_fee": 0.0009, "maker_to_taker_prob": 0.30}),
            ("Fees1.5x_Fill75pct", {"maker_fee": 0.0003, "taker_fee": 0.0009, "fill_prob": 0.75}),
            ("M2T30pct_Slip3x", {"maker_to_taker_prob": 0.30, "slippage": 0.0003}),
            ("Fees2x_Fill75pct_Slip3x", {"maker_fee": 0.0004, "taker_fee": 0.0012, "fill_prob": 0.75, "slippage": 0.0003}),
        ]
        dir_stress: Dict[str, Any] = {}
        for did in ("D0", "D1", "D2"):
            dir_stress[f"{did}_L10"] = [
                {"scenario": sname, **_mc_summary(pool, did, GE_CONSOLIDATED_L10_CFG, seeds_30, ov)}
                for sname, ov in comb_scenarios
            ]

        cross_specs = [
            ("SOL/USDT:USDT", 0.1, 1.0, 5.0),
            ("ETH/USDT:USDT", 0.001, 1.0, 20.0),
            ("BNB/USDT:USDT", 0.01, 1.0, 5.0),
            ("BTC/USDT:USDT", 0.001, 1.0, 100.0),
        ]
        cross_rows: List[Dict[str, Any]] = []
        for sym, csize, min_c, min_not in cross_specs:
            a15, _ = fetch_and_cache_ohlcv(sym, "15m", 410, "binanceusdm")
            a4h, _ = fetch_and_cache_ohlcv(sym, "4h", 532, "binanceusdm")
            afund = fetch_and_cache_funding(sym, 410, "binanceusdm")
            cut_a = a15["timestamp"].iloc[-1] - pd.Timedelta(days=365)
            start_a = max(200, int((a15["timestamp"] < cut_a).sum()))
            cfg_a = replace(GE_CONSOLIDATED_L10_CFG, capital_usdt=500.0, leverage=3.0, contract_size=csize, min_contracts=min_c, min_order_notional_usdt=min_not)
            for did in ("D0", "D1", "D2"):
                asig = _sig(a15, a4h, did, hysteresis=None)
                ra = _strip(run_grid_v2(a15, asig, afund, cfg_a, eval_start_idx=start_a, name=f"{did}_{sym}"))
                cross_rows.append({
                    "symbol": sym,
                    "dir_id": did,
                    "net_return_pct": ra["net_return_pct"],
                    "max_drawdown_pct": ra["max_drawdown_pct"],
                    "sharpe": ra["sharpe"],
                    "profit_factor": ra["profit_factor"],
                    "hard_stops": ra["hard_stops"],
                    "total_fees_usdt": ra["total_fees_usdt"],
                    "infeasible_open_skips": ra["infeasible_open_skips"],
                })

        _save_json("phase_13_6_dir_robustness.json", {
            "stress_30seeds": dir_stress,
            "cross_asset_12m_500_3x": cross_rows,
        })
        print("[13.6] Saved phase_13_6_dir_robustness.json", flush=True)

        # 13.7, 13.8, 13.9
        print("[13.7-13.9] Dynamic V2, Cooldown adverse & Margin Reserves...", flush=True)
        dyn_variants = [
            ("Dyn_original", {}),
            ("Dyn_cap_8", {"dynamic_cap_levels": 8}),
            ("Dyn_cap_10", {"dynamic_cap_levels": 10}),
            ("Dyn_cap_12", {"dynamic_cap_levels": 12}),
            ("Dyn_cap_10_L10fallback", {"dynamic_cap_levels": 10, "fixed_l10_fallback": True}),
        ]
        dyn_v2_rows = []
        for dlabel, dkw in dyn_variants:
            cfg_d = replace(GE_DYNAMIC_CFG, **dkw)
            r_base = _strip(run_grid_v2(df_15m, sigs_stateless["D0"], fund_24m, cfg_d, eval_start_idx=eval_24m, name=dlabel))
            mc_adv = _mc_summary(
                pool, "D0", cfg_d, seeds_30,
                {"maker_fee": 0.0003, "taker_fee": 0.0009, "maker_to_taker_prob": 0.30},
            )
            dyn_v2_rows.append({
                "variant": dlabel,
                "base_ret_24m": r_base["net_return_pct"],
                "base_dd_24m": r_base["max_drawdown_pct"],
                "base_sharpe_24m": r_base["sharpe"],
                "avg_eff_levels": r_base["avg_effective_levels"],
                "infeasible_open_skips": r_base["infeasible_open_skips"],
                "quant_loss_pct": r_base["quantization_loss_pct"],
                "adv_median_ret": mc_adv["median_ret"],
                "adv_median_dd": mc_adv["median_dd"],
                "adv_pct_profitable": mc_adv["pct_profitable"],
            })

        cooldown_adv_rows = []
        cool_variants = [
            ("Prog_4", {"progressive_cooldown": True, "cooldown_bars": 4}),
            ("Fixed_8", {"progressive_cooldown": False, "cooldown_bars": 8}),
            ("Fixed_0", {"progressive_cooldown": False, "cooldown_bars": 0}),
        ]
        for base_label, did in [("L10_D0", "D0"), ("D1_L10", "D1"), ("D2_L10", "D2")]:
            for cname, ckw in cool_variants:
                cfg_c = replace(GE_CONSOLIDATED_L10_CFG, **ckw)
                r_clean = _strip(run_grid_v2(df_15m, sigs_stateless[did], fund_24m, cfg_c, eval_start_idx=eval_24m))
                mc_adv = _mc_summary(
                    pool, did, cfg_c, seeds_30,
                    {"maker_fee": 0.0003, "taker_fee": 0.0009, "maker_to_taker_prob": 0.30},
                )
                cooldown_adv_rows.append({
                    "base": base_label,
                    "cooldown": cname,
                    "clean_ret_24m": r_clean["net_return_pct"],
                    "clean_dd_24m": r_clean["max_drawdown_pct"],
                    "adv_median_ret": mc_adv["median_ret"],
                    "adv_median_dd": mc_adv["median_dd"],
                    "adv_pct_profitable": mc_adv["pct_profitable"],
                })

        reserve_rows = []
        for base_label, did in [("L10_D0", "D0"), ("D1_L10", "D1"), ("D2_L10", "D2")]:
            for res_pct in (0.0, 0.05, 0.10, 0.15, 0.20):
                cfg_r = replace(GE_CONSOLIDATED_L10_CFG, margin_reserve_pct=res_pct)
                rr = _strip(run_grid_v2(df_15m, sigs_stateless[did], fund_24m, cfg_r, eval_start_idx=eval_24m))
                reserve_rows.append({
                    "base": base_label,
                    "reserve_pct": int(res_pct * 100),
                    "net_return_pct": rr["net_return_pct"],
                    "max_drawdown_pct": rr["max_drawdown_pct"],
                    "sharpe": rr["sharpe"],
                    "avg_idle_capital_pct": rr["avg_idle_capital_pct"],
                    "effective_leverage_avg": rr["effective_leverage_avg"],
                    "effective_leverage_max": rr["effective_leverage_max"],
                    "quantization_loss_pct": rr["quantization_loss_pct"],
                    "infeasible_open_skips": rr["infeasible_open_skips"],
                })

        _save_json("phase_13_7_8_9_dyn_cool_risk.json", {
            "dynamic_v2": dyn_v2_rows,
            "cooldown_adverse": cooldown_adv_rows,
            "margin_reserves": reserve_rows,
        })
    print("Fase 13 concluida com sucesso!", flush=True)


if __name__ == "__main__":
    main()
