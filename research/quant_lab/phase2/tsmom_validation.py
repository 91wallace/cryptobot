"""Frente B: TSMOM Engine Reconciliation (B1), Return Attribution (B2), Risk (B3) & Grid Complementarity (B4)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import vectorbt as vbt

from research.quant_lab import ARTIFACTS_DIR, CAPITAL_INITIAL_USDT, PROJECT_ROOT
from research.quant_lab.costs import get_cost_model, simulate_executable_strategy
from research.quant_lab.data_manager import load_dataset, load_funding, split_dataframe
from research.quant_lab.engines import compute_ema
from research.quant_lab.families.q01_tsmom import (
    compute_causal_ewma_vol,
    compute_log_momentum,
    direction_from_momentum,
    load_grid_expert_daily_benchmark,
)
from research.quant_lab.phase2 import FROZEN_TSMOM_CANDIDATES
from research.quant_lab.phase2.nautilus_reconciled import run_reconciled_nautilus
from research.quant_lab.stats import compute_daily_returns, compute_performance_suite


def _build_candidate_signal(df: pd.DataFrame, cfg: Dict[str, Any]) -> pd.Series:
    mom = compute_log_momentum(df["close"], int(cfg["lookback"]))
    sig = direction_from_momentum(mom)
    if not cfg.get("allow_short", True):
        sig = sig.clip(lower=0.0)
    if "target_ann_vol" in cfg:
        ewma_vol = compute_causal_ewma_vol(df["close"], cfg["timeframe"], span=30).clip(lower=float(cfg["vol_floor"]))
        scale = (float(cfg["target_ann_vol"]) / ewma_vol).clip(upper=float(cfg["max_lev"]))
        sig = sig * scale
    sig.index = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    return sig


def _run_reconciled_vectorbt(
    df: pd.DataFrame,
    sig: pd.Series,
    one_way_rate: float,
    *,
    init_cash: float = CAPITAL_INITIAL_USDT,
) -> Dict[str, Any]:
    """Reconciled VectorBT execution using price=open[t], close=close[t], val_price=open[t]."""
    ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    opens = pd.Series(df["open"].to_numpy(dtype=np.float64), index=ts_idx)
    closes = pd.Series(df["close"].to_numpy(dtype=np.float64), index=ts_idx)
    target_pct = sig.reindex(ts_idx).shift(1).fillna(0.0)

    # Note: for targetpercent > 0.99, cap slightly inside 1.0 - fee or leave exact for lot_free comparison
    pf = vbt.Portfolio.from_orders(
        close=closes,
        size=target_pct,
        size_type="targetpercent",
        price=opens,
        val_price=opens,
        init_cash=float(init_cash),
        fees=float(one_way_rate),
        freq="1D",
    )
    eq = pf.value()
    return {
        "engine": "vectorbt_reconciled",
        "equity_curve": eq,
        "final_equity": round(float(eq.iloc[-1]), 4),
        "net_return_pct": round(float((eq.iloc[-1] / init_cash - 1.0) * 100.0), 4),
        "trades": int(pf.trades.count()),
    }


def _compute_recovery_days(equity: pd.Series) -> int:
    """Maximum underwater duration in days across the equity curve."""
    daily_eq = equity.resample("1D").last().dropna()
    if daily_eq.empty:
        return 0
    arr = daily_eq.to_numpy(dtype=np.float64)
    peaks = np.maximum.accumulate(arr)
    underwater = arr < peaks
    max_streak = 0
    cur = 0
    for u in underwater:
        if u:
            cur += 1
            max_streak = max(max_streak, cur)
        else:
            cur = 0
    return int(max_streak)


def _risk_metrics_block(sim: Dict[str, Any]) -> Dict[str, Any]:
    eq: pd.Series = sim["equity_curve"]
    daily = compute_daily_returns(eq)
    r = daily.to_numpy(dtype=np.float64)
    perf = compute_performance_suite(sim, n_boot=200, seed=42)
    var_95 = float(np.percentile(r, 5)) if len(r) > 5 else 0.0
    cvar_95 = float(np.mean(r[r <= var_95])) * 100.0 if np.any(r <= var_95) else var_95 * 100.0
    weekly = eq.resample("7D").last().pct_change().dropna().to_numpy() * 100.0
    monthly = eq.resample("30D").last().pct_change().dropna().to_numpy() * 100.0
    return {
        "cagr_pct": perf["cagr_pct"],
        "net_return_pct": perf["net_return_pct"],
        "sharpe": perf["sharpe"],
        "calmar": perf["calmar"],
        "max_drawdown_pct": perf["max_drawdown_pct"],
        "max_recovery_days": _compute_recovery_days(eq),
        "annual_turnover": perf["annual_turnover"],
        "cvar_95_daily_pct": round(cvar_95, 4),
        "worst_day_pct": round(float(np.min(r) * 100.0), 4) if len(r) else 0.0,
        "worst_week_pct": round(float(np.min(weekly)), 4) if len(weekly) else 0.0,
        "worst_month_pct": round(float(np.min(monthly)), 4) if len(monthly) else 0.0,
    }


def run_frente_b_tsmom() -> Dict[str, Any]:
    """Execute Section 5 validation for TSM-A, TSM-B, TSM-C on Dev+Val (70%)."""
    spec_path = ARTIFACTS_DIR / "kucoin_contract_specs.json"
    kucoin_specs = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {}
    q01_phase1 = json.loads((ARTIFACTS_DIR / "q01_tsmom_results.json").read_text(encoding="utf-8"))
    phase1_parity = q01_phase1.get("cross_engine_parity", [])

    # Grid Expert daily historical returns (read-only) + BTC regime reference
    grid_daily_rets = load_grid_expert_daily_benchmark()
    btc_full = split_dataframe(load_dataset("binanceusdm", "perp", "BTC", "1d"), "dev_val")
    btc_idx = pd.DatetimeIndex(pd.to_datetime(btc_full["timestamp"], utc=True))
    btc_close = pd.Series(btc_full["close"].to_numpy(dtype=np.float64), index=btc_idx)
    btc_ema200 = compute_ema(btc_close, 200)
    btc_daily_vol = btc_close.pct_change().rolling(30).std()

    # Read local prospective Grid Expert paper snapshot (strictly separated, read-only)
    paper_state_path = PROJECT_ROOT / "data" / "grid_paper_state.json"
    grid_paper_snapshot = {}
    if paper_state_path.exists():
        raw_ps = json.loads(paper_state_path.read_text(encoding="utf-8"))
        grid_paper_snapshot = {
            "source": "data/grid_paper_state.json (read-only prospective snapshot, NOT mixed with historical backtest)",
            "symbol": raw_ps.get("symbol"),
            "realized_pnl": raw_ps.get("realized_pnl"),
            "last_updated_utc": raw_ps.get("last_updated_utc"),
        }

    reconciliation_rows: List[Dict[str, Any]] = []
    attribution_rows: List[Dict[str, Any]] = []
    risk_matrix_rows: List[Dict[str, Any]] = []
    complementarity_rows: List[Dict[str, Any]] = []

    for cid, cfg in FROZEN_TSMOM_CANDIDATES.items():
        asset = cfg["asset"]
        market = cfg["market"]
        source = "binance" if market == "spot" else "binanceusdm"
        tf = cfg["timeframe"]
        df = split_dataframe(load_dataset(source, market, asset, tf), "dev_val")
        fdf = load_funding(asset) if market == "perp" else None
        cm = get_cost_model(market, asset, multiplier=1.0)
        spec = kucoin_specs.get(asset, {})
        sig = _build_candidate_signal(df, cfg)

        # B1: Reconcile ExecSim (lot-free & quantized), VectorBT reconciled, NautilusTrader reconciled
        sim_quant = simulate_executable_strategy(
            df, sig, cm, contract_spec=spec, funding_df=fdf, allow_short=cfg["allow_short"], lot_free_diagnostic=False
        )
        sim_lf = simulate_executable_strategy(
            df, sig, cm, contract_spec=spec, funding_df=fdf, allow_short=cfg["allow_short"], lot_free_diagnostic=True
        )
        vbt_rec = _run_reconciled_vectorbt(df, sig, cm.effective_one_way_rate)
        nt_rec = run_reconciled_nautilus(
            df,
            sig,
            asset=asset,
            timeframe=tf,
            one_way_rate=cm.effective_one_way_rate,
            allow_short=cfg["allow_short"],
            funding_df=fdf,
        )

        # Equity-curve correlation across the 3 reconciled engines
        eq_exec = sim_lf["equity_curve"].resample("1D").last().dropna()
        eq_vbt = vbt_rec["equity_curve"].resample("1D").last().dropna()
        eq_nt = nt_rec["equity_curve"].resample("1D").last().dropna()
        corr_df = pd.concat([eq_exec.rename("exec"), eq_vbt.rename("vbt"), eq_nt.rename("nt")], axis=1).pct_change().dropna()
        corr_exec_nt = float(corr_df["exec"].corr(corr_df["nt"])) if len(corr_df) > 10 else 0.0
        corr_exec_vbt = float(corr_df["exec"].corr(corr_df["vbt"])) if len(corr_df) > 10 else 0.0

        p1_row = next(
            (p for p in phase1_parity if p["asset"] == asset and p["market"] == market and p["variant"] == cfg["variant"]),
            {},
        )
        reconciliation_rows.append(
            {
                "candidate": cid,
                "phase1_experiment_id": cfg["phase1_experiment_id"],
                "phase1_exec_pct": p1_row.get("executable_sim_net_pct"),
                "phase1_vbt_pct": p1_row.get("vectorbt_net_pct"),
                "phase1_nt_pct": p1_row.get("nautilus_net_pct"),
                "reconciled_exec_quant_pct": round(sim_quant["net_return_pct"], 4),
                "reconciled_exec_lotfree_pct": round(sim_lf["net_return_pct"], 4),
                "reconciled_vbt_pct": vbt_rec["net_return_pct"],
                "reconciled_nt_pct": nt_rec["net_return_pct"],
                "exec_vs_nt_diff_pct": round(abs(sim_lf["net_return_pct"] - nt_rec["net_return_pct"]), 4),
                "daily_return_corr_exec_nt": round(corr_exec_nt, 6),
                "daily_return_corr_exec_vbt": round(corr_exec_vbt, 6),
                "exec_trades": sim_lf["trades"],
                "nt_trade_events": nt_rec["strategy_trade_events"],
                "note_vbt_vs_exec": "VectorBT omits 8h funding (affects TSM-C) and uses fee-on-target-percent rather than fixed 5% vol rebalance deadband.",
            }
        )

        # B2: Return Attribution & Concentration Diagnostic
        ts_idx = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
        bh_sig = pd.Series(1.0, index=ts_idx)
        sim_bh = simulate_executable_strategy(df, bh_sig, cm, contract_spec=spec, funding_df=fdf, allow_short=False)
        avg_exp = float(np.mean(sim_quant["exposure_series"]))
        sim_exp_matched_bh = simulate_executable_strategy(
            df, bh_sig * avg_exp, cm, contract_spec=spec, funding_df=fdf, allow_short=False
        )
        ewma_vol = compute_causal_ewma_vol(df["close"], tf, span=30).clip(lower=0.10)
        strat_daily = compute_daily_returns(sim_quant["equity_curve"])
        target_bh_vol = float(strat_daily.std(ddof=1) * np.sqrt(365.0)) if len(strat_daily) > 5 else 0.20
        vol_matched_sig = (target_bh_vol / ewma_vol).clip(upper=1.5)
        sim_vol_matched_bh = simulate_executable_strategy(
            df, vol_matched_sig, cm, contract_spec=spec, funding_df=fdf, allow_short=False
        )

        # Compounding vs arithmetic sum of daily returns
        arith_sum_pct = float(strat_daily.sum() * 100.0)
        compounding_effect_pct = float(sim_quant["net_return_pct"] - arith_sum_pct)
        # Timing alpha = Strategy net - Exposure-matched B&H net
        timing_alpha_pct = float(sim_quant["net_return_pct"] - sim_exp_matched_bh["net_return_pct"])

        # Vol-scaling attribution for TSM-C vs unscaled L30 perp
        unscaled_net = None
        if cid == "TSM-C":
            unscaled_sig = direction_from_momentum(compute_log_momentum(df["close"], 30))
            unscaled_sig.index = ts_idx
            sim_unscaled = simulate_executable_strategy(df, unscaled_sig, cm, contract_spec=spec, funding_df=fdf, allow_short=True)
            unscaled_net = round(sim_unscaled["net_return_pct"], 4)

        # Concentration diagnostic: remove top K best daily returns
        sorted_desc = np.sort(strat_daily.to_numpy(dtype=np.float64))[::-1]
        r_arr = strat_daily.to_numpy(dtype=np.float64)
        concentration: Dict[str, Any] = {}
        for k in (1, 3, 5, 10):
            if len(sorted_desc) > k + 10:
                thr_k = sorted_desc[k - 1]
                # Remove exact k occurrences
                rem = list(r_arr)
                for val in sorted_desc[:k]:
                    rem.remove(val)
                rem_arr = np.asarray(rem, dtype=np.float64)
                net_ex_k = (float(np.prod(1.0 + rem_arr)) - 1.0) * 100.0
                sh_ex_k = float((np.mean(rem_arr) / np.std(rem_arr, ddof=1)) * np.sqrt(365.0)) if np.std(rem_arr, ddof=1) > 1e-12 else 0.0
                concentration[f"ex_top_{k}"] = {"net_return_pct": round(net_ex_k, 4), "sharpe": round(sh_ex_k, 4)}

        attribution_rows.append(
            {
                "candidate": cid,
                "strategy_net_pct": round(sim_quant["net_return_pct"], 4),
                "buy_and_hold_1x_net_pct": round(sim_bh["net_return_pct"], 4),
                "exposure_matched_bh_net_pct": round(sim_exp_matched_bh["net_return_pct"], 4),
                "vol_matched_bh_net_pct": round(sim_vol_matched_bh["net_return_pct"], 4),
                "avg_exposure": round(avg_exp, 4),
                "timing_and_cash_avoidance_alpha_pct": round(timing_alpha_pct, 4),
                "arithmetic_sum_daily_pct": round(arith_sum_pct, 4),
                "compounding_effect_pct": round(compounding_effect_pct, 4),
                "long_pnl_usdt": round(sim_quant["long_pnl_usdt"], 4),
                "short_pnl_usdt": round(sim_quant["short_pnl_usdt"], 4),
                "fees_slip_usdt": round(sim_quant["total_fees_slip_usdt"], 4),
                "funding_usdt": round(sim_quant["total_funding_usdt"], 4),
                "unscaled_1x_perp_net_pct": unscaled_net,
                "concentration_ex_top_days": concentration,
            }
        )

        # B3: Risk Characterization at 1.0x, 0.50x, 0.25x
        for mult in (1.0, 0.50, 0.25):
            sim_r = simulate_executable_strategy(
                df, sig * mult, cm, contract_spec=spec, funding_df=fdf, allow_short=cfg["allow_short"]
            )
            rm = _risk_metrics_block(sim_r)
            risk_matrix_rows.append({"candidate": cid, "exposure_mult": mult, **rm})

        # B4: Complementarity with Grid Expert (chronologically aligned, read-only)
        if not grid_daily_rets.empty:
            joined = pd.concat(
                [
                    strat_daily.rename("tsmom"),
                    grid_daily_rets.rename("grid"),
                    btc_close.rename("btc"),
                    btc_ema200.rename("ema200"),
                    btc_daily_vol.rename("vol"),
                ],
                axis=1,
            ).dropna(subset=["tsmom", "grid"])
            if len(joined) >= 30:
                med_vol = float(joined["vol"].median())
                bull = joined[joined["btc"] > joined["ema200"]]
                bear = joined[joined["btc"] <= joined["ema200"]]
                # Grid Expert drawdown episodes (> 3% drawdown on daily grid proxy)
                g_eq = (1.0 + joined["grid"]).cumprod()
                g_dd = (g_eq - g_eq.cummax()) / g_eq.cummax()
                dd_mask = joined[g_dd < -0.03]
                hv_mask = joined[joined["vol"] > med_vol]

                def _corr(sub: pd.DataFrame) -> Any:
                    if len(sub) < 15 or sub["tsmom"].std() < 1e-12 or sub["grid"].std() < 1e-12:
                        return None
                    return round(float(sub["tsmom"].corr(sub["grid"])), 4)

                complementarity_rows.append(
                    {
                        "candidate": cid,
                        "aligned_days": int(len(joined)),
                        "start_utc": joined.index[0].strftime("%Y-%m-%d"),
                        "end_utc": joined.index[-1].strftime("%Y-%m-%d"),
                        "corr_overall": _corr(joined),
                        "corr_bull_btc_above_ema200": _corr(bull),
                        "corr_bear_btc_below_ema200": _corr(bear),
                        "corr_during_grid_drawdown": _corr(dd_mask),
                        "corr_high_vol": _corr(hv_mask),
                    }
                )

    out = {
        "frente": "B_TSMOM",
        "frozen_candidates": FROZEN_TSMOM_CANDIDATES,
        "engine_reconciliation": reconciliation_rows,
        "return_attribution": attribution_rows,
        "risk_characterization": risk_matrix_rows,
        "grid_expert_complementarity_historical_sim": complementarity_rows,
        "grid_expert_prospective_paper_snapshot": grid_paper_snapshot,
    }
    (ARTIFACTS_DIR / "phase2_tsmom.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return out


if __name__ == "__main__":
    res = run_frente_b_tsmom()
    print("Engine Reconciliation:")
    for r in res["engine_reconciliation"]:
        print(r["candidate"], "ExecLF=", r["reconciled_exec_lotfree_pct"], "VBT=", r["reconciled_vbt_pct"], "NT=", r["reconciled_nt_pct"], "corr_NT=", r["daily_return_corr_exec_nt"])
