"""Section 7 Complementarity & Concentration Analysis with Grid Expert (Read-Only)."""

from __future__ import annotations

import json
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT
from research.quant_lab.costs import get_cost_model, simulate_executable_strategy
from research.quant_lab.data_manager import load_dataset, load_funding, split_dataframe
from research.quant_lab.families.q01_tsmom import load_grid_expert_daily_benchmark
from research.quant_lab.phase2.tsmom_validation import _build_candidate_signal
from research.quant_lab.phase3 import FROZEN_TSMOM_CANDIDATES
from research.quant_lab.stats import compute_daily_returns


def run_grid_complementarity_analysis() -> Dict[str, Any]:
    """Evaluate historical alignment, SOL concentration & prospective comparison schema with Grid Expert."""
    spec_path = ARTIFACTS_DIR / "kucoin_contract_specs.json"
    kucoin_specs = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {}
    grid_daily = load_grid_expert_daily_benchmark()

    daily_map: Dict[str, pd.Series] = {}
    exposure_map: Dict[str, pd.Series] = {}

    for cid, cfg in FROZEN_TSMOM_CANDIDATES.items():
        source = "binance" if cfg["market"] == "spot" else "binanceusdm"
        df = split_dataframe(load_dataset(source, cfg["market"], cfg["asset"], cfg["timeframe"]), "dev_val")
        fdf = load_funding(cfg["asset"]) if cfg["market"] == "perp" else None
        cm = get_cost_model(cfg["market"], cfg["asset"])
        sig = _build_candidate_signal(df, cfg)
        sim = simulate_executable_strategy(
            df, sig, cm, contract_spec=kucoin_specs.get(cfg["asset"], {}), funding_df=fdf, allow_short=cfg["allow_short"]
        )
        daily_map[cid] = compute_daily_returns(sim["equity_curve"])
        exposure_map[cid] = sim["exposure_series"].resample("1D").mean()

    df_all = pd.DataFrame({**daily_map, "GRID": grid_daily}).dropna()
    corr_matrix = df_all.corr().round(4).to_dict() if not df_all.empty else {}

    # Drawdown-regime correlation & directional exposure overlap
    tsma_vs_tsmc_corr = round(float(df_all["TSM-A"].corr(df_all["TSM-C"])), 4) if len(df_all) > 10 else None
    g_eq = (1.0 + df_all["GRID"]).cumprod()
    g_dd = (g_eq - g_eq.cummax()) / g_eq.cummax()
    dd_sub = df_all[g_dd < -0.02]
    dd_corr = {
        cid: round(float(dd_sub[cid].corr(dd_sub["GRID"])), 4)
        for cid in FROZEN_TSMOM_CANDIDATES
        if len(dd_sub) >= 10 and dd_sub[cid].std() > 1e-12 and dd_sub["GRID"].std() > 1e-12
    }

    # Stylized 50/50 portfolio combinations (Grid + each TSMOM) to inspect consolidated CVaR, MaxDD & SOL concentration
    combo_rows: List[Dict[str, Any]] = []
    for cid in FROZEN_TSMOM_CANDIDATES:
        r_comb = 0.5 * df_all["GRID"] + 0.5 * df_all[cid]
        eq = (1.0 + r_comb).cumprod()
        mdd = float(((eq - eq.cummax()) / eq.cummax()).min() * 100.0)
        var95 = float(np.percentile(r_comb, 5))
        cvar95 = float(r_comb[r_comb <= var95].mean() * 100.0)
        sh = float((r_comb.mean() / r_comb.std(ddof=1)) * np.sqrt(365.0)) if r_comb.std(ddof=1) > 1e-12 else 0.0
        sol_weight = 1.0 if FROZEN_TSMOM_CANDIDATES[cid]["asset"] == "SOL" else 0.5
        combo_rows.append(
            {
                "combination": f"50% GE_DYNAMIC_CAP8 + 50% {cid}",
                "aligned_days": int(len(df_all)),
                "sol_concentration_pct": round(sol_weight * 100.0, 1),
                "consolidated_sharpe": round(sh, 4),
                "consolidated_max_dd_pct": round(mdd, 4),
                "consolidated_cvar_95_pct": round(cvar95, 4),
                "tsmom_active_exposure_mean": round(float(exposure_map[cid].reindex(df_all.index).mean()), 4),
            }
        )

    # Read-only prospective Grid Expert state snapshot (strictly separated)
    ps_path = PROJECT_ROOT / "data" / "grid_paper_state.json"
    grid_paper = json.loads(ps_path.read_text(encoding="utf-8")) if ps_path.exists() else {}

    out = {
        "aligned_window": f"{df_all.index[0].strftime('%Y-%m-%d')}..{df_all.index[-1].strftime('%Y-%m-%d')}" if not df_all.empty else None,
        "aligned_days": int(len(df_all)),
        "pairwise_daily_correlation_matrix": corr_matrix,
        "tsm_a_vs_tsm_c_sol_correlation": tsma_vs_tsmc_corr,
        "drawdown_regime_corr_with_grid": dd_corr,
        "consolidated_50_50_diagnostics": combo_rows,
        "concentration_warning": (
            "TSM-A (SOL Spot) and TSM-C (SOL Perp) both trade SOL and correlate with each other "
            f"(r={tsma_vs_tsmc_corr}); combining GE_DYNAMIC_CAP8 (SOL) + TSM-A + TSM-C yields 100% single-asset SOL exposure."
        ),
        "grid_prospective_paper_readonly_snapshot": {
            "symbol": grid_paper.get("symbol"),
            "realized_pnl": grid_paper.get("realized_pnl"),
            "last_updated_utc": grid_paper.get("last_updated_utc"),
            "grid_expert_modified": False,
        },
        "prospective_alignment_protocol": (
            "Compare daily realized Grid Paper Runner UTC PnL returns vs prospective TSMOM cohort daily returns "
            "on overlapping UTC dates > 2026-11-29T13:27:27+00:00 without touching grid-paper-runner.service."
        ),
    }
    (ARTIFACTS_DIR / "phase3_grid_complementarity.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    return out
