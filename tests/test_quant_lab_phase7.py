"""Automated tests for Quant Research Lab Phase 7: Q09 Derivatives Positioning, Governance & L2 Profiles."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5.trade_flow_pipeline import assert_authorized_date_range
from research.quant_lab.phase6.governance_audit import benjamini_yekutieli
from research.quant_lab.phase7 import HOLDOUT_START_UTC, PRIMARY_TF_HORIZONS, Q09_UNIVERSE
from research.quant_lab.phase7.derivatives_data import aggregate_metrics_to_1h, parse_metrics_csv_bytes
from research.quant_lab.phase7.governance_and_ops import (
    audit_registry_anomalous_pvalues,
    build_l2_collection_profiles,
)
from research.quant_lab.phase7.q09_research import compute_q09_factors, verify_q09_prefix_invariance


def test_metrics_csv_parse_and_1h_causal_aggregation():
    csv_bytes = (
        "create_time,symbol,sum_open_interest,sum_open_interest_value,count_toptrader_long_short_ratio,"
        "sum_toptrader_long_short_ratio,count_long_short_ratio,sum_taker_long_short_vol_ratio\n"
        "2024-06-01 00:00:00,BTCUSDT,100.0,6000000.0,1.5,1.2,1.8,0.9\n"
        "2024-06-01 00:55:00,BTCUSDT,120.0,7200000.0,1.7,1.4,1.6,1.1\n"
    ).encode("utf-8")
    df_5m = parse_metrics_csv_bytes(csv_bytes)
    assert len(df_5m) == 2
    df_1h = aggregate_metrics_to_1h(df_5m)
    assert len(df_1h) == 1
    assert df_1h["sum_open_interest"].iloc[0] == pytest.approx(120.0)
    assert df_1h["sum_taker_long_short_vol_ratio"].iloc[0] == pytest.approx(1.0)


def test_all_11_q09_factors_strictly_causal_prefix_invariant():
    rng = np.random.default_rng(77)
    n = 400
    ts = pd.date_range("2024-01-01T00:00:00Z", periods=n, freq="4h", tz="UTC")
    px = 100.0 + np.cumsum(rng.normal(0.0, 0.5, n))
    df = pd.DataFrame(
        {
            "timestamp": ts,
            "open": px,
            "high": px + 1.0,
            "low": px - 1.0,
            "close": px,
            "volume": rng.uniform(1000.0, 5000.0, n),
            "sum_open_interest": 50000.0 + np.cumsum(rng.normal(0.0, 200.0, n)),
            "funding_rate": rng.normal(0.0001, 0.0002, n),
            "spot_perp_basis_bps": rng.normal(2.0, 5.0, n),
            "sum_toptrader_long_short_ratio": rng.uniform(0.8, 1.8, n),
            "sum_taker_long_short_vol_ratio": rng.uniform(0.7, 1.5, n),
        }
    )
    res = verify_q09_prefix_invariance(df, "4h", cutoff_idx=250)
    assert res["checked_factors"] == 11
    assert res["all_causal"] is True, f"Leaked factors: {res['leaked_factors']}"
    f_df, c_df = compute_q09_factors(df, "4h")
    assert len(f_df.columns) == 11
    assert "C_EMA200_TREND" in c_df.columns


def test_holdout_boundary_enforced():
    assert_authorized_date_range("2022-01-01", "2025-05-29")
    with pytest.raises(PermissionError):
        assert_authorized_date_range("2022-01-01", HOLDOUT_START_UTC[:10])


def test_coherent_dependent_fdr_not_deflated_by_pooling():
    q09_pvals = [0.002, 0.01, 0.25, 0.80]
    q_by = benjamini_yekutieli(q09_pvals)
    assert all(q >= p for q, p in zip(q_by, q09_pvals))


def test_section7_registry_pvalue_audit_and_l2_profiles():
    reg_audit = audit_registry_anomalous_pvalues()
    assert reg_audit["registry_jsonl_records"] >= 367
    assert reg_audit["exact_zero_pvalue_count"] == 5
    assert reg_audit["missing_pvalue_count"] == 8
    assert all(r["one_sided_alpha_p_value"] == 1.0 for r in reg_audit["exact_zero_records"])

    l2_profs = build_l2_collection_profiles()
    assert l2_profs["q08_b_classification"] == "DATA_INSUFFICIENT"
    assert l2_profs["persistent_l2_daemon_started"] is False
    assert l2_profs["oracle_grid_expert_vm_used"] is False
    assert l2_profs["profiles"]["pilot_24h"]["recommended_storage_with_25pct_reserve_gb"] == pytest.approx(2.75)
    assert l2_profs["profiles"]["pilot_7d"]["recommended_storage_with_25pct_reserve_gb"] == pytest.approx(19.25)
    assert l2_profs["profiles"]["collection_90d"]["recommended_storage_with_25pct_reserve_gb"] == pytest.approx(247.5)


def test_grid_expert_untouched_and_phase7_artifacts_consistent():
    diff_out = subprocess.check_output(
        ["git", "diff", "--name-only", "HEAD", "--", "tools/grid_expert.py", "tools/grid_paper_runner.py"],
        text=True,
    ).strip()
    assert diff_out == ""

    summary_path = ARTIFACTS_DIR / "phase7_summary.json"
    if summary_path.exists():
        s = json.loads(summary_path.read_text(encoding="utf-8"))
        assert s["q08_a_formal_status"] == "CLOSE_Q08_A_NO_ECONOMIC_EDGE"
        assert s["q08_b_status"] == "DATA_INSUFFICIENT"
        assert s["operations"]["grid_expert_modified"] is False
        assert s["operations"]["persistent_l2_daemon_started"] is False
        assert s["q09_summary"]["active_hypotheses_tested"] == 11 * len(Q09_UNIVERSE) * sum(len(v) for v in PRIMARY_TF_HORIZONS.values())
