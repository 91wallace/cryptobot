"""Q03_CSMOM: Cross-Sectional Momentum across BTC/ETH/SOL/BNB (market-neutral relative ranking)."""

from __future__ import annotations

import json
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from research.quant_lab import ARTIFACTS_DIR, CAPITAL_INITIAL_USDT, UNIVERSE_ASSETS
from research.quant_lab.costs import align_funding_to_bars, get_cost_model
from research.quant_lab.data_manager import load_dataset, load_funding, split_dataframe
from research.quant_lab.registry import ExperimentRegistry
from research.quant_lab.stats import (
    benjamini_hochberg,
    classify_hypothesis,
    compute_daily_returns,
    newey_west_tstat,
    stationary_block_bootstrap,
)


def run_q03_research(
    registry: ExperimentRegistry,
    manifest: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute Wave 1 Q03_CSMOM across BTC/ETH/SOL/BNB on Dev+Val (70%)."""
    results: List[Dict[str, Any]] = []
    event_ic_rows: List[Dict[str, Any]] = []

    configs = [
        ("1d", 7, "daily"),
        ("1d", 14, "daily"),
        ("1d", 30, "daily"),
        ("1d", 90, "weekly"),
        ("1d", 30, "weekly"),
        ("4h", 42, "daily"),
        ("4h", 84, "daily"),
        ("4h", 180, "daily"),
    ]

    for tf, lookback, cadence in configs:
        closes_map: Dict[str, pd.Series] = {}
        opens_map: Dict[str, pd.Series] = {}
        fund_map: Dict[str, pd.DataFrame] = {}
        for asset in UNIVERSE_ASSETS:
            try:
                full_df = load_dataset("binanceusdm", "perp", asset, tf)
            except FileNotFoundError:
                continue
            dv = split_dataframe(full_df, "dev_val")
            idx = pd.DatetimeIndex(pd.to_datetime(dv["timestamp"], utc=True))
            closes_map[asset] = pd.Series(dv["close"].to_numpy(dtype=np.float64), index=idx)
            opens_map[asset] = pd.Series(dv["open"].to_numpy(dtype=np.float64), index=idx)
            fund_map[asset] = load_funding(asset)

        if len(closes_map) < 4:
            continue

        close_df = pd.DataFrame(closes_map).dropna()
        open_df = pd.DataFrame(opens_map).reindex(close_df.index).dropna()
        common_idx = close_df.index.intersection(open_df.index)
        close_df = close_df.loc[common_idx]
        open_df = open_df.loc[common_idx]
        if len(close_df) <= lookback + 40:
            continue

        mom_df = np.log(close_df / close_df.shift(lookback))
        fwd_open_to_close = np.log(close_df.shift(-6) / open_df.shift(-1))

        # Cross-sectional Rank IC Event Study
        ics: List[float] = []
        for ts in mom_df.index[lookback:-6]:
            m_row = mom_df.loc[ts].to_numpy()
            f_row = fwd_open_to_close.loc[ts].to_numpy()
            if np.all(np.isfinite(m_row)) and np.all(np.isfinite(f_row)):
                corr = scipy_stats.spearmanr(m_row, f_row).statistic
                if np.isfinite(corr):
                    ics.append(float(corr))
        if len(ics) >= 20:
            nw_ic = newey_west_tstat(ics, max_lag=6)
            event_ic_rows.append(
                {
                    "timeframe": tf,
                    "lookback": lookback,
                    "cadence": cadence,
                    "n_periods": len(ics),
                    "mean_rank_ic": round(float(np.mean(ics)), 4),
                    "hac_t_stat": round(float(nw_ic["t_stat"]), 3),
                    "p_value": round(float(nw_ic["p_value"]), 6),
                }
            )

        # Dollar-neutral Top-1 Long / Bottom-1 Short portfolio (+0.5 / -0.5 weights)
        weights = pd.DataFrame(0.0, index=close_df.index, columns=close_df.columns)
        for i in range(lookback, len(close_df)):
            ts = close_df.index[i]
            if cadence == "daily" and tf == "4h" and ts.hour != 0:
                weights.iloc[i] = weights.iloc[i - 1]
                continue
            if cadence == "weekly" and tf == "1d" and ts.dayofweek != 0:
                weights.iloc[i] = weights.iloc[i - 1]
                continue
            row = mom_df.iloc[i]
            if row.isna().any():
                continue
            top_a = row.idxmax()
            bot_a = row.idxmin()
            if top_a != bot_a:
                weights.loc[ts, top_a] = 0.5
                weights.loc[ts, bot_a] = -0.5

        # Shift weights by 1 bar: decision at closed t-1 executes at open[t]
        exec_w = weights.shift(1).fillna(0.0)
        bar_open_rets = open_df.pct_change().fillna(0.0)
        # Approximate bar return using open-to-open for rebalanced exposure + funding
        delta_w = exec_w.diff().abs().fillna(exec_w.abs())
        avg_one_way_cost = np.mean([get_cost_model("perp", a).effective_one_way_rate for a in close_df.columns])
        fund_mat = pd.DataFrame(
            {a: align_funding_to_bars(close_df.index, fund_map[a]) for a in close_df.columns},
            index=close_df.index,
        )

        # Execute at open[t]: return from open[t] to open[t+1] earned by exec_w[t]
        next_open_ret = (open_df.shift(-1) / open_df - 1.0).fillna(0.0)
        gross_ret = (exec_w * next_open_ret).sum(axis=1)
        cost_drag = (delta_w.sum(axis=1) * avg_one_way_cost)
        funding_drag = -(exec_w * fund_mat).sum(axis=1)
        net_bar_ret = gross_ret + funding_drag - cost_drag

        eq = CAPITAL_INITIAL_USDT * (1.0 + net_bar_ret).cumprod()
        daily_ret = compute_daily_returns(eq)
        r = daily_ret.to_numpy(dtype=np.float64)
        years = max((close_df.index[-1] - close_df.index[0]).total_seconds() / 86400.0 / 365.0, 1.0 / 365.0)
        cagr = ((eq.iloc[-1] / CAPITAL_INITIAL_USDT) ** (1.0 / years) - 1.0) * 100.0 if eq.iloc[-1] > 0 else -100.0
        sharpe = float((np.mean(r) / np.std(r, ddof=1)) * np.sqrt(365.0)) if len(r) > 5 and np.std(r, ddof=1) > 1e-12 else 0.0
        peaks = np.maximum.accumulate(eq.to_numpy())
        mdd = float(np.min((eq.to_numpy() - peaks) / peaks) * 100.0)
        nw = newey_west_tstat(r, max_lag=7)
        boot = stationary_block_bootstrap(
            r,
            stat_fn=lambda a: float((np.mean(a) / np.std(a, ddof=1)) * np.sqrt(365.0)) if np.std(a, ddof=1) > 1e-12 else 0.0,
            n_boot=200,
            mean_block_len=14,
            seed=42,
        )
        ann_turn = float(delta_w.sum(axis=1).sum() / years)
        metrics = {
            "cagr_pct": round(float(cagr), 4),
            "net_return_pct": round(float((eq.iloc[-1] / CAPITAL_INITIAL_USDT - 1.0) * 100.0), 4),
            "sharpe": round(sharpe, 4),
            "sharpe_ci_low": round(boot["ci_low"], 4),
            "sharpe_ci_high": round(boot["ci_high"], 4),
            "max_drawdown_pct": round(mdd, 4),
            "annual_turnover": round(ann_turn, 4),
            "n_eff_days": round(float(nw["n_eff"]), 2),
            "p_value": round(float(nw["p_value"]), 6),
        }
        results.append(
            {
                "variant": f"CSMOM_L{lookback}_{cadence}",
                "timeframe": tf,
                "lookback": lookback,
                "cadence": cadence,
                "metrics": metrics,
            }
        )

    if results:
        qs = benjamini_hochberg([r["metrics"]["p_value"] for r in results])
        for row, q in zip(results, qs):
            row["metrics"]["q_fdr"] = round(q, 6)
            cls = classify_hypothesis(
                data_sufficient=True,
                n_eff=row["metrics"]["n_eff_days"],
                net_return_pct=row["metrics"]["net_return_pct"],
                sharpe=row["metrics"]["sharpe"],
                sharpe_ci_low=row["metrics"]["sharpe_ci_low"],
                q_fdr=q,
            )
            row["classification"] = cls
            registry.record(
                family="Q03_CSMOM",
                variant=row["variant"],
                asset="BTC_ETH_SOL_BNB",
                market="perp",
                timeframe=row["timeframe"],
                split="dev_val_70pct",
                dataset_hash="multi_asset_perp",
                params={"lookback": row["lookback"], "cadence": row["cadence"]},
                cost_model="kucoin_perp_avg_m1.0",
                prior_exposure={"prior_exposed_projects": ["grid_expert", "apex_dinamics", "fimathe_ca_c1"]},
                metrics=row["metrics"],
                classification=cls,
                decision="SCREENED",
            )

    ranked = sorted(
        [{"variant": r["variant"], "tf": r["timeframe"], "classification": r["classification"], **r["metrics"]} for r in results],
        key=lambda x: x["sharpe"],
        reverse=True,
    )
    out = {"family": "Q03_CSMOM", "event_study_rank_ic": event_ic_rows, "ranked_strategies": ranked}
    (ARTIFACTS_DIR / "q03_csmom_results.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return out
