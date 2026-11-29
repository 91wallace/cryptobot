"""Frente B2-B5 & Frente C: Causal Crypto Factor Catalog, Purged Models, Economic Validation & RD-Agent Governance."""

from __future__ import annotations

import ast
import json
import os
import shutil
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import lightgbm as lgb
import numpy as np
import pandas as pd
import talib
from scipy import stats as scipy_stats
from sklearn.linear_model import Ridge

from research.quant_lab import ARTIFACTS_DIR, CAPITAL_INITIAL_USDT, PROJECT_ROOT, UNIVERSE_ASSETS
from research.quant_lab.costs import get_cost_model, simulate_executable_strategy
from research.quant_lab.data_manager import load_dataset, load_funding, split_dataframe
from research.quant_lab.engines import run_vectorbt_screening
from research.quant_lab.phase3.audit_phase2 import run_native_nautilus_audit
from research.quant_lab.phase4 import BASELINE_COMMIT, DISCOVERY_BUDGET
from research.quant_lab.phase4.qlib_crypto_provider import AuthorizedDataGuard, CryptoQlibDataProvider
from research.quant_lab.stats import benjamini_hochberg, compute_performance_suite, newey_west_tstat


@dataclass(frozen=True)
class FactorMetadata:
    factor_id: str
    category: str
    formula: str
    economic_rationale: str
    dependencies: List[str]
    complexity: str


FACTOR_CATALOG: List[FactorMetadata] = [
    FactorMetadata("ret_1b", "cumulative_return", "ln(close[t]/close[t-1])", "Immediate 1-bar return persistence/reversal.", ["close"], "O(1)"),
    FactorMetadata("ret_3b", "cumulative_return", "ln(close[t]/close[t-3])", "Short multi-bar cumulative return.", ["close"], "O(1)"),
    FactorMetadata("ret_7d", "cumulative_return", "ln(close[t]/close[t-7d])", "Weekly trend persistence.", ["close"], "O(1)"),
    FactorMetadata("ret_30d", "cumulative_return", "ln(close[t]/close[t-30d])", "Monthly TSMOM return.", ["close"], "O(1)"),
    FactorMetadata("vol_adj_mom_7d", "vol_adjusted_momentum", "ret_7d / rvol_14", "Sharpe-like short trend signal.", ["close"], "O(W)"),
    FactorMetadata("vol_adj_mom_30d", "vol_adjusted_momentum", "ret_30d / rvol_30", "Risk-normalized monthly momentum.", ["close"], "O(W)"),
    FactorMetadata("mom_accel_7_30", "momentum_acceleration", "ret_7d - (7/30)*ret_30d", "Short vs medium trend acceleration.", ["close"], "O(W)"),
    FactorMetadata("rev_1b", "short_term_reversal", "-ret_1b", "1-bar liquidity shock mean reversion.", ["close"], "O(1)"),
    FactorMetadata("rev_3b", "short_term_reversal", "-ret_3b", "3-bar overextension mean reversion.", ["close"], "O(1)"),
    FactorMetadata("ema_slope_20_50", "ma_slope", "(EMA20 - EMA50) / EMA50", "Causal moving-average trend slope.", ["close"], "O(W)"),
    FactorMetadata("atr_norm_14", "volatility", "ATR14 / close", "Normalized range volatility.", ["high", "low", "close"], "O(W)"),
    FactorMetadata("rvol_14", "volatility", "std(ret_1b, 14) * sqrt(ann)", "Short-window realized volatility.", ["close"], "O(W)"),
    FactorMetadata("rvol_30", "volatility", "std(ret_1b, 30) * sqrt(ann)", "Medium-window realized volatility.", ["close"], "O(W)"),
    FactorMetadata("vol_comp_14_60", "volatility_compression", "rvol_14 / rvol_60", "Volatility squeeze / breakout precondition.", ["close"], "O(W)"),
    FactorMetadata("adx_14", "trend_strength", "ADX(high, low, close, 14)", "Directional trend intensity.", ["high", "low", "close"], "O(W)"),
    FactorMetadata("rel_vol_20", "volume", "volume / mean(volume, 20)", "Abnormal volume participation.", ["volume"], "O(W)"),
    FactorMetadata("obv_z_20", "volume_flow", "(OBV - mean(OBV,20)) / std(OBV,20)", "Causal On-Balance Volume flow impulse.", ["close", "volume"], "O(W)"),
    FactorMetadata("mfi_14", "volume_flow", "MFI(high, low, close, volume, 14)", "Volume-weighted buying/selling pressure.", ["high", "low", "close", "volume"], "O(W)"),
    FactorMetadata("corr_btc_30", "cross_asset", "rolling_corr(ret_1b, btc_ret_1b, 30)", "Beta/decorrelation regime vs BTC.", ["close", "btc_close"], "O(W)"),
    FactorMetadata("rs_vs_btc_14", "relative_strength", "ret_14(asset) - ret_14(BTC)", "Cross-asset leadership vs BTC.", ["close", "btc_close"], "O(W)"),
    FactorMetadata("funding_ma7d", "derivatives", "rolling_mean(funding_rate, 7d)", "Lagged realized perpetual funding pressure.", ["funding_rate"], "O(W)"),
    FactorMetadata("basis_bps_ma7d", "derivatives", "rolling_mean(basis_bps, 7d)", "Observed perp-vs-spot premium/discount.", ["basis_bps"], "O(W)"),
]


class BudgetTracker:
    """Enforces Section 6.C2 strict experimental budgets without silent resets."""

    def __init__(self) -> None:
        self.classical_factors_used = 0
        self.rd_agent_hypotheses_used = 0
        self.combinations_used = 0
        self.model_classes_used = 0

    def consume_classical_factor(self) -> None:
        if self.classical_factors_used >= DISCOVERY_BUDGET["max_classical_factors"]:
            raise RuntimeError("Classical factor budget exhausted.")
        self.classical_factors_used += 1

    def consume_combination(self) -> None:
        if self.combinations_used >= DISCOVERY_BUDGET["max_factor_combinations"]:
            raise RuntimeError("Factor combination budget exhausted.")
        self.combinations_used += 1

    def consume_model_class(self) -> None:
        if self.model_classes_used >= DISCOVERY_BUDGET["max_model_classes"]:
            raise RuntimeError("Model class budget exhausted.")
        self.model_classes_used += 1

    def summary(self) -> Dict[str, Any]:
        return {
            "classical_factors": f"{self.classical_factors_used}/{DISCOVERY_BUDGET['max_classical_factors']}",
            "rd_agent_hypotheses": f"{self.rd_agent_hypotheses_used}/{DISCOVERY_BUDGET['max_rd_agent_hypotheses']}",
            "factor_combinations": f"{self.combinations_used}/{DISCOVERY_BUDGET['max_factor_combinations']}",
            "model_classes": f"{self.model_classes_used}/{DISCOVERY_BUDGET['max_model_classes']}",
        }


def compute_classical_factors(df: pd.DataFrame, btc_close: pd.Series, timeframe: str) -> pd.DataFrame:
    """Compute all 22 strictly causal classical crypto factors on a single asset OHLCV+funding+basis DataFrame."""
    bars_per_day = {"1h": 24, "4h": 6, "1d": 1}[timeframe]
    ann = np.sqrt({"1h": 8760.0, "4h": 2190.0, "1d": 365.0}[timeframe])
    c = df["close"].astype("float64")
    h = df["high"].astype("float64")
    l = df["low"].astype("float64")
    v = df["volume"].astype("float64")

    w7 = 7 * bars_per_day
    w14 = 14 * bars_per_day
    w20 = 20 * bars_per_day
    w30 = 30 * bars_per_day
    w50 = 50 * bars_per_day
    w60 = 60 * bars_per_day

    ret_1b = np.log(c / c.shift(1))
    ret_3b = np.log(c / c.shift(3))
    ret_7d = np.log(c / c.shift(w7))
    ret_30d = np.log(c / c.shift(w30))

    rvol_14 = ret_1b.rolling(w14, min_periods=max(5, w14 // 2)).std() * ann
    rvol_30 = ret_1b.rolling(w30, min_periods=max(10, w30 // 2)).std() * ann
    rvol_60 = ret_1b.rolling(w60, min_periods=max(15, w60 // 2)).std() * ann

    ema20 = pd.Series(talib.EMA(c.to_numpy(), timeperiod=w20), index=c.index)
    ema50 = pd.Series(talib.EMA(c.to_numpy(), timeperiod=w50), index=c.index)
    atr14 = pd.Series(talib.ATR(h.to_numpy(), l.to_numpy(), c.to_numpy(), timeperiod=14), index=c.index)
    adx14 = pd.Series(talib.ADX(h.to_numpy(), l.to_numpy(), c.to_numpy(), timeperiod=14), index=c.index)
    obv = pd.Series(talib.OBV(c.to_numpy(), v.to_numpy()), index=c.index)
    mfi14 = pd.Series(talib.MFI(h.to_numpy(), l.to_numpy(), c.to_numpy(), v.to_numpy(), timeperiod=14), index=c.index)

    obv_mean = obv.rolling(w20).mean()
    obv_std = obv.rolling(w20).std().replace(0.0, np.nan)

    btc_aligned = btc_close.reindex(c.index).astype("float64")
    btc_ret_1b = np.log(btc_aligned / btc_aligned.shift(1))
    ret_14 = np.log(c / c.shift(w14))
    btc_ret_14 = np.log(btc_aligned / btc_aligned.shift(w14))

    f_col = df["funding_rate"].astype("float64") if "funding_rate" in df.columns else pd.Series(0.0, index=c.index)
    b_col = df["basis_bps"].astype("float64") if "basis_bps" in df.columns else pd.Series(0.0, index=c.index)

    out = pd.DataFrame(
        {
            "ret_1b": ret_1b,
            "ret_3b": ret_3b,
            "ret_7d": ret_7d,
            "ret_30d": ret_30d,
            "vol_adj_mom_7d": ret_7d / rvol_14.replace(0.0, np.nan),
            "vol_adj_mom_30d": ret_30d / rvol_30.replace(0.0, np.nan),
            "mom_accel_7_30": ret_7d - (7.0 / 30.0) * ret_30d,
            "rev_1b": -ret_1b,
            "rev_3b": -ret_3b,
            "ema_slope_20_50": (ema20 - ema50) / ema50.replace(0.0, np.nan),
            "atr_norm_14": atr14 / c.replace(0.0, np.nan),
            "rvol_14": rvol_14,
            "rvol_30": rvol_30,
            "vol_comp_14_60": rvol_14 / rvol_60.replace(0.0, np.nan),
            "adx_14": adx14,
            "rel_vol_20": v / v.rolling(w20).mean().replace(0.0, np.nan),
            "obv_z_20": (obv - obv_mean) / obv_std,
            "mfi_14": mfi14,
            "corr_btc_30": ret_1b.rolling(w30).corr(btc_ret_1b),
            "rs_vs_btc_14": ret_14 - btc_ret_14,
            "funding_ma7d": f_col.rolling(w7, min_periods=1).mean(),
            "basis_bps_ma7d": b_col.rolling(w7, min_periods=1).mean(),
        },
        index=c.index,
    )
    return out


def verify_factor_prefix_invariance(df: pd.DataFrame, btc_close: pd.Series, timeframe: str, cutoff_idx: int = 200) -> Dict[str, Any]:
    """Verify strictly causal prefix invariance: mutating bars > cutoff_idx leaves factor[..cutoff_idx] identical."""
    f1 = compute_classical_factors(df, btc_close, timeframe)
    df_mut = df.copy()
    df_mut.iloc[cutoff_idx + 1 :, df_mut.columns.get_loc("close")] *= 2.75
    df_mut.iloc[cutoff_idx + 1 :, df_mut.columns.get_loc("high")] *= 2.90
    df_mut.iloc[cutoff_idx + 1 :, df_mut.columns.get_loc("low")] *= 0.45
    df_mut.iloc[cutoff_idx + 1 :, df_mut.columns.get_loc("volume")] *= 4.0
    btc_mut = btc_close.copy()
    btc_mut.iloc[cutoff_idx + 1 :] *= 2.75
    f2 = compute_classical_factors(df_mut, btc_mut, timeframe)

    leaked: List[str] = []
    for col in f1.columns:
        a = f1[col].iloc[: cutoff_idx + 1].dropna()
        b = f2[col].iloc[: cutoff_idx + 1].dropna()
        if not np.allclose(a.to_numpy(), b.to_numpy(), atol=1e-12, rtol=1e-12):
            leaked.append(col)
    return {"checked_factors": len(f1.columns), "leaked_factors": leaked, "all_causal": len(leaked) == 0}


def validate_hypothesis_code_ast(source_code: str) -> Dict[str, Any]:
    """Static AST guard for autonomous hypotheses: forbid network, file I/O, holdout access & negative shift."""
    tree = ast.parse(source_code)
    forbidden_names = {"open", "exec", "eval", "__import__", "holdout", "prospective", "subprocess", "socket"}
    violations: List[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id.lower() in forbidden_names:
            violations.append(f"Forbidden identifier: {node.id}")
        if isinstance(node, ast.Import) or isinstance(node, ast.ImportFrom):
            violations.append("Dynamic imports forbidden in hypothesis formulas.")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "shift":
            for arg in node.args:
                if isinstance(arg, ast.UnaryOp) and isinstance(arg.op, ast.USub):
                    violations.append("Negative .shift(-k) lookahead forbidden.")
    return {"valid": len(violations) == 0, "violations": violations}


def audit_rd_agent_integration() -> Dict[str, Any]:
    """Audit ferramentas/RD-Agent dependencies, Docker, API keys & governance."""
    rd_dir = PROJECT_ROOT / "ferramentas" / "RD-Agent"
    docker_bin = shutil.which("docker")
    has_openai = bool(os.environ.get("OPENAI_API_KEY"))
    has_gemini = bool(os.environ.get("GEMINI_API_KEY"))
    blockers: List[str] = []
    if docker_bin is None:
        blockers.append("Docker CLI/Daemon not installed in local environment.")
    if not (has_openai or has_gemini):
        blockers.append("No external LLM API key (OPENAI_API_KEY / GEMINI_API_KEY) configured for RD-Agent loop.")
    blockers.append("ferramentas/RD-Agent targets Python 3.10-3.11 and requires installed Qlib backend.")

    out = {
        "audited_at_utc": datetime.now(timezone.utc).isoformat(),
        "repo_present": rd_dir.exists(),
        "license": "MIT",
        "operational": False,
        "docker_available": docker_bin is not None,
        "llm_keys_configured": has_openai or has_gemini,
        "blockers": blockers,
        "governed_workflow_ready": True,
        "governance_rules": {
            "static_ast_guard": True,
            "prefix_invariance_guard": True,
            "authorized_splits_only": sorted(AuthorizedDataGuard.ALLOWED_DISCOVERY_SPLITS),
            "prospective_tsmom_isolated": True,
            "holdout_30pct_isolated": True,
            "budget": DISCOVERY_BUDGET,
        },
        "hypotheses_generated": 0,
        "hypotheses_validated": 0,
    }
    (ARTIFACTS_DIR / "phase4_rd_agent_audit.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def _evaluate_single_factor(
    factor_meta: FactorMetadata,
    factor_panel: pd.Series,
    fwd_ret_panel: pd.Series,
    horizon_bars: int,
    roundtrip_cost: float = 0.0016,
) -> Dict[str, Any]:
    """Section 5.B4 evaluation for one factor x horizon across BTC/ETH/SOL/BNB (Dev+Val 70%)."""
    joined = pd.concat([factor_panel.rename("f"), fwd_ret_panel.rename("y")], axis=1).dropna()
    if len(joined) < 120:
        return {"factor_id": factor_meta.factor_id, "horizon_bars": horizon_bars, "status": "INSUFFICIENT_SAMPLES"}

    f = joined["f"].to_numpy(dtype=np.float64)
    y = joined["y"].to_numpy(dtype=np.float64)
    ic_p = float(scipy_stats.pearsonr(f, y).statistic)
    ic_s = float(scipy_stats.spearmanr(f, y).statistic)

    # Rolling chronological IC across 4 splits for stability & ICIR
    n = len(joined)
    fold_ics: List[float] = []
    for k in range(4):
        sub = joined.iloc[k * (n // 4) : (k + 1) * (n // 4)]
        if len(sub) >= 25 and sub["f"].std() > 1e-12:
            c_s = float(scipy_stats.spearmanr(sub["f"], sub["y"]).statistic)
            if np.isfinite(c_s):
                fold_ics.append(c_s)
    icir = (float(np.mean(fold_ics)) / float(np.std(fold_ics, ddof=1))) if len(fold_ics) >= 2 and np.std(fold_ics, ddof=1) > 1e-9 else 0.0
    pos_folds_pct = float(np.mean([x > 0 for x in fold_ics]) * 100.0) if (ic_s >= 0 and fold_ics) else (
        float(np.mean([x < 0 for x in fold_ics]) * 100.0) if fold_ics else 0.0
    )

    # Per-asset Rank IC stability
    asset_ics: List[float] = []
    for asset in UNIVERSE_ASSETS:
        try:
            sub_a = joined.xs(asset, level="instrument")
            if len(sub_a) >= 40 and sub_a["f"].std() > 1e-12:
                ca = float(scipy_stats.spearmanr(sub_a["f"], sub_a["y"]).statistic)
                if np.isfinite(ca):
                    asset_ics.append(ca)
        except KeyError:
            continue
    same_sign_assets = sum(1 for a in asset_ics if (a * ic_s) > 0)

    # Quantile monotonicity (5 quantiles) & Top-Bottom conditional return
    try:
        q_bins = pd.qcut(joined["f"], 5, labels=False, duplicates="drop")
        q_means = joined.groupby(q_bins)["y"].mean()
        mono_ic = float(scipy_stats.spearmanr(q_means.index.to_numpy(), q_means.to_numpy()).statistic) if len(q_means) >= 3 else 0.0
        tb_gross_bps = float((q_means.iloc[-1] - q_means.iloc[0]) * 10000.0)
        if ic_s < 0:
            tb_gross_bps = -tb_gross_bps  # oriented spread
        tb_net_bps = tb_gross_bps - (2.0 * roundtrip_cost * 10000.0)
    except Exception:
        mono_ic = 0.0
        tb_gross_bps = 0.0
        tb_net_bps = 0.0

    # Signal series = oriented long-short proxy using BTC/ETH/SOL/BNB average signed return for HAC p-value
    sign_f = np.sign(f) * (1.0 if ic_s >= 0 else -1.0)
    signed_ret = sign_f * y
    nw = newey_west_tstat(signed_ret, max_lag=max(4, horizon_bars))

    # Turnover estimate across time per asset
    turns = []
    for asset in UNIVERSE_ASSETS:
        try:
            fa = joined.xs(asset, level="instrument")["f"]
            turns.append(float((fa.rank(pct=True).diff().abs()).mean()))
        except KeyError:
            continue

    return {
        "factor_id": factor_meta.factor_id,
        "category": factor_meta.category,
        "horizon_bars": horizon_bars,
        "n_obs": int(len(joined)),
        "n_eff": round(float(nw["n_eff"]), 2),
        "ic_pearson": round(ic_p, 4) if np.isfinite(ic_p) else 0.0,
        "ic_spearman": round(ic_s, 4) if np.isfinite(ic_s) else 0.0,
        "icir": round(icir, 4),
        "quantile_monotonicity": round(mono_ic, 4) if np.isfinite(mono_ic) else 0.0,
        "top_bottom_gross_bps": round(tb_gross_bps, 2),
        "top_bottom_net_bps": round(tb_net_bps, 2),
        "turnover_est": round(float(np.mean(turns)) if turns else 0.0, 4),
        "chrono_stability_pct": round(pos_folds_pct, 1),
        "asset_stability": f"{same_sign_assets}/{len(asset_ics)}",
        "hac_t_stat": round(float(nw["t_stat"]), 3),
        "p_value": round(float(nw["p_value"]), 6),
    }


def run_alpha_discovery_pipeline(registry: Any = None) -> Dict[str, Any]:
    """Execute Frente B1-B5 + Frente C governance & Section 9 economic validation."""
    budget = BudgetTracker()
    provider = CryptoQlibDataProvider(split="dev_val")
    qlib_audit = provider.audit_qlib_repo()
    equiv_1d = provider.verify_equivalence(timeframe="1d", market="perp")
    equiv_4h = provider.verify_equivalence(timeframe="4h", market="perp")

    rd_audit = audit_rd_agent_integration()

    # Load 1D & 4H authorized Dev+Val panels (70% max)
    panel_1d = provider.load_features_panel(timeframe="1d", market="perp")
    panel_4h = provider.load_features_panel(timeframe="4h", market="perp")
    btc_1d = panel_1d.xs("BTC", level="instrument")["close"]
    btc_4h = panel_4h.xs("BTC", level="instrument")["close"]

    # Prefix-invariance causality audit on all 22 classical factors
    sol_1d_df = panel_1d.xs("SOL", level="instrument").copy()
    sol_1d_df["timestamp"] = sol_1d_df.index
    causality_check = verify_factor_prefix_invariance(sol_1d_df, btc_1d, "1d", cutoff_idx=400)

    # Alpha158 / Alpha360 compatibility audit
    alpha158_audit = {
        "compatible_subsets": ["KBAR candle ratios", "ROC/Return lags", "MA/STD/RANK OHLCV rolling windows"],
        "excluded_incompatible": ["VWAP (no intraday equity auction)", "Open Interest (absent in OHLCV datasets)", "Equity limit-up/limit-down flags"],
        "zero_fabricated_vars": True,
    }

    # Build factor panels on 1D & 4H
    def _build_factor_matrix(panel: pd.DataFrame, btc_s: pd.Series, tf: str) -> pd.DataFrame:
        parts: List[pd.DataFrame] = []
        for asset in UNIVERSE_ASSETS:
            sub = panel.xs(asset, level="instrument").copy()
            sub["timestamp"] = sub.index
            fmat = compute_classical_factors(sub, btc_s, tf)
            fmat["datetime"] = fmat.index
            fmat["instrument"] = asset
            parts.append(fmat.reset_index(drop=True))
        res = pd.concat(parts, ignore_index=True).set_index(["datetime", "instrument"]).sort_index()
        return res

    fmat_1d = _build_factor_matrix(panel_1d, btc_1d, "1d")
    fmat_4h = _build_factor_matrix(panel_4h, btc_4h, "4h")

    # Compute forward returns executed strictly at open[t+1] -> close[t+h]
    def _build_fwd_returns(panel: pd.DataFrame, horizons: List[int]) -> Dict[int, pd.Series]:
        out: Dict[int, pd.Series] = {}
        for h in horizons:
            parts = []
            for asset in UNIVERSE_ASSETS:
                sub = panel.xs(asset, level="instrument")
                fwd = np.log(sub["close"].shift(-h) / sub["open"].shift(-1))
                parts.append(pd.DataFrame({"datetime": fwd.index, "instrument": asset, "y": fwd.to_numpy()}))
            s = pd.concat(parts, ignore_index=True).set_index(["datetime", "instrument"])["y"].sort_index()
            out[h] = s
        return out

    fwd_1d = _build_fwd_returns(panel_1d, [1, 3, 7, 30])  # 24h, 3d, 7d, 30d
    fwd_4h = _build_fwd_returns(panel_4h, [1, 6])  # 4h, 24h

    # Evaluate all 22 classical factors (consuming 22/30 factor budget)
    factor_evals: List[Dict[str, Any]] = []
    for fm in FACTOR_CATALOG:
        budget.consume_classical_factor()
        for h in (1, 3, 7, 30):
            ev = _evaluate_single_factor(fm, fmat_1d[fm.factor_id], fwd_1d[h], horizon_bars=h)
            ev["timeframe"] = "1d"
            factor_evals.append(ev)
        # Targeted 4h short-horizon check for intraday/reversal/vol factors
        for h4 in (1, 6):
            ev4 = _evaluate_single_factor(fm, fmat_4h[fm.factor_id], fwd_4h[h4], horizon_bars=h4)
            ev4["timeframe"] = "4h"
            factor_evals.append(ev4)

    # Redundancy matrix across 1D factors
    corr_1d = fmat_1d.corr().abs()
    for ev in factor_evals:
        fid = ev["factor_id"]
        if fid in corr_1d.columns:
            others = corr_1d[fid].drop(labels=[fid])
            ev["max_redundancy_corr"] = round(float(others.max()), 4)

    # Cumulative BH-FDR preserving 356 prior trials penalty!
    valid_evals = [e for e in factor_evals if "p_value" in e]
    # Include 356 dummy conservative p=1.0 penalty slots OR apply BH over (N_prior + N_new) total hypotheses
    prior_trials_count = 356
    raw_p = [e["p_value"] for e in valid_evals]
    q_factor_only = benjamini_hochberg(raw_p)
    # Cumulative BH-FDR: m_eff = prior_trials_count + len(raw_p) (conservative: prior penalty retained)
    m_cum = prior_trials_count + len(raw_p)
    q_cumulative = [min(1.0, q * (m_cum / max(len(raw_p), 1))) for q in q_factor_only]

    promising_factors = []
    rejected_factors = []
    for ev, qf, qc in zip(valid_evals, q_factor_only, q_cumulative):
        ev["q_fdr_factors"] = round(qf, 6)
        ev["q_fdr_cumulative_with_prior_356"] = round(qc, 6)
        is_promising = (
            abs(ev["ic_spearman"]) >= 0.03
            and ev["top_bottom_net_bps"] > 0.0
            and qc <= 0.10
            and ev["n_eff"] >= 50.0
        )
        ev["status"] = "PROMISING_FACTOR" if is_promising else "REJECTED"
        if is_promising:
            promising_factors.append(ev)
        else:
            rejected_factors.append(ev)

    # B5: Purged Model Comparison (Train Dev 50% -> Embargo 30d -> Test Val 20% OOS) on 1D 7-day horizon
    # Strictly NO Holdout (30%) access!
    budget.consume_model_class()  # Linear / Equal Weight
    budget.consume_model_class()  # Ridge
    budget.consume_model_class()  # LightGBM
    budget.consume_combination()  # Top-5 Equal Weight

    y7 = fwd_1d[7].rename("y")
    ds_1d = fmat_1d.join(y7, how="inner").dropna()
    dts = ds_1d.index.get_level_values("datetime").unique().sort_values()
    n_dt = len(dts)
    dev_cut = int(n_dt * (5.0 / 7.0))  # within 70% Dev+Val: first 50/70 = Dev, embargo 30d, last 20/70 = Val
    embargo_bars = 30
    train_dts = dts[: max(10, dev_cut - embargo_bars)]
    val_dts = dts[dev_cut:]

    train_df = ds_1d[ds_1d.index.get_level_values("datetime").isin(train_dts)]
    val_df = ds_1d[ds_1d.index.get_level_values("datetime").isin(val_dts)]

    feature_cols = list(fmat_1d.columns)
    X_train = train_df[feature_cols].to_numpy(dtype=np.float64)
    y_train = train_df["y"].to_numpy(dtype=np.float64)
    X_val = val_df[feature_cols].to_numpy(dtype=np.float64)
    y_val = val_df["y"].to_numpy(dtype=np.float64)

    # Standardize using train stats only (causal)
    mu = np.mean(X_train, axis=0)
    sd = np.where(np.std(X_train, axis=0) > 1e-9, np.std(X_train, axis=0), 1.0)
    X_tr_z = np.clip((X_train - mu) / sd, -5.0, 5.0)
    X_va_z = np.clip((X_val - mu) / sd, -5.0, 5.0)

    # Rank training ICs strictly on train_df (zero Val leakage)
    train_ics = {col: float(scipy_stats.spearmanr(train_df[col], train_df["y"]).statistic) for col in feature_cols}
    top5_cols = sorted(feature_cols, key=lambda c: abs(train_ics.get(c, 0.0)), reverse=True)[:5]
    best1_col = top5_cols[0]

    # 1. Best Single Factor
    pred_single = np.sign(train_ics[best1_col]) * X_va_z[:, feature_cols.index(best1_col)]
    # 2. Equal-Weight Top-5
    pred_eq5 = np.mean([np.sign(train_ics[c]) * X_va_z[:, feature_cols.index(c)] for c in top5_cols], axis=0)
    # 3. Ridge Regression
    ridge = Ridge(alpha=100.0)
    ridge.fit(X_tr_z, y_train)
    pred_ridge = ridge.predict(X_va_z)
    # 4. LightGBM
    gbm = lgb.LGBMRegressor(
        n_estimators=80,
        max_depth=3,
        num_leaves=7,
        learning_rate=0.05,
        subsample=0.8,
        colsample_bytree=0.8,
        random_state=42,
        verbose=-1,
    )
    gbm.fit(X_tr_z, y_train)
    pred_lgb = gbm.predict(X_va_z)

    model_comparisons: List[Dict[str, Any]] = []
    # Also run Section 9 economic backtest on Val (20%) for SOL Perp 1d as representative executable check
    sol_val_full = split_dataframe(load_dataset("binanceusdm", "perp", "SOL", "1d"), "val")
    sol_val_idx = pd.DatetimeIndex(pd.to_datetime(sol_val_full["timestamp"], utc=True))
    sol_fdf = load_funding("SOL")
    sol_cm = get_cost_model("perp", "SOL", multiplier=1.0)

    for mname, preds in (
        (f"1_SingleFactor({best1_col})", pred_single),
        ("2_EqualWeight_Top5", pred_eq5),
        ("3_Ridge_Linear", pred_ridge),
        ("4_LightGBM", pred_lgb),
    ):
        ic_val = float(scipy_stats.spearmanr(preds, y_val).statistic)
        signed = np.sign(preds) * y_val
        nw = newey_west_tstat(signed, max_lag=7)

        # Economic simulation on SOL Val (20%)
        pred_series = pd.Series(preds, index=val_df.index).xs("SOL", level="instrument")
        sig_sol = pd.Series(np.where(pred_series > 0, 1.0, np.where(pred_series < 0, -1.0, 0.0)), index=pred_series.index)
        sig_sol = sig_sol.reindex(sol_val_idx).fillna(0.0)

        sim_exec = simulate_executable_strategy(sol_val_full, sig_sol, sol_cm, funding_df=sol_fdf, allow_short=True, lot_free_diagnostic=False)
        perf_exec = compute_performance_suite(sim_exec, n_boot=150, seed=42)
        vbt_val = run_vectorbt_screening(sol_val_full, sig_sol, "1d", fees=sol_cm.effective_one_way_rate)
        nt_val = run_native_nautilus_audit(sol_val_full, sig_sol, "SOL", "1d", sol_cm.effective_one_way_rate, allow_short=True)

        model_comparisons.append(
            {
                "model": mname,
                "val_oos_rank_ic": round(ic_val, 4) if np.isfinite(ic_val) else 0.0,
                "val_oos_hac_t": round(float(nw["t_stat"]), 3),
                "val_oos_p_value": round(float(nw["p_value"]), 6),
                "sol_val_exec_net_pct": perf_exec["net_return_pct"],
                "sol_val_exec_sharpe": perf_exec["sharpe"],
                "sol_val_exec_max_dd_pct": perf_exec["max_drawdown_pct"],
                "sol_val_vbt_net_pct": vbt_val["net_return_pct"],
                "sol_val_native_nt_net_pct": nt_val["native_net_return_pct"],
            }
        )

    out = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": BASELINE_COMMIT,
        "qlib_audit": qlib_audit,
        "data_provider_equivalence": {"1d": equiv_1d, "4h": equiv_4h},
        "alpha158_360_compatibility": alpha158_audit,
        "causality_prefix_invariance": causality_check,
        "budget_consumed": budget.summary(),
        "factor_catalog_count": len(FACTOR_CATALOG),
        "factor_evaluations_count": len(valid_evals),
        "promising_factors_count": len(promising_factors),
        "rejected_factors_count": len(rejected_factors),
        "top_factors_by_abs_ic": sorted(valid_evals, key=lambda x: abs(x["ic_spearman"]), reverse=True)[:15],
        "promising_factors": promising_factors,
        "purged_val_split": {"train_bars": int(len(train_dts)), "embargo_bars": embargo_bars, "val_bars": int(len(val_dts)), "top5_train_features": top5_cols},
        "model_comparisons_val_oos": model_comparisons,
        "rd_agent_audit": rd_audit,
    }
    (ARTIFACTS_DIR / "phase4_alpha_discovery.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    return out
