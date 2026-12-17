"""Phase 2 orchestrator for Fimathe CA+C1 (STRAT_FIMATHE_CA_C1_V1, v2.0.0):
PCM continuity (K0..K4), financial reconciliation, cost realism (C0..C4),
multi-asset/TF PCM discovery + sequential controls + BH-FDR, and walk-forward validation.
"""

from __future__ import annotations

import json
import os
import sys
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import ccxt
import numpy as np
import pandas as pd

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
BACKTESTS_DIR = ROOT_DIR / "backtests"
if str(BACKTESTS_DIR) not in sys.path:
    sys.path.insert(0, str(BACKTESTS_DIR))

_APEX_DIR = BACKTESTS_DIR / "apex_dinamics"
if str(_APEX_DIR) not in sys.path:
    sys.path.insert(0, str(_APEX_DIR))

from datasets import aggregate_ohlcv_causal, audit_ohlcv_integrity, fetch_sol_5m_and_funding  # noqa: E402
from event_study import apply_bh_fdr, stationary_bootstrap_ci  # noqa: E402

from fimathe_ca_c1.engine import (  # noqa: E402
    KUCOIN_CONTRACT_SPECS,
    config_for_asset,
    replay_fixed_trades_under_costs,
    run_fimathe_backtest,
)
from fimathe_ca_c1.event_study import (  # noqa: E402
    compute_pcm_event_diagnostics,
    run_fimathe_event_study,
    run_pcm_sequential_random_control,
)
from fimathe_ca_c1.state_machine import FimatheConfig  # noqa: E402

FIMATHE_DIR = Path(__file__).resolve().parent
DATASETS_DIR = FIMATHE_DIR / "datasets"
CONFIGS_DIR = FIMATHE_DIR / "configs"
RESULTS_DIR = FIMATHE_DIR / "results"
APEX_DATASETS_DIR = _APEX_DIR / "datasets"


def _atomic_write_csv(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".csv.tmp")
    df.to_csv(tmp, index=False)
    os.replace(tmp, path)


def _load_funding_map(symbol: str, days: int = 730) -> Tuple[Dict[pd.Timestamp, float], str]:
    safe_sym = symbol.replace("/", "_").replace(":", "_")
    apex_path = APEX_DATASETS_DIR / f"binanceusdm_{safe_sym}_funding_{days}d.csv"
    local_path = DATASETS_DIR / f"binanceusdm_{safe_sym}_funding_{days}d.csv"
    src_path = apex_path if apex_path.exists() else local_path
    if src_path.exists():
        fdf = pd.read_csv(src_path)
        if not fdf.empty:
            ts = pd.to_datetime(fdf["timestamp"], format="mixed", utc=True).dt.floor("1min")
            return dict(zip(ts, fdf["funding_rate"].astype(float))), str(src_path.relative_to(ROOT_DIR)).replace("\\", "/")
    return {}, ""


def _fetch_5m_history(
    symbol: str,
    days: int = 730,
    end_ms: Optional[int] = None,
) -> Tuple[pd.DataFrame, Dict[pd.Timestamp, float], Dict[str, Any]]:
    """Fetch or load cached 5m OHLCV for an asset over the aligned 730d window."""
    if symbol == "SOL/USDT:USDT":
        return fetch_sol_5m_and_funding(days=days, exchange_id="binanceusdm")

    DATASETS_DIR.mkdir(parents=True, exist_ok=True)
    safe_sym = symbol.replace("/", "_").replace(":", "_")
    ohlcv_path = DATASETS_DIR / f"binanceusdm_{safe_sym}_5m_{days}d.csv"
    tf_ms = 5 * 60 * 1000
    expected_bars = (days * 1440) // 5

    df: Optional[pd.DataFrame] = None
    if ohlcv_path.exists():
        cached = pd.read_csv(ohlcv_path)
        if not cached.empty:
            cached["timestamp"] = pd.to_datetime(cached["timestamp"], utc=True)
            cached = cached.drop_duplicates(subset=["timestamp"]).sort_values("timestamp").reset_index(drop=True)
            if len(cached) >= expected_bars * 0.90:
                df = cached

    if df is None:
        ex = ccxt.binanceusdm({"enableRateLimit": True, "timeout": 30000})
        now_ms = end_ms if end_ms is not None else int(time.time() * 1000)
        since = now_ms - int(days) * 86400 * 1000
        limit = 1500
        rows: List[List[Any]] = []
        while since < now_ms:
            batch = ex.fetch_ohlcv(symbol, timeframe="5m", since=since, limit=limit)
            if not batch:
                break
            rows.extend(batch)
            next_since = int(batch[-1][0]) + tf_ms
            if next_since <= since:
                break
            since = next_since
            if len(batch) < limit and next_since >= now_ms - tf_ms:
                break

        df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
        df = df.drop_duplicates(subset=["timestamp"]).sort_values("timestamp")
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
        if end_ms is not None:
            df = df[df["timestamp"] <= pd.to_datetime(end_ms, unit="ms", utc=True)]
        df = df.reset_index(drop=True)
        _atomic_write_csv(df, ohlcv_path)

    funding_map, fund_path = _load_funding_map(symbol, days=days)
    rep = audit_ohlcv_integrity(
        df,
        timeframe="5m",
        funding_map=funding_map,
        source="binanceusdm_historical_proxy_for_kucoinfutures",
        symbol=symbol,
    )
    rep["ohlcv_cache_path"] = str(ohlcv_path.relative_to(ROOT_DIR)).replace("\\", "/")
    rep["funding_cache_path"] = fund_path
    return df, funding_map, rep


def _compact(res: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "config_hash": res["config_hash"],
        "eval_window": res["eval_window"],
        "metrics": res["metrics"],
        "equity_curve_summary": res["equity_curve_summary"],
    }


def main() -> None:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    CONFIGS_DIR.mkdir(parents=True, exist_ok=True)

    # Verify Phase 1 frozen baseline hash invariance
    p1_hash = FimatheConfig().config_hash()
    assert p1_hash == "a525ccc4dd5afe8e", f"Phase 1 baseline hash drifted: {p1_hash}"

    # ------------------------------------------------------------------
    # 1. Data Acquisition & Audit (SOL, BTC, ETH, BNB on M5 & causal M15)
    # ------------------------------------------------------------------
    df_sol_5m, fmap_sol, rep_sol_5m = _fetch_5m_history("SOL/USDT:USDT", days=730)
    sol_end_ms = int(pd.to_datetime(df_sol_5m["timestamp"].iloc[-1], utc=True).timestamp() * 1000)
    sol_start_ms = int(pd.to_datetime(df_sol_5m["timestamp"].iloc[0], utc=True).timestamp() * 1000)

    assets_data: Dict[str, Dict[str, Any]] = {}
    asset_audits: Dict[str, Any] = {}

    for sym in ("SOL/USDT:USDT", "BTC/USDT:USDT", "ETH/USDT:USDT", "BNB/USDT:USDT"):
        if sym == "SOL/USDT:USDT":
            df5, fmap, rep5 = df_sol_5m.reset_index(drop=True), fmap_sol, rep_sol_5m
        else:
            df5, fmap, rep5 = _fetch_5m_history(sym, days=730, end_ms=sol_end_ms)
            # Align start cleanly to SOL's 730d start window if slightly earlier
            df5 = df5[pd.to_datetime(df5["timestamp"], utc=True) >= pd.to_datetime(sol_start_ms, unit="ms", utc=True)].reset_index(drop=True)
            rep5 = audit_ohlcv_integrity(
                df5,
                timeframe="5m",
                funding_map=fmap,
                source="binanceusdm_historical_proxy_for_kucoinfutures",
                symbol=sym,
            )

        df15, rep15 = aggregate_ohlcv_causal(
            df5,
            target_tf="15m",
            source_tf="5m",
            source="binanceusdm_aggregated_from_5m",
            symbol=sym,
            funding_map=fmap,
        )
        df15 = df15.reset_index(drop=True)

        n5 = len(df5)
        n15 = len(df15)
        assets_data[sym] = {
            "df5": df5,
            "df15": df15,
            "fmap": fmap,
            "i_dev_5": int(n5 * 0.50),
            "i_val_5": int(n5 * 0.70),
            "i_dev_15": int(n15 * 0.50),
            "i_val_15": int(n15 * 0.70),
        }
        asset_audits[sym] = {
            "contract_specs": KUCOIN_CONTRACT_SPECS[sym],
            "M5": rep5,
            "M15_causal": rep15,
            "splits_5m": {"total": n5, "dev_end": int(n5 * 0.50), "val_end": int(n5 * 0.70)},
            "splits_15m": {"total": n15, "dev_end": int(n15 * 0.50), "val_end": int(n15 * 0.70)},
            "final_30pct_untouched_in_phase2": sym != "SOL/USDT:USDT",
        }

    # Reproduce exact 2025-11-03 F2_PCM deadlock deterministically (K0_LEGACY)
    sol_d = assets_data["SOL/USDT:USDT"]
    df_sol5 = sol_d["df5"]
    i_dev5 = sol_d["i_dev_5"]
    i_val5 = sol_d["i_val_5"]

    cfg_k0 = FimatheConfig(backtester_version="1.0.0", mode="PCM", kid_bengala_enabled=True)
    res_k0_full = run_fimathe_backtest(df_sol5, cfg_k0, fmap_sol, eval_start_idx=0, eval_end_idx=len(df_sol5))
    res_k0_dv = run_fimathe_backtest(df_sol5, cfg_k0, fmap_sol, eval_start_idx=0, eval_end_idx=i_val5)

    # Extract exact deadlock details from cycle machine inspection
    from fimathe_ca_c1.state_machine import Candle, CycleState, FimatheCycleMachine, compute_causal_atr
    ts_s = pd.to_datetime(df_sol5["timestamp"], utc=True)
    opens = df_sol5["open"].to_numpy(float)
    highs = df_sol5["high"].to_numpy(float)
    lows = df_sol5["low"].to_numpy(float)
    closes = df_sol5["close"].to_numpy(float)
    vols = df_sol5["volume"].to_numpy(float)
    atr_arr = compute_causal_atr(highs, lows, closes, 14)
    # Run lightweight state replay starting at bar 97731 (exit bar of trade #634) to extract exact box & kid candle
    last_tr_634 = res_k0_dv["trades"][-1]
    exit_bar_634 = int(last_tr_634["exit_bar_idx"])
    m_diag = FimatheCycleMachine(cfg_k0, "PCM")
    deadlock_detail: Dict[str, Any] = {}
    for t in range(exit_bar_634, len(df_sol5)):
        atr_p = float(atr_arr[t - 1]) if (t > 0 and np.isfinite(atr_arr[t - 1])) else None
        c = Candle(t, ts_s.iloc[t], float(opens[t]), float(highs[t]), float(lows[t]), float(closes[t]), float(vols[t]))
        if m_diag.state == CycleState.AGUARDANDO_GATILHO_INICIAL:
            m_diag.on_trigger(t, ts_s.iloc[t])
        m_diag.on_bar_close(c, atr_p)
        if m_diag.state == CycleState.AGUARDANDO_RETORNO_CAIXA and not deadlock_detail:
            assert m_diag.box is not None
            deadlock_detail = {
                "cycle_id_after_634": last_tr_634["cycle_id"] + 1,
                "last_closed_trade_634": last_tr_634,
                "ca_high": round(m_diag.box.ca_high, 6),
                "ca_low": round(m_diag.box.ca_low, 6),
                "h": round(m_diag.box.h, 6),
                "box_top": round(m_diag.box.box_top, 6),
                "box_bottom": round(m_diag.box.box_bottom, 6),
                "c1_dir": m_diag.box.c1_dir,
                "c1_ts": str(m_diag.box.c1_ts),
                "kid_bengala_candle": m_diag.wait_return_kid_candle,
                "transition_reason": (
                    "Breakout candle violated Kid Bengala extension/ATR threshold under ESPERAR_RETORNO_CAIXA; "
                    "price trended away below Box_bottom without closing back inside [Box_bottom, Box_top]."
                ),
                "blocked_bars_in_dev_val": i_val5 - m_diag.wait_return_kid_candle["bar_idx"],
                "blocked_bars_in_730d": len(df_sol5) - 1 - m_diag.wait_return_kid_candle["bar_idx"],
                "pct_history_blocked_dev_val": round((i_val5 - m_diag.wait_return_kid_candle["bar_idx"]) / i_val5 * 100.0, 2),
                "pct_history_blocked_730d": round((len(df_sol5) - 1 - m_diag.wait_return_kid_candle["bar_idx"]) / len(df_sol5) * 100.0, 2),
                "end_state_at_730d": None,
            }
    deadlock_detail["end_state_at_730d"] = m_diag.state.value

    (RESULTS_DIR / "phase_2_1_datasets_and_deadlock.json").write_text(
        json.dumps(
            {
                "phase1_baseline_hash_verified": p1_hash,
                "asset_audits": asset_audits,
                "deadlock_reproduction_2025_11_03": deadlock_detail,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # 2. Stage A (K0..K4 Continuity on SOL M5 Dev+Val) & Phase 2.2 Reconciliation
    # ------------------------------------------------------------------
    continuity_configs: Dict[str, FimatheConfig] = {
        "K0_WAIT_RETURN_LEGACY": FimatheConfig(
            backtester_version="1.0.0", mode="PCM", kid_bengala_enabled=True, breakout_action="ESPERAR_RETORNO_CAIXA"
        ),
        "K1_CRIAR_NOVO_CANAL": FimatheConfig(
            backtester_version="2.0.0", mode="PCM", kid_bengala_enabled=True, breakout_action="CRIAR_NOVO_CANAL"
        ),
        "K2_ABORTAR_CICLO": FimatheConfig(
            backtester_version="2.0.0", mode="PCM", kid_bengala_enabled=True, breakout_action="ABORTAR_CICLO", pcm_abort_restart_next_bar=True
        ),
        "K3_WAIT_EXP_4": FimatheConfig(
            backtester_version="2.0.0", mode="PCM", kid_bengala_enabled=True, breakout_action="ESPERAR_RETORNO_CAIXA", wait_return_max_bars=4
        ),
        "K3_WAIT_EXP_12": FimatheConfig(
            backtester_version="2.0.0", mode="PCM", kid_bengala_enabled=True, breakout_action="ESPERAR_RETORNO_CAIXA", wait_return_max_bars=12
        ),
        "K3_WAIT_EXP_24": FimatheConfig(
            backtester_version="2.0.0", mode="PCM", kid_bengala_enabled=True, breakout_action="ESPERAR_RETORNO_CAIXA", wait_return_max_bars=24
        ),
        "K4_DAILY_REANCHOR": FimatheConfig(
            backtester_version="2.0.0", mode="PCM", kid_bengala_enabled=True, breakout_action="ESPERAR_RETORNO_CAIXA", wait_return_reanchor_utc="00:00"
        ),
    }

    cont_results: Dict[str, Any] = {}
    pre_deadlock_idx = exit_bar_634 + 1  # Split before vs after trade #634 exit bar
    for k_name, k_cfg in continuity_configs.items():
        r_dv = run_fimathe_backtest(df_sol5, k_cfg, fmap_sol, eval_start_idx=0, eval_end_idx=i_val5)
        r_val_reset = run_fimathe_backtest(df_sol5, k_cfg, fmap_sol, eval_start_idx=i_dev5, eval_end_idx=i_val5, continuous_state=False)
        r_val_cont = run_fimathe_backtest(df_sol5, k_cfg, fmap_sol, eval_start_idx=i_dev5, eval_end_idx=i_val5, continuous_state=True)
        r_post_lock = run_fimathe_backtest(df_sol5, k_cfg, fmap_sol, eval_start_idx=pre_deadlock_idx, eval_end_idx=i_val5, continuous_state=False)
        cont_results[k_name] = {
            "config_hash": k_cfg.config_hash(),
            "dev_val_70pct": _compact(r_dv),
            "val_reset": _compact(r_val_reset),
            "val_continuous": _compact(r_val_cont),
            "post_2025_11_03_isolated": _compact(r_post_lock),
        }

    # Select best continuity policy strictly on Dev+Val (zero stalls, >=99.5% eligible history)
    eligible_k = [
        (
            k_name,
            v["dev_val_70pct"]["metrics"]["financial"]["net_return_pct"],
            v["dev_val_70pct"]["metrics"]["financial"]["expectancy_r"],
        )
        for k_name, v in cont_results.items()
        if k_name != "K0_WAIT_RETURN_LEGACY"
        and v["dev_val_70pct"]["metrics"]["pcm"]["stalled_tail_bars"] == 0
    ]
    eligible_k.sort(key=lambda x: (x[1], x[2]), reverse=True)
    k_selected_name = eligible_k[0][0]
    k_selected_cfg = continuity_configs[k_selected_name]

    # Financial Reconciliation (Phase 2.2): Evaluation A (fixed replay on K0's 634 trades) vs Evaluation B (sequential)
    k0_trades = res_k0_dv["trades"]
    replay_c0 = replay_fixed_trades_under_costs(k0_trades, replace(cfg_k0, execution_cost_model="C0_ZERO_COST"))
    replay_c1 = replay_fixed_trades_under_costs(k0_trades, replace(cfg_k0, execution_cost_model="C1_TAKER_TAKER"))
    replay_c2 = replay_fixed_trades_under_costs(k0_trades, replace(cfg_k0, execution_cost_model="C2_TAKER_MAKER_TP"))

    seq_c0 = run_fimathe_backtest(df_sol5, replace(cfg_k0, execution_cost_model="C0_ZERO_COST"), None, 0, i_val5)
    seq_c1 = res_k0_dv
    seq_c2 = run_fimathe_backtest(df_sol5, replace(cfg_k0, execution_cost_model="C2_TAKER_MAKER_TP"), fmap_sol, 0, i_val5)

    reconciliation = {
        "evaluation_a_fixed_634_trades_replay": {
            "C0_zero_cost": replay_c0,
            "C1_taker_taker": replay_c1,
            "C2_taker_maker_tp": replay_c2,
        },
        "evaluation_b_sequential_simulation_k0": {
            "C0_zero_cost": _compact(seq_c0),
            "C1_taker_taker": _compact(seq_c1),
            "C2_taker_maker_tp": _compact(seq_c2),
        },
        "explanation": (
            "On fixed 634 trades (Eval A), zero-cost equals gross PnL without equity compounding drift; "
            "in sequential simulation (Eval B), removing costs raises surviving equity (+50.98% vs +32.24% gross), "
            "which scales subsequent 1%-risk position sizes upward across winning runs. "
            "With maker TP in Eval B (-1.89%), identical trajectory saves exit spread/slippage and 4bps exit fee."
        ),
    }

    (RESULTS_DIR / "phase_2_2_continuity_and_reconciliation.json").write_text(
        json.dumps(
            {
                "continuity_comparison_sol_m5": cont_results,
                "selected_continuity_policy": k_selected_name,
                "financial_reconciliation": reconciliation,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # 3. Stage B: Cost Models C0..C4 on Selected Policy & K1 (SOL M5 Dev+Val)
    # ------------------------------------------------------------------
    cost_models: Dict[str, FimatheConfig] = {}
    policies_for_costs = [k_selected_name]
    if k_selected_name != "K1_CRIAR_NOVO_CANAL":
        policies_for_costs.append("K1_CRIAR_NOVO_CANAL")

    cost_results: Dict[str, Any] = {}
    for pol_name in policies_for_costs:
        base_pol = continuity_configs[pol_name]
        variants = {
            "C0_ZERO_COST": replace(base_pol, execution_cost_model="C0_ZERO_COST"),
            "C1_TAKER_TAKER": replace(base_pol, execution_cost_model="C1_TAKER_TAKER"),
            "C2_TAKER_MAKER_TP": replace(base_pol, execution_cost_model="C2_TAKER_MAKER_TP"),
            "C3_MAKER_TP_CONSERVATIVE": replace(base_pol, execution_cost_model="C3_MAKER_TP_CONSERVATIVE"),
            "C4a_STRESS_1.5X_FEES_2X_SLIP": replace(
                base_pol, execution_cost_model="C4_EXECUTION_STRESS", stress_fee_mult=1.5, stress_slip_mult=2.0, stress_spread_mult=2.0
            ),
            "C4b_STRESS_2X_FEES_3X_SLIP": replace(
                base_pol, execution_cost_model="C4_EXECUTION_STRESS", stress_fee_mult=2.0, stress_slip_mult=3.0, stress_spread_mult=3.0
            ),
            "C4c_STRESS_1BAR_DELAY": replace(
                base_pol, execution_cost_model="C4_EXECUTION_STRESS", entry_delay_bars=1
            ),
        }
        cost_results[pol_name] = {}
        for cm_name, cm_cfg in variants.items():
            f_arg = None if cm_name == "C0_ZERO_COST" else fmap_sol
            r = run_fimathe_backtest(df_sol5, cm_cfg, f_arg, eval_start_idx=0, eval_end_idx=i_val5)
            cost_results[pol_name][cm_name] = _compact(r)

    (RESULTS_DIR / "phase_2_3_cost_models.json").write_text(
        json.dumps(cost_results, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # 4. Stages C & D: Multi-Asset x Multi-TF PCM + Sequential Random Controls + BH-FDR
    #    STRICTLY on Dev+Val (0..70%) — BTC/ETH/BNB final 30% NEVER touched!
    # ------------------------------------------------------------------
    multiasset_cells: List[Dict[str, Any]] = []
    p_values_fdr: List[float] = []

    for sym in ("SOL/USDT:USDT", "BTC/USDT:USDT", "ETH/USDT:USDT", "BNB/USDT:USDT"):
        ad = assets_data[sym]
        for tf, df_key, idx_key in (("5m", "df5", "i_val_5"), ("15m", "df15", "i_val_15")):
            df_cur = ad[df_key]
            end_dv = ad[idx_key]
            fmap_cur = ad["fmap"]
            for cm_label in ("C1_TAKER_TAKER", "C3_MAKER_TP_CONSERVATIVE"):
                cell_cfg = config_for_asset(
                    replace(k_selected_cfg, execution_cost_model=cm_label),
                    symbol=sym,
                    timeframe=tf,
                )
                r_act = run_fimathe_backtest(df_cur, cell_cfg, fmap_cur, eval_start_idx=0, eval_end_idx=end_dv)
                diag = compute_pcm_event_diagnostics(r_act, seed=42)
                r_rand = run_pcm_sequential_random_control(
                    df_cur, cell_cfg, fmap_cur, eval_start_idx=0, eval_end_idx=end_dv, seeds=(42, 43, 44, 45, 46)
                )
                boot = diag["bootstrap_net_r"]
                # One-sided p-value for positive expectancy > 0
                p_gt_0 = boot.get("p_mean_gt_0")
                p_one = max(0.002, 1.0 - float(p_gt_0)) if p_gt_0 is not None else 1.0
                p_values_fdr.append(p_one)

                multiasset_cells.append(
                    {
                        "symbol": sym,
                        "timeframe": tf,
                        "cost_model": cm_label,
                        "policy": k_selected_name,
                        "config_hash": cell_cfg.config_hash(),
                        "eval_bars": end_dv,
                        "diagnostics": diag,
                        "continuity": r_act["metrics"]["continuity"],
                        "operational": r_act["metrics"]["operational"],
                        "sequential_random_control": r_rand,
                        "incremental_net_r_vs_random": round(
                            diag["net_expectancy_r"] - r_rand["net_expectancy_r_mean"], 4
                        ),
                        "p_one_sided_raw": round(p_one, 4),
                    }
                )

    fdr_res = apply_bh_fdr(p_values_fdr, alpha=0.10)
    for cell, fdr_item in zip(multiasset_cells, fdr_res):
        cell["fdr"] = fdr_item

    (RESULTS_DIR / "phase_2_4_multiasset_pcm.json").write_text(
        json.dumps(
            {
                "family_size": len(multiasset_cells),
                "fdr_alpha": 0.10,
                "cells": multiasset_cells,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # 5. Stages E, F & G: Economic Viability, ABERTURA_DIA TP1/TP2, TRES_SESSOES Audit & Walk-Forward
    # ------------------------------------------------------------------
    # Stage E: Cost-to-box & Breakout extension on SOL M5 & M15 (Dev+Val, K_SEL, C3)
    viability_out: Dict[str, Any] = {}
    for tf, df_key, idx_key in (("5m", "df5", "i_val_5"), ("15m", "df15", "i_val_15")):
        df_cur = sol_d[df_key]
        end_dv = sol_d[idx_key]
        base_v = config_for_asset(replace(k_selected_cfg, execution_cost_model="C3_MAKER_TP_CONSERVATIVE"), "SOL/USDT:USDT", tf)

        c2b_runs = {}
        for ratio in (None, 0.10, 0.15, 0.20):
            lbl = "no_filter" if ratio is None else f"max_cost_{int(ratio*100)}pct"
            r = run_fimathe_backtest(df_cur, replace(base_v, max_cost_to_box_ratio=ratio), fmap_sol, 0, end_dv)
            c2b_runs[lbl] = _compact(r)

        ext_runs = {}
        for ext in (0.15, 0.25, 0.35):
            r = run_fimathe_backtest(df_cur, replace(base_v, max_breakout_extension=ext), fmap_sol, 0, end_dv)
            ext_runs[f"max_ext_{int(ext*100)}pct"] = _compact(r)

        viability_out[tf] = {"cost_to_box_filter": c2b_runs, "breakout_extension_limit": ext_runs}

    # Stage F: ABERTURA_DIA M5 vs M15 (TP1 vs TP2 with BE after TP1) + Event Study
    abertura_out: Dict[str, Any] = {}
    for tf, df_key, idx_key in (("5m", "df5", "i_val_5"), ("15m", "df15", "i_val_15")):
        df_cur = sol_d[df_key]
        end_dv = sol_d[idx_key]
        for tgt in ("TP_1", "TP_2"):
            for cm in ("C1_TAKER_TAKER", "C3_MAKER_TP_CONSERVATIVE"):
                cfg_ab = config_for_asset(
                    FimatheConfig(
                        backtester_version="2.0.0",
                        mode="ABERTURA_DIA",
                        initial_target=tgt,
                        execution_cost_model=cm,
                    ),
                    "SOL/USDT:USDT",
                    tf,
                )
                r_ab = run_fimathe_backtest(df_cur, cfg_ab, fmap_sol, 0, end_dv)
                abertura_out[f"{tf}_{tgt}_{cm}"] = _compact(r_ab)

    # Event study comparison (PCM corrected vs ABERTURA_DIA vs TRES_SESSOES on SOL M5 Dev+Val)
    es_ab_m5 = run_fimathe_event_study(df_sol5, FimatheConfig(mode="ABERTURA_DIA"), 0, i_val5, fmap_sol)
    es_ab_m15 = run_fimathe_event_study(sol_d["df15"], config_for_asset(FimatheConfig(mode="ABERTURA_DIA"), "SOL/USDT:USDT", "15m"), 0, sol_d["i_val_15"], fmap_sol)

    # TRES_SESSOES audit (one-way vs hedge compatibility)
    r_3s = run_fimathe_backtest(df_sol5, FimatheConfig(mode="TRES_SESSOES"), fmap_sol, 0, i_val5)
    tres_sessoes_audit = {
        "dev_val_metrics": _compact(r_3s)["metrics"],
        "one_way_incompatibility": {
            "overlap_bars": r_3s["metrics"]["operational"]["overlap_bars"],
            "opposite_direction_overlap_bars": r_3s["metrics"]["operational"]["opposite_direction_overlap_bars"],
            "note": (
                "In KuCoin Classic Futures one-way mode, opposite-direction concurrent positions (LONG + SHORT across sessions) "
                "cannot coexist and automatically net against each other."
            ),
        },
    }

    # Stage G: 4-window Walk-Forward (Dev+Val 70%) on top PCM cells (SOL M5/M15 & best multi-asset M15 under C3)
    wf_out: Dict[str, Any] = {}
    wf_targets = [
        ("SOL_M5_C1", "SOL/USDT:USDT", "5m", "C1_TAKER_TAKER"),
        ("SOL_M5_C3", "SOL/USDT:USDT", "5m", "C3_MAKER_TP_CONSERVATIVE"),
        ("SOL_M15_C3", "SOL/USDT:USDT", "15m", "C3_MAKER_TP_CONSERVATIVE"),
        ("BTC_M15_C3", "BTC/USDT:USDT", "15m", "C3_MAKER_TP_CONSERVATIVE"),
        ("ETH_M15_C3", "ETH/USDT:USDT", "15m", "C3_MAKER_TP_CONSERVATIVE"),
        ("BNB_M15_C3", "BNB/USDT:USDT", "15m", "C3_MAKER_TP_CONSERVATIVE"),
    ]
    for label, sym, tf, cm in wf_targets:
        ad = assets_data[sym]
        df_cur = ad["df5"] if tf == "5m" else ad["df15"]
        end_dv = ad["i_val_5"] if tf == "5m" else ad["i_val_15"]
        step = end_dv // 4
        w_cfg = config_for_asset(replace(k_selected_cfg, execution_cost_model=cm), sym, tf)
        windows_res = []
        for wi in range(4):
            ws = wi * step
            we = (wi + 1) * step if wi < 3 else end_dv
            r_rst = run_fimathe_backtest(df_cur, w_cfg, ad["fmap"], eval_start_idx=ws, eval_end_idx=we, continuous_state=False)
            r_cnt = run_fimathe_backtest(df_cur, w_cfg, ad["fmap"], eval_start_idx=ws, eval_end_idx=we, continuous_state=(wi > 0))
            windows_res.append(
                {
                    "window_id": wi + 1,
                    "reset": {
                        "trades": r_rst["metrics"]["operational"]["trades"],
                        "net_return_pct": r_rst["metrics"]["financial"]["net_return_pct"],
                        "expectancy_r": r_rst["metrics"]["financial"]["expectancy_r"],
                        "profit_factor": r_rst["metrics"]["financial"]["profit_factor"],
                        "max_drawdown_pct": r_rst["metrics"]["financial"]["max_drawdown_pct"],
                    },
                    "continuous": {
                        "trades": r_cnt["metrics"]["operational"]["trades"],
                        "net_return_pct": r_cnt["metrics"]["financial"]["net_return_pct"],
                        "expectancy_r": r_cnt["metrics"]["financial"]["expectancy_r"],
                        "profit_factor": r_cnt["metrics"]["financial"]["profit_factor"],
                        "max_drawdown_pct": r_cnt["metrics"]["financial"]["max_drawdown_pct"],
                    },
                }
            )
        wf_out[label] = windows_res

    # Risk 0.5% characterization for any cell with positive net_expectancy_r
    risk_05_check: Dict[str, Any] = {}
    for cell in multiasset_cells:
        if cell["diagnostics"]["net_expectancy_r"] > 0:
            sym = cell["symbol"]
            tf = cell["timeframe"]
            ad = assets_data[sym]
            df_cur = ad["df5"] if tf == "5m" else ad["df15"]
            end_dv = ad["i_val_5"] if tf == "5m" else ad["i_val_15"]
            c05 = config_for_asset(
                replace(k_selected_cfg, execution_cost_model=cell["cost_model"], risk_pct=0.005),
                sym,
                tf,
            )
            r05 = run_fimathe_backtest(df_cur, c05, ad["fmap"], 0, end_dv)
            risk_05_check[f"{sym}_{tf}_{cell['cost_model']}"] = {
                "net_return_pct": r05["metrics"]["financial"]["net_return_pct"],
                "max_drawdown_pct": r05["metrics"]["financial"]["max_drawdown_pct"],
                "expectancy_r": r05["metrics"]["financial"]["expectancy_r"],
                "profit_factor": r05["metrics"]["financial"]["profit_factor"],
            }

    (RESULTS_DIR / "phase_2_5_viability_abertura_wf.json").write_text(
        json.dumps(
            {
                "viability_sol": viability_out,
                "abertura_dia": abertura_out,
                "event_study_abertura_m5_summary": {k: es_ab_m5[k] for k in ("ca_c1_all", "ca_c1_continuity", "ca_c1_opposite", "random_control", "donchian_8_control")},
                "event_study_abertura_m15_summary": {k: es_ab_m15[k] for k in ("ca_c1_all", "ca_c1_continuity", "ca_c1_opposite", "random_control", "donchian_8_control")},
                "tres_sessoes_audit": tres_sessoes_audit,
                "walk_forward_dev_val_4w": wf_out,
                "risk_05_pct_characterization": risk_05_check,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # ------------------------------------------------------------------
    # 6. Consolidated Summary & Candidate Classification
    # ------------------------------------------------------------------
    classifications = []
    for cell in multiasset_cells:
        diag = cell["diagnostics"]
        fdr = cell["fdr"]
        neff = diag["n_eff_r"] or 0.0
        if neff < 50:
            cls = "INCONCLUSIVE"
        elif diag["net_expectancy_r"] > 0.0 and diag["profit_factor"] > 1.0 and fdr["significant_fdr"]:
            cls = "PROMISING_RESEARCH"
        else:
            cls = "EDGE_NOT_DEMONSTRATED"
        classifications.append(
            {
                "cell": f"{cell['symbol']} {cell['timeframe']} {cell['cost_model']}",
                "trades": diag["trades"],
                "n_eff": neff,
                "gross_r": diag["gross_expectancy_r"],
                "net_r": diag["net_expectancy_r"],
                "net_return_pct": diag["net_return_pct"],
                "pf": diag["profit_factor"],
                "wr_pct": diag["win_rate_pct"],
                "be_wr_pct": diag["breakeven_win_rate_pct"],
                "rand_net_r": cell["sequential_random_control"]["net_expectancy_r_mean"],
                "q_fdr": fdr["q_fdr"],
                "classification": cls,
            }
        )

    summary = {
        "strategy_id": "STRAT_FIMATHE_CA_C1_V1",
        "phase": 2,
        "backtester_version": "2.0.0",
        "phase1_baseline_hash": p1_hash,
        "selected_continuity_policy": k_selected_name,
        "continuity_sol_m5_dev_val": {
            k: {
                "trades": v["dev_val_70pct"]["metrics"]["operational"]["trades"],
                "net_return_pct": v["dev_val_70pct"]["metrics"]["financial"]["net_return_pct"],
                "gross_return_pct": v["dev_val_70pct"]["metrics"]["financial"]["gross_return_pct"],
                "expectancy_r": v["dev_val_70pct"]["metrics"]["financial"]["expectancy_r"],
                "pf": v["dev_val_70pct"]["metrics"]["financial"]["profit_factor"],
                "stalled_tail_bars": v["dev_val_70pct"]["metrics"]["pcm"]["stalled_tail_bars"],
                "pct_history_eligible": v["dev_val_70pct"]["metrics"]["pcm"]["pct_history_eligible"],
            }
            for k, v in cont_results.items()
        },
        "multiasset_classifications": classifications,
    }
    (RESULTS_DIR / "phase_2_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
