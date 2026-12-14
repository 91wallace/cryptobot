"""Phase 10 Monthly Return Reporting & CLI Read-Only Aggregation.

Reuses canonical calculation primitives from `tools.metrics` and `research.quant_lab.stats`
without modifying dashboards, database schemas, Grid Expert, or frozen research artifacts.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.costs import get_cost_model, simulate_executable_strategy
from research.quant_lab.data_manager import load_dataset, load_funding, split_dataframe
from research.quant_lab.phase2.tsmom_validation import _build_candidate_signal
from research.quant_lab.phase3 import FROZEN_TSMOM_CANDIDATES
from research.quant_lab.phase3.tsmom_prospective_tracker import OBS_LOG_PATH, get_progress
from research.quant_lab.phase10 import PHASE10_BASELINE_COMMIT, PHASE10_STATUS
from research.quant_lab.stats import compute_performance_suite
from tools.metrics import (
    MONTHLY_METRICS_CONTRACT_VERSION,
    compute_metrics,
    compute_monthly_return_metrics,
    load_returns_from_bot_db,
)


def _compute_tsmom_historical_monthly() -> Dict[str, Dict[str, Any]]:
    """Compute standardized Dev+Val (< 2025-05-30) monthly metrics for preserved TSMOM candidates."""
    spec_path = ARTIFACTS_DIR / "kucoin_contract_specs.json"
    kucoin_specs = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.exists() else {}

    out: Dict[str, Dict[str, Any]] = {}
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
        sim = simulate_executable_strategy(
            df,
            sig,
            cm,
            contract_spec=spec,
            funding_df=fdf,
            allow_short=cfg["allow_short"],
            lot_free_diagnostic=False,
        )
        perf = compute_performance_suite(sim, n_boot=100, seed=42)
        out[cid] = {
            "candidate_id": cid,
            "asset": asset,
            "market": market,
            "timeframe": tf,
            "window": "dev_val (< 2025-05-30T00:00:00Z, holdout sealed)",
            "net_return_pct": perf["net_return_pct"],
            "cagr_pct": perf["cagr_pct"],
            "sharpe": perf["sharpe"],
            "max_drawdown_pct": perf["max_drawdown_pct"],
            "monthly_return_pct": perf["monthly_return_pct"],
            "compound_monthly_return_pct": perf["compound_monthly_return_pct"],
            "median_monthly_return_pct": perf["median_monthly_return_pct"],
            "monthly_returns_history": perf["monthly_returns_history"],
            "best_month": perf["best_month"],
            "worst_month": perf["worst_month"],
            "profitable_months_pct": perf["profitable_months_pct"],
            "return_last_30d_pct": perf["return_last_30d_pct"],
            "months_count": perf["months_count"],
            "profitable_months_count": perf["profitable_months_count"],
        }
    return out


def _compute_prospective_tsmom_monthly(
    *,
    obs_log_path: Path = OBS_LOG_PATH,
    progress_override: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Read-only standardized monthly view over TSMOM prospective observation log."""
    progress = progress_override if progress_override is not None else get_progress()
    obs_count = int(progress.get("prospective_observations", 0))
    semantic_notes = {
        "return_basis": "OBSERVED_MTM_NET_OF_COSTS_AND_FUNDING",
        "normalized_monthly_note": (
            "compound_monthly_return_pct is geometric normalized % a.m. over elapsed calendar days and is "
            "suppressed as null whenever span_days < 7 (never presented as realized return on short windows)."
        ),
    }
    if obs_count == 0 or not obs_log_path.exists():
        empty_contract = compute_monthly_return_metrics(pd.Series(dtype="float64"))
        return {
            "status": "AWAITING_FIRST_OBSERVATION",
            "prospective_observations": obs_count,
            "first_eligible_1d_candle_close_utc": progress.get("first_eligible_1d_candle_close_utc"),
            "cohorts": {},
            "default_empty_contract": empty_contract,
            **semantic_notes,
        }

    rows_by_cohort: Dict[str, List[Dict[str, Any]]] = {}
    with obs_log_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            rec = json.loads(line)
            cid = rec.get("cohort_id")
            if not cid:
                continue
            eq_val = rec.get("simulated_equity_usdt", rec.get("equity_usdt"))
            rows_by_cohort.setdefault(cid, []).append(
                {
                    "ts": rec.get("candle_close_utc") or rec.get("ts"),
                    "equity": eq_val,
                    "cost_usdt": float(rec.get("estimated_cost_usdt", 0.0) or 0.0),
                    "funding_usdt": float(rec.get("observed_funding_usdt", 0.0) or 0.0),
                    "state": rec.get("state", "UNKNOWN"),
                }
            )

    cohorts_monthly: Dict[str, Any] = {}
    for cid, pts in sorted(rows_by_cohort.items()):
        df = pd.DataFrame(pts).dropna(subset=["ts", "equity"])
        total_cost = round(float(df["cost_usdt"].sum()), 6) if not df.empty else 0.0
        total_funding = round(float(df["funding_usdt"].sum()), 6) if not df.empty else 0.0
        if len(df) >= 2:
            df["ts"] = pd.to_datetime(df["ts"], utc=True)
            df = df.sort_values("ts")
            eq = pd.Series(df["equity"].to_numpy(dtype=float), index=df["ts"])
            daily_rets = eq.pct_change().dropna()
            metrics = compute_monthly_return_metrics(daily_rets)
            observed_period_ret_pct = round(float((eq.iloc[-1] / eq.iloc[0] - 1.0) * 100.0), 4) if eq.iloc[0] > 0 else None
        else:
            metrics = compute_monthly_return_metrics(pd.Series(dtype="float64"))
            observed_period_ret_pct = None
        cohorts_monthly[cid] = {
            **metrics,
            "return_basis": "OBSERVED_MTM_NET_OF_COSTS_AND_FUNDING",
            "observed_period_return_pct": observed_period_ret_pct,
            "total_estimated_cost_usdt": total_cost,
            "total_observed_funding_usdt": total_funding,
            "latest_state": str(df["state"].iloc[-1]) if not df.empty else "UNKNOWN",
        }

    return {
        "status": "ACTIVE_OBSERVATION",
        "prospective_observations": obs_count,
        "first_eligible_1d_candle_close_utc": progress.get("first_eligible_1d_candle_close_utc"),
        "cohorts": cohorts_monthly,
        **semantic_notes,
    }


def _compute_local_bot_db_monthly(db_path: str = "data/bot.db") -> Dict[str, Any]:
    """Read-only standardized monthly metrics from local `data/bot.db` if trades exist."""
    returns = load_returns_from_bot_db(db_path=db_path)
    if len(returns) < 2:
        monthly = compute_monthly_return_metrics(returns)
        return {
            "status": "INSUFFICIENT_LOCAL_DB_TRADES",
            "db_path": db_path,
            "periods": int(len(returns)),
            "metrics": monthly,
        }
    full = compute_metrics(returns)
    return {
        "status": "OK",
        "db_path": db_path,
        "periods": int(len(returns)),
        "metrics": full["monthly_metrics"],
        "cumulative_return_pct": full["cumulative_return_pct"],
        "sharpe": full["sharpe"],
        "max_drawdown_pct": full["max_drawdown_pct"],
    }


def get_phase10_monthly_cli_view(db_path: str = "data/bot.db") -> Dict[str, Any]:
    """Return read-only CLI payload combining local DB and Phase 10 report summary."""
    report_path = ARTIFACTS_DIR / "phase10_monthly_metrics_report.json"
    local_db = _compute_local_bot_db_monthly(db_path=db_path)
    if report_path.exists():
        rep = json.loads(report_path.read_text(encoding="utf-8"))
        return {
            "contract_version": MONTHLY_METRICS_CONTRACT_VERSION,
            "generated_at_utc": rep.get("generated_at_utc"),
            "status": PHASE10_STATUS,
            "dashboard_modified": False,
            "local_bot_db": local_db,
            "tsmom_historical_dev_val_summary": {
                cid: {
                    "monthly_return_pct": data["monthly_return_pct"],
                    "compound_monthly_return_pct": data["compound_monthly_return_pct"],
                    "median_monthly_return_pct": data["median_monthly_return_pct"],
                    "best_month": data["best_month"],
                    "worst_month": data["worst_month"],
                    "profitable_months_pct": data["profitable_months_pct"],
                    "return_last_30d_pct": data["return_last_30d_pct"],
                    "months_count": data["months_count"],
                }
                for cid, data in rep.get("tsmom_historical_dev_val", {}).items()
            },
            "tsmom_prospective": rep.get("tsmom_prospective", {}),
        }
    return run_phase10_monthly_reporting(db_path=db_path)


def run_phase10_monthly_reporting(db_path: str = "data/bot.db") -> Dict[str, Any]:
    """Generate and persist Phase 10 monthly metrics reports without touching dashboards."""
    now_utc = datetime.now(timezone.utc).isoformat()
    tsmom_hist = _compute_tsmom_historical_monthly()
    tsmom_prosp = _compute_prospective_tsmom_monthly()
    local_db = _compute_local_bot_db_monthly(db_path=db_path)

    report = {
        "generated_at_utc": now_utc,
        "phase": 10,
        "baseline_commit": PHASE10_BASELINE_COMMIT,
        "status": PHASE10_STATUS,
        "contract_version": MONTHLY_METRICS_CONTRACT_VERSION,
        "dashboard_preservation": {
            "dashboard_modified": False,
            "deferred_to_future_phase": True,
            "preserved_modules": ["web_dashboard.py", "dashboard.py", "fast_dashboard.py", "tui/*"],
        },
        "tsmom_historical_dev_val": tsmom_hist,
        "tsmom_prospective": tsmom_prosp,
        "local_bot_db": local_db,
    }
    (ARTIFACTS_DIR / "phase10_monthly_metrics_report.json").write_text(
        json.dumps(report, indent=2),
        encoding="utf-8",
    )

    summary = {
        "generated_at_utc": now_utc,
        "project": "CryptoBot Quant Research Lab",
        "phase": 10,
        "baseline_commit": PHASE10_BASELINE_COMMIT,
        "status": PHASE10_STATUS,
        "contract_version": MONTHLY_METRICS_CONTRACT_VERSION,
        "tsmom_candidates_reported": list(tsmom_hist.keys()),
        "tsmom_prospective_status": tsmom_prosp["status"],
        "local_bot_db_status": local_db["status"],
        "operations": {
            "dashboard_modified": False,
            "db_schema_modified": False,
            "grid_expert_modified": False,
            "grid_expert_interrupted": False,
            "prior_ledgers_modified": False,
            "real_capital_authorized": False,
        },
    }
    (ARTIFACTS_DIR / "phase10_summary.json").write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )
    return report


if __name__ == "__main__":
    res = run_phase10_monthly_reporting()
    print(json.dumps({"status": res["status"], "candidates": list(res["tsmom_historical_dev_val"].keys())}, indent=2))
