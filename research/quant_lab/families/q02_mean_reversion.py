"""Q02_MEAN_REVERSION: Causal z-score mean reversion Event Study & VectorBT/executable screening."""

from __future__ import annotations

import json
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats

from research.quant_lab import ARTIFACTS_DIR, UNIVERSE_ASSETS
from research.quant_lab.costs import get_cost_model, simulate_executable_strategy
from research.quant_lab.data_manager import load_dataset, load_funding, split_dataframe
from research.quant_lab.registry import ExperimentRegistry
from research.quant_lab.stats import (
    benjamini_hochberg,
    classify_hypothesis,
    compute_performance_suite,
    newey_west_tstat,
)


def run_q02_research(
    registry: ExperimentRegistry,
    manifest: Dict[str, Any],
    kucoin_specs: Dict[str, Dict[str, Any]],
) -> Dict[str, Any]:
    """Execute Wave 1 Q02_MEAN_REVERSION Event Study & screening on Dev+Val (70%)."""
    event_study_rows: List[Dict[str, Any]] = []
    strategy_rows: List[Dict[str, Any]] = []

    for asset in UNIVERSE_ASSETS:
        fdf = load_funding(asset)
        spec = kucoin_specs.get(asset, {})
        for tf in ("1h", "4h", "1d"):
            try:
                full_df = load_dataset("binanceusdm", "perp", asset, tf)
            except FileNotFoundError:
                continue
            df = split_dataframe(full_df, "dev_val")
            d_key = f"binanceusdm_perp_{asset}_{tf}"
            meta = manifest["datasets"].get(d_key, {})
            d_hash = meta.get("sha256", "unknown")[:16]
            prior = meta.get("splits", {})
            cm = get_cost_model("perp", asset, multiplier=1.0)
            close = df["close"].astype("float64")
            open_px = df["open"].astype("float64")

            for win in (12, 24, 48):
                if len(df) <= win + 40:
                    continue
                ma = close.rolling(win, min_periods=win).mean()
                sd = close.rolling(win, min_periods=win).std().replace(0.0, np.nan)
                z = (close - ma) / sd

                # Event study at |z| > 2.0 (expected reversion sign = -sign(z))
                trigger = z.abs() > 2.0
                for h in (1, 3, 6, 12):
                    fwd = np.log(close.shift(-h) / open_px.shift(-1))
                    valid = trigger & fwd.notna() & z.notna()
                    if valid.sum() < 25:
                        continue
                    rev_sig = -np.sign(z[valid].to_numpy())
                    r_v = fwd[valid].to_numpy()
                    signed_gross = rev_sig * r_v
                    signed_net = signed_gross - 2.0 * cm.effective_one_way_rate
                    ic = float(scipy_stats.spearmanr(-z[valid].to_numpy(), r_v).statistic)
                    nw = newey_west_tstat(signed_gross, max_lag=max(h, 4))
                    event_study_rows.append(
                        {
                            "asset": asset,
                            "timeframe": tf,
                            "window": win,
                            "horizon": h,
                            "n_events": int(len(signed_gross)),
                            "n_eff": round(float(nw["n_eff"]), 2),
                            "ic_spearman": round(ic, 4) if np.isfinite(ic) else 0.0,
                            "gross_mean_bps": round(float(np.mean(signed_gross) * 10000.0), 2),
                            "net_mean_bps": round(float(np.mean(signed_net) * 10000.0), 2),
                            "p_value": round(float(nw["p_value"]), 6),
                        }
                    )

                # Stateful causal hysteresis signal: enter at |z| > 2.0, exit when |z| < 0.5
                z_arr = z.to_numpy(dtype=np.float64)
                sig_arr = np.zeros(len(df), dtype=np.float64)
                cur = 0.0
                for i in range(len(df)):
                    zv = z_arr[i]
                    if not np.isfinite(zv):
                        cur = 0.0
                    elif cur == 0.0:
                        if zv > 2.0:
                            cur = -1.0
                        elif zv < -2.0:
                            cur = 1.0
                    elif (cur > 0 and zv >= -0.5) or (cur < 0 and zv <= 0.5):
                        cur = 0.0
                    sig_arr[i] = cur

                sig = pd.Series(sig_arr, index=pd.DatetimeIndex(df["timestamp"]))
                sim = simulate_executable_strategy(df, sig, cm, contract_spec=spec, funding_df=fdf)
                perf = compute_performance_suite(sim, n_boot=150, seed=42)
                strategy_rows.append(
                    {
                        "asset": asset,
                        "timeframe": tf,
                        "window": win,
                        "d_hash": d_hash,
                        "prior": prior,
                        "cm": cm.name,
                        "perf": perf,
                    }
                )

    if strategy_rows:
        qs = benjamini_hochberg([r["perf"]["p_value"] for r in strategy_rows])
        for row, q in zip(strategy_rows, qs):
            row["perf"]["q_fdr"] = round(q, 6)
            cls = classify_hypothesis(
                data_sufficient=True,
                n_eff=row["perf"]["n_eff_days"],
                net_return_pct=row["perf"]["net_return_pct"],
                sharpe=row["perf"]["sharpe"],
                sharpe_ci_low=row["perf"]["sharpe_ci_low"],
                q_fdr=q,
            )
            row["classification"] = cls
            registry.record(
                family="Q02_MEAN_REVERSION",
                variant=f"ZSCORE_W{row['window']}",
                asset=row["asset"],
                market="perp",
                timeframe=row["timeframe"],
                split="dev_val_70pct",
                dataset_hash=row["d_hash"],
                params={"window": row["window"], "entry_z": 2.0, "exit_z": 0.5},
                cost_model=row["cm"],
                prior_exposure=row["prior"],
                metrics=row["perf"],
                classification=cls,
                decision="SCREENED",
            )

    summary_rows = sorted(
        [{"asset": r["asset"], "tf": r["timeframe"], "window": r["window"], "classification": r["classification"], **r["perf"]} for r in strategy_rows],
        key=lambda x: x["sharpe"],
        reverse=True,
    )
    out = {
        "family": "Q02_MEAN_REVERSION",
        "event_study": event_study_rows,
        "ranked_strategies": summary_rows,
    }
    (ARTIFACTS_DIR / "q02_mean_reversion_results.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return out
