"""Statistical inference for overlapping returns, bootstrap CIs, BH-FDR, QuantStats metrics & classification."""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from research.quant_lab.catalog import HypothesisStatus
from tools.metrics import compute_monthly_return_metrics


def _clean_array(values: Iterable[float]) -> np.ndarray:
    arr = np.asarray(list(values), dtype=np.float64)
    return arr[np.isfinite(arr)]


def signed_bar_pnl(prev_pos: Any, pos: Any, gap: Any, intrabar: Any) -> Any:
    """Bar PnL when the position changes at the bar open.

    Prior exposure earns the previous-close-to-open gap, then current exposure earns
    the open-to-close move, compounded sequentially within the bar. Returned in
    position units (1x notional). Works for scalars and numpy arrays.
    """
    return (1.0 + prev_pos * gap) * (1.0 + pos * intrabar) - 1.0


def effective_sample_size(values: Iterable[float], max_lag: Optional[int] = None) -> float:
    """Compute Effective Sample Size N_eff accounting for serial autocorrelation."""
    x = _clean_array(values)
    n = len(x)
    if n < 5:
        return float(n)
    x_centered = x - np.mean(x)
    var = float(np.dot(x_centered, x_centered))
    if var <= 0.0:
        return float(n)

    if max_lag is None:
        max_lag = min(int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0))) + 4, max(1, n // 4))
    max_lag = max(1, min(int(max_lag), n - 2))

    acf_sum = 0.0
    for k in range(1, max_lag + 1):
        cov_k = float(np.dot(x_centered[k:], x_centered[:-k]))
        rho_k = cov_k / var
        weight = 1.0 - (k / (max_lag + 1.0))
        if rho_k > 0.0:
            acf_sum += weight * rho_k
    n_eff = n / max(1.0, 1.0 + 2.0 * acf_sum)
    return float(max(1.0, min(float(n), n_eff)))


def newey_west_tstat(values: Iterable[float], max_lag: Optional[int] = None) -> Dict[str, float]:
    """Newey-West HAC t-statistic and two-sided p-value for the mean (Bartlett kernel)."""
    x = _clean_array(values)
    n = len(x)
    if n < 5:
        return {"n": float(n), "n_eff": float(n), "mean": float(np.mean(x)) if n > 0 else 0.0, "t_stat": 0.0, "p_value": 1.0}

    mean_x = float(np.mean(x))
    e = x - mean_x
    if max_lag is None:
        max_lag = max(1, int(math.floor(4.0 * (n / 100.0) ** (2.0 / 9.0))))
    L = max(1, min(int(max_lag), n - 2))

    gamma0 = float(np.dot(e, e)) / n
    nw_var = gamma0
    for l in range(1, L + 1):
        w = 1.0 - (l / (L + 1.0))
        gamma_l = float(np.dot(e[l:], e[:-l])) / n
        nw_var += 2.0 * w * gamma_l

    nw_var = max(nw_var, 1e-18)
    se = math.sqrt(nw_var / n)
    t_stat = mean_x / se if se > 0 else 0.0
    n_eff = effective_sample_size(x, max_lag=L)
    df = max(1.0, n_eff - 1.0)
    p_val = float(2.0 * scipy_stats.t.sf(abs(t_stat), df=df))
    return {
        "n": float(n),
        "n_eff": float(n_eff),
        "mean": mean_x,
        "se_hac": se,
        "t_stat": float(t_stat),
        "p_value": p_val,
    }


def stationary_block_bootstrap(
    values: Iterable[float],
    stat_fn: Optional[Callable[[np.ndarray], float]] = None,
    n_boot: int = 400,
    mean_block_len: int = 10,
    seed: int = 42,
) -> Dict[str, float]:
    """Politis-Romano Stationary Block Bootstrap 95% confidence interval."""
    x = _clean_array(values)
    n = len(x)
    if n < 8:
        val = float(stat_fn(x) if stat_fn else (np.mean(x) if n > 0 else 0.0))
        return {"point": val, "ci_low": val, "ci_high": val}

    fn = stat_fn or (lambda a: float(np.mean(a)))
    point = float(fn(x))
    rng = np.random.default_rng(seed)
    p = 1.0 / max(1.0, float(mean_block_len))

    # Fast exact prefix-sum path when stat_fn is None (mean CI on large 1h arrays)
    x_wrap = np.concatenate([x, x])
    expected_blocks = max(4, int(math.ceil((n * p) * 2.0)) + 16)
    boot_stats = np.empty(n_boot, dtype=np.float64)
    if stat_fn is None:
        cs = np.empty(len(x_wrap) + 1, dtype=np.float64)
        cs[0] = 0.0
        np.cumsum(x_wrap, out=cs[1:])
        for b in range(n_boot):
            starts = rng.integers(0, n, size=expected_blocks)
            lengths = np.minimum(rng.geometric(p, size=expected_blocks), n)
            cum_len = np.cumsum(lengths)
            cut_idx = int(np.searchsorted(cum_len, n, side="left"))
            if cut_idx >= expected_blocks:
                # Rare fallback if geometric draws were shorter than n
                chunks = [x_wrap[s : s + l] for s, l in zip(starts, lengths)]
                total = int(cum_len[-1])
                while total < n:
                    s = int(rng.integers(0, n))
                    l = min(int(rng.geometric(p)), n)
                    chunks.append(x_wrap[s : s + l])
                    total += l
                sample = np.concatenate(chunks)[:n]
                boot_stats[b] = float(np.mean(sample))
            else:
                prev_tot = int(cum_len[cut_idx - 1]) if cut_idx > 0 else 0
                rem = n - prev_tot
                s_full = starts[:cut_idx]
                l_full = lengths[:cut_idx]
                s_last = starts[cut_idx]
                total_sum = float(np.sum(cs[s_full + l_full] - cs[s_full]) + (cs[s_last + rem] - cs[s_last]))
                boot_stats[b] = total_sum / n
    else:
        for b in range(n_boot):
            chunks = []
            total = 0
            while total < n:
                starts = rng.integers(0, n, size=expected_blocks)
                lengths = np.minimum(rng.geometric(p, size=expected_blocks), n)
                for s, l in zip(starts, lengths):
                    chunks.append(x_wrap[s : s + l])
                    total += int(l)
                    if total >= n:
                        break
            sample = np.concatenate(chunks)[:n]
            boot_stats[b] = float(fn(sample))

    valid = boot_stats[np.isfinite(boot_stats)]
    if len(valid) == 0:
        return {"point": point, "ci_low": point, "ci_high": point}
    return {
        "point": point,
        "ci_low": float(np.percentile(valid, 2.5)),
        "ci_high": float(np.percentile(valid, 97.5)),
    }


def benjamini_hochberg(p_values: List[float]) -> List[float]:
    """Compute Benjamini-Hochberg FDR adjusted q-values preserving input order."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda kv: kv[1])
    q_sorted = np.empty(m, dtype=np.float64)
    prev = 1.0
    for rank_rev in range(m - 1, -1, -1):
        rank = rank_rev + 1
        p = float(indexed[rank_rev][1])
        q = min(prev, (p * m) / rank)
        q_sorted[rank_rev] = min(1.0, max(0.0, q))
        prev = q_sorted[rank_rev]

    out = [1.0] * m
    for pos, (orig_idx, _) in enumerate(indexed):
        out[orig_idx] = float(q_sorted[pos])
    return out


def compute_daily_returns(equity_curve: pd.Series) -> pd.Series:
    """Resample an equity curve to daily UTC close-to-close returns."""
    if equity_curve.empty:
        return pd.Series(dtype="float64")
    daily_eq = equity_curve.resample("1D").last().dropna()
    if len(daily_eq) < 2:
        return pd.Series(dtype="float64")
    rets = daily_eq.pct_change().replace([np.inf, -np.inf], np.nan).dropna()
    return rets.astype("float64")


def compute_performance_suite(
    sim_res: Dict[str, Any],
    *,
    grid_daily_returns: Optional[pd.Series] = None,
    n_boot: int = 300,
    seed: int = 42,
) -> Dict[str, Any]:
    """Compute Section 15 performance & risk metrics from a simulation result."""
    eq: pd.Series = sim_res["equity_curve"]
    daily_rets = compute_daily_returns(eq)
    years = max(float(sim_res.get("years_span", 1.0)), 1.0 / 365.0)
    init_cap = float(sim_res["init_capital"])
    final_eq = float(sim_res["final_equity"])

    if final_eq > 0 and init_cap > 0:
        cagr_pct = ((final_eq / init_cap) ** (1.0 / years) - 1.0) * 100.0
    else:
        cagr_pct = -100.0

    arr_eq = eq.to_numpy(dtype=np.float64)
    peaks = np.maximum.accumulate(np.maximum(arr_eq, 1e-12))
    dd = (arr_eq - peaks) / peaks
    max_dd_pct = float(np.min(dd) * 100.0) if len(dd) > 0 else 0.0

    r = daily_rets.to_numpy(dtype=np.float64)
    if len(r) >= 5 and np.std(r) > 1e-12:
        ann_factor = math.sqrt(365.0)
        sharpe = float((np.mean(r) / np.std(r, ddof=1)) * ann_factor)
        downside = r[r < 0.0]
        down_std = float(np.sqrt(np.mean(downside ** 2))) if len(downside) > 0 else 0.0
        sortino = float((np.mean(r) / down_std) * ann_factor) if down_std > 1e-12 else 0.0
    else:
        sharpe = 0.0
        sortino = 0.0

    calmar = float(cagr_pct / abs(max_dd_pct)) if abs(max_dd_pct) > 1e-6 else 0.0
    avg_exp = float(sim_res.get("avg_exposure", 0.0))
    net_ret_pct = float(sim_res["net_return_pct"])
    ret_per_exposure = float(net_ret_pct / avg_exp) if avg_exp > 1e-6 else 0.0

    trade_pnls = np.asarray(sim_res.get("trade_pnls", []), dtype=np.float64)
    gross_wins = float(np.sum(trade_pnls[trade_pnls > 0])) if len(trade_pnls) > 0 else 0.0
    gross_losses = float(abs(np.sum(trade_pnls[trade_pnls < 0]))) if len(trade_pnls) > 0 else 0.0
    profit_factor = float(gross_wins / gross_losses) if gross_losses > 1e-9 else (99.0 if gross_wins > 0 else 0.0)

    # Inference on daily returns
    nw = newey_west_tstat(r, max_lag=7) if len(r) >= 10 else {"n": len(r), "n_eff": len(r), "t_stat": 0.0, "p_value": 1.0}
    sharpe_boot = stationary_block_bootstrap(
        r,
        stat_fn=lambda a: float((np.mean(a) / np.std(a, ddof=1)) * math.sqrt(365.0)) if np.std(a, ddof=1) > 1e-12 else 0.0,
        n_boot=n_boot,
        mean_block_len=14,
        seed=seed,
    )

    grid_corr: Optional[float] = None
    if grid_daily_returns is not None and not grid_daily_returns.empty and not daily_rets.empty:
        joined = pd.concat([daily_rets.rename("strat"), grid_daily_returns.rename("grid")], axis=1).dropna()
        if len(joined) >= 20 and joined["strat"].std() > 1e-12 and joined["grid"].std() > 1e-12:
            grid_corr = float(joined["strat"].corr(joined["grid"]))

    monthly = compute_monthly_return_metrics(daily_rets)

    return {
        "cagr_pct": round(cagr_pct, 4),
        "net_return_pct": round(net_ret_pct, 4),
        "sharpe": round(sharpe, 4),
        "sharpe_ci_low": round(sharpe_boot["ci_low"], 4),
        "sharpe_ci_high": round(sharpe_boot["ci_high"], 4),
        "sortino": round(sortino, 4),
        "calmar": round(calmar, 4),
        "max_drawdown_pct": round(max_dd_pct, 4),
        "annual_turnover": round(float(sim_res.get("annual_turnover", 0.0)), 4),
        "avg_exposure": round(avg_exp, 4),
        "annual_cost_drag_pct": round(float(sim_res.get("annual_cost_drag_pct", 0.0)), 4),
        "total_fees_slip_usdt": round(float(sim_res.get("total_fees_slip_usdt", 0.0)), 4),
        "total_funding_usdt": round(float(sim_res.get("total_funding_usdt", 0.0)), 4),
        "return_per_unit_exposure_pct": round(ret_per_exposure, 4),
        "long_pnl_usdt": round(float(sim_res.get("long_pnl_usdt", 0.0)), 4),
        "short_pnl_usdt": round(float(sim_res.get("short_pnl_usdt", 0.0)), 4),
        "trades": int(sim_res.get("trades", 0)),
        "win_rate_pct": round(float(sim_res.get("win_rate_pct", 0.0)), 2),
        "profit_factor": round(profit_factor, 4),
        "liquidated": bool(sim_res.get("liquidated", False)),
        "n_days": int(len(r)),
        "n_eff_days": round(float(nw["n_eff"]), 2),
        "hac_t_stat": round(float(nw["t_stat"]), 4),
        "p_value": round(float(nw["p_value"]), 6),
        "grid_expert_corr": round(grid_corr, 4) if grid_corr is not None else None,
        "monthly_return_pct": monthly["monthly_return_pct"],
        "compound_monthly_return_pct": monthly["compound_monthly_return_pct"],
        "median_monthly_return_pct": monthly["median_monthly_return_pct"],
        "monthly_returns_history": monthly["monthly_returns_history"],
        "best_month": monthly["best_month"],
        "worst_month": monthly["worst_month"],
        "profitable_months_pct": monthly["profitable_months_pct"],
        "return_last_30d_pct": monthly["return_last_30d_pct"],
        "months_count": monthly["months_count"],
        "profitable_months_count": monthly["profitable_months_count"],
    }


def classify_hypothesis(
    *,
    data_sufficient: bool,
    n_eff: float,
    net_return_pct: float,
    sharpe: float,
    sharpe_ci_low: float,
    q_fdr: float,
    beats_matched_random: bool = True,
    wf_positive_folds_ratio: float = 0.0,
    cost_breakeven_mult: float = 1.0,
    cross_engine_parity_ok: bool = False,
) -> str:
    """Apply Section 16 deterministic hypothesis classification."""
    if not data_sufficient:
        return HypothesisStatus.DATA_INSUFFICIENT.value
    if n_eff < 30.0:
        return HypothesisStatus.INCONCLUSIVE.value
    if net_return_pct <= 0.0 or sharpe <= 0.0:
        return HypothesisStatus.EDGE_NOT_DEMONSTRATED.value
    if q_fdr > 0.10 or not beats_matched_random:
        return HypothesisStatus.EDGE_NOT_DEMONSTRATED.value if sharpe < 0.5 else HypothesisStatus.INCONCLUSIVE.value
    if (
        sharpe >= 0.75
        and sharpe_ci_low > 0.0
        and wf_positive_folds_ratio >= 0.60
        and cost_breakeven_mult >= 1.5
        and cross_engine_parity_ok
    ):
        return HypothesisStatus.ROBUST_CANDIDATE.value
    if sharpe >= 0.35 and q_fdr <= 0.10:
        return HypothesisStatus.PROMISING_RESEARCH.value
    return HypothesisStatus.INCONCLUSIVE.value
