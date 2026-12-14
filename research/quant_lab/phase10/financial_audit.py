"""Phase 10B: Financial Consistency Audit for Standardized Monthly Return Metrics."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pandas as pd

from research.quant_lab import ARTIFACTS_DIR
from tools.metrics import (
    MONTHLY_METRICS_CONTRACT_VERSION,
    compute_monthly_return_metrics,
    compute_monthly_return_metrics_from_equity,
)


def _check(name: str, passed: bool, details: Dict[str, Any]) -> Dict[str, Any]:
    return {"scenario": name, "passed": bool(passed), "details": details}


def run_financial_consistency_audit(*, write_artifact: bool = True, artifacts_dir: Path = ARTIFACTS_DIR) -> Dict[str, Any]:
    """Validate 7 mandatory financial consistency scenarios against canonical Contract 1.0.0."""
    scenarios: List[Dict[str, Any]] = []

    # 1. Complete and partial months
    jan = pd.Series(np.full(31, 0.001), index=pd.date_range("2026-01-01", periods=31, freq="1D", tz="UTC"))
    feb_part = pd.Series(np.full(10, 0.002), index=pd.date_range("2026-02-01", periods=10, freq="1D", tz="UTC"))
    s1 = compute_monthly_return_metrics(pd.concat([jan, feb_part]))
    h1 = s1["monthly_returns_history"]
    p1 = (
        len(h1) == 2
        and h1[0]["is_partial"] is False
        and h1[0]["obs_days"] == 31
        and h1[1]["is_partial"] is True
        and h1[1]["obs_days"] == 10
        and abs(h1[1]["return_pct"] - round(((1.002**10) - 1.0) * 100.0, 4)) < 1e-6
    )
    scenarios.append(_check("complete_and_partial_months", p1, {"history": h1, "compound_monthly_return_pct": s1["compound_monthly_return_pct"]}))

    # 2. Months without operations (cash-only 0% idle month)
    m1 = pd.Series(np.full(31, 0.002), index=pd.date_range("2026-01-01", periods=31, freq="1D", tz="UTC"))
    m2_idle = pd.Series(np.zeros(28), index=pd.date_range("2026-02-01", periods=28, freq="1D", tz="UTC"))
    m3 = pd.Series(np.full(31, -0.001), index=pd.date_range("2026-03-01", periods=31, freq="1D", tz="UTC"))
    s2 = compute_monthly_return_metrics(pd.concat([m1, m2_idle, m3]))
    h2 = s2["monthly_returns_history"]
    p2 = (
        s2["months_count"] == 3
        and h2[1]["return_pct"] == 0.0
        and s2["profitable_months_count"] == 1
        and s2["profitable_months_pct"] == 33.33
        and s2["median_monthly_return_pct"] == 0.0
    )
    scenarios.append(_check("zero_trade_months", p2, {"history": h2, "profitable_months_pct": s2["profitable_months_pct"], "median_monthly_return_pct": s2["median_monthly_return_pct"]}))

    # 3. Capital in cash dilution (50% deployed + 50% idle USDT cash)
    idx3 = pd.date_range("2026-01-01", periods=31, freq="1D", tz="UTC")
    deployed_rets = np.full(30, 0.01)  # +1%/day on deployed half only
    eq_deployed = 500.0 * np.cumprod(np.concatenate([[1.0], 1.0 + deployed_rets]))
    eq_total = pd.Series(500.0 + eq_deployed, index=idx3)  # 500 idle cash + deployed equity
    s3 = compute_monthly_return_metrics_from_equity(eq_total)
    expected_total_ret = round(float((eq_total.iloc[-1] / eq_total.iloc[0] - 1.0) * 100.0), 4)
    deployed_only_ret = round(float(((1.01**30) - 1.0) * 100.0), 4)
    p3 = (
        s3["monthly_return_pct"] is not None
        and abs(s3["monthly_return_pct"] - expected_total_ret) < 1e-3
        and s3["monthly_return_pct"] < deployed_only_ret * 0.65
    )
    scenarios.append(_check("cash_capital_dilution", p3, {"portfolio_return_pct": s3["monthly_return_pct"], "expected_total_ret_pct": expected_total_ret, "deployed_only_ret_pct": deployed_only_ret}))

    # 4. Open positions marked-to-market (MTM unrealized != realized)
    idx4 = pd.date_range("2026-01-01", periods=31, freq="1D", tz="UTC")
    # Position opened on day 1 stays open at month-end with +5% MTM gain, realized_pnl = 0.0
    eq4 = pd.Series(np.linspace(1000.0, 1050.0, 31), index=idx4)
    s4 = compute_monthly_return_metrics_from_equity(eq4)
    realized_return_pct = 0.0
    observed_mtm_return_pct = s4["monthly_return_pct"]
    p4 = observed_mtm_return_pct is not None and abs(observed_mtm_return_pct - 5.0) < 1e-3 and realized_return_pct == 0.0
    scenarios.append(_check("open_positions_mtm", p4, {"realized_return_pct": realized_return_pct, "observed_mtm_return_pct": observed_mtm_return_pct}))

    # 5. Commissions & 8h funding netting
    idx5 = pd.date_range("2026-01-01", periods=31, freq="1D", tz="UTC")
    gross_daily = np.full(30, 0.002)
    eq5_gross = pd.Series(1000.0 * np.cumprod(np.concatenate([[1.0], 1.0 + gross_daily])), index=idx5)
    # Apply 10 bps commission drag on day 1 & day 30 + 3 bps/day funding drag
    net_daily = gross_daily - 0.0003
    net_daily[0] -= 0.0010
    net_daily[-1] -= 0.0010
    eq5_net = pd.Series(1000.0 * np.cumprod(np.concatenate([[1.0], 1.0 + net_daily])), index=idx5)
    s5_gross = compute_monthly_return_metrics_from_equity(eq5_gross)
    s5_net = compute_monthly_return_metrics_from_equity(eq5_net)
    p5 = (
        s5_gross["monthly_return_pct"] is not None
        and s5_net["monthly_return_pct"] is not None
        and s5_net["monthly_return_pct"] < s5_gross["monthly_return_pct"]
    )
    scenarios.append(_check("fees_and_funding_netting", p5, {"gross_monthly_pct": s5_gross["monthly_return_pct"], "net_monthly_pct": s5_net["monthly_return_pct"]}))

    # 6. Absence of data / sparse series
    s6_empty = compute_monthly_return_metrics(pd.Series(dtype="float64"))
    s6_nan = compute_monthly_return_metrics(pd.Series([np.nan, np.nan], index=pd.date_range("2026-01-01", periods=2, freq="1D", tz="UTC")))
    s6_single = compute_monthly_return_metrics_from_equity(pd.Series([1000.0], index=pd.date_range("2026-01-01", periods=1, freq="1D", tz="UTC")))
    p6 = (
        s6_empty["monthly_return_pct"] is None
        and s6_empty["monthly_returns_history"] == []
        and s6_nan["monthly_return_pct"] is None
        and s6_single["monthly_return_pct"] is None
    )
    scenarios.append(_check("missing_data_and_sparse_series", p6, {"empty_months": s6_empty["months_count"], "nan_months": s6_nan["months_count"], "single_eq_months": s6_single["months_count"]}))

    # 7. Short-window extrapolation guard & realized vs observed vs normalized distinction.
    # Use a window inside one calendar month: monthly_return_pct is the latest calendar
    # month by contract, so only then does it equal the whole observed-period return.
    short_idx = pd.date_range("2026-11-02", periods=4, freq="1D", tz="UTC")
    short_eq = pd.Series([100.0, 100.4, 100.9, 101.5], index=short_idx)
    s7 = compute_monthly_return_metrics_from_equity(short_eq)
    observed_period_ret = round(float((short_eq.iloc[-1] / short_eq.iloc[0] - 1.0) * 100.0), 4)
    # Cross-month window documents the contract: monthly_return_pct is the last month only.
    cross_idx = pd.date_range("2026-11-28", periods=4, freq="1D", tz="UTC")
    cross_eq = pd.Series([100.0, 100.4, 100.9, 101.5], index=cross_idx)
    s7_cross = compute_monthly_return_metrics_from_equity(cross_eq)
    cross_last_month_ret = round(float((cross_eq.iloc[-1] / cross_eq.iloc[2] - 1.0) * 100.0), 4)
    p7 = (
        s7["annualization_guard_applied"] is True
        and s7["compound_monthly_return_pct"] is None
        and s7["months_count"] == 1
        and abs(s7["monthly_return_pct"] - observed_period_ret) < 1e-4
        and s7_cross["months_count"] == 2
        and abs(s7_cross["monthly_return_pct"] - cross_last_month_ret) < 1e-4
    )
    scenarios.append(
        _check(
            "short_window_no_extrapolation",
            p7,
            {
                "span_days": s7["span_days"],
                "annualization_guard_applied": s7["annualization_guard_applied"],
                "realized_return_pct": 0.0,
                "observed_period_return_pct": observed_period_ret,
                "normalized_monthly_return_pct": s7["compound_monthly_return_pct"],
                "cross_month_last_month_return_pct": s7_cross["monthly_return_pct"],
                "cross_month_expected_last_month_return_pct": cross_last_month_ret,
            },
        )
    )

    all_passed = all(sc["passed"] for sc in scenarios)
    report = {
        "audited_at_utc": datetime.now(timezone.utc).isoformat(),
        "contract_version": MONTHLY_METRICS_CONTRACT_VERSION,
        "total_scenarios": len(scenarios),
        "passed_scenarios": sum(1 for sc in scenarios if sc["passed"]),
        "all_passed": all_passed,
        "scenarios": scenarios,
    }
    if write_artifact:
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        (artifacts_dir / "phase10_financial_audit.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    res = run_financial_consistency_audit()
    print(json.dumps({"all_passed": res["all_passed"], "passed": f"{res['passed_scenarios']}/{res['total_scenarios']}"}, indent=2))
