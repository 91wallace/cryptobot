"""Automated Phase 4 tests: 24/7 calendar, Qlib provider, prefix invariance, isolation, budgets & CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase3.tsmom_prospective_tracker import PROSPECTIVE_DIR
from research.quant_lab.phase4.alpha_discovery import (
    FACTOR_CATALOG,
    BudgetTracker,
    validate_hypothesis_code_ast,
    verify_factor_prefix_invariance,
)
from research.quant_lab.phase4.qlib_crypto_provider import AuthorizedDataGuard, CryptoQlibDataProvider


def test_crypto_24_7_calendar_and_qlib_provider_equivalence():
    prov = CryptoQlibDataProvider(split="dev_val")
    cal = prov.calendar("1d")
    assert cal.tz is not None
    assert cal.is_monotonic_increasing
    # 24/7 crypto calendar includes Saturdays and Sundays (dayofweek 5 and 6)
    assert {5, 6}.issubset(set(cal.dayofweek.unique()))

    eq_1d = prov.verify_equivalence(timeframe="1d", market="perp")
    assert eq_1d["equivalent"] is True
    assert eq_1d["max_close_abs_diff"] < 1e-12


def test_factor_causality_and_prefix_invariance():
    prov = CryptoQlibDataProvider(split="dev_val")
    panel = prov.load_features_panel(timeframe="1d", market="perp")
    btc = panel.xs("BTC", level="instrument")["close"]
    sol = panel.xs("SOL", level="instrument").copy()
    sol["timestamp"] = sol.index
    res = verify_factor_prefix_invariance(sol, btc, "1d", cutoff_idx=300)
    assert res["checked_factors"] == len(FACTOR_CATALOG) == 22
    assert res["all_causal"] is True
    assert res["leaked_factors"] == []


def test_holdout_and_prospective_isolation_and_ast_guard():
    with pytest.raises(PermissionError):
        CryptoQlibDataProvider(split="holdout")
    with pytest.raises(PermissionError):
        CryptoQlibDataProvider(split="full")

    bad_df = pd.DataFrame({"timestamp": [pd.Timestamp("2026-12-05T00:00:00Z")]})
    with pytest.raises(PermissionError):
        AuthorizedDataGuard.validate_end_timestamp(bad_df)

    assert validate_hypothesis_code_ast("sig = close.pct_change(5)")["valid"] is True
    assert validate_hypothesis_code_ast("sig = close.shift(-1)")["valid"] is False
    assert validate_hypothesis_code_ast("x = open('holdout.csv')")["valid"] is False


def test_budget_limits_and_registry_preservation():
    bt = BudgetTracker()
    for _ in range(30):
        bt.consume_classical_factor()
    with pytest.raises(RuntimeError):
        bt.consume_classical_factor()

    for _ in range(3):
        bt.consume_model_class()
    with pytest.raises(RuntimeError):
        bt.consume_model_class()

    reg = json.loads((ARTIFACTS_DIR / "registry_summary.json").read_text(encoding="utf-8"))
    assert reg["total_experiments"] >= 356


def test_native_tsmom_audit_external_anchor_and_unavailable_data():
    anchor = json.loads((PROSPECTIVE_DIR / "external_anchor.json").read_text(encoding="utf-8"))
    assert anchor["cohorts_manifest_lock_hash"] is not None
    assert anchor["observations_rows"] == 0

    sd = json.loads((ARTIFACTS_DIR / "phase4_specialized_data.json").read_text(encoding="utf-8"))
    assert sd["Q06_VOL_RISK_PREMIUM"]["status"] == "DATA_INSUFFICIENT"
    assert sd["Q08_OFI"]["status"] == "DATA_INSUFFICIENT"
    assert sd["Q06_VOL_RISK_PREMIUM"]["daemon_or_purchase_triggered"] is False


def test_phase4_cli_integration():
    for action in ("factors", "models", "causality-audit"):
        proc = subprocess.run(
            [sys.executable, "tools_cli.py", "quant-lab", action],
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.returncode == 0
        assert len(proc.stdout.strip()) > 10
