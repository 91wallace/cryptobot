"""Phase 5 Frente B2: Q08-A Trade Flow Imbalance Scientific Discovery, Controls & Economic Validation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Tuple

import numpy as np
import pandas as pd
import statsmodels.api as sm
import vectorbt as vbt
from scipy import stats as scipy_stats

from research.quant_lab import ARTIFACTS_DIR, CAPITAL_INITIAL_USDT
from research.quant_lab.phase5 import (
    MICROSTRUCTURE_CONSERVATIVE_COSTS,
    PILOT_DEV_END_DATE,
    PILOT_END_DATE,
    PILOT_START_DATE,
    PILOT_SYMBOLS,
    PILOT_VAL_START_DATE,
    PRE_REGISTERED_TF_HORIZONS,
)
from research.quant_lab.phase5.integrity_reconciliation import run_true_native_nautilus
from research.quant_lab.phase5.trade_flow_pipeline import load_pilot_1m
from research.quant_lab.stats import benjamini_hochberg, compute_performance_suite

TRADE_FLOW_FACTORS = [
    ("F01_TFI", "Order-flow imbalance (V_buy - V_sell) / (V_buy + V_sell)", "imbalance"),
    ("F02_CVD", "Rolling 12-bar normalized cumulative volume delta", "cumulative_flow"),
    ("F03_REL_AGGR_VOL", "Net aggressor volume scaled by 24-bar average total volume", "intensity_flow"),
    ("F04_TRADE_INTENSITY", "Signed abnormal individual trade count intensity", "micro_activity"),
    ("F05_SIZE_IMBALANCE", "Large (>=10k USDT) minus small (<10k USDT) net buy ratio", "size_asymmetry"),
    ("F06_AGGR_PERSISTENCE", "Signed causal persistence of TFI sign across 6 bars", "persistence"),
    ("F07_PRICE_FLOW_DIV", "Z-score divergence between CVD and 12-bar log return", "divergence"),
    ("F08_FLOW_PRICE_IMPACT", "Causal rolling Kyle's lambda slope cov(ret, signed_vol)/var(signed_vol)", "price_impact"),
    ("F09_APPARENT_ABSORPTION_PROXY", "Statistical absorption proxy: TFI / (|ret|/rvol + 0.5)", "absorption_proxy"),
    ("F10_EXTREME_FLOW_REV", "Extreme aggressor flow reversal (-TFI when |z(TFI)| > 2)", "reversal_test"),
]


def resample_1m_trade_flow(df_1m: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """Strictly causal OHLCV + Trade Flow aggregation from 1m bars to 5m, 15m, or 1h."""
    if timeframe == "1m":
        return df_1m.copy().sort_values("timestamp").reset_index(drop=True)

    freq_map = {"5m": "5min", "15m": "15min", "1h": "1h"}
    if timeframe not in freq_map:
        raise ValueError(f"Unsupported resample timeframe: {timeframe}")

    work = df_1m.copy()
    work["timestamp"] = pd.to_datetime(work["timestamp"], utc=True)
    work = work.set_index("timestamp").sort_index()
    agg = work.resample(freq_map[timeframe], label="left", closed="left").agg(
        {
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum",
            "quote_volume": "sum",
            "buy_vol": "sum",
            "sell_vol": "sum",
            "buy_quote_vol": "sum",
            "sell_quote_vol": "sum",
            "agg_trade_count": "sum",
            "indiv_trade_count": "sum",
            "large_buy_vol": "sum",
            "large_sell_vol": "sum",
            "small_buy_vol": "sum",
            "small_sell_vol": "sum",
            "has_trades": "any",
        }
    )
    agg["vwap"] = agg["quote_volume"] / agg["volume"].replace(0.0, np.nan)
    agg["vwap"] = agg["vwap"].fillna(agg["close"])
    return agg.dropna(subset=["close"]).reset_index()


def compute_trade_flow_factors(df: pd.DataFrame, seed: int = 42) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """Compute all 10 strictly causal Trade Flow factors and 5 OHLCV/Random control series."""
    eps = 1e-9
    c = df["close"].astype("float64")
    v = df["volume"].astype("float64")
    bv = df["buy_vol"].astype("float64")
    sv = df["sell_vol"].astype("float64")
    bqv = df["buy_quote_vol"].astype("float64")
    sqv = df["sell_quote_vol"].astype("float64")
    itc = df["indiv_trade_count"].astype("float64")
    lb = df["large_buy_vol"].astype("float64")
    ls = df["large_sell_vol"].astype("float64")
    sb = df["small_buy_vol"].astype("float64")
    ss = df["small_sell_vol"].astype("float64")

    ret_1b = np.log(c / c.shift(1))
    ret_12 = np.log(c / c.shift(12))
    rvol_24 = ret_1b.rolling(24, min_periods=8).std()

    def _z24(s: pd.Series) -> pd.Series:
        mu = s.rolling(24, min_periods=8).mean()
        sd = s.rolling(24, min_periods=8).std().replace(0.0, np.nan)
        return (s - mu) / sd

    net_vol = bv - sv
    tot_vol = (bv + sv).replace(0.0, np.nan)
    f01_tfi = net_vol / tot_vol
    f02_cvd = net_vol.rolling(12, min_periods=4).sum() / v.rolling(12, min_periods=4).sum().replace(0.0, np.nan)
    f03_rel_aggr = net_vol / v.rolling(24, min_periods=8).mean().replace(0.0, np.nan)

    itc_mean = itc.rolling(24, min_periods=8).mean().replace(0.0, np.nan)
    f04_intensity = np.sign(net_vol) * (itc / itc_mean - 1.0)

    large_ratio = (lb - ls) / (lb + ls + eps)
    small_ratio = (sb - ss) / (sb + ss + eps)
    f05_size = large_ratio - small_ratio

    # Causal rolling sign persistence weighted by current TFI magnitude
    f06_persist = np.sign(f01_tfi).rolling(6, min_periods=3).mean() * np.abs(f01_tfi)

    f07_div = _z24(f02_cvd) - _z24(ret_12)

    signed_qm = (bqv - sqv) / 1_000_000.0
    cov_rq = ret_1b.rolling(24, min_periods=10).cov(signed_qm)
    var_q = signed_qm.rolling(24, min_periods=10).var().replace(0.0, np.nan)
    f08_impact = cov_rq / (var_q + 1e-6)

    f09_absorb = f01_tfi / ((np.abs(ret_1b) / (rvol_24 + eps)) + 0.5)

    z_tfi = _z24(f01_tfi)
    f10_rev = -f01_tfi * (np.abs(z_tfi) > 2.0).astype("float64")

    factors = pd.DataFrame(
        {
            "F01_TFI": f01_tfi,
            "F02_CVD": f02_cvd,
            "F03_REL_AGGR_VOL": f03_rel_aggr,
            "F04_TRADE_INTENSITY": f04_intensity,
            "F05_SIZE_IMBALANCE": f05_size,
            "F06_AGGR_PERSISTENCE": f06_persist,
            "F07_PRICE_FLOW_DIV": f07_div,
            "F08_FLOW_PRICE_IMPACT": f08_impact,
            "F09_APPARENT_ABSORPTION_PROXY": f09_absorb,
            "F10_EXTREME_FLOW_REV": f10_rev,
        },
        index=df.index,
    )

    rng = np.random.default_rng(seed)
    controls = pd.DataFrame(
        {
            "C01_PAST_RET": ret_1b,
            "C02_VOL_Z": _z24(v),
            "C03_REALIZED_VOL": rvol_24,
            "C04_MOMENTUM": ret_12,
            "C05_RANDOM_MATCHED": pd.Series(rng.standard_normal(len(df)), index=df.index, dtype="float64"),
        },
        index=df.index,
    )
    return factors, controls


def verify_trade_flow_prefix_invariance(df: pd.DataFrame, cutoff_idx: int = 200) -> Dict[str, Any]:
    """Verify mutating future bars > cutoff_idx leaves factors[..cutoff_idx] bit-for-bit identical."""
    f1, _ = compute_trade_flow_factors(df, seed=7)
    df_mut = df.copy()
    for col in ("close", "open", "high", "low", "volume", "buy_vol", "sell_vol", "buy_quote_vol", "sell_quote_vol", "indiv_trade_count", "large_buy_vol", "large_sell_vol"):
        if np.issubdtype(df_mut[col].dtype, np.integer):
            df_mut.iloc[cutoff_idx + 1 :, df_mut.columns.get_loc(col)] *= 3
        else:
            df_mut.iloc[cutoff_idx + 1 :, df_mut.columns.get_loc(col)] *= 2.35
    f2, _ = compute_trade_flow_factors(df_mut, seed=7)

    leaked: List[str] = []
    for col in f1.columns:
        a = f1[col].iloc[: cutoff_idx + 1].dropna()
        b = f2[col].iloc[: cutoff_idx + 1].dropna()
        if len(a) != len(b) or not np.allclose(a.to_numpy(), b.to_numpy(), atol=1e-12, rtol=1e-12):
            leaked.append(col)
    return {"checked_factors": len(f1.columns), "leaked_factors": leaked, "all_causal": len(leaked) == 0}


def _evaluate_hypothesis(
    symbol: str,
    timeframe: str,
    horizon_bars: int,
    factor_id: str,
    f_ser: pd.Series,
    controls_df: pd.DataFrame,
    df: pd.DataFrame,
    roundtrip_cost_frac: float,
    *,
    is_control: bool = False,
) -> Dict[str, Any]:
    """Evaluate 1 factor x asset x timeframe x horizon with 1-bar latency, HAC, partial IC vs OHLCV, and net expectancy."""
    # Causal 1-bar execution latency: signal observed at close[t], entered at open[t+1], exited at close[t+horizon_bars]
    fwd_ret = np.log(df["close"].shift(-horizon_bars) / df["open"].shift(-1))
    ts = pd.to_datetime(df["timestamp"], utc=True)

    joined = pd.concat(
        [ts.rename("ts"), f_ser.rename("f"), fwd_ret.rename("y"), controls_df[["C01_PAST_RET", "C02_VOL_Z", "C03_REALIZED_VOL", "C04_MOMENTUM"]]],
        axis=1,
    ).dropna()

    if len(joined) < 120:
        return {
            "hypothesis_id": f"H_P5_TF_{symbol}_{timeframe}_{factor_id}_h{horizon_bars}",
            "symbol": symbol,
            "timeframe": timeframe,
            "horizon_bars": horizon_bars,
            "factor_id": factor_id,
            "is_control": is_control,
            "n_obs": len(joined),
            "p_value": 1.0,
            "status": "INSUFFICIENT_SAMPLES",
        }

    f = joined["f"].to_numpy(dtype=np.float64)
    y = joined["y"].to_numpy(dtype=np.float64)
    ic_p = float(scipy_stats.pearsonr(f, y).statistic) if np.std(f) > 1e-12 else 0.0
    ic_s = float(scipy_stats.spearmanr(f, y).statistic) if np.std(f) > 1e-12 else 0.0

    # Newey-West HAC regression on standardized factor
    f_std = (f - np.mean(f)) / max(np.std(f), 1e-12)
    X = sm.add_constant(f_std)
    ols = sm.OLS(y, X).fit(cov_type="HAC", cov_kwds={"maxlags": max(horizon_bars, 4)})
    hac_t = float(ols.tvalues[1]) if len(ols.tvalues) > 1 else 0.0
    p_val = float(ols.pvalues[1]) if len(ols.pvalues) > 1 else 1.0
    if not np.isfinite(p_val):
        p_val = 1.0

    # Decay profile across h/2, h, 2h
    decay = {}
    for mult_name, h_step in [("half_h", max(1, horizon_bars // 2)), ("target_h", horizon_bars), ("double_h", horizon_bars * 2)]:
        fy = np.log(df["close"].shift(-h_step) / df["open"].shift(-1))
        sub_d = pd.concat([f_ser.rename("f"), fy.rename("y")], axis=1).dropna()
        decay[mult_name] = round(float(scipy_stats.spearmanr(sub_d["f"], sub_d["y"]).statistic), 5) if len(sub_d) >= 50 else 0.0

    # Pilot Dev (Apr 1-20) vs Pilot Val (Apr 21-30) directional stability
    cutoff = pd.Timestamp(f"{PILOT_VAL_START_DATE}T00:00:00Z")
    sub_dev = joined[joined["ts"] < cutoff]
    sub_val = joined[joined["ts"] >= cutoff]
    ic_dev = float(scipy_stats.spearmanr(sub_dev["f"], sub_dev["y"]).statistic) if len(sub_dev) >= 30 and sub_dev["f"].std() > 1e-12 else 0.0
    ic_val = float(scipy_stats.spearmanr(sub_val["f"], sub_val["y"]).statistic) if len(sub_val) >= 30 and sub_val["f"].std() > 1e-12 else 0.0
    sign_consistent = (ic_dev * ic_val) > 0.0

    # Conditional returns (Q5 - Q1) oriented along observed Pilot Dev sign if checking strategy or raw Q5-Q1
    q_bins = pd.qcut(joined["f"].rank(method="first"), 5, labels=False)
    q5_ret = float(joined.loc[q_bins == 4, "y"].mean())
    q1_ret = float(joined.loc[q_bins == 0, "y"].mean())
    raw_spread_bps = (q5_ret - q1_ret) * 10_000.0
    # Directional top/bottom bucket return aligned with IC_dev sign (to avoid lookahead on validation sign)
    dir_sign = 1.0 if ic_dev >= 0.0 else -1.0
    if dir_sign > 0:
        gross_spread_bps = (q5_ret - q1_ret) * 10_000.0 * 0.5
        regime = "CONTINUATION" if ic_s >= 0 else "MIXED"
    else:
        gross_spread_bps = (q1_ret - q5_ret) * 10_000.0 * 0.5
        regime = "REVERSAL" if ic_s < 0 else "MIXED"
    if abs(ic_s) < 1e-4:
        regime = "NEUTRAL"
    else:
        regime = "CONTINUATION" if ic_s > 0 else "REVERSAL"

    # Non-overlapping step sampling to compute conservative per-trade net expectancy & turnover
    step = max(1, horizon_bars)
    non_ov = joined.iloc[::step].copy()
    sig_bin = np.where(non_ov["f"] > non_ov["f"].median(), dir_sign, -dir_sign)
    turnover_per_trade = float(np.mean(np.abs(np.diff(sig_bin, prepend=0.0)) > 0))
    gross_trade_bps = float(np.mean(sig_bin * non_ov["y"].to_numpy(dtype=np.float64)) * 10_000.0)
    net_trade_bps = gross_trade_bps - (turnover_per_trade * roundtrip_cost_frac * 10_000.0)

    # Incremental value over OHLCV controls (Partial Spearman IC & Delta R^2)
    partial_ic_s = 0.0
    delta_r2 = 0.0
    if not is_control:
        ctrl_cols = ["C01_PAST_RET", "C02_VOL_Z", "C03_REALIZED_VOL", "C04_MOMENTUM"]
        Xc = sm.add_constant(joined[ctrl_cols].to_numpy(dtype=np.float64))
        y_res = sm.OLS(y, Xc).fit().resid
        f_res = sm.OLS(f_std, Xc).fit().resid
        if np.std(f_res) > 1e-12 and np.std(y_res) > 1e-12:
            partial_ic_s = float(scipy_stats.spearmanr(f_res, y_res).statistic)
        r2_ctrl = float(sm.OLS(y, Xc).fit().rsquared)
        r2_both = float(sm.OLS(y, np.column_stack([Xc, f_std])).fit().rsquared)
        delta_r2 = max(0.0, r2_both - r2_ctrl)

    return {
        "hypothesis_id": f"H_P5_TF_{symbol}_{timeframe}_{factor_id}_h{horizon_bars}",
        "symbol": symbol,
        "timeframe": timeframe,
        "horizon_bars": int(horizon_bars),
        "factor_id": factor_id,
        "is_control": is_control,
        "n_obs": int(len(joined)),
        "ic_pearson": round(ic_p, 5),
        "ic_spearman": round(ic_s, 5),
        "partial_ic_spearman_vs_ohlcv": round(partial_ic_s, 5),
        "delta_r2_vs_ohlcv": round(delta_r2, 6),
        "hac_t_stat": round(hac_t, 4),
        "p_value": round(p_val, 6),
        "ic_pilot_dev": round(ic_dev, 5),
        "ic_pilot_val": round(ic_val, 5),
        "sign_consistent_dev_val": bool(sign_consistent),
        "regime_observed": regime,
        "q5_minus_q1_bps": round(raw_spread_bps, 2),
        "gross_trade_bps": round(gross_trade_bps, 2),
        "conservative_cost_bps": round(roundtrip_cost_frac * 10_000.0, 2),
        "net_trade_bps": round(net_trade_bps, 2),
        "turnover_rate": round(turnover_per_trade, 4),
        "decay_profile": decay,
    }


def _screen_vectorbt_candidate(df: pd.DataFrame, factor_ser: pd.Series, direction: float, one_way_cost: float, timeframe: str) -> Dict[str, Any]:
    """Quick VectorBT screening at open[t+1] from thresholded causal signal."""
    ts = pd.DatetimeIndex(pd.to_datetime(df["timestamp"], utc=True))
    z = (factor_ser - factor_ser.rolling(24, min_periods=8).mean()) / factor_ser.rolling(24, min_periods=8).std().replace(0.0, np.nan)
    sig = pd.Series(0.0, index=ts)
    sig[z.to_numpy() > 1.0] = direction
    sig[z.to_numpy() < -1.0] = -direction
    target_pct = sig.shift(1).fillna(0.0)
    opens = pd.Series(df["open"].to_numpy(dtype=np.float64), index=ts)
    closes = pd.Series(df["close"].to_numpy(dtype=np.float64), index=ts)
    freq_str = {"1m": "1min", "5m": "5min", "15m": "15min", "1h": "1h"}[timeframe]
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
    net_ret_pct = (float(eq.iloc[-1]) / float(CAPITAL_INITIAL_USDT) - 1.0) * 100.0
    max_dd_pct = float(pf.max_drawdown() * 100.0)
    return {
        "net_return_pct": round(net_ret_pct, 4),
        "max_drawdown_pct": round(-abs(max_dd_pct), 4),
        "trades": int(pf.trades.count()),
    }


def run_trade_flow_research() -> Dict[str, Any]:
    """Execute Frente B2 Trade Flow discovery (Q08-A), OHLCV controls & cumulative BH-FDR."""
    # Load prior active p-values from A2 ledger (never reset FDR!)
    ledger_path = ARTIFACTS_DIR / "phase5_hypothesis_ledger.json"
    prior_active_pvals: List[float] = []
    if ledger_path.exists():
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        for entry in ledger.get("entries", []):
            if entry.get("counts_in_active_fdr"):
                pv = entry.get("p_value")
                prior_active_pvals.append(float(pv) if pv is not None and np.isfinite(pv) else 1.0)

    all_active_results: List[Dict[str, Any]] = []
    all_control_results: List[Dict[str, Any]] = []
    causality_checks: Dict[str, Any] = {}
    summary_by_factor: Dict[str, Dict[str, Any]] = {fid: {"count": 0, "max_abs_ic_s": 0.0, "max_abs_partial_ic": 0.0} for fid, _, _ in TRADE_FLOW_FACTORS}

    for sym in PILOT_SYMBOLS:
        df_1m = load_pilot_1m(sym, PILOT_START_DATE, PILOT_END_DATE)
        costs = MICROSTRUCTURE_CONSERVATIVE_COSTS[sym]
        one_way_cost = costs["taker_fee"] + costs["half_spread"] + costs["slippage"]

        for tf, horizons in PRE_REGISTERED_TF_HORIZONS.items():
            df_tf = resample_1m_trade_flow(df_1m, tf)
            if tf == "15m":
                causality_checks[f"{sym}_{tf}"] = verify_trade_flow_prefix_invariance(df_tf, cutoff_idx=200)

            factors_df, controls_df = compute_trade_flow_factors(df_tf, seed=42)
            bars_per_8h = {"1m": 480.0, "5m": 96.0, "15m": 32.0, "1h": 8.0}[tf]

            for h in horizons:
                rt_cost = 2.0 * one_way_cost + costs["funding_per_8h"] * (float(h) / bars_per_8h)
                for fid, _, _ in TRADE_FLOW_FACTORS:
                    ev = _evaluate_hypothesis(sym, tf, h, fid, factors_df[fid], controls_df, df_tf, rt_cost, is_control=False)
                    all_active_results.append(ev)
                    s_info = summary_by_factor[fid]
                    s_info["count"] += 1
                    s_info["max_abs_ic_s"] = max(s_info["max_abs_ic_s"], abs(ev.get("ic_spearman", 0.0)))
                    s_info["max_abs_partial_ic"] = max(s_info["max_abs_partial_ic"], abs(ev.get("partial_ic_spearman_vs_ohlcv", 0.0)))

                # Evaluate matched controls & OHLCV benchmarks on same (sym, tf, h)
                for cid in controls_df.columns:
                    cev = _evaluate_hypothesis(sym, tf, h, cid, controls_df[cid], controls_df, df_tf, rt_cost, is_control=True)
                    all_control_results.append(cev)

    # BH-FDR: family Q08-A (210 active tests) AND cumulative with prior phases (N_prior + 210)
    fam_pvals = [float(r.get("p_value", 1.0)) for r in all_active_results]
    q_family = benjamini_hochberg(fam_pvals)
    q_cum_all = benjamini_hochberg(prior_active_pvals + fam_pvals)
    q_cum_trade_flow = q_cum_all[len(prior_active_pvals) :]

    qualified_candidates: List[Dict[str, Any]] = []
    for r, qf, qc in zip(all_active_results, q_family, q_cum_trade_flow):
        r["q_fdr_family"] = round(float(qf), 6)
        r["q_fdr_cumulative"] = round(float(qc), 6)
        qualifies = (
            qc <= 0.10
            and r.get("net_trade_bps", -999.0) > 0.0
            and abs(r.get("partial_ic_spearman_vs_ohlcv", 0.0)) >= 0.015
            and bool(r.get("sign_consistent_dev_val", False))
        )
        r["status"] = "QUALIFIED_FOR_VALIDATION" if qualifies else ("FDR_ONLY_NEGATIVE_NET" if qc <= 0.10 else "EDGE_NOT_DEMONSTRATED")
        if qualifies:
            qualified_candidates.append(r)

    # VectorBT economic screening on top 5 by |partial_ic| (explicitly diagnostic if none pass FDR+net)
    top_by_abs_ic = sorted(all_active_results, key=lambda x: abs(x.get("ic_spearman", 0.0)), reverse=True)[:15]
    top_by_partial = sorted(all_active_results, key=lambda x: abs(x.get("partial_ic_spearman_vs_ohlcv", 0.0)), reverse=True)[:5]

    vbt_screenings: List[Dict[str, Any]] = []
    cache_tf: Dict[Tuple[str, str], Tuple[pd.DataFrame, pd.DataFrame]] = {}
    for cand in top_by_partial:
        sym, tf, fid = cand["symbol"], cand["timeframe"], cand["factor_id"]
        if (sym, tf) not in cache_tf:
            df_tf = resample_1m_trade_flow(load_pilot_1m(sym, PILOT_START_DATE, PILOT_END_DATE), tf)
            fdf, _ = compute_trade_flow_factors(df_tf, seed=42)
            cache_tf[(sym, tf)] = (df_tf, fdf)
        df_tf, fdf = cache_tf[(sym, tf)]
        costs = MICROSTRUCTURE_CONSERVATIVE_COSTS[sym]
        one_way = costs["taker_fee"] + costs["half_spread"] + costs["slippage"]
        direction = 1.0 if cand.get("ic_pilot_dev", 0.0) >= 0.0 else -1.0
        vbt_res = _screen_vectorbt_candidate(df_tf, fdf[fid], direction, one_way, tf)
        vbt_screenings.append(
            {
                "hypothesis_id": cand["hypothesis_id"],
                "symbol": sym,
                "timeframe": tf,
                "factor_id": fid,
                "direction": "CONTINUATION" if direction > 0 else "REVERSAL",
                "ic_spearman": cand["ic_spearman"],
                "q_fdr_cumulative": cand["q_fdr_cumulative"],
                "vectorbt_screen": vbt_res,
            }
        )

    # Only run Native NautilusTrader if a candidate actually survives cumulative BH-FDR AND conservative positive net expectancy
    nautilus_validations: List[Dict[str, Any]] = []
    for cand in qualified_candidates[:2]:
        sym, tf, fid = cand["symbol"], cand["timeframe"], cand["factor_id"]
        df_tf, fdf = cache_tf.get((sym, tf), (None, None))
        if df_tf is None:
            df_tf = resample_1m_trade_flow(load_pilot_1m(sym, PILOT_START_DATE, PILOT_END_DATE), tf)
            fdf, _ = compute_trade_flow_factors(df_tf, seed=42)
        z = (fdf[fid] - fdf[fid].rolling(24, min_periods=8).mean()) / fdf[fid].rolling(24, min_periods=8).std().replace(0.0, np.nan)
        direction = 1.0 if cand.get("ic_pilot_dev", 0.0) >= 0.0 else -1.0
        sig = pd.Series(0.0, index=pd.DatetimeIndex(pd.to_datetime(df_tf["timestamp"], utc=True)))
        sig[z.to_numpy() > 1.0] = direction
        sig[z.to_numpy() < -1.0] = -direction
        costs = MICROSTRUCTURE_CONSERVATIVE_COSTS[sym]
        nt_res = run_true_native_nautilus(
            df_tf,
            sig,
            sym.replace("USDT", ""),
            costs["taker_fee"],
            costs["half_spread"] + costs["slippage"],
            True,
            lot_free=True,
        )
        nautilus_validations.append({"hypothesis_id": cand["hypothesis_id"], **{k: v for k, v in nt_res.items() if k != "equity_curve"}})

    fam_sig_010 = int(sum(1 for q in q_family if q <= 0.10))
    cum_sig_010 = int(sum(1 for q in q_cum_trade_flow if q <= 0.10))
    net_pos_and_fdr = len(qualified_candidates)

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "family": "Q08_A_TRADE_FLOW",
        "pilot_window": {"start_date": PILOT_START_DATE, "end_date": PILOT_END_DATE, "pilot_dev_end": PILOT_DEV_END_DATE, "pilot_val_start": PILOT_VAL_START_DATE},
        "pre_registered_budget": {
            "factors": len(TRADE_FLOW_FACTORS),
            "symbols": len(PILOT_SYMBOLS),
            "tf_horizon_pairs": sum(len(v) for v in PRE_REGISTERED_TF_HORIZONS.values()),
            "total_active_hypotheses": len(all_active_results),
            "total_control_runs_excluded_from_fdr": len(all_control_results),
            "prior_cumulative_fdr_denominator": len(prior_active_pvals),
            "new_cumulative_fdr_denominator": len(prior_active_pvals) + len(all_active_results),
        },
        "causality_prefix_invariance": causality_checks,
        "fdr_summary": {
            "family_significant_q_le_0_10": fam_sig_010,
            "cumulative_significant_q_le_0_10": cum_sig_010,
            "positive_net_expectancy_count": int(sum(1 for r in all_active_results if r.get("net_trade_bps", -1.0) > 0.0)),
            "qualified_fdr_and_positive_net_count": net_pos_and_fdr,
            "continuation_ic_gt_0_count": int(sum(1 for r in all_active_results if r.get("ic_spearman", 0.0) > 0.0)),
            "reversal_ic_lt_0_count": int(sum(1 for r in all_active_results if r.get("ic_spearman", 0.0) < 0.0)),
        },
        "overall_classification": "PROMISING_RESEARCH" if net_pos_and_fdr > 0 else "EDGE_NOT_DEMONSTRATED",
        "factor_max_summary": summary_by_factor,
        "top_15_by_abs_ic": top_by_abs_ic,
        "qualified_candidates": qualified_candidates,
        "vectorbt_top5_screening": vbt_screenings,
        "nautilus_validations": nautilus_validations,
        "control_benchmarks_summary": {
            "random_matched_max_abs_ic": round(
                max((abs(c.get("ic_spearman", 0.0)) for c in all_control_results if c["factor_id"] == "C05_RANDOM_MATCHED"), default=0.0),
                5,
            ),
            "ohlcv_max_abs_ic": round(
                max((abs(c.get("ic_spearman", 0.0)) for c in all_control_results if c["factor_id"] != "C05_RANDOM_MATCHED"), default=0.0),
                5,
            ),
        },
        "all_hypotheses": all_active_results,
    }
    (ARTIFACTS_DIR / "phase5_trade_flow.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    import os
    os.environ.setdefault("MPLBACKEND", "Agg")
    res = run_trade_flow_research()
    print("FDR summary:", json.dumps(res["fdr_summary"], indent=2))
    print("Classification:", res["overall_classification"])
