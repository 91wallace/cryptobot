"""Automated tests for Quant Research Lab Phase 8: Q10 Broad-Universe Momentum, PIT Causality & Governance."""

from __future__ import annotations

import json
import subprocess

import numpy as np
import pandas as pd
import pytest

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5.trade_flow_pipeline import assert_authorized_date_range
from research.quant_lab.phase8 import DELISTING_HAIRCUT, HOLDOUT_START_UTC
from research.quant_lab.phase8.broad_universe_data import get_pit_members, parse_spot_klines_csv_bytes
from research.quant_lab.phase8.q10_research import (
    _precompute_daily_features,
    simulate_pit_portfolio,
    verify_q10_prefix_invariance,
)


def test_spot_klines_parser_handles_ms_and_us_timestamps():
    csv_bytes = (
        "1640995200000,46000.0,47000.0,45500.0,46800.0,1000.0,1641081599999,46500000.0,100,500.0,23250000.0,0\n"
        "1735689600000000,93000.0,94000.0,92500.0,93500.0,800.0,1735775999999999,74800000.0,90,400.0,37400000.0,0\n"
    ).encode("utf-8")
    df = parse_spot_klines_csv_bytes(csv_bytes)
    assert len(df) == 2
    assert df["timestamp"].iloc[0] == pd.Timestamp("2022-01-01T00:00:00Z")
    assert df["timestamp"].iloc[1] == pd.Timestamp("2025-01-01T00:00:00Z")


def test_q10_pit_selection_delisting_haircut_and_prefix_invariance():
    rng = np.random.default_rng(99)
    n = 460
    dates = pd.date_range("2022-01-01", periods=n, freq="1D", tz="UTC")
    syms = [f"COIN{i}USDT" for i in range(10)]
    close_data = {}
    open_data = {}
    qvol_data = {}
    act_data = {}
    for i, s in enumerate(syms):
        px = 50.0 + np.cumsum(rng.normal(0.05, 1.0, n))
        px = np.maximum(px, 1.0)
        close_data[s] = px
        open_data[s] = px * 0.999
        qvol_data[s] = np.full(n, 1e6 * (10 - i))
        act = np.ones(n, dtype=bool)
        if i == 0:
            # Simulate delisting of top-liquid COIN0USDT at index 420
            act[420:] = False
            close_data[s][420:] = np.nan
            open_data[s][420:] = np.nan
        act_data[s] = act

    close_df = pd.DataFrame(close_data, index=dates)
    open_df = pd.DataFrame(open_data, index=dates)
    qvol_df = pd.DataFrame(qvol_data, index=dates)
    active_df = pd.DataFrame(act_data, index=dates)

    # Prefix invariance across all 11 strategies
    caus = verify_q10_prefix_invariance(close_df, qvol_df, active_df, cutoff_idx=350)
    assert caus["checked_strategies"] == 11
    assert caus["all_causal"] is True, f"Leaked: {caus['leaked']}"

    # At index 420, COIN0USDT is delisted and must be excluded from PIT selection
    pit_before = get_pit_members(419, 5, qvol_df, active_df)
    pit_after = get_pit_members(420, 5, qvol_df, active_df)
    assert "COIN0USDT" in pit_before
    assert "COIN0USDT" not in pit_after

    # Simulate portfolio holding COIN0USDT across delisting index 420 -> triggers DELISTING_HAIRCUT
    feats = _precompute_daily_features(close_df)
    sim = simulate_pit_portfolio(
        "CTRL_EW_PIT", 5, "M", 380, 440, close_df, open_df, qvol_df, active_df, feats, 0.0025
    )
    assert sim["delisting_exits_triggered"] >= 1
    assert DELISTING_HAIRCUT == pytest.approx(0.05)


def test_holdout_boundary_enforced_in_phase8():
    assert_authorized_date_range("2021-01-01", "2025-05-29")
    with pytest.raises(PermissionError):
        assert_authorized_date_range("2021-01-01", HOLDOUT_START_UTC[:10])


def test_phase8_ledger_continuity_tsmom_l2_and_grid_expert_isolation():
    diff_out = subprocess.check_output(
        ["git", "diff", "--name-only", "HEAD", "--", "tools/grid_expert.py", "tools/grid_paper_runner.py"],
        text=True,
    ).strip()
    assert diff_out == ""

    summary_path = ARTIFACTS_DIR / "phase8_summary.json"
    if summary_path.exists():
        s = json.loads(summary_path.read_text(encoding="utf-8"))
        assert s["q10_summary"]["active_hypotheses_tested"] == 66
        assert s["ledger_total_entries"] >= 1140 + 66
        assert s["ledger_cumulative_active"] == 921 + 66
        assert s["operations"]["grid_expert_modified"] is False
        assert s["operations"]["persistent_l2_daemon_started"] is False
        assert s["operations"]["real_capital_authorized"] is False
