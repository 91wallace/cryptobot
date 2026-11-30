"""Automated tests for Quant Research Lab Phase 9: Consolidation, Prospective Idempotency & Invariants."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone

import pytest

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase3.tsmom_prospective_tracker import PROSPECTIVE_DIR, update_prospective
from research.quant_lab.phase5.trade_flow_pipeline import assert_authorized_date_range
from research.quant_lab.phase6.tsmom_check import EXPECTED_FROZEN_HASHES
from research.quant_lab.phase9 import PHASE9_STATUS
from research.quant_lab.phase9.consolidation import get_consolidated_observability_view


def test_ledger_integrity_and_prior_checkpoints_preserved():
    p8_led = json.loads((ARTIFACTS_DIR / "phase8_hypothesis_ledger.json").read_text(encoding="utf-8"))
    assert len(p8_led["entries"]) == 1215
    assert p8_led["cumulative_active_fdr_denominator"] == 987
    assert p8_led["fdr_reset_occurred"] is False

    reg_count = sum(1 for line in (ARTIFACTS_DIR / "registry.jsonl").open("r", encoding="utf-8") if line.strip())
    assert reg_count == 367

    for commit_hash in ("e5493f7", "c174ea5", "80ed05a", "68ee750"):
        res = subprocess.run(["git", "rev-parse", "--verify", f"{commit_hash}^{{commit}}"], capture_output=True, text=True)
        assert res.returncode == 0, f"Missing checkpoint {commit_hash}"


def test_tsmom_cohorts_immutability_and_sha256_chain():
    manifest = json.loads((PROSPECTIVE_DIR / "cohorts_manifest.json").read_text(encoding="utf-8"))
    cohorts = manifest["cohorts"]
    assert len(cohorts) == 15
    for cid, exp_hash in EXPECTED_FROZEN_HASHES.items():
        assert cohorts[f"{cid}_E1_00"]["config"]["phase1_experiment_id"] == exp_hash

    obs_view = get_consolidated_observability_view()
    chain = obs_view["layers_separated"]["prospective_observation_tsmom"]["audit_chain_integrity"]
    assert chain["valid"] is True
    assert chain["duplicates"] == 0


def test_prospective_update_idempotent_before_dec1_and_holdout_isolated():
    # Calling update_prospective before 2026-12-01T00:00:00Z must NOT record/fabricate any prospective observation
    res1 = update_prospective(now_utc=datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc))
    res2 = update_prospective(now_utc=datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc))
    assert res1["new_observations_recorded"] == 0
    assert res2["new_observations_recorded"] == 0
    assert res2["integrity_valid"] is True

    with pytest.raises(PermissionError):
        assert_authorized_date_range("2025-05-01", "2025-05-30")


def test_cli_overview_readonly_and_grid_expert_isolated():
    proc = subprocess.run(
        [".\\.venv_tools\\Scripts\\python.exe", "tools_cli.py", "quant-lab", "overview"],
        capture_output=True,
        text=True,
        check=True,
    )
    payload = json.loads(proc.stdout)
    assert payload["read_only"] is True
    assert "paper_trading_live_grid_expert" in payload["layers_separated"]
    assert "prospective_observation_tsmom" in payload["layers_separated"]
    assert payload["layers_separated"]["backtest_and_theoretical_portfolios"]["approval_status"] == "THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE"

    diff_out = subprocess.check_output(
        ["git", "diff", "--name-only", "HEAD", "--", "tools/grid_expert.py", "tools/grid_paper_runner.py"],
        text=True,
    ).strip()
    assert diff_out == ""

    summary_path = ARTIFACTS_DIR / "phase9_summary.json"
    if summary_path.exists():
        s = json.loads(summary_path.read_text(encoding="utf-8"))
        assert s["status"] == PHASE9_STATUS
        assert s["operations"]["grid_expert_modified"] is False
        assert s["operations"]["persistent_l2_daemon_started"] is False
        assert s["operations"]["prospective_scheduler_activated"] is False
        assert s["operations"]["real_capital_authorized"] is False
