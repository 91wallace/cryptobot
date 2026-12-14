"""Phase 8 Q10: Broad-Universe Momentum (CSMOM, Rotation, Breadth, Div-TSMOM, DualMom) & Multiplicity Control."""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import riskfolio as rp
import talib
import vectorbt as vbt
from scipy import stats as scipy_stats

from research.quant_lab import ARTIFACTS_DIR, CAPITAL_INITIAL_USDT
from research.quant_lab.phase6.governance_audit import benjamini_yekutieli, holm_bonferroni
from research.quant_lab.phase8 import (
    COST_STRESS_MULTIPLIERS,
    DELISTING_HAIRCUT,
    DEV_END_UTC,
    DEV_START_UTC,
    PRE_REGISTERED_Q10_GATE,
    Q10_STRATEGIES_SPEC,
    REBALANCE_CADENCES,
    SPOT_ONE_WAY_COST_1X,
    UNIVERSE_SIZES,
    VAL_END_UTC,
    VAL_START_UTC,
)
from research.quant_lab.phase8.broad_universe_data import (
    build_pit_universe_panels,
    get_pit_members,
)
from research.quant_lab.stats import (
    benjamini_hochberg,
    compute_performance_suite,
    newey_west_tstat,
)


def _precompute_daily_features(close_df: pd.DataFrame) -> Dict[str, pd.DataFrame]:
    """Compute strictly causal trailing returns, volatility & TA-Lib EMA50 across all symbols."""
    ret_1d = close_df.pct_change(fill_method=None)
    ret_30d = close_df.pct_change(30, fill_method=None)
    ret_60d = close_df.pct_change(60, fill_method=None)
    ret_90d = close_df.pct_change(90, fill_method=None)
    vol_30d = ret_1d.rolling(30, min_periods=20).std() * math.sqrt(365.0)
    mom_90_voladj = ret_90d / vol_30d.replace(0.0, np.nan)

    # Reuse TA-Lib EMA per symbol column cleanly without lookahead
    ema50_dict: Dict[str, np.ndarray] = {}
    for col in close_df.columns:
        arr = close_df[col].to_numpy(dtype=np.float64)
        ema_arr = np.full_like(arr, np.nan)
        valid_idx = np.where(np.isfinite(arr))[0]
        if len(valid_idx) >= 50:
            first_v = int(valid_idx[0])
            sub = arr[first_v:]
            # Handle interior gaps causally only if contiguous
            if np.all(np.isfinite(sub)):
                ema_arr[first_v:] = talib.EMA(sub, timeperiod=50)
            else:
                ema_arr[first_v:] = pd.Series(sub).ewm(span=50, min_periods=50, adjust=False).mean().to_numpy()
        ema50_dict[col] = ema_arr
    ema50 = pd.DataFrame(ema50_dict, index=close_df.index)

    return {
        "ret_1d": ret_1d,
        "ret_30d": ret_30d,
        "ret_60d": ret_60d,
        "ret_90d": ret_90d,
        "vol_30d": vol_30d,
        "mom_90_voladj": mom_90_voladj,
        "ema50": ema50,
    }


def compute_strategy_weights_at_date(
    strategy_id: str,
    date_idx: int,
    n_top: int,
    close_df: pd.DataFrame,
    qvol_df: pd.DataFrame,
    active_df: pd.DataFrame,
    feats: Dict[str, pd.DataFrame],
    rng: Optional[np.random.Generator] = None,
    pit: Optional[List[str]] = None,
) -> Dict[str, float]:
    """Compute strictly causal long-only target weights (sum <= 1.0, residual = Cash) at close[date_idx]."""
    if pit is None:
        pit = get_pit_members(date_idx, n_top, qvol_df, active_df, min_history_days=60)
    if not pit:
        return {}

    r30 = feats["ret_30d"].iloc[date_idx][pit].dropna()
    r60 = feats["ret_60d"].iloc[date_idx][pit].dropna()
    r90 = feats["ret_90d"].iloc[date_idx][pit].dropna()
    v30 = feats["vol_30d"].iloc[date_idx][pit].dropna()
    m90v = feats["mom_90_voladj"].iloc[date_idx][pit].dropna()
    c_row = close_df.iloc[date_idx][pit]
    ema_row = feats["ema50"].iloc[date_idx][pit]

    above_ema = ((c_row > ema_row) & ema_row.notna()).astype("float64")
    breadth_ema50 = float(above_ema.mean()) if len(above_ema) > 0 else 0.0
    breadth_mom30 = float((r30 > 0.0).mean()) if len(r30) > 0 else 0.0

    if strategy_id == "CTRL_EW_PIT":
        w = 1.0 / len(pit)
        return {s: w for s in pit}
    if strategy_id == "CTRL_BTC_BH":
        return {"BTCUSDT": 1.0} if "BTCUSDT" in pit else {}
    if strategy_id == "CTRL_BTC_EMA50":
        if "BTCUSDT" in pit and bool(above_ema.get("BTCUSDT", 0.0) > 0.5):
            return {"BTCUSDT": 1.0}
        return {}
    if strategy_id == "CTRL_RANDOM_TOP20":
        k = max(1, int(math.ceil(0.20 * len(pit))))
        chosen = list((rng or np.random.default_rng(42)).choice(pit, size=min(k, len(pit)), replace=False))
        return {s: 1.0 / len(chosen) for s in chosen}

    if strategy_id == "Q10_A1_CSMOM_30D_TOP20":
        if r30.empty:
            return {}
        k = max(1, int(math.ceil(0.20 * len(pit))))
        top = list(r30.sort_values(ascending=False).index[:k])
        return {s: 1.0 / len(top) for s in top}

    if strategy_id == "Q10_A2_CSMOM_90D_VOLADJ_TOP20":
        valid = m90v.index.intersection(v30[v30 > 1e-6].index)
        if len(valid) == 0:
            return {}
        k = max(1, int(math.ceil(0.20 * len(pit))))
        top = list(m90v[valid].sort_values(ascending=False).index[:k])
        inv_v = 1.0 / v30[top]
        inv_v = inv_v / inv_v.sum()
        return {s: float(inv_v[s]) for s in top}

    if strategy_id == "Q10_B1_ROTATION_TOP3":
        if r60.empty:
            return {}
        pos = r60[r60 > 0.0].sort_values(ascending=False)
        top = list(pos.index[:3])
        return {s: 1.0 / 3.0 for s in top}  # Unfilled slots stay in Cash

    if strategy_id == "Q10_B2_ROTATION_TOP5":
        if r90.empty:
            return {}
        pos = r90[r90 > 0.0].sort_values(ascending=False)
        top = list(pos.index[:5])
        return {s: 1.0 / 5.0 for s in top}

    if strategy_id == "Q10_C1_BREADTH_EMA50_BTC":
        if breadth_ema50 >= 0.50 and "BTCUSDT" in pit:
            return {"BTCUSDT": 1.0}
        return {}

    if strategy_id == "Q10_C2_BREADTH_MOM30_EWPIT":
        if breadth_mom30 >= 0.50:
            return {s: 1.0 / len(pit) for s in pit}
        return {}

    if strategy_id == "Q10_C3_BREADTH_REGIME_ALLOC":
        alloc = min(1.0, max(0.0, breadth_ema50))
        if alloc <= 0.0:
            return {}
        w = alloc / len(pit)
        return {s: w for s in pit}

    if strategy_id == "Q10_D1_DIV_TSMOM_30D_EWPIT":
        pos = list(r30[r30 > 0.0].index)
        if not pos:
            return {}
        w = 1.0 / len(pit)
        return {s: w for s in pos}

    if strategy_id == "Q10_D2_DIV_TSMOM_60D_INVVOL":
        pos = r60[r60 > 0.0].index.intersection(v30[v30 > 1e-6].index)
        if len(pos) == 0:
            return {}
        scale = len(pos) / len(pit)
        inv_v = 1.0 / v30[pos]
        inv_v = (inv_v / inv_v.sum()) * scale
        return {s: float(inv_v[s]) for s in pos}

    if strategy_id == "Q10_E1_DUAL_MOM_30D_TOP20":
        if breadth_ema50 < 0.40 or r30.empty:
            return {}
        k = max(1, int(math.ceil(0.20 * len(pit))))
        top = [s for s in r30.sort_values(ascending=False).index[:k] if float(r30[s]) > 0.0]
        return {s: 1.0 / k for s in top}

    if strategy_id == "Q10_E2_DUAL_MOM_90D_TOP25":
        if r90.empty:
            return {}
        k = max(1, int(math.ceil(0.25 * len(pit))))
        top = [s for s in r90.sort_values(ascending=False).index[:k] if float(r90[s]) > 0.0]
        return {s: 1.0 / k for s in top}

    raise ValueError(f"Unknown strategy_id: {strategy_id}")


def verify_q10_prefix_invariance(
    close_df: pd.DataFrame,
    qvol_df: pd.DataFrame,
    active_df: pd.DataFrame,
    cutoff_idx: int = 400,
) -> Dict[str, Any]:
    """Verify mutating future bars > cutoff_idx leaves PIT membership and weights up to cutoff_idx identical."""
    feats1 = _precompute_daily_features(close_df)
    c_mut = close_df.copy()
    q_mut = qvol_df.copy()
    c_mut.iloc[cutoff_idx + 1 :] = c_mut.iloc[cutoff_idx + 1 :] * 1.85 + 3.0
    q_mut.iloc[cutoff_idx + 1 :] = q_mut.iloc[cutoff_idx + 1 :] * 3.5 + 1000.0
    feats2 = _precompute_daily_features(c_mut)

    leaked: List[str] = []
    pit1 = get_pit_members(cutoff_idx, 30, qvol_df, active_df)
    pit2 = get_pit_members(cutoff_idx, 30, q_mut, active_df)
    if pit1 != pit2:
        leaked.append("PIT_MEMBERSHIP")

    for spec in Q10_STRATEGIES_SPEC:
        sid = spec["strategy_id"]
        w1 = compute_strategy_weights_at_date(sid, cutoff_idx, 30, close_df, qvol_df, active_df, feats1)
        w2 = compute_strategy_weights_at_date(sid, cutoff_idx, 30, c_mut, q_mut, active_df, feats2)
        if w1.keys() != w2.keys() or not all(abs(w1[k] - w2[k]) <= 1e-12 for k in w1):
            leaked.append(sid)

    return {"checked_strategies": len(Q10_STRATEGIES_SPEC), "leaked": leaked, "all_causal": len(leaked) == 0}


def simulate_pit_portfolio(
    strategy_id: str,
    n_top: int,
    cadence: str,
    start_idx: int,
    end_idx: int,
    close_df: pd.DataFrame,
    open_df: pd.DataFrame,
    qvol_df: pd.DataFrame,
    active_df: pd.DataFrame,
    feats: Dict[str, pd.DataFrame],
    one_way_cost: float,
    *,
    bench_daily_rets: Optional[pd.Series] = None,
) -> Dict[str, Any]:
    """
    Simulate Spot long-only portfolio with 1-day open[t+1] execution lag, drifted weight turnover,
    and 5% forced-exit haircut if a held asset delists.
    """
    dates = close_df.index
    rebal_set = set()
    prev_ym = None
    for idx in range(start_idx, end_idx):
        dt = dates[idx]
        if cadence == "W" and dt.weekday() == 0:
            rebal_set.add(idx)
        elif cadence == "M":
            ym = (dt.year, dt.month)
            if ym != prev_ym:
                rebal_set.add(idx)
                prev_ym = ym
    # Always initialize on start_idx
    rebal_set.add(start_idx)

    rng = np.random.default_rng(42)
    eq = float(CAPITAL_INITIAL_USDT)
    eq_vals = [eq]
    eq_dates = [dates[start_idx]]
    cur_weights: Dict[str, float] = {}
    pending_target: Optional[Dict[str, float]] = None
    total_turnover = 0.0
    delisting_events = 0
    exposures: List[float] = []

    for idx in range(start_idx + 1, end_idx + 1):
        # 1) Close[idx-1] -> Open[idx] overnight mark-to-market on existing weights, plus delisting check
        delisted_today = []
        overnight_ret = 0.0
        new_drifted: Dict[str, float] = {}
        for sym, w in cur_weights.items():
            if w <= 0.0:
                continue
            if not bool(active_df.iloc[idx][sym]) or pd.isna(open_df.iloc[idx][sym]) or pd.isna(close_df.iloc[idx - 1][sym]):
                overnight_ret -= w * DELISTING_HAIRCUT
                delisted_today.append(sym)
                delisting_events += 1
            else:
                r_on = float(open_df.iloc[idx][sym]) / float(close_df.iloc[idx - 1][sym]) - 1.0
                overnight_ret += w * r_on
                new_drifted[sym] = w * (1.0 + r_on)

        norm_on = 1.0 + overnight_ret
        if norm_on > 1e-12:
            cur_weights = {s: v / norm_on for s, v in new_drifted.items()}
        else:
            cur_weights = {}
        eq *= max(1e-9, norm_on)

        # 2) Execute pending target weights (computed at close[idx-1]) at open[idx]
        if pending_target is not None:
            all_syms = set(cur_weights) | set(pending_target)
            t_over = sum(abs(pending_target.get(s, 0.0) - cur_weights.get(s, 0.0)) for s in all_syms)
            total_turnover += t_over
            eq *= max(1e-9, 1.0 - t_over * one_way_cost)
            cur_weights = {s: w for s, w in pending_target.items() if w > 0.0}
            pending_target = None

        # 3) Open[idx] -> Close[idx] intraday mark-to-market
        intraday_ret = 0.0
        end_weights: Dict[str, float] = {}
        for sym, w in cur_weights.items():
            if not bool(active_df.iloc[idx][sym]) or pd.isna(close_df.iloc[idx][sym]) or pd.isna(open_df.iloc[idx][sym]):
                intraday_ret -= w * DELISTING_HAIRCUT
                delisting_events += 1
            else:
                r_in = float(close_df.iloc[idx][sym]) / float(open_df.iloc[idx][sym]) - 1.0
                intraday_ret += w * r_in
                end_weights[sym] = w * (1.0 + r_in)

        norm_in = 1.0 + intraday_ret
        if norm_in > 1e-12:
            cur_weights = {s: v / norm_in for s, v in end_weights.items()}
        else:
            cur_weights = {}
        eq *= max(1e-9, norm_in)

        exposures.append(float(sum(cur_weights.values())))
        eq_vals.append(eq)
        eq_dates.append(dates[idx])

        # 4) If idx is a rebalance decision date (at close[idx]), compute target for open[idx+1]
        if idx in rebal_set and idx < end_idx:
            pending_target = compute_strategy_weights_at_date(
                strategy_id, idx, n_top, close_df, qvol_df, active_df, feats, rng=rng
            )

    eq_ser = pd.Series(eq_vals, index=pd.DatetimeIndex(eq_dates), dtype="float64")
    years = max((eq_ser.index[-1] - eq_ser.index[0]).total_seconds() / (365.0 * 86400.0), 1.0 / 365.0)
    net_ret_pct = (eq_ser.iloc[-1] / float(CAPITAL_INITIAL_USDT) - 1.0) * 100.0
    avg_exp = float(np.mean(exposures)) if exposures else 0.0

    suite = compute_performance_suite(
        {
            "equity_curve": eq_ser,
            "init_capital": float(CAPITAL_INITIAL_USDT),
            "final_equity": float(eq_ser.iloc[-1]),
            "years_span": years,
            "net_return_pct": net_ret_pct,
            "avg_exposure": avg_exp,
        },
        n_boot=250,
    )

    daily_r = eq_ser.pct_change().dropna()
    nw_raw = newey_west_tstat(daily_r.to_numpy(dtype=np.float64), max_lag=7)
    p_one_sided_raw = float(scipy_stats.t.sf(nw_raw["t_stat"], df=max(1.0, nw_raw["n_eff"] - 1.0)))

    p_one_sided_excess = 1.0
    hac_t_excess = 0.0
    excess_sharpe_vs_bench = 0.0
    if bench_daily_rets is not None:
        aligned = pd.concat([daily_r.rename("s"), bench_daily_rets.rename("b")], axis=1).dropna()
        if len(aligned) >= 15:
            diff_r = aligned["s"] - aligned["b"]
            nw_ex = newey_west_tstat(diff_r.to_numpy(dtype=np.float64), max_lag=7)
            hac_t_excess = float(nw_ex["t_stat"])
            p_one_sided_excess = float(scipy_stats.t.sf(hac_t_excess, df=max(1.0, nw_ex["n_eff"] - 1.0)))
            b_sh = (
                float((aligned["b"].mean() / aligned["b"].std(ddof=1)) * math.sqrt(365.0))
                if aligned["b"].std(ddof=1) > 1e-12
                else 0.0
            )
            excess_sharpe_vs_bench = float(suite["sharpe"]) - b_sh

    return {
        "net_return_pct": round(net_ret_pct, 3),
        "cagr_pct": round(float(suite["cagr_pct"]), 3),
        "sharpe": round(float(suite["sharpe"]), 4),
        "sharpe_ci95": [round(float(suite["sharpe_ci_low"]), 4), round(float(suite["sharpe_ci_high"]), 4)],
        "sortino": round(float(suite["sortino"]), 4),
        "calmar": round(float(suite["calmar"]), 4),
        "max_drawdown_pct": round(float(suite["max_drawdown_pct"]), 3),
        "avg_exposure": round(avg_exp, 4),
        "return_per_exposure": round(float(suite["return_per_unit_exposure_pct"]), 3),
        "annualized_turnover": round(total_turnover / years, 3),
        "delisting_exits_triggered": delisting_events,
        "n_eff": round(float(nw_raw["n_eff"]), 1),
        "hac_t_raw": round(float(nw_raw["t_stat"]), 4),
        "p_one_sided_raw": round(p_one_sided_raw, 6),
        "hac_t_excess_vs_ew_pit": round(hac_t_excess, 4),
        "p_one_sided_excess_vs_ew_pit": round(p_one_sided_excess, 6),
        "excess_sharpe_vs_ew_pit": round(excess_sharpe_vs_bench, 4),
        "_daily_rets": daily_r,
        "_equity_ser": eq_ser,
    }


def run_event_studies(
    close_df: pd.DataFrame,
    qvol_df: pd.DataFrame,
    active_df: pd.DataFrame,
    feats: Dict[str, pd.DataFrame],
    dev_start_idx: int,
    dev_end_idx: int,
    val_start_idx: int,
    val_end_idx: int,
) -> Dict[str, Any]:
    """Run causal cross-sectional momentum IC & Breadth conditional return Event Studies."""
    cs_ic_summary: Dict[str, Any] = {}
    for n_top in UNIVERSE_SIZES:
        cs_ic_summary[f"N{n_top}"] = {}
        for split_name, s_i, e_i in (("dev", dev_start_idx, dev_end_idx), ("val", val_start_idx, val_end_idx)):
            ic_30_7d, ic_90v_30d = [], []
            for idx in range(s_i, e_i - 30, 7):  # Weekly non-overlapping sampling
                pit = get_pit_members(idx, n_top, qvol_df, active_df)
                if len(pit) < 8:
                    continue
                f30 = feats["ret_30d"].iloc[idx][pit]
                f90v = feats["mom_90_voladj"].iloc[idx][pit]
                y7 = close_df.iloc[idx + 7][pit] / close_df.iloc[idx + 1][pit] - 1.0
                y30 = close_df.iloc[idx + 30][pit] / close_df.iloc[idx + 1][pit] - 1.0
                p1 = pd.concat([f30.rename("f"), y7.rename("y")], axis=1).dropna()
                p2 = pd.concat([f90v.rename("f"), y30.rename("y")], axis=1).dropna()
                if len(p1) >= 8:
                    ic_30_7d.append(float(scipy_stats.spearmanr(p1["f"], p1["y"]).statistic))
                if len(p2) >= 8:
                    ic_90v_30d.append(float(scipy_stats.spearmanr(p2["f"], p2["y"]).statistic))
            cs_ic_summary[f"N{n_top}"][split_name] = {
                "mean_cs_ic_30d_vs_7d": round(float(np.nanmean(ic_30_7d)), 4) if ic_30_7d else 0.0,
                "mean_cs_ic_90dvol_vs_30d": round(float(np.nanmean(ic_90v_30d)), 4) if ic_90v_30d else 0.0,
                "rebalances_sampled": len(ic_30_7d),
            }

    # Market Breadth (% > EMA50 on PIT N=30) conditional forward 7d/30d BTC return
    breadth_summary: Dict[str, Any] = {}
    for split_name, s_i, e_i in (("dev", dev_start_idx, dev_end_idx), ("val", val_start_idx, val_end_idx)):
        high_b_7d, low_b_7d, high_b_30d, low_b_30d = [], [], [], []
        for idx in range(s_i, e_i - 30, 7):
            pit = get_pit_members(idx, 30, qvol_df, active_df)
            if not pit or "BTCUSDT" not in close_df.columns:
                continue
            b = float(((close_df.iloc[idx][pit] > feats["ema50"].iloc[idx][pit]) & feats["ema50"].iloc[idx][pit].notna()).mean())
            r7 = float(close_df.iloc[idx + 7]["BTCUSDT"] / close_df.iloc[idx + 1]["BTCUSDT"] - 1.0)
            r30 = float(close_df.iloc[idx + 30]["BTCUSDT"] / close_df.iloc[idx + 1]["BTCUSDT"] - 1.0)
            if b >= 0.50:
                high_b_7d.append(r7 * 100.0)
                high_b_30d.append(r30 * 100.0)
            else:
                low_b_7d.append(r7 * 100.0)
                low_b_30d.append(r30 * 100.0)
        breadth_summary[split_name] = {
            "breadth_ge_50pct_mean_btc_7d_pct": round(float(np.mean(high_b_7d)), 3) if high_b_7d else 0.0,
            "breadth_lt_50pct_mean_btc_7d_pct": round(float(np.mean(low_b_7d)), 3) if low_b_7d else 0.0,
            "breadth_ge_50pct_mean_btc_30d_pct": round(float(np.mean(high_b_30d)), 3) if high_b_30d else 0.0,
            "breadth_lt_50pct_mean_btc_30d_pct": round(float(np.mean(low_b_30d)), 3) if low_b_30d else 0.0,
            "n_high_weeks": len(high_b_7d),
            "n_low_weeks": len(low_b_7d),
        }

    return {"cross_sectional_ic": cs_ic_summary, "market_breadth_btc_forward": breadth_summary}


def _compute_riskfolio_hrp_diagnostic(close_df: pd.DataFrame, qvol_df: pd.DataFrame, active_df: pd.DataFrame, dev_end_idx: int) -> Dict[str, Any]:
    """Use Riskfolio-Lib HRP on PIT N=15 Dev returns to verify concentration vs equal weight."""
    pit15 = get_pit_members(dev_end_idx, 15, qvol_df, active_df)
    rets = close_df[pit15].iloc[max(0, dev_end_idx - 365) : dev_end_idx + 1].pct_change().dropna(axis=0, how="all").dropna(axis=1)
    if rets.shape[1] < 5 or rets.shape[0] < 60:
        return {"available": False}
    port = rp.HCPortfolio(returns=rets)
    w_hrp = port.optimization(model="HRP", codependence="pearson", rm="MV", linkage="single")
    w_arr = w_hrp["weights"].to_numpy(dtype=np.float64)
    hhi_hrp = float(np.sum(w_arr**2))
    hhi_ew = 1.0 / len(w_arr)
    return {
        "available": True,
        "assets_used": int(len(w_arr)),
        "hrp_herfindahl_index": round(hhi_hrp, 4),
        "equal_weight_hhi": round(hhi_ew, 4),
        "max_hrp_weight": round(float(np.max(w_arr)), 4),
        "min_hrp_weight": round(float(np.min(w_arr)), 4),
    }


def _cross_check_vbt_btc_breadth(close_df: pd.DataFrame, open_df: pd.DataFrame, qvol_df: pd.DataFrame, active_df: pd.DataFrame, feats: Dict[str, pd.DataFrame], val_start_idx: int, val_end_idx: int) -> Dict[str, Any]:
    """Cross-verify single-asset Q10_C1_BREADTH_EMA50_BTC (N=30, W) using VectorBT Portfolio.from_orders."""
    dates = close_df.index
    sig = pd.Series(0.0, index=dates)
    cur_sig = 0.0
    for idx in range(val_start_idx, val_end_idx + 1):
        if dates[idx].weekday() == 0 or idx == val_start_idx:
            w = compute_strategy_weights_at_date("Q10_C1_BREADTH_EMA50_BTC", idx, 30, close_df, qvol_df, active_df, feats)
            cur_sig = float(w.get("BTCUSDT", 0.0))
        sig.iloc[idx] = cur_sig
    sub_idx = dates[val_start_idx : val_end_idx + 1]
    target_pct = sig.iloc[val_start_idx : val_end_idx + 1].shift(1).fillna(0.0)
    opens = open_df["BTCUSDT"].iloc[val_start_idx : val_end_idx + 1]
    closes = close_df["BTCUSDT"].iloc[val_start_idx : val_end_idx + 1]
    pf = vbt.Portfolio.from_orders(
        close=closes, size=target_pct, size_type="targetpercent", price=opens, val_price=opens,
        init_cash=float(CAPITAL_INITIAL_USDT), fees=float(SPOT_ONE_WAY_COST_1X), freq="1D",
    )
    eq = pf.value()
    return {
        "strategy": "Q10_C1_BREADTH_EMA50_BTC_N30_W_VAL",
        "vbt_net_return_pct": round((float(eq.iloc[-1]) / float(CAPITAL_INITIAL_USDT) - 1.0) * 100.0, 3),
        "vbt_trades": int(pf.trades.count()),
        "_vbt_eq": eq,
    }


def run_q10_research() -> Dict[str, Any]:
    """Execute complete Phase 8 Q10 Broad-Universe Momentum & Breadth research pipeline."""
    close_df, open_df, qvol_df, active_df, _ = build_pit_universe_panels()
    feats = _precompute_daily_features(close_df)
    causality = verify_q10_prefix_invariance(close_df, qvol_df, active_df, cutoff_idx=400)

    idx_dates = close_df.index
    dev_start_idx = int(idx_dates.searchsorted(pd.Timestamp(DEV_START_UTC)))
    dev_end_idx = int(idx_dates.searchsorted(pd.Timestamp(DEV_END_UTC), side="right")) - 1
    val_start_idx = int(idx_dates.searchsorted(pd.Timestamp(VAL_START_UTC)))
    val_end_idx = int(idx_dates.searchsorted(pd.Timestamp(VAL_END_UTC), side="right")) - 1

    event_studies = run_event_studies(close_df, qvol_df, active_df, feats, dev_start_idx, dev_end_idx, val_start_idx, val_end_idx)

    # Precompute PIT members cache vectorized once using trailing 30d qvol and cumulative active counts
    qvol_roll30 = qvol_df.rolling(30, min_periods=1).mean()
    hist_counts_all = active_df.cumsum()
    pit_cache: Dict[Tuple[int, int], List[str]] = {}
    rebal_dates_cache: Dict[Tuple[int, int, str], set] = {}
    dates_idx = close_df.index

    def _get_pit_fast(r_idx: int, n_top: int) -> List[str]:
        key = (r_idx, n_top)
        if key not in pit_cache:
            if r_idx < 59:
                pit_cache[key] = []
            else:
                elig = active_df.iloc[r_idx] & (hist_counts_all.iloc[r_idx] >= 60)
                if not elig.any():
                    pit_cache[key] = []
                else:
                    pit_cache[key] = list(qvol_roll30.iloc[r_idx][elig].sort_values(ascending=False).index[:n_top])
        return pit_cache[key]

    def _get_rebal_set(s_i: int, e_i: int, cad: str) -> set:
        key = (s_i, e_i, cad)
        if key not in rebal_dates_cache:
            rset = {s_i}
            prev_ym = None
            for ii in range(s_i, e_i):
                dt = dates_idx[ii]
                if cad == "W" and dt.weekday() == 0:
                    rset.add(ii)
                elif cad == "M":
                    ym = (dt.year, dt.month)
                    if ym != prev_ym:
                        rset.add(ii)
                        prev_ym = ym
            rebal_dates_cache[key] = rset
        return rebal_dates_cache[key]

    sym_to_col = {s: j for j, s in enumerate(close_df.columns)}
    close_np = close_df.to_numpy(dtype=np.float64)
    open_np = open_df.to_numpy(dtype=np.float64)
    active_np = active_df.to_numpy(dtype=bool)

    def _fast_sim(
        sid: str,
        n_top: int,
        cad: str,
        s_i: int,
        e_i: int,
        cost_mults: Tuple[float, ...],
        bench_daily_rets: Optional[pd.Series] = None,
    ) -> Dict[float, Dict[str, Any]]:
        rset = _get_rebal_set(s_i, e_i, cad)
        rng_l = np.random.default_rng(42)
        targets_by_idx: Dict[int, Dict[int, float]] = {}
        for r_idx in rset:
            if r_idx < e_i:
                pit_list = _get_pit_fast(r_idx, n_top)
                w_dict = compute_strategy_weights_at_date(
                    sid, r_idx, n_top, close_df, qvol_df, active_df, feats, rng=rng_l, pit=pit_list
                )
                targets_by_idx[r_idx] = {sym_to_col[k]: float(v) for k, v in w_dict.items() if v > 0.0 and k in sym_to_col}

        out_by_mult: Dict[float, Dict[str, Any]] = {}
        for cm in cost_mults:
            one_way = SPOT_ONE_WAY_COST_1X * cm
            eq = float(CAPITAL_INITIAL_USDT)
            eq_vals = [eq]
            cur_w: Dict[int, float] = {}
            pending: Optional[Dict[int, float]] = None
            tot_turn = 0.0
            delist_ev = 0
            exps: List[float] = []

            for ii in range(s_i + 1, e_i + 1):
                on_ret = 0.0
                new_drifted: Dict[int, float] = {}
                for c_j, w in cur_w.items():
                    if (not active_np[ii, c_j]) or np.isnan(open_np[ii, c_j]) or np.isnan(close_np[ii - 1, c_j]):
                        on_ret -= w * DELISTING_HAIRCUT
                        delist_ev += 1
                    else:
                        r_on = open_np[ii, c_j] / close_np[ii - 1, c_j] - 1.0
                        on_ret += w * r_on
                        new_drifted[c_j] = w * (1.0 + r_on)
                norm_on = 1.0 + on_ret
                cur_w = {c_j: v / norm_on for c_j, v in new_drifted.items()} if norm_on > 1e-12 else {}
                eq *= max(1e-9, norm_on)

                if pending is not None:
                    t_over = sum(abs(pending.get(c_j, 0.0) - cur_w.get(c_j, 0.0)) for c_j in (set(cur_w) | set(pending)))
                    tot_turn += t_over
                    eq *= max(1e-9, 1.0 - t_over * one_way)
                    cur_w = dict(pending)
                    pending = None

                in_ret = 0.0
                end_w: Dict[int, float] = {}
                for c_j, w in cur_w.items():
                    if (not active_np[ii, c_j]) or np.isnan(close_np[ii, c_j]) or np.isnan(open_np[ii, c_j]):
                        in_ret -= w * DELISTING_HAIRCUT
                        delist_ev += 1
                    else:
                        r_in = close_np[ii, c_j] / open_np[ii, c_j] - 1.0
                        in_ret += w * r_in
                        end_w[c_j] = w * (1.0 + r_in)
                norm_in = 1.0 + in_ret
                cur_w = {c_j: v / norm_in for c_j, v in end_w.items()} if norm_in > 1e-12 else {}
                eq *= max(1e-9, norm_in)
                exps.append(float(sum(cur_w.values())))
                eq_vals.append(eq)
                if ii in targets_by_idx:
                    pending = targets_by_idx[ii]

            eq_ser = pd.Series(eq_vals, index=pd.DatetimeIndex(dates_idx[s_i : e_i + 1]), dtype="float64")
            years = max((eq_ser.index[-1] - eq_ser.index[0]).total_seconds() / (365.0 * 86400.0), 1.0 / 365.0)
            net_ret_pct = (eq_ser.iloc[-1] / float(CAPITAL_INITIAL_USDT) - 1.0) * 100.0
            avg_exp = float(np.mean(exps)) if exps else 0.0
            suite = compute_performance_suite(
                {
                    "equity_curve": eq_ser,
                    "init_capital": float(CAPITAL_INITIAL_USDT),
                    "final_equity": float(eq_ser.iloc[-1]),
                    "years_span": years,
                    "net_return_pct": net_ret_pct,
                    "avg_exposure": avg_exp,
                },
                n_boot=120 if cm == 1.0 else 20,
            )
            daily_r = eq_ser.pct_change().dropna()
            nw_raw = newey_west_tstat(daily_r.to_numpy(dtype=np.float64), max_lag=7)
            p_raw = float(scipy_stats.t.sf(nw_raw["t_stat"], df=max(1.0, nw_raw["n_eff"] - 1.0)))
            p_ex, t_ex, ex_sh = 1.0, 0.0, 0.0
            if bench_daily_rets is not None:
                aligned = pd.concat([daily_r.rename("s"), bench_daily_rets.rename("b")], axis=1).dropna()
                if len(aligned) >= 15:
                    diff_r = aligned["s"] - aligned["b"]
                    nw_ex = newey_west_tstat(diff_r.to_numpy(dtype=np.float64), max_lag=7)
                    t_ex = float(nw_ex["t_stat"])
                    p_ex = float(scipy_stats.t.sf(t_ex, df=max(1.0, nw_ex["n_eff"] - 1.0)))
                    b_sh = float((aligned["b"].mean() / aligned["b"].std(ddof=1)) * math.sqrt(365.0)) if aligned["b"].std(ddof=1) > 1e-12 else 0.0
                    ex_sh = float(suite["sharpe"]) - b_sh

            out_by_mult[cm] = {
                "net_return_pct": round(net_ret_pct, 3),
                "cagr_pct": round(float(suite["cagr_pct"]), 3),
                "sharpe": round(float(suite["sharpe"]), 4),
                "sharpe_ci95": [round(float(suite["sharpe_ci_low"]), 4), round(float(suite["sharpe_ci_high"]), 4)],
                "sortino": round(float(suite["sortino"]), 4),
                "calmar": round(float(suite["calmar"]), 4),
                "max_drawdown_pct": round(float(suite["max_drawdown_pct"]), 3),
                "avg_exposure": round(avg_exp, 4),
                "return_per_exposure": round(float(suite["return_per_unit_exposure_pct"]), 3),
                "annualized_turnover": round(tot_turn / years, 3),
                "delisting_exits_triggered": delist_ev,
                "n_eff": round(float(nw_raw["n_eff"]), 1),
                "hac_t_raw": round(float(nw_raw["t_stat"]), 4),
                "p_one_sided_raw": round(p_raw, 6),
                "hac_t_excess_vs_ew_pit": round(t_ex, 4),
                "p_one_sided_excess_vs_ew_pit": round(p_ex, 6),
                "excess_sharpe_vs_ew_pit": round(ex_sh, 4),
                "_daily_rets": daily_r,
                "_equity_ser": eq_ser,
            }
        return out_by_mult

    # Pre-run matched controls across (N, cadence) and BTC B&H / EMA50 / Random using _fast_sim
    controls: Dict[str, Any] = {}
    ew_daily_cache: Dict[Tuple[str, int, str], pd.Series] = {}

    for split_name, s_i, e_i in (("dev", dev_start_idx, dev_end_idx), ("val", val_start_idx, val_end_idx)):
        btc_bh = _fast_sim("CTRL_BTC_BH", 15, "M", s_i, e_i, (1.0,))[1.0]
        btc_ema = _fast_sim("CTRL_BTC_EMA50", 15, "W", s_i, e_i, (1.0,))[1.0]
        rand_ctrl = _fast_sim("CTRL_RANDOM_TOP20", 30, "W", s_i, e_i, (1.0,))[1.0]
        for d in (btc_bh, btc_ema, rand_ctrl):
            d.pop("_daily_rets", None)
            d.pop("_equity_ser", None)
        controls[f"CTRL_BTC_BH_{split_name}"] = btc_bh
        controls[f"CTRL_BTC_EMA50_{split_name}"] = btc_ema
        controls[f"CTRL_RANDOM_TOP20_{split_name}"] = rand_ctrl

        for n_top in UNIVERSE_SIZES:
            for cad in REBALANCE_CADENCES:
                ew_res = _fast_sim("CTRL_EW_PIT", n_top, cad, s_i, e_i, (1.0,))[1.0]
                ew_daily_cache[(split_name, n_top, cad)] = ew_res.pop("_daily_rets")
                ew_res.pop("_equity_ser", None)
                controls[f"CTRL_EW_PIT_N{n_top}_{cad}_{split_name}"] = ew_res

    # Evaluate all 66 active hypotheses across 1.0x, 1.5x, 2.0x cost stress
    active_results: List[Dict[str, Any]] = []
    val_p_raw: List[float] = []
    val_p_excess: List[float] = []
    c1_n30_w_val_eq: Optional[pd.Series] = None

    for spec in Q10_STRATEGIES_SPEC:
        sid = spec["strategy_id"]
        for n_top in UNIVERSE_SIZES:
            for cad in REBALANCE_CADENCES:
                hid = f"H_P8_{sid}_N{n_top}_{cad}"
                dev_1x = _fast_sim(sid, n_top, cad, dev_start_idx, dev_end_idx, (1.0,), bench_daily_rets=ew_daily_cache[("dev", n_top, cad)])[1.0]
                dev_1x.pop("_daily_rets", None)
                dev_1x.pop("_equity_ser", None)

                val_all = _fast_sim(sid, n_top, cad, val_start_idx, val_end_idx, COST_STRESS_MULTIPLIERS, bench_daily_rets=ew_daily_cache[("val", n_top, cad)])
                val_1x, val_1_5x, val_2x = val_all[1.0], val_all[1.5], val_all[2.0]
                val_eq = val_1x.pop("_equity_ser")
                val_1x.pop("_daily_rets", None)
                val_1_5x.pop("_daily_rets", None)
                val_1_5x.pop("_equity_ser", None)
                val_2x.pop("_daily_rets", None)
                val_2x.pop("_equity_ser", None)
                if sid == "Q10_C1_BREADTH_EMA50_BTC" and n_top == 30 and cad == "W":
                    c1_n30_w_val_eq = val_eq

                val_p_raw.append(float(val_1x["p_one_sided_raw"]))
                val_p_excess.append(float(val_1x["p_one_sided_excess_vs_ew_pit"]))

                active_results.append(
                    {
                        "hypothesis_id": hid,
                        "strategy_id": sid,
                        "family": spec["family"],
                        "universe_size": n_top,
                        "rebalance": cad,
                        "dev_1x": dev_1x,
                        "val_1x": val_1x,
                        "val_1_5x": val_1_5x,
                        "val_2x": val_2x,
                    }
                )

    if len(active_results) != 66:
        raise AssertionError(f"Expected 66 active Q10 hypotheses, got {len(active_results)}")

    # Coherent Q10-family multiplicity control (m = 66)
    q_bh_raw = benjamini_hochberg(val_p_raw)
    q_by_raw = benjamini_yekutieli(val_p_raw)
    p_holm_raw = holm_bonferroni(val_p_raw)
    q_bh_ex = benjamini_hochberg(val_p_excess)
    q_by_ex = benjamini_yekutieli(val_p_excess)

    btc_val_sharpe = float(controls["CTRL_BTC_BH_val"]["sharpe"])
    qualified_candidates: List[str] = []

    for r, qbh_r, qby_r, ph_r, qbh_e, qby_e in zip(
        active_results, q_bh_raw, q_by_raw, p_holm_raw, q_bh_ex, q_by_ex
    ):
        r["val_1x"]["q_bh_raw_66"] = round(float(qbh_r), 6)
        r["val_1x"]["q_by_raw_66"] = round(float(qby_r), 6)
        r["val_1x"]["p_holm_raw_66"] = round(float(ph_r), 6)
        r["val_1x"]["q_bh_excess_66"] = round(float(qbh_e), 6)
        r["val_1x"]["q_by_excess_66"] = round(float(qby_e), 6)
        r["val_1x"]["excess_sharpe_vs_btc_bh"] = round(float(r["val_1x"]["sharpe"]) - btc_val_sharpe, 4)

        qualifies = (
            float(r["dev_1x"]["sharpe"]) >= PRE_REGISTERED_Q10_GATE["min_dev_sharpe_1x"]
            and float(r["val_1_5x"]["sharpe"]) >= PRE_REGISTERED_Q10_GATE["min_val_sharpe_1_5x"]
            and float(qby_e) <= PRE_REGISTERED_Q10_GATE["max_val_by_fdr_q"]
            and float(r["val_1x"]["excess_sharpe_vs_ew_pit"]) > PRE_REGISTERED_Q10_GATE["min_val_excess_sharpe_vs_ew_pit"]
            and float(r["val_1x"]["excess_sharpe_vs_btc_bh"]) > PRE_REGISTERED_Q10_GATE["min_val_excess_sharpe_vs_btc_bh"]
            and float(r["val_1x"]["max_drawdown_pct"]) >= PRE_REGISTERED_Q10_GATE["min_val_max_drawdown_pct"]
        )
        r["qualifies"] = bool(qualifies)
        if qualifies:
            qualified_candidates.append(r["hypothesis_id"])

    # Summaries by subfamily (Q10-A..Q10-E) and universe size (15, 30, 50)
    by_subfamily: Dict[str, Any] = {}
    for fam in ("Q10_A_CSMOM", "Q10_B_ROTATION", "Q10_C_BREADTH", "Q10_D_DIV_TSMOM", "Q10_E_DUAL_MOM"):
        sub = [r for r in active_results if r["family"] == fam]
        best = max(sub, key=lambda x: x["val_1_5x"]["sharpe"])
        by_subfamily[fam] = {
            "count": len(sub),
            "best_hypothesis_id": best["hypothesis_id"],
            "best_val_1_5x_sharpe": best["val_1_5x"]["sharpe"],
            "best_val_1x_cagr_pct": best["val_1x"]["cagr_pct"],
            "best_val_1x_max_dd_pct": best["val_1x"]["max_drawdown_pct"],
            "best_dev_1x_sharpe": best["dev_1x"]["sharpe"],
            "beat_ew_pit_count": sum(1 for r in sub if r["val_1x"]["excess_sharpe_vs_ew_pit"] > 0),
            "beat_btc_bh_count": sum(1 for r in sub if r["val_1x"]["excess_sharpe_vs_btc_bh"] > 0),
            "by_excess_q_le_0_10_count": sum(1 for r in sub if r["val_1x"]["q_by_excess_66"] <= 0.10),
        }

    by_universe: Dict[str, Any] = {}
    for n_top in UNIVERSE_SIZES:
        sub = [r for r in active_results if r["universe_size"] == n_top]
        by_universe[f"N{n_top}"] = {
            "count": len(sub),
            "median_val_1x_sharpe": round(float(np.median([r["val_1x"]["sharpe"] for r in sub])), 4),
            "max_val_1_5x_sharpe": round(float(max(r["val_1_5x"]["sharpe"] for r in sub)), 4),
            "beat_ew_pit_count": sum(1 for r in sub if r["val_1x"]["excess_sharpe_vs_ew_pit"] > 0),
            "beat_btc_bh_count": sum(1 for r in sub if r["val_1x"]["excess_sharpe_vs_btc_bh"] > 0),
        }

    # VectorBT cross-check & Riskfolio-Lib HRP diagnostic
    vbt_check = _cross_check_vbt_btc_breadth(close_df, open_df, qvol_df, active_df, feats, val_start_idx, val_end_idx)
    vbt_eq = vbt_check.pop("_vbt_eq")
    if c1_n30_w_val_eq is not None:
        aligned_v = pd.concat([c1_n30_w_val_eq.pct_change().rename("sim"), vbt_eq.pct_change().rename("vbt")], axis=1).dropna()
        vbt_check["daily_return_corr_vs_pit_sim"] = round(float(aligned_v["sim"].corr(aligned_v["vbt"])), 6) if len(aligned_v) > 5 else 0.0

    hrp_diag = _compute_riskfolio_hrp_diagnostic(close_df, qvol_df, active_df, dev_end_idx)
    top_10_val = sorted(active_results, key=lambda r: r["val_1_5x"]["sharpe"], reverse=True)[:10]

    overall_summary = {
        "active_hypotheses_tested": len(active_results),
        "val_beat_ew_pit_sharpe_count": sum(1 for r in active_results if r["val_1x"]["excess_sharpe_vs_ew_pit"] > 0),
        "val_beat_btc_bh_sharpe_count": sum(1 for r in active_results if r["val_1x"]["excess_sharpe_vs_btc_bh"] > 0),
        "val_raw_bh_q_le_0_10_count": sum(1 for r in active_results if r["val_1x"]["q_bh_raw_66"] <= 0.10),
        "val_raw_by_q_le_0_10_count": sum(1 for r in active_results if r["val_1x"]["q_by_raw_66"] <= 0.10),
        "val_excess_bh_q_le_0_10_count": sum(1 for r in active_results if r["val_1x"]["q_bh_excess_66"] <= 0.10),
        "val_excess_by_q_le_0_10_count": sum(1 for r in active_results if r["val_1x"]["q_by_excess_66"] <= 0.10),
        "qualified_candidates_count": len(qualified_candidates),
        "overall_classification": "ROBUST_CANDIDATE" if qualified_candidates else "EDGE_NOT_DEMONSTRATED",
    }

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "80ed05a",
        "splits": {
            "dev": f"{DEV_START_UTC[:10]}..{DEV_END_UTC[:10]}",
            "embargo_days": 30,
            "val_purged_embargoed": f"{VAL_START_UTC[:10]}..{VAL_END_UTC[:10]}",
            "holdout_sealed": ">= 2025-05-30 (UNTOUCHED)",
        },
        "pre_registered_gate": PRE_REGISTERED_Q10_GATE,
        "causality_prefix_invariance": causality,
        "event_studies": event_studies,
        "summary": overall_summary,
        "by_subfamily": by_subfamily,
        "by_universe_size": by_universe,
        "controls": controls,
        "vbt_cross_check": vbt_check,
        "riskfolio_hrp_diagnostic": hrp_diag,
        "top_10_val_by_1_5x_sharpe": top_10_val,
        "qualified_candidates": qualified_candidates,
        "nautilus_validations": [],
        "all_active_hypotheses": active_results,
    }
    (ARTIFACTS_DIR / "phase8_q10_research.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    res = run_q10_research()
    print("Q10 Summary:", json.dumps(res["summary"], indent=2))
    print("By Subfamily:", json.dumps(res["by_subfamily"], indent=2))
    print("By Universe:", json.dumps(res["by_universe_size"], indent=2))
