"""Phase 10 Tests: Standardized Monthly Net Return (% a.m.), Regression, CLI & Dashboard Preservation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT
from research.quant_lab.stats import compute_performance_suite
from tools.metrics import (
    MONTHLY_METRICS_CONTRACT_VERSION,
    compute_metrics,
    compute_monthly_return_metrics,
    compute_monthly_return_metrics_from_equity,
)


def test_monthly_metrics_deterministic_math():
    # Jan 2026: 31 days at +0.1% daily; Feb 2026: 28 days at -0.1% daily; Mar 2026: 31 days at +0.2% daily
    jan = pd.Series(np.full(31, 0.001), index=pd.date_range("2026-01-01", periods=31, freq="1D", tz="UTC"))
    feb = pd.Series(np.full(28, -0.001), index=pd.date_range("2026-02-01", periods=28, freq="1D", tz="UTC"))
    mar = pd.Series(np.full(31, 0.002), index=pd.date_range("2026-03-01", periods=31, freq="1D", tz="UTC"))
    rets = pd.concat([jan, feb, mar])

    m = compute_monthly_return_metrics(rets)
    assert m["contract_version"] == MONTHLY_METRICS_CONTRACT_VERSION
    assert m["months_count"] == 3
    assert m["profitable_months_count"] == 2
    assert m["profitable_months_pct"] == 66.67
    assert m["span_days"] == 90
    assert m["annualization_guard_applied"] is False

    exp_jan = round(((1.001**31) - 1.0) * 100.0, 4)
    exp_feb = round(((0.999**28) - 1.0) * 100.0, 4)
    exp_mar = round(((1.002**31) - 1.0) * 100.0, 4)

    assert m["monthly_return_pct"] == exp_mar
    assert m["median_monthly_return_pct"] == exp_jan
    assert m["best_month"] == {"month": "2026-03", "return_pct": exp_mar}
    assert m["worst_month"] == {"month": "2026-02", "return_pct": exp_feb}
    assert [h["month"] for h in m["monthly_returns_history"]] == ["2026-01", "2026-02", "2026-03"]
    assert all(not h["is_partial"] for h in m["monthly_returns_history"])

    # Trailing 30 calendar days from 2026-03-31 -> 2026-03-02..2026-03-31 (30 days in Mar)
    exp_30d = round(((1.002**30) - 1.0) * 100.0, 4)
    assert m["return_last_30d_pct"] == exp_30d

    total_factor = (1.001**31) * (0.999**28) * (1.002**31)
    exp_comp_m = round(((total_factor ** ((365.25 / 12.0) / 90.0)) - 1.0) * 100.0, 4)
    assert m["compound_monthly_return_pct"] == exp_comp_m


def test_monthly_metrics_edge_cases_and_equity_wrapper():
    empty = compute_monthly_return_metrics(pd.Series(dtype="float64"))
    assert empty["monthly_return_pct"] is None
    assert empty["monthly_returns_history"] == []
    assert empty["months_count"] == 0

    # Short 3-day window must suppress compound annualization extrapolation
    short_rets = pd.Series([0.01, -0.005, 0.02], index=pd.date_range("2026-05-01", periods=3, freq="1D", tz="UTC"))
    short_m = compute_monthly_return_metrics(short_rets)
    assert short_m["annualization_guard_applied"] is True
    assert short_m["compound_monthly_return_pct"] is None
    assert short_m["monthly_returns_history"][0]["is_partial"] is True
    assert short_m["monthly_returns_history"][0]["obs_days"] == 3

    # Equity curve wrapper equivalence
    idx = pd.date_range("2026-01-01", periods=45, freq="1D", tz="UTC")
    daily_r = pd.Series(np.full(44, 0.0015), index=idx[1:])
    eq = pd.Series(1000.0 * np.cumprod(np.concatenate([[1.0], 1.0 + daily_r.to_numpy()])), index=idx)
    m_ret = compute_monthly_return_metrics(daily_r)
    m_eq = compute_monthly_return_metrics_from_equity(eq)
    assert m_eq["monthly_return_pct"] == m_ret["monthly_return_pct"]
    assert m_eq["compound_monthly_return_pct"] == m_ret["compound_monthly_return_pct"]
    assert m_eq["return_last_30d_pct"] == m_ret["return_last_30d_pct"]


def test_backward_compatibility_compute_metrics_and_quant_lab_suite():
    idx = pd.date_range("2025-01-01", periods=91, freq="1D", tz="UTC")
    rng = np.random.default_rng(123)
    rets = pd.Series(rng.normal(0.001, 0.012, size=90), index=idx[1:])

    cm = compute_metrics(rets)
    legacy_cm_keys = {
        "periods",
        "cumulative_return_pct",
        "sharpe",
        "sortino",
        "calmar",
        "max_drawdown_pct",
        "win_rate_pct",
        "profit_factor",
        "var_95_pct",
        "cvar_95_pct",
    }
    assert legacy_cm_keys.issubset(cm.keys())
    additive_keys = {
        "monthly_return_pct",
        "compound_monthly_return_pct",
        "median_monthly_return_pct",
        "monthly_returns_history",
        "best_month",
        "worst_month",
        "profitable_months_pct",
        "return_last_30d_pct",
        "monthly_metrics",
    }
    assert additive_keys.issubset(cm.keys())

    eq = pd.Series(1000.0 * np.cumprod(np.concatenate([[1.0], 1.0 + rets.to_numpy()])), index=idx)
    sim_res = {
        "equity_curve": eq,
        "init_capital": 1000.0,
        "final_equity": float(eq.iloc[-1]),
        "years_span": 90.0 / 365.0,
        "net_return_pct": float((eq.iloc[-1] / 1000.0 - 1.0) * 100.0),
        "avg_exposure": 0.5,
        "trades": 12,
        "win_rate_pct": 58.33,
        "trade_pnls": [10.0, -4.0, 15.0],
    }
    suite = compute_performance_suite(sim_res, n_boot=50, seed=7)
    legacy_ql_keys = {
        "cagr_pct",
        "net_return_pct",
        "sharpe",
        "sharpe_ci_low",
        "sharpe_ci_high",
        "sortino",
        "calmar",
        "max_drawdown_pct",
        "return_per_unit_exposure_pct",
        "profit_factor",
        "win_rate_pct",
        "n_days",
    }
    assert legacy_ql_keys.issubset(suite.keys())
    assert suite["monthly_return_pct"] == cm["monthly_return_pct"]
    assert suite["best_month"] == cm["best_month"]


def test_phase10_artifacts_cli_and_preservation():
    rep_path = ARTIFACTS_DIR / "phase10_monthly_metrics_report.json"
    sum_path = ARTIFACTS_DIR / "phase10_summary.json"
    contract_doc = PROJECT_ROOT / "docs" / "quant-lab" / "phase10-monthly-metrics-contract.md"
    handoff_doc = PROJECT_ROOT / "docs" / "quant-lab" / "phase10-handoff.md"
    assert rep_path.exists()
    assert sum_path.exists()
    assert contract_doc.exists()
    assert handoff_doc.exists()

    summary = json.loads(sum_path.read_text(encoding="utf-8"))
    assert summary["phase"] == 10
    assert summary["contract_version"] == MONTHLY_METRICS_CONTRACT_VERSION
    assert summary["operations"]["dashboard_modified"] is False
    assert summary["operations"]["grid_expert_modified"] is False

    # Read-only CLI check
    proc = subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "tools_cli.py"), "quant-lab", "monthly-metrics"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    cli_payload = json.loads(proc.stdout)
    assert cli_payload["dashboard_modified"] is False
    assert set(cli_payload["tsmom_historical_dev_val_summary"].keys()) == {"TSM-A", "TSM-B", "TSM-C"}

    # Ensure Phase 10 metrics hooks were NOT wired into any dashboard or Grid Expert file
    diff_proc = subprocess.run(
        [
            "git",
            "diff",
            "--name-only",
            "HEAD",
            "--",
            "web_dashboard.py",
            "dashboard.py",
            "tools/grid_expert.py",
            "tools/grid_paper_runner.py",
            "research/quant_lab/artifacts/phase8_hypothesis_ledger.json",
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert diff_proc.stdout.strip() == ""

    dashboard_paths = [
        PROJECT_ROOT / "web_dashboard.py",
        PROJECT_ROOT / "dashboard.py",
        PROJECT_ROOT / "fast_dashboard.py",
        *(PROJECT_ROOT / "tui").rglob("*.py"),
    ]
    for p in dashboard_paths:
        if p.exists():
            txt = p.read_text(encoding="utf-8", errors="ignore")
            assert "compute_monthly_return_metrics" not in txt
            assert "monthly_metrics" not in txt
