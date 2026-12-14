"""Phase 15 Targeted Validation Suite: 60s WS L2 Integrity, Risk/Post-Only Parity & Adverse Selection Guards."""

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
from tools.kucoin_ws_engine import KuCoinFuturesWSEngine

RESULTS_DIR = PKG_DIR / "results"

DIR_SPECS: Dict[str, Dict[str, Any]] = {
    "D0": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0005, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
    "D2": {"period": 200, "min_dist_pct": 0.003, "min_slope_pct": 0.0010, "slope_lookback": 3, "confirm_bars": 2, "tf_minutes": 240, "hysteresis_exit_dist_pct": None},
}

GE_STANDARD = GridBacktestConfig(
    capital_usdt=100.0, leverage=3.0, range_atr_mult=6.0, step_atr_mult=1.0,
    min_step_pct=0.35, max_levels=10, stop_mode="atr_2.0", progressive_cooldown=True, cooldown_bars=4,
)
GE_ADAPTIVE = replace(
    GE_STANDARD, max_levels=20, dynamic_levels=True, dynamic_cap_levels=8,
    margin_reserve_pct=0.10, min_econ_notional_usdt=15.0,
)
GE_STANDARD_FIXED = replace(GE_STANDARD, progressive_cooldown=False, cooldown_bars=8)

_CTX: Dict[str, Any] = {}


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


def _init_worker(df_15m: pd.DataFrame, sigs: Dict[str, List[str]], fund_map: Dict[pd.Timestamp, float], eval_idx: int) -> None:
    _CTX["df"] = df_15m
    _CTX["sigs"] = sigs
    _CTX["fund"] = fund_map
    _CTX["eval"] = eval_idx


def _seed_task(args: Tuple[str, GridBacktestConfig, int, Dict[str, Any]]) -> Tuple[float, float, float, int]:
    did, cfg, seed_val, ov = args
    r = run_grid_v2(
        _CTX["df"], _CTX["sigs"][did], _CTX["fund"],
        replace(cfg, seed=seed_val, **ov), eval_start_idx=_CTX["eval"],
    )
    return r["net_return_pct"], r["max_drawdown_pct"], r["sharpe"], r.get("entries_blocked_guard", 0)


def _run_mc(pool: ProcessPoolExecutor, did: str, cfg: GridBacktestConfig, seeds: List[int], ov: Dict[str, Any]) -> Dict[str, Any]:
    res = list(pool.map(_seed_task, [(did, cfg, s, ov) for s in seeds]))
    rets = [x[0] for x in res]
    dds = [x[1] for x in res]
    shs = [x[2] for x in res]
    blks = [x[3] for x in res]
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
        "mean_entries_blocked_guard": round(float(np.mean(blks)), 1),
    }


def _strip_summary(r: Dict[str, Any], label: str) -> Dict[str, Any]:
    return {
        "label": label,
        "net_return_pct": r["net_return_pct"],
        "max_drawdown_pct": r["max_drawdown_pct"],
        "sharpe": r["sharpe"],
        "profit_factor": r["profit_factor"],
        "exposure_time_pct": r["exposure_time_pct"],
        "effective_leverage_avg": r["effective_leverage_avg"],
        "effective_leverage_max": r["effective_leverage_max"],
        "total_fees_usdt": r["total_fees_usdt"],
        "net_funding_usdt": r["net_funding_usdt"],
        "hard_stops": r["hard_stops"],
        "cycles_total": r["cycles_total"],
        "entries_blocked_risk": r.get("entries_blocked_risk", 0),
        "entries_blocked_guard": r.get("entries_blocked_guard", 0),
        "entries_blocked_postonly": r.get("entries_blocked_postonly", 0),
        "cb_tripped": r.get("cb_tripped", False),
        "avg_elapsed_markout_60m_pct": r.get("avg_elapsed_markout_60m_pct", 0.0),
    }


def run_ws_capture_60s() -> Dict[str, Any]:
    print("[15.1] Running 60s continuous live KuCoin Futures WS L2 capture...", flush=True)
    eng = KuCoinFuturesWSEngine(symbol="SOL/USDT:USDT")
    t0 = time.time()
    eng.start()
    time.sleep(60.0)
    snap, _, _ = eng.get_snapshot_and_candles()
    dur = round(time.time() - t0, 2)
    gaps_log = list(eng.data_gaps)
    eng.stop()
    res = {
        "duration_s": dur,
        "source": snap["source"],
        "ws_connected": snap["ws_connected"],
        "ws_stale": snap["ws_stale"],
        "book_consistent": snap["book_consistent"],
        "best_bid": snap["best_bid"],
        "best_ask": snap["best_ask"],
        "spread_pct": snap["spread_pct"],
        "network_rtt_ms": snap["network_rtt_ms"],
        "trades_received_total": snap["trades_received_total"],
        "initial_snapshots_total": snap["initial_snapshots_total"],
        "l2_real_gaps_total": snap["l2_real_gaps_total"],
        "l2_preventive_resyncs_total": snap["l2_preventive_resyncs_total"],
        "l2_book_resets_total": snap["l2_book_resets_total"],
        "l2_resyncs_total": snap["l2_resyncs_total"],
        "duplicate_events_total": snap["duplicate_events_total"],
        "out_of_order_events_total": snap["out_of_order_events_total"],
        "delayed_events_total": snap["delayed_events_total"],
        "events_dropped_total": snap["events_dropped_total"],
        "reconnect_count": snap["reconnect_count"],
        "bids_levels": len(snap["bids_book"]),
        "asks_levels": len(snap["asks_book"]),
        "recent_gaps": gaps_log[-10:],
    }
    (RESULTS_DIR / "phase_15_1_ws_integrity.json").write_text(json.dumps(res, indent=2), encoding="utf-8")
    print(
        f"[15.1] Saved phase_15_1_ws_integrity.json: real_gaps={res['l2_real_gaps_total']} "
        f"book_consistent={res['book_consistent']} trades={res['trades_received_total']}",
        flush=True,
    )
    return res


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    if not (RESULTS_DIR / "phase_15_1_ws_integrity.json").exists() or "--force-ws" in sys.argv:
        run_ws_capture_60s()

    df_15m, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "15m", 760, "binanceusdm")
    df_4h, _ = fetch_and_cache_ohlcv("SOL/USDT:USDT", "4h", 900, "binanceusdm")
    fund_24m = fetch_and_cache_funding("SOL/USDT:USDT", 775, "binanceusdm")
    cutoff_24m = df_15m["timestamp"].iloc[-1] - pd.Timedelta(days=730)
    eval_24m = max(200, int((df_15m["timestamp"] < cutoff_24m).sum()))
    sigs = {"D0": _sig(df_15m, df_4h, "D0"), "D2": _sig(df_15m, df_4h, "D2")}

    # =========================================================================
    # 15.2: Parity Audit (Risk Limits & Post-Only Initialization Modes)
    # =========================================================================
    print("[15.2] Running Risk Limits & Post-Only Parity audit (24m SOL)...", flush=True)
    candidates = [
        ("GE_STANDARD_L10", "D0", GE_STANDARD),
        ("GE_ADAPTIVE_DynCap8", "D0", GE_ADAPTIVE),
        ("GE_STANDARD_FIXED8", "D0", GE_STANDARD_FIXED),
        ("GE_DIRECTIONAL_D2_L10", "D2", GE_STANDARD),
    ]
    parity_rows: List[Dict[str, Any]] = []
    for cname, did, cfg in candidates:
        for mode_label, ov in [
            ("unconstrained_original", {"enforce_risk_limits": False, "post_only_init": "original"}),
            ("risk_enforced_original", {"enforce_risk_limits": True, "post_only_init": "original"}),
            ("risk_enforced_strict_post_only", {"enforce_risk_limits": True, "post_only_init": "strict_post_only"}),
            ("risk_enforced_passive_reprice", {"enforce_risk_limits": True, "post_only_init": "passive_reprice"}),
            ("risk_enforced_no_init_inv", {"enforce_risk_limits": True, "post_only_init": "no_init_inv"}),
        ]:
            r = run_grid_v2(df_15m, sigs[did], fund_24m, replace(cfg, **ov), eval_start_idx=eval_24m, name=f"{cname}_{mode_label}")
            row = _strip_summary(r, mode_label)
            row["candidate"] = cname
            parity_rows.append(row)

    (RESULTS_DIR / "phase_15_2_parity_report.json").write_text(
        json.dumps({"sol_24m_parity": parity_rows}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print("[15.2] Saved phase_15_2_parity_report.json", flush=True)

    # =========================================================================
    # 15.3, 15.4 & 15.5: Adverse Selection Guards (AS0..AS4) & Cross-Asset Risk-Matched
    # =========================================================================
    print("[15.3-15.5] Running Adverse Selection Guards & Cross-Asset Validation...", flush=True)
    as_modes = [
        ("AS0_baseline", "none"),
        ("AS1_inventory_guard", "inventory_guard"),
        ("AS2_fill_imbalance_guard", "fill_imbalance_guard"),
        ("AS3_adverse_markout_guard", "adverse_markout_guard"),
        ("AS4_adaptive_spacing", "adaptive_spacing"),
    ]
    seeds_30 = list(range(101, 131))
    n_workers = min(6, max(2, (os.cpu_count() or 4) - 2))

    as_rows: List[Dict[str, Any]] = []
    with ProcessPoolExecutor(
        max_workers=n_workers,
        initializer=_init_worker,
        initargs=(df_15m, sigs, fund_24m, eval_24m),
    ) as pool:
        for base_name, base_cfg in [("L10", GE_STANDARD), ("DynCap8", GE_ADAPTIVE)]:
            for as_label, as_mode in as_modes:
                cfg_as = replace(base_cfg, enforce_risk_limits=True, post_only_init="strict_post_only", adverse_guard_mode=as_mode)
                r_norm = run_grid_v2(df_15m, sigs["D0"], fund_24m, cfg_as, eval_start_idx=eval_24m)
                mc_ext = _run_mc(pool, "D0", cfg_as, seeds_30, {"maker_fee": 0.0004, "taker_fee": 0.0012, "fill_prob": 0.75, "slippage": 0.0003})
                mc_adv = _run_mc(pool, "D0", cfg_as, seeds_30, {"maker_fee": 0.0003, "taker_fee": 0.0009, "fill_prob": 0.75, "adverse_fill_corr": 0.50})
                as_rows.append({
                    "candidate": base_name,
                    "guard": as_label,
                    "normal_24m": _strip_summary(r_norm, as_label),
                    "stress_extreme_30s": mc_ext,
                    "adverse_corr_0_5_30s": mc_adv,
                })
                print(
                    f"  [{base_name} / {as_label}] norm={r_norm['net_return_pct']}% | "
                    f"ext_med={mc_ext['median_ret']}% | adv_med={mc_adv['median_ret']}%",
                    flush=True,
                )

    cross_specs = [
        ("SOL/USDT:USDT", 0.1, 1.0, 5.0),
        ("ETH/USDT:USDT", 0.001, 1.0, 20.0),
        ("BNB/USDT:USDT", 0.01, 1.0, 5.0),
        ("BTC/USDT:USDT", 0.001, 1.0, 100.0),
    ]
    cross_risk_rows: List[Dict[str, Any]] = []
    for sym, csize, min_c, min_not in cross_specs:
        a15, _ = fetch_and_cache_ohlcv(sym, "15m", 410, "binanceusdm")
        a4h, _ = fetch_and_cache_ohlcv(sym, "4h", 532, "binanceusdm")
        afund = fetch_and_cache_funding(sym, 410, "binanceusdm")
        cut_a = a15["timestamp"].iloc[-1] - pd.Timedelta(days=365)
        start_a = max(200, int((a15["timestamp"] < cut_a).sum()))
        asigs = {"D0": _sig(a15, a4h, "D0"), "D2": _sig(a15, a4h, "D2")}
        for cname, did, cfg in candidates:
            cfg_a = replace(
                cfg, capital_usdt=500.0, leverage=3.0, contract_size=csize, min_contracts=min_c,
                min_order_notional_usdt=min_not, enforce_risk_limits=True, post_only_init="strict_post_only",
            )
            ra = run_grid_v2(a15, asigs[did], afund, cfg_a, eval_start_idx=start_a, name=f"{cname}_{sym}")
            row = _strip_summary(ra, sym)
            row["candidate"] = cname
            row["symbol"] = sym
            cross_risk_rows.append(row)

    (RESULTS_DIR / "phase_15_3_4_5_adverse_and_validation.json").write_text(
        json.dumps(
            {
                "adverse_fill_corr_audit": {
                    "exit_formula": "eff_exit_prob = max(0.05, fill_prob * (1.0 - adverse_fill_corr)) -> cuts TP limit fill prob from 75% to 37.5% on EVERY winning bar regardless of price action.",
                    "entry_formula": "eff_in_prob = fill_prob + corr*(1-fill_prob) when close crosses unfavorably (87.5%), else fill_prob*(1 - 0.5*corr) (56.25%).",
                    "critique": "Economically compounds adverse selection twice: doubles missed exits AND skews losing fills, making even unbiased grids lose money on fees + adverse drift. Preserved strictly as an extreme tail-stress test.",
                },
                "adverse_guards_eval": as_rows,
                "cross_asset_12m_risk_matched_500_3x": cross_risk_rows,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print("[15.3-15.5] Saved phase_15_3_4_5_adverse_and_validation.json", flush=True)


if __name__ == "__main__":
    main()
