"""Phase 14.5, 14.6 & 14.7 Validation Suite: Dynamic Cap 8 Cross-Asset, Stress Finalists & Drain Risk Audit."""

from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
PKG_DIR = Path(__file__).resolve().parent
for _p in (str(ROOT_DIR), str(PKG_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from datasets import fetch_and_cache_funding, fetch_and_cache_ohlcv
from engine import GridBacktestConfig, align_htf_signal_to_ltf, compute_ema_direction_v2, run_grid_v2

RESULTS_DIR = PKG_DIR / "results"

DIR_SPECS: Dict[str, Dict[str, Any]] = {
    "D0": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0005, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D2": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0010, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
}

G0_L10 = GridBacktestConfig(
    capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
    min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True, cooldown_bars=4,
)
G1_DYN_CAP8 = replace(
    G0_L10, max_levels=20, dynamic_levels=True, dynamic_cap_levels=8,
    margin_reserve_pct=0.10, min_econ_notional_usdt=15.0,
)
G1_DYN_CAP8_RES0 = replace(G1_DYN_CAP8, margin_reserve_pct=0.0)
G2_L10_FIXED8 = replace(G0_L10, progressive_cooldown=False, cooldown_bars=8)
G3_CAP8_FIXED8 = replace(G1_DYN_CAP8, progressive_cooldown=False, cooldown_bars=8)
G4_CAP8_FIXED8_RES15 = replace(G3_CAP8_FIXED8, margin_reserve_pct=0.15)


def _extract_145(res: Dict[str, Any], label: str) -> Dict[str, Any]:
    return {
        "config_id": label,
        "feasibility_status": res.get("feasibility_status", "FEASIBLE"),
        "min_required_capital_usdt": res.get("min_required_capital_usdt", 0.0),
        "net_return_pct": res["net_return_pct"],
        "max_drawdown_pct": res["max_drawdown_pct"],
        "sharpe": res["sharpe"],
        "sortino": res["sortino"],
        "profit_factor": res["profit_factor"],
        "exposure_time_pct": res["exposure_time_pct"],
        "effective_leverage_avg": res["effective_leverage_avg"],
        "effective_leverage_max": res["effective_leverage_max"],
        "avg_idle_capital_pct": res["avg_idle_capital_pct"],
        "quantization_loss_pct": res["quantization_loss_pct"],
        "avg_effective_levels": res["avg_effective_levels"],
        "orders_rejected_min_lot": res["orders_rejected_min_lot"],
        "infeasible_open_skips": res["infeasible_open_skips"],
        "hard_stops": res["hard_stops"],
        "total_fees_usdt": res["total_fees_usdt"],
        "net_funding_usdt": res["net_funding_usdt"],
    }


def _sig(df_15m: pd.DataFrame, df_4h: pd.DataFrame, dir_id: str) -> List[str]:
    sp = DIR_SPECS[dir_id]
    htf = compute_ema_direction_v2(
        df_4h,
        period=sp["period"],
        min_dist_pct=sp["min_dist_pct"],
        min_slope_pct=sp["min_slope_pct"],
        slope_lookback=sp["slope_lookback"],
        confirm_bars=sp["confirm_bars"],
        hysteresis_exit_dist_pct=sp["hysteresis_exit_dist_pct"],
        tf_minutes=sp["tf_minutes"],
    )
    return align_htf_signal_to_ltf(df_15m, htf)


_CTX: Dict[str, Any] = {}


def _init_worker(df_15m: pd.DataFrame, sig_d0: List[str], fund_map: Dict[pd.Timestamp, float], eval_idx: int) -> None:
    _CTX["df"] = df_15m
    _CTX["sig"] = sig_d0
    _CTX["fund"] = fund_map
    _CTX["eval"] = eval_idx


def _seed_task(args: Tuple[GridBacktestConfig, int, Dict[str, Any]]) -> Tuple[float, float, float]:
    cfg, seed_val, ov = args
    r = run_grid_v2(_CTX["df"], _CTX["sig"], _CTX["fund"], replace(cfg, seed=seed_val, **ov), eval_start_idx=_CTX["eval"])
    return r["net_return_pct"], r["max_drawdown_pct"], r["sharpe"]


def _run_mc(pool: ProcessPoolExecutor, cfg: GridBacktestConfig, seeds: List[int], ov: Dict[str, Any]) -> Dict[str, Any]:
    res = list(pool.map(_seed_task, [(cfg, s, ov) for s in seeds]))
    rets = [x[0] for x in res]
    dds = [x[1] for x in res]
    shs = [x[2] for x in res]
    return {
        "seeds": len(seeds),
        "mean_ret": round(float(np.mean(rets)), 2),
        "median_ret": round(float(np.median(rets)), 2),
        "p05_ret": round(float(np.percentile(rets, 5)), 2),
        "p95_ret": round(float(np.percentile(rets, 95)), 2),
        "worst_ret": round(float(np.min(rets)), 2),
        "pct_profitable": round(float(np.mean([x > 0 for x in rets]) * 100.0), 1),
        "median_dd": round(float(np.median(dds)), 2),
        "worst_dd": round(float(np.min(dds)), 2),
        "median_sharpe": round(float(np.median(shs)), 2),
    }


def main() -> None:
    t_start = time.perf_counter()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    df_15m, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "15m", 760, "binanceusdm")
    df_4h, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "4h", 900, "binanceusdm")
    fund_24m = fetch_and_cache_funding("SOL/USDT:USDT", 775, "binanceusdm")
    cutoff_24m = df_15m["timestamp"].iloc[-1] - pd.Timedelta(days=730)
    eval_24m = max(200, int((df_15m["timestamp"] < cutoff_24m).sum()))
    sig_d0 = _sig(df_15m, df_4h, "D0")
    sig_d2 = _sig(df_15m, df_4h, "D2")

    # =========================================================================
    # 14.5: Dynamic Cap 8 Validation (Isolated, Cross-Asset 12m, Cap x Lev 24m)
    # =========================================================================
    out_145 = RESULTS_DIR / "phase_14_5_dynamic_cap8.json"
    if out_145.exists():
        print("[14.5] Reusing existing phase_14_5_dynamic_cap8.json", flush=True)
    else:
        print("[14.5] Running Dynamic Cap 8 24m isolated/combined & cross-asset 12m...", flush=True)
        variants = [
            ("G0_L10", G0_L10),
            ("G1_DynCap8", G1_DYN_CAP8),
            ("G1_DynCap8_Res0", G1_DYN_CAP8_RES0),
            ("G2_L10_Fixed8", G2_L10_FIXED8),
            ("G3_DynCap8_Fixed8", G3_CAP8_FIXED8),
            ("G4_DynCap8_Fixed8_Res15", G4_CAP8_FIXED8_RES15),
        ]

        sol_24m_compare = [
            _extract_145(run_grid_v2(df_15m, sig_d0, fund_24m, cfg, eval_start_idx=eval_24m, name=lbl), lbl)
            for lbl, cfg in variants
        ]

        cross_specs = [
            ("SOL/USDT:USDT", 0.1, 1.0, 5.0),
            ("ETH/USDT:USDT", 0.001, 1.0, 20.0),
            ("BNB/USDT:USDT", 0.01, 1.0, 5.0),
            ("BTC/USDT:USDT", 0.001, 1.0, 100.0),
        ]
        cross_12m_rows: List[Dict[str, Any]] = []
        for sym, csize, min_c, min_not in cross_specs:
            a15, _ = fetch_and_cache_ohlcv(sym, "15m", 410, "binanceusdm")
            a4h, _ = fetch_and_cache_ohlcv(sym, "4h", 532, "binanceusdm")
            afund = fetch_and_cache_funding(sym, 410, "binanceusdm")
            cut_a = a15["timestamp"].iloc[-1] - pd.Timedelta(days=365)
            start_a = max(200, int((a15["timestamp"] < cut_a).sum()))
            asig = _sig(a15, a4h, "D0")
            for lbl, cfg in variants:
                if lbl == "G1_DynCap8_Res0":
                    continue
                cfg_a = replace(
                    cfg, capital_usdt=500.0, leverage=3.0,
                    contract_size=csize, min_contracts=min_c, min_order_notional_usdt=min_not,
                )
                ra = run_grid_v2(a15, asig, afund, cfg_a, eval_start_idx=start_a, name=f"{lbl}_{sym}")
                row = _extract_145(ra, lbl)
                row["symbol"] = sym
                cross_12m_rows.append(row)

        cap_lev_rows: List[Dict[str, Any]] = []
        for cap in (100.0, 250.0, 500.0, 1000.0):
            for lev in (1.0, 2.0, 3.0):
                for lbl, cfg in variants:
                    if lbl == "G1_DynCap8_Res0":
                        continue
                    cfg_cl = replace(cfg, capital_usdt=cap, leverage=lev)
                    rc = run_grid_v2(df_15m, sig_d0, fund_24m, cfg_cl, eval_start_idx=eval_24m, name=f"{lbl}_{cap}_{lev}x")
                    row = _extract_145(rc, lbl)
                    row["capital_usdt"] = cap
                    row["leverage"] = lev
                    cap_lev_rows.append(row)

        out_145.write_text(
            json.dumps(
                {
                    "sol_24m_100_3x": sol_24m_compare,
                    "cross_asset_12m_500_3x": cross_12m_rows,
                    "capital_leverage_matrix_24m_sol": cap_lev_rows,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print("[14.5] Saved phase_14_5_dynamic_cap8.json", flush=True)

    # =========================================================================
    # 14.6: Stress Tests on Finalists (G0 L10, G1 DynCap8, G3 DynCap8+Fixed8)
    # =========================================================================
    n_workers = min(6, max(2, (os.cpu_count() or 4) - 2))
    print(f"[14.6] Running finalists stress tests ({n_workers} workers)...", flush=True)
    seeds_30 = list(range(101, 131))
    seeds_50 = list(range(101, 151))

    finalists = [
        ("G0_L10", G0_L10),
        ("G1_DynCap8", G1_DYN_CAP8),
        ("G3_DynCap8_Fixed8", G3_CAP8_FIXED8),
    ]
    stress_scenarios: List[Tuple[str, Dict[str, Any], int]] = [
        ("Fees_1.5x", {"maker_fee": 0.0003, "taker_fee": 0.0009}, 1),
        ("Fees_2.0x", {"maker_fee": 0.0004, "taker_fee": 0.0012}, 1),
        ("M2T_30pct", {"maker_to_taker_prob": 0.30}, 30),
        ("M2T_50pct", {"maker_to_taker_prob": 0.50}, 30),
        ("M2T_75pct", {"maker_to_taker_prob": 0.75}, 30),
        ("FillProb_75pct", {"fill_prob": 0.75}, 30),
        ("FillProb_50pct", {"fill_prob": 0.50}, 30),
        ("Slippage_3x", {"slippage": 0.0003}, 1),
        ("Fees_1.5x_M2T_30pct", {"maker_fee": 0.0003, "taker_fee": 0.0009, "maker_to_taker_prob": 0.30}, 50),
        ("Fees_1.5x_Fill_75pct", {"maker_fee": 0.0003, "taker_fee": 0.0009, "fill_prob": 0.75}, 50),
        ("M2T_30pct_Slip_3x", {"maker_to_taker_prob": 0.30, "slippage": 0.0003}, 50),
        ("Fees_2x_Fill_75pct_Slip_3x", {"maker_fee": 0.0004, "taker_fee": 0.0012, "fill_prob": 0.75, "slippage": 0.0003}, 50),
        # Exploratory high-taker (from early paper observation) & adversely correlated fills
        ("Exploratory_Fees1.5x_M2T_75pct", {"maker_fee": 0.0003, "taker_fee": 0.0009, "maker_to_taker_prob": 0.75}, 30),
        ("AdverseCorr_0.5_Fill75_Fees1.5x", {"maker_fee": 0.0003, "taker_fee": 0.0009, "fill_prob": 0.75, "adverse_fill_corr": 0.50}, 30),
    ]

    stress_results: Dict[str, List[Dict[str, Any]]] = {lbl: [] for lbl, _ in finalists}
    with ProcessPoolExecutor(
        max_workers=n_workers,
        initializer=_init_worker,
        initargs=(df_15m, sig_d0, fund_24m, eval_24m),
    ) as pool:
        for sname, ov, n_seeds in stress_scenarios:
            print(f"  [14.6] {sname} ({n_seeds} seeds)...", flush=True)
            use_seeds = [42] if n_seeds == 1 else (seeds_50 if n_seeds == 50 else seeds_30)
            for lbl, cfg in finalists:
                mc = _run_mc(pool, cfg, use_seeds, ov)
                stress_results[lbl].append({"scenario": sname, **mc})

    (RESULTS_DIR / "phase_14_6_stress_finalists.json").write_text(
        json.dumps({"finalists": stress_results}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print("[14.6] Saved phase_14_6_stress_finalists.json", flush=True)

    # =========================================================================
    # 14.7: Drain Tail-Risk & Risk Limits Audit (DR0 vs DR3)
    # =========================================================================
    print("[14.7] Running Drain & Tail-Risk Audit...", flush=True)
    drain_candidates = [
        ("L10_D0", G0_L10, sig_d0),
        ("DynCap8_D0", G1_DYN_CAP8, sig_d0),
        ("DynCap8_Fixed8_D0", G3_CAP8_FIXED8, sig_d0),
        ("D2_L10", G0_L10, sig_d2),
    ]
    drain_rows: List[Dict[str, Any]] = []
    for cname, cfg, sig_use in drain_candidates:
        for dmode in ("natural", "adaptive_tp"):
            cfg_d = replace(cfg, drain_mode=dmode)
            r = run_grid_v2(df_15m, sig_use, fund_24m, cfg_d, eval_start_idx=eval_24m, name=f"{cname}_{dmode}")
            drain_rows.append({
                "candidate": cname,
                "drain_mode": "DR0_natural" if dmode == "natural" else "DR3_adaptive_tp",
                "net_return_pct": r["net_return_pct"],
                "max_drawdown_pct": r["max_drawdown_pct"],
                "sharpe": r["sharpe"],
                "drain_sessions": r["drain_sessions"],
                "drain_duration_stats": r["drain_duration_stats"],
                "drain_tp_exits_net_pnl_usdt": r["drain_tp_exits_net_pnl_usdt"],
                "drain_stops_net_pnl_usdt": r["drain_stops_net_pnl_usdt"],
                "drain_funding_usdt": r["drain_funding_usdt"],
                "drain_total_fees_usdt": r["drain_total_fees_usdt"],
                "drain_mtm_pnl_usdt": r["drain_mtm_pnl_usdt"],
                "drain_max_adverse_exposure_usdt": r["drain_max_adverse_exposure_usdt"],
                "drain_max_committed_capital_usdt": r["drain_max_committed_capital_usdt"],
                "drain_min_dist_to_liq_pct": r["drain_min_dist_to_liq_pct"],
            })

    (RESULTS_DIR / "phase_14_7_drain_risk.json").write_text(
        json.dumps(
            {
                "drain_audit": drain_rows,
                "duration_independent_risk_limits": {
                    "max_exposure_notional_multiplier": 3.0,
                    "max_margin_utilization_pct": 85.0,
                    "min_distance_to_liquidation_pct": 15.0,
                    "max_portfolio_drawdown_pct": 25.0,
                    "stale_data_block_sec": 90.0,
                    "consecutive_comm_errors_circuit_breaker": 10,
                },
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"[14.5-14.7] Completed in {time.perf_counter() - t_start:.1f}s", flush=True)


if __name__ == "__main__":
    main()
