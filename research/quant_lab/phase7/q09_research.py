"""Phase 7 Q09: Derivatives Positioning Alpha — Event Study, Incremental Info, Controls, VectorBT & Native NT Gate."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
import vectorbt as vbt
from scipy import stats as scipy_stats

from research.quant_lab import ARTIFACTS_DIR, CAPITAL_INITIAL_USDT
from research.quant_lab.phase6.governance_audit import benjamini_yekutieli, holm_bonferroni
from research.quant_lab.phase7 import (
    ACTIVE_Q09_SPECS,
    DEV_END_UTC,
    DIAGNOSTIC_TF_HORIZONS,
    EMBARGO_DAYS,
    PRE_REGISTERED_Q09_GATE,
    PRIMARY_TF_HORIZONS,
    Q09_COSTS,
    Q09_HYPOTHESES_SPEC,
    Q09_UNIVERSE,
    VAL_START_UTC,
)
from research.quant_lab.phase7.derivatives_data import build_aligned_derivatives_panel
from research.quant_lab.stats import (
    benjamini_hochberg,
    compute_performance_suite,
    effective_sample_size,
    stationary_block_bootstrap,
)


def compute_q09_factors(df: pd.DataFrame, timeframe: str, seed: int = 42) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Compute all 11 testable Q09 positioning factors and 7 OHLCV/classic benchmarks strictly causally."""
    bpd = {"1h": 24, "4h": 6, "1d": 1}[timeframe]
    w_1d = max(1, bpd)
    w_3d = 3 * bpd
    w_7d = 7 * bpd
    w_30d = 30 * bpd

    def _z30(s: pd.Series) -> pd.Series:
        min_p = max(6, w_30d // 3)
        mu = s.rolling(w_30d, min_periods=min_p).mean()
        sd = s.rolling(w_30d, min_periods=min_p).std().replace(0.0, np.nan)
        return ((s - mu) / sd).clip(-5.0, 5.0)

    c = df["close"].astype("float64")
    v = df["volume"].astype("float64")
    oi = df["sum_open_interest"].astype("float64").ffill()
    fund = df["funding_rate"].astype("float64").ffill().fillna(0.0)
    basis = df["spot_perp_basis_bps"].astype("float64").ffill().fillna(0.0)
    top_ls = df["sum_toptrader_long_short_ratio"].astype("float64").ffill()
    taker_ls = df["sum_taker_long_short_vol_ratio"].astype("float64").ffill()

    ret_1b = np.log(c / c.shift(1))
    ret_1d = np.log(c / c.shift(w_1d))
    ret_3d = np.log(c / c.shift(w_3d))
    ret_7d = np.log(c / c.shift(w_7d))

    oi_pct_1d = oi.pct_change(w_1d)
    oi_pct_3d = oi.pct_change(w_3d)
    oi_pct_7d = oi.pct_change(w_7d)

    z_oi_1d = _z30(oi_pct_1d)
    z_oi_3d = _z30(oi_pct_3d)
    z_oi_7d = _z30(oi_pct_7d)
    z_ret_7d = _z30(ret_7d)
    z_fund = _z30(fund)
    basis_ema7 = basis.ewm(span=max(2, w_7d), min_periods=max(2, w_1d), adjust=False).mean()
    z_basis_dev = _z30(basis - basis_ema7)
    z_top_ls = _z30(top_ls)
    z_taker_ls = _z30(taker_ls - 1.0)

    q01 = np.sign(ret_3d) * z_oi_3d * (oi_pct_3d > 0.0).astype("float64")
    q02 = -np.sign(ret_3d) * _z30(-oi_pct_3d) * (oi_pct_3d < 0.0).astype("float64")
    q03 = z_oi_7d - z_ret_7d
    q04 = -z_fund * (np.abs(z_fund) > 1.5).astype("float64")
    q05 = np.sign(ret_7d) * (np.abs(z_fund) <= 1.5).astype("float64") * z_ret_7d.clip(-3.0, 3.0)
    q06 = -z_basis_dev
    delev_mag = np.maximum(0.0, -z_oi_1d) * (z_oi_1d < -1.5).astype("float64")
    q07 = -np.sign(ret_1d) * delev_mag
    q08 = np.sign(ret_1d) * delev_mag
    q10 = z_oi_1d * z_taker_ls
    q11 = z_ret_7d - z_fund
    q12 = 0.35 * (-z_fund) + 0.35 * (-z_basis_dev) + 0.30 * (-z_top_ls)

    factors = pd.DataFrame(
        {
            "Q09_01_OI_TREND_EXPANSION": q01,
            "Q09_02_OI_TREND_CONTRACTION": q02,
            "Q09_03_PRICE_OI_DIVERGENCE": q03,
            "Q09_04_FUNDING_EXTREME_REVERSAL": q04,
            "Q09_05_FUNDING_COND_CONTINUATION": q05,
            "Q09_06_BASIS_COMPRESSION_EXPANSION": q06,
            "Q09_07_DELEVERAGING_REVERSAL": q07,
            "Q09_08_DELEVERAGING_CONTINUATION": q08,
            "Q09_10_OI_VOLUME_INTERACTION": q10,
            "Q09_11_FUNDING_MOMENTUM_INTERACTION": q11,
            "Q09_12_COMPOSITE_POSITIONING": q12,
        },
        index=df.index,
    )

    ema50 = c.ewm(span=50 * bpd, min_periods=max(10, 10 * bpd), adjust=False).mean()
    ema200 = c.ewm(span=200 * bpd, min_periods=max(20, 20 * bpd), adjust=False).mean()
    rvol = ret_1b.rolling(w_30d, min_periods=max(8, w_7d)).std()
    rng = np.random.default_rng(seed)

    controls = pd.DataFrame(
        {
            "C_PAST_RET": ret_1d,
            "C_MOM_7D": ret_7d,
            "C_VOL_Z": _z30(v),
            "C_REALIZED_VOL": rvol,
            "C_EMA50_TREND": (c > ema50).astype("float64") * 2.0 - 1.0,
            "C_EMA200_TREND": (c > ema200).astype("float64") * 2.0 - 1.0,
            "C_RANDOM_MATCHED": pd.Series(rng.standard_normal(len(df)), index=df.index, dtype="float64"),
        },
        index=df.index,
    )
    return factors, controls


def verify_q09_prefix_invariance(df: pd.DataFrame, timeframe: str, cutoff_idx: int = 300) -> Dict[str, Any]:
    """Verify mutating future rows > cutoff_idx leaves all 11 Q09 factors up to cutoff_idx identical."""
    f1, _ = compute_q09_factors(df, timeframe, seed=7)
    df_mut = df.copy()
    for col in (
        "open",
        "high",
        "low",
        "close",
        "volume",
        "sum_open_interest",
        "funding_rate",
        "spot_perp_basis_bps",
        "sum_toptrader_long_short_ratio",
        "sum_taker_long_short_vol_ratio",
    ):
        if col in df_mut.columns:
            df_mut.iloc[cutoff_idx + 1 :, df_mut.columns.get_loc(col)] = (
                df_mut.iloc[cutoff_idx + 1 :, df_mut.columns.get_loc(col)].astype("float64") * 2.15 + 0.05
            )
    f2, _ = compute_q09_factors(df_mut, timeframe, seed=7)

    leaked: List[str] = []
    for col in f1.columns:
        a = f1[col].iloc[: cutoff_idx + 1].dropna()
        b = f2[col].iloc[: cutoff_idx + 1].dropna()
        if len(a) != len(b) or not np.allclose(a.to_numpy(), b.to_numpy(), atol=1e-12, rtol=1e-12):
            leaked.append(col)
    return {"checked_factors": len(f1.columns), "leaked_factors": leaked, "all_causal": len(leaked) == 0}


def _evaluate_split(
    sub: pd.DataFrame,
    horizon_bars: int,
    prereg_dir: float,
    base_rt_cost: float,
    *,
    compute_bootstrap: bool = False,
) -> Dict[str, Any]:
    """Compute Spearman/Pearson IC, Partial IC vs OHLCV, HAC t/p, N_eff, and 1x/1.5x/2x cost net bps."""
    if len(sub) < 60 or sub["f"].std() <= 1e-12:
        return {
            "n_obs": int(len(sub)),
            "n_eff": float(len(sub)),
            "ic_spearman": 0.0,
            "ic_pearson": 0.0,
            "partial_ic_spearman_vs_ohlcv": 0.0,
            "delta_r2_vs_ohlcv": 0.0,
            "hac_t_stat": 0.0,
            "p_value": 1.0,
            "net_bps_1x": -999.0,
        }

    f = sub["f"].to_numpy(dtype=np.float64)
    y = sub["y"].to_numpy(dtype=np.float64)
    ic_s = float(scipy_stats.spearmanr(f, y).statistic)
    ic_p = float(scipy_stats.pearsonr(f, y).statistic)

    f_std = (f - np.mean(f)) / max(float(np.std(f)), 1e-12)
    ols = sm.OLS(y, sm.add_constant(f_std)).fit(cov_type="HAC", cov_kwds={"maxlags": max(horizon_bars, 4)})
    hac_t = float(ols.tvalues[1]) if len(ols.tvalues) > 1 else 0.0
    p_val = float(ols.pvalues[1]) if len(ols.pvalues) > 1 else 1.0
    if not np.isfinite(p_val):
        p_val = 1.0

    # Incremental predictive power controlling for OHLCV price/mom/volume/vol
    ctrl_cols = ["C_PAST_RET", "C_MOM_7D", "C_VOL_Z", "C_REALIZED_VOL"]
    Xc = sm.add_constant(sub[ctrl_cols].to_numpy(dtype=np.float64))
    y_res = sm.OLS(y, Xc).fit().resid
    f_res = sm.OLS(f_std, Xc).fit().resid
    partial_ic_s = (
        float(scipy_stats.spearmanr(f_res, y_res).statistic)
        if np.std(f_res) > 1e-12 and np.std(y_res) > 1e-12
        else 0.0
    )
    r2_ctrl = float(sm.OLS(y, Xc).fit().rsquared)
    r2_both = float(sm.OLS(y, np.column_stack([Xc, f_std])).fit().rsquared)
    delta_r2 = max(0.0, r2_both - r2_ctrl)

    # Non-overlapping step evaluation using FROZEN pre-registered direction
    step = max(1, horizon_bars)
    non_ov = sub.iloc[::step]
    n_eff = effective_sample_size(y, max_lag=max(horizon_bars * 2, 8))

    # Thresholded signal: active only when factor deviates materially (|f| > 0.25 or above/below median for continuous)
    med_f = float(sub["f"].median())
    sig_bin = np.where(non_ov["f"].to_numpy() > med_f, prereg_dir, -prereg_dir)
    # Zero out flat bars for sparse event signals (e.g., Q09_04/Q09_07/Q09_08)
    zero_mask = np.abs(non_ov["f"].to_numpy()) < 1e-9
    sig_bin = np.where(zero_mask, 0.0, sig_bin)

    turnover = float(np.mean(np.abs(np.diff(sig_bin, prepend=0.0)) > 0))
    gross_rets_bps = sig_bin * non_ov["y"].to_numpy(dtype=np.float64) * 10_000.0
    gross_bps = float(np.mean(gross_rets_bps))
    cost_1x_bps = turnover * base_rt_cost * 10_000.0
    net_1x_rets_bps = gross_rets_bps - cost_1x_bps

    out: Dict[str, Any] = {
        "n_obs": int(len(sub)),
        "n_eff": round(float(n_eff), 1),
        "ic_pearson": round(ic_p, 5),
        "ic_spearman": round(ic_s, 5),
        "partial_ic_spearman_vs_ohlcv": round(partial_ic_s, 5),
        "delta_r2_vs_ohlcv": round(delta_r2, 6),
        "hac_t_stat": round(hac_t, 4),
        "p_value": round(p_val, 6),
        "matches_prereg_direction": bool((ic_s * prereg_dir) > 0.0),
        "gross_trade_bps": round(gross_bps, 3),
        "turnover_rate": round(turnover, 4),
        "net_bps_1x": round(float(gross_bps - cost_1x_bps), 3),
        "net_bps_1_5x": round(float(gross_bps - 1.5 * cost_1x_bps), 3),
        "net_bps_2x": round(float(gross_bps - 2.0 * cost_1x_bps), 3),
    }
    if compute_bootstrap and len(net_1x_rets_bps) >= 8:
        boot = stationary_block_bootstrap(net_1x_rets_bps, n_boot=300, mean_block_len=5, seed=42)
        out["bootstrap_net_1x_ci95_bps"] = [round(boot["ci_low"], 3), round(boot["ci_high"], 3)]
    return out


def _run_vbt_backtest(
    df_tf: pd.DataFrame,
    sig_series: pd.Series,
    one_way_cost: float,
    timeframe: str,
    start_ts: pd.Timestamp,
) -> Dict[str, Any]:
    """Run causal open[t+1] VectorBT backtest from signal series on the Purged+Embargoed Val window."""
    mask = pd.to_datetime(df_tf["timestamp"], utc=True) >= start_ts
    sub = df_tf[mask].copy().reset_index(drop=True)
    sig_sub = sig_series.loc[sub.index] if sig_series.index.equals(df_tf.index) else sig_series.iloc[mask.to_numpy()]

    ts_idx = pd.DatetimeIndex(pd.to_datetime(sub["timestamp"], utc=True))
    # 1-bar causal execution latency: signal observed at close[t], applied at open[t+1]
    target_pct = pd.Series(sig_sub.to_numpy(dtype=np.float64), index=ts_idx).shift(1).fillna(0.0)
    opens = pd.Series(sub["open"].to_numpy(dtype=np.float64), index=ts_idx)
    closes = pd.Series(sub["close"].to_numpy(dtype=np.float64), index=ts_idx)
    freq_str = {"1h": "1h", "4h": "4h", "1d": "1D"}[timeframe]

    pf = vbt.Portfolio.from_orders(
        close=closes,
        size=target_pct,
        size_type="targetpercent",
        price=opens,
        val_price=opens,
        init_cash=float(CAPITAL_INITIAL_USDT),
        fees=float(one_way_cost),
        freq=freq_str,
    )
    eq = pf.value()
    n_days = max(1.0, (ts_idx[-1] - ts_idx[0]).total_seconds() / 86400.0)
    total_ret = float(eq.iloc[-1]) / float(CAPITAL_INITIAL_USDT) - 1.0
    suite = compute_performance_suite(
        {
            "equity_curve": eq,
            "init_capital": float(CAPITAL_INITIAL_USDT),
            "final_equity": float(eq.iloc[-1]),
            "years_span": n_days / 365.0,
            "net_return_pct": total_ret * 100.0,
        }
    )
    cagr = float(suite.get("cagr_pct", 0.0))
    return {
        "net_return_pct": round(total_ret * 100.0, 3),
        "cagr_pct": round(cagr, 3),
        "sharpe": round(float(suite.get("sharpe", 0.0)), 4),
        "sortino": round(float(suite.get("sortino", 0.0)), 4),
        "max_drawdown_pct": round(float(suite.get("max_drawdown_pct", 0.0)), 3),
        "trades": int(pf.trades.count()),
        "turnover_annualized": round(float(pf.trades.count()) * (365.0 / n_days), 2),
    }


def run_q09_research() -> Dict[str, Any]:
    """Execute full Phase 7 Q09 Derivatives Positioning research pipeline."""
    dev_end_ts = pd.Timestamp(DEV_END_UTC)
    val_start_ts = pd.Timestamp(VAL_START_UTC)

    panels: Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]] = {}
    causality_checks: Dict[str, Any] = {}

    all_tfs = list(PRIMARY_TF_HORIZONS.keys()) + list(DIAGNOSTIC_TF_HORIZONS.keys())
    for asset in Q09_UNIVERSE:
        for tf in all_tfs:
            df_p = build_aligned_derivatives_panel(asset, tf)
            if tf == "4h":
                causality_checks[f"{asset}_{tf}"] = verify_q09_prefix_invariance(df_p, tf, cutoff_idx=300)
            fdf, cdf = compute_q09_factors(df_p, tf, seed=42)
            panels[(asset, tf)] = (df_p, fdf, cdf)

    # Evaluate all 264 active hypotheses (11 factors x 4 assets x 2 primary TFs x 3 horizons)
    active_results: List[Dict[str, Any]] = []
    diagnostic_1h_results: List[Dict[str, Any]] = []

    for tf, horizons in {**PRIMARY_TF_HORIZONS, **DIAGNOSTIC_TF_HORIZONS}.items():
        is_diag = tf in DIAGNOSTIC_TF_HORIZONS
        bars_per_8h = {"1h": 8.0, "4h": 2.0, "1d": 1.0 / 3.0}[tf]
        for asset in Q09_UNIVERSE:
            df_p, fdf, cdf = panels[(asset, tf)]
            costs = Q09_COSTS[asset]
            one_way = costs["taker_fee"] + costs["half_spread"] + costs["slippage"]
            ts = pd.to_datetime(df_p["timestamp"], utc=True)

            for h in horizons:
                rt_cost = 2.0 * one_way + costs["funding_per_8h"] * (float(h) / bars_per_8h)
                fwd_ret = np.log(df_p["close"].shift(-h) / df_p["open"].shift(-1))

                for spec in ACTIVE_Q09_SPECS:
                    fid = spec["factor_id"]
                    prereg_dir = float(spec["pre_registered_direction"])
                    joined = pd.concat(
                        [
                            ts.rename("ts"),
                            fdf[fid].rename("f"),
                            fwd_ret.rename("y"),
                            cdf[["C_PAST_RET", "C_MOM_7D", "C_VOL_Z", "C_REALIZED_VOL"]],
                        ],
                        axis=1,
                    ).dropna()

                    sub_dev = joined[joined["ts"] <= dev_end_ts]
                    sub_val = joined[joined["ts"] >= val_start_ts]

                    ev_dev = _evaluate_split(sub_dev, h, prereg_dir, rt_cost, compute_bootstrap=False)
                    ev_val = _evaluate_split(sub_val, h, prereg_dir, rt_cost, compute_bootstrap=True)

                    rec = {
                        "hypothesis_id": f"H_P7_{fid}_{asset}_{tf}_h{h}",
                        "factor_id": fid,
                        "factor_name": spec["name"],
                        "asset": asset,
                        "timeframe": tf,
                        "horizon_bars": int(h),
                        "horizon_hours": int(h) * {"1h": 1, "4h": 4, "1d": 24}[tf],
                        "pre_registered_direction": prereg_dir,
                        "is_diagnostic_only": is_diag,
                        "rt_cost_1x_bps": round(rt_cost * 10_000.0, 2),
                        "dev": ev_dev,
                        "val": ev_val,
                    }
                    if is_diag:
                        diagnostic_1h_results.append(rec)
                    else:
                        active_results.append(rec)

    if len(active_results) != 264:
        raise AssertionError(f"Expected 264 active Q09 hypotheses, got {len(active_results)}")

    # Coherent Q09-family multiplicity control (m = 264) on Val p-values (NO pooling with Phases 1-6!)
    val_pvals = [float(r["val"]["p_value"]) for r in active_results]
    q_bh_264 = benjamini_hochberg(val_pvals)
    q_by_264 = benjamini_yekutieli(val_pvals)
    p_holm_264 = holm_bonferroni(val_pvals)

    dev_pvals = [float(r["dev"]["p_value"]) for r in active_results]
    q_by_dev_264 = benjamini_yekutieli(dev_pvals)

    for r, qbh, qby, pholm, qby_d in zip(active_results, q_bh_264, q_by_264, p_holm_264, q_by_dev_264):
        r["val"]["q_bh_q09_264"] = round(float(qbh), 6)
        r["val"]["q_by_q09_264"] = round(float(qby), 6)
        r["val"]["p_holm_q09_264"] = round(float(pholm), 6)
        r["dev"]["q_by_q09_264"] = round(float(qby_d), 6)

    # Top 5 candidates for VectorBT portfolio evaluation (ranked by Val |partial_ic| among same-sign Dev+Val, or best Val |partial_ic|)
    ranked_for_vbt = sorted(
        active_results,
        key=lambda r: (
            1 if (r["val"].get("matches_prereg_direction") and r["dev"].get("matches_prereg_direction")) else 0,
            abs(float(r["val"].get("partial_ic_spearman_vs_ohlcv", 0.0))),
            float(r["val"].get("net_bps_1x", -999.0)),
        ),
        reverse=True,
    )[:5]

    vbt_screenings: List[Dict[str, Any]] = []
    qualified_candidates: List[Dict[str, Any]] = []

    for cand in ranked_for_vbt:
        asset = cand["asset"]
        tf = cand["timeframe"]
        fid = cand["factor_id"]
        prereg_dir = float(cand["pre_registered_direction"])
        df_p, fdf, cdf = panels[(asset, tf)]
        costs = Q09_COSTS[asset]
        one_way = costs["taker_fee"] + costs["half_spread"] + costs["slippage"]

        ser = fdf[fid]
        # Build discrete target exposure (-1, 0, +1) from causal rolling z-score or sparse event sign
        if fid in ("Q09_04_FUNDING_EXTREME_REVERSAL", "Q09_07_DELEVERAGING_REVERSAL", "Q09_08_DELEVERAGING_CONTINUATION"):
            sig = np.sign(ser).fillna(0.0) * prereg_dir
        else:
            bpd = {"4h": 6, "1d": 1}[tf]
            mu = ser.rolling(30 * bpd, min_periods=10).mean()
            sd = ser.rolling(30 * bpd, min_periods=10).std().replace(0.0, np.nan)
            z = (ser - mu) / sd
            sig = pd.Series(0.0, index=df_p.index)
            sig[z > 0.75] = prereg_dir
            sig[z < -0.75] = -prereg_dir

        vbt_1x = _run_vbt_backtest(df_p, sig, one_way * 1.0, tf, val_start_ts)
        vbt_1_5x = _run_vbt_backtest(df_p, sig, one_way * 1.5, tf, val_start_ts)
        vbt_2x = _run_vbt_backtest(df_p, sig, one_way * 2.0, tf, val_start_ts)

        # Benchmarks on identical Val window
        bench_bh = _run_vbt_backtest(df_p, pd.Series(1.0, index=df_p.index), one_way, tf, val_start_ts)
        bench_cash = {"net_return_pct": 0.0, "cagr_pct": 0.0, "sharpe": 0.0, "max_drawdown_pct": 0.0, "trades": 0}
        bench_mom7d = _run_vbt_backtest(df_p, np.sign(cdf["C_MOM_7D"]).fillna(0.0), one_way, tf, val_start_ts)
        bench_ema50 = _run_vbt_backtest(df_p, cdf["C_EMA50_TREND"], one_way, tf, val_start_ts)
        bench_ema200 = _run_vbt_backtest(df_p, cdf["C_EMA200_TREND"], one_way, tf, val_start_ts)
        bench_rand = _run_vbt_backtest(df_p, np.sign(cdf["C_RANDOM_MATCHED"]).fillna(0.0), one_way, tf, val_start_ts)
        val_mask = (pd.to_datetime(df_p["timestamp"], utc=True) >= val_start_ts).to_numpy()
        avg_abs_exp = float(np.mean(np.abs(sig.iloc[val_mask])))
        bench_exp_bh = _run_vbt_backtest(df_p, pd.Series(avg_abs_exp, index=df_p.index), one_way, tf, val_start_ts)

        # Pre-registered qualification gate check
        qualifies = (
            bool(cand["val"]["matches_prereg_direction"])
            and bool(cand["dev"]["matches_prereg_direction"])
            and float(cand["val"]["q_by_q09_264"]) <= PRE_REGISTERED_Q09_GATE["max_val_by_fdr_q"]
            and abs(float(cand["val"]["partial_ic_spearman_vs_ohlcv"])) >= PRE_REGISTERED_Q09_GATE["min_abs_val_partial_ic_vs_ohlcv"]
            and float(cand["val"]["net_bps_1x"]) > PRE_REGISTERED_Q09_GATE["min_val_net_expectancy_bps"]
            and float(vbt_1_5x["sharpe"]) > PRE_REGISTERED_Q09_GATE["min_val_vbt_sharpe_at_1_5x_cost"]
        )
        if qualifies:
            qualified_candidates.append(cand["hypothesis_id"])

        vbt_screenings.append(
            {
                "hypothesis_id": cand["hypothesis_id"],
                "val_ic_spearman": cand["val"]["ic_spearman"],
                "val_partial_ic": cand["val"]["partial_ic_spearman_vs_ohlcv"],
                "val_q_by_q09_264": cand["val"]["q_by_q09_264"],
                "val_net_bps_1x": cand["val"]["net_bps_1x"],
                "qualifies_for_native_nt": qualifies,
                "vbt_cost_stress": {"1.0x": vbt_1x, "1.5x": vbt_1_5x, "2.0x": vbt_2x},
                "benchmarks_val": {
                    "buy_and_hold": bench_bh,
                    "cash": bench_cash,
                    "momentum_7d": bench_mom7d,
                    "ema50": bench_ema50,
                    "ema200": bench_ema200,
                    "random_matched": bench_rand,
                    "exposure_matched_bh": bench_exp_bh,
                },
            }
        )

    # Record Q09-09 liquidation DATA_INSUFFICIENT slots explicitly (no fabricated values)
    q09_09_slots = [
        {
            "hypothesis_id": f"H_P7_Q09_09_EXTREME_LIQUIDATIONS_{asset}_{tf}_h{h}",
            "factor_id": "Q09_09_EXTREME_LIQUIDATIONS",
            "asset": asset,
            "timeframe": tf,
            "horizon_bars": h,
            "status": "DATA_INSUFFICIENT",
            "reason": "Public Binance Vision liquidationSnapshot returns 404; synthetic liquidations forbidden.",
        }
        for asset in Q09_UNIVERSE
        for tf, horizons in PRIMARY_TF_HORIZONS.items()
        for h in horizons
    ]

    # Summarize across assets and horizons on Val
    by_asset_summary: Dict[str, Any] = {}
    for asset in Q09_UNIVERSE:
        sub = [r for r in active_results if r["asset"] == asset]
        by_asset_summary[asset] = {
            "total_hypotheses": len(sub),
            "val_matches_prereg_dir": sum(1 for r in sub if r["val"]["matches_prereg_direction"]),
            "val_hac_p_lt_0_05": sum(1 for r in sub if r["val"]["p_value"] < 0.05),
            "val_by_q_le_0_10": sum(1 for r in sub if r["val"]["q_by_q09_264"] <= 0.10),
            "val_net_1x_positive": sum(1 for r in sub if r["val"]["net_bps_1x"] > 0.0),
            "max_val_abs_partial_ic": round(max(abs(r["val"]["partial_ic_spearman_vs_ohlcv"]) for r in sub), 5),
        }

    by_horizon_summary: Dict[str, Any] = {}
    for h_hrs in (24, 72, 168):
        sub = [r for r in active_results if r["horizon_hours"] == h_hrs]
        by_horizon_summary[f"{h_hrs}h"] = {
            "total_hypotheses": len(sub),
            "val_matches_prereg_dir": sum(1 for r in sub if r["val"]["matches_prereg_direction"]),
            "val_hac_p_lt_0_05": sum(1 for r in sub if r["val"]["p_value"] < 0.05),
            "val_by_q_le_0_10": sum(1 for r in sub if r["val"]["q_by_q09_264"] <= 0.10),
            "val_net_1x_positive": sum(1 for r in sub if r["val"]["net_bps_1x"] > 0.0),
        }

    top_10_val = sorted(
        active_results,
        key=lambda r: abs(float(r["val"]["partial_ic_spearman_vs_ohlcv"])),
        reverse=True,
    )[:10]

    overall_summary = {
        "active_hypotheses_tested": len(active_results),
        "q09_09_data_insufficient_slots": len(q09_09_slots),
        "diagnostic_1h_evaluated": len(diagnostic_1h_results),
        "val_matches_prereg_dir_count": sum(1 for r in active_results if r["val"]["matches_prereg_direction"]),
        "val_and_dev_same_prereg_dir_count": sum(
            1 for r in active_results if r["val"]["matches_prereg_direction"] and r["dev"]["matches_prereg_direction"]
        ),
        "val_hac_p_lt_0_05_count": sum(1 for r in active_results if r["val"]["p_value"] < 0.05),
        "val_bh_q_le_0_10_count": sum(1 for r in active_results if r["val"]["q_bh_q09_264"] <= 0.10),
        "val_by_q_le_0_10_count": sum(1 for r in active_results if r["val"]["q_by_q09_264"] <= 0.10),
        "val_holm_p_le_0_10_count": sum(1 for r in active_results if r["val"]["p_holm_q09_264"] <= 0.10),
        "val_net_1x_positive_and_dir_match_count": sum(
            1 for r in active_results if r["val"]["net_bps_1x"] > 0.0 and r["val"]["matches_prereg_direction"]
        ),
        "qualified_candidates_count": len(qualified_candidates),
        "overall_classification": "ROBUST_CANDIDATE" if qualified_candidates else "EDGE_NOT_DEMONSTRATED",
        "rd_agent_enabled": False,
    }

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "c174ea5",
        "splits": {
            "dev": f"2022-01-01..{DEV_END_UTC[:10]}",
            "embargo_days": EMBARGO_DAYS,
            "val_purged_embargoed": f"{VAL_START_UTC[:10]}..2025-05-29",
            "holdout_sealed": ">= 2025-05-30 (UNTOUCHED)",
        },
        "pre_registered_specs": Q09_HYPOTHESES_SPEC,
        "pre_registered_gate": PRE_REGISTERED_Q09_GATE,
        "causality_prefix_invariance": causality_checks,
        "summary": overall_summary,
        "by_asset": by_asset_summary,
        "by_horizon": by_horizon_summary,
        "top_10_val_by_abs_partial_ic": top_10_val,
        "vbt_top5_screening": vbt_screenings,
        "qualified_candidates": qualified_candidates,
        "nautilus_validations": [],
        "q09_09_data_insufficient": q09_09_slots,
        "diagnostic_1h": diagnostic_1h_results,
        "all_active_hypotheses": active_results,
    }
    (ARTIFACTS_DIR / "phase7_q09_research.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = run_q09_research()
    print("Q09 Summary:", json.dumps(res["summary"], indent=2))
    print("By Asset:", json.dumps(res["by_asset"], indent=2))
    print("By Horizon:", json.dumps(res["by_horizon"], indent=2))
