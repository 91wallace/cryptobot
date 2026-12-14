"""Automated Phase 3 tests: prospective boundary, immutability, idempotency, idle yield, non-atomic legs & CLI."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from research.quant_lab.phase2.funding_carry_ledger import TwoLegCarryConfig
from research.quant_lab.phase3 import PROSPECTIVE_FREEZE_UTC
from research.quant_lab.phase3.funding_carry_efficiency import (
    IdleYieldFrictionConfig,
    simulate_carry_with_idle_yield,
    simulate_non_atomic_execution_stress,
)
from research.quant_lab.phase3.tsmom_prospective_tracker import (
    CHECKPOINT_PATH,
    MANIFEST_PATH,
    OBS_LOG_PATH,
    PROSPECTIVE_DIR,
    audit_integrity,
    build_cohorts_spec,
    init_cohorts,
    update_prospective,
)


def _make_daily_frames(last_date_str: str = "2026-12-02", n_warmup: int = 380) -> dict[str, pd.DataFrame]:
    end = pd.Timestamp(last_date_str, tz="UTC")
    idx = pd.date_range(end=end, periods=n_warmup, freq="1D", tz="UTC")
    rng = np.random.default_rng(7)
    closes = 100.0 * np.exp(np.cumsum(rng.normal(0.001, 0.02, size=n_warmup)))
    opens = np.roll(closes, 1)
    opens[0] = 100.0
    base_df = pd.DataFrame(
        {
            "timestamp": idx,
            "open": opens,
            "high": np.maximum(opens, closes) * 1.01,
            "low": np.minimum(opens, closes) * 0.99,
            "close": closes,
            "volume": np.full(n_warmup, 5000.0),
            "candle_close_utc": idx + pd.Timedelta(days=1),
            "provenance": "synthetic_test_only",
        },
        index=idx,
    )
    return {"SOL_spot": base_df.copy(), "BTC_spot": base_df.copy(), "SOL_perp": base_df.copy()}


def test_prospective_boundary_incomplete_candles_idempotency_and_tamper(tmp_path: Path, monkeypatch):
    # Redirect prospective storage paths to tmp_path so real prospective logs stay untouched
    import research.quant_lab.phase3.tsmom_prospective_tracker as tr

    monkeypatch.setattr(tr, "PROSPECTIVE_DIR", tmp_path)
    monkeypatch.setattr(tr, "MANIFEST_PATH", tmp_path / "cohorts_manifest.json")
    monkeypatch.setattr(tr, "OBS_LOG_PATH", tmp_path / "observations.jsonl")
    monkeypatch.setattr(tr, "CHECKPOINT_PATH", tmp_path / "checkpoint.json")

    tr.init_cohorts(force=False)
    frames = _make_daily_frames("2026-12-01")
    # Set now_utc = 2026-12-01T12:00Z -> pass full frames including 2026-12-01 (incomplete, closes 2026-12-02T00:00Z -> must be rejected!)
    # Candle 2026-11-29 opened before freeze -> rejected; Candle 2026-11-30 opened > freeze and closed 2026-12-01T00:00Z -> 15 cohorts * 1 bar = 15 rows!
    now1 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    r1 = tr.update_prospective(now_utc=now1, override_market_frames=frames)
    assert r1["new_observations_recorded"] == 15
    assert r1["integrity_valid"] is True

    # Idempotency: running again at same now_utc adds 0 rows
    r2 = tr.update_prospective(now_utc=now1, override_market_frames=frames)
    assert r2["new_observations_recorded"] == 0
    assert r2["total_logged_rows"] == 15

    # Resumption at next day adds next closed bar (15 more rows -> 30 total)
    now2 = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)
    r3 = tr.update_prospective(now_utc=now2, override_market_frames=frames)
    assert r3["new_observations_recorded"] == 15
    assert r3["total_logged_rows"] == 30

    # Tamper protection: modifying 1 character in observations.jsonl breaks hash chain
    txt = (tmp_path / "observations.jsonl").read_text(encoding="utf-8")
    (tmp_path / "observations.jsonl").write_text(txt.replace('"ACTIVE"', '"CASH"', 1) if '"ACTIVE"' in txt else txt.replace('"CASH"', '"ACTIVE"', 1), encoding="utf-8")
    assert tr.audit_integrity()["hash_chain"]["valid"] is False

    # Config immutability lock check
    m = json.loads((tmp_path / "cohorts_manifest.json").read_text(encoding="utf-8"))
    m["manifest_lock_hash"] = "tampered"
    (tmp_path / "cohorts_manifest.json").write_text(json.dumps(m), encoding="utf-8")
    with pytest.raises(RuntimeError):
        tr.init_cohorts(force=False)


def test_idle_yield_no_double_counting_and_redemption_lag():
    idx = pd.date_range("2025-01-01", periods=24 * 60, freq="1h", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": idx,
            "spot_open": np.full(len(idx), 100.0),
            "spot_high": np.full(len(idx), 100.1),
            "spot_low": np.full(len(idx), 99.9),
            "spot_close": np.full(len(idx), 100.0),
            "perp_open": np.full(len(idx), 100.0),
            "perp_high": np.full(len(idx), 100.1),
            "perp_low": np.full(len(idx), 99.9),
            "perp_close": np.full(len(idx), 100.0),
            "mark_high": np.full(len(idx), 100.1),
            "mark_low": np.full(len(idx), 99.9),
            "mark_close": np.full(len(idx), 100.0),
            "funding_rate": np.zeros(len(idx)),
            "is_funding_bar": (idx.hour % 8) == 0,
        },
        index=idx,
    )
    carry_cfg = TwoLegCarryConfig(init_capital=1000.0, spot_taker_fee=0.0, perp_taker_fee=0.0, half_spread_slip=0.0, contract_size=0.01)

    # 100% deployed signal -> MUST earn exactly 0.0 idle yield (no double counting!)
    sig_always = pd.Series(1.0, index=idx)
    res_always = simulate_carry_with_idle_yield(
        df, sig_always, carry_cfg, IdleYieldFrictionConfig(apy=0.08, redemption_lag_hours=24, transfer_cost_bps=2.0)
    )
    assert res_always["idle_yield_earned_usdt"] == 0.0
    assert res_always["eligible_idle_pct"] == 0.0

    # 100% flat signal -> first 24h redemption lag earns 0, remaining ~59 days earn yield net of transfer cost & haircut
    sig_flat = pd.Series(0.0, index=idx)
    res_flat = simulate_carry_with_idle_yield(
        df, sig_flat, carry_cfg, IdleYieldFrictionConfig(apy=0.04, redemption_lag_hours=24, transfer_cost_bps=2.0, collateral_haircut=0.05)
    )
    assert res_flat["idle_yield_earned_usdt"] > 0.0
    assert res_flat["eligible_idle_pct"] < 99.0  # 24h lag excluded
    assert res_flat["incremental_return_over_cash_pct"] < 0.0  # 5% haircut + lag + transfer < 100% cash


def test_non_atomic_two_leg_exposure_and_audit_reconciliation():
    idx = pd.date_range("2025-01-01", periods=48, freq="1h", tz="UTC")
    df = pd.DataFrame(
        {
            "timestamp": idx,
            "spot_open": np.full(48, 100.0),
            "spot_high": np.full(48, 101.0),
            "spot_low": np.full(48, 99.0),
            "spot_close": np.full(48, 100.0),
            "perp_open": np.full(48, 100.0),
            "perp_high": np.full(48, 101.0),
            "perp_low": np.full(48, 99.0),
            "perp_close": np.full(48, 100.0),
            "mark_high": np.full(48, 101.0),
            "mark_low": np.full(48, 99.0),
            "mark_close": np.full(48, 100.0),
            "funding_rate": np.zeros(48),
            "is_funding_bar": (idx.hour % 8) == 0,
        },
        index=idx,
    )
    sig = pd.Series(1.0, index=idx)
    cfg = TwoLegCarryConfig(init_capital=1000.0, contract_size=0.01)
    na = simulate_non_atomic_execution_stress(df, sig, cfg)
    assert na["atomic_guarantee_assumed"] is False
    assert na["naked_cap_5pct_breached_on_fail"] is True


def test_holdouts_and_phase3_artifacts_and_cli_integration():
    assert build_cohorts_spec()["prospective_freeze_utc"] == PROSPECTIVE_FREEZE_UTC
    assert MANIFEST_PATH.exists()
    assert audit_integrity()["manifest_lock_intact"] is True

    # Verify CLI subcommands execute cleanly without private credentials or real orders
    for action in ("candidates", "status", "audit"):
        proc = subprocess.run(
            [sys.executable, "tools_cli.py", "quant-lab", action],
            capture_output=True,
            text=True,
            check=True,
        )
        assert proc.returncode == 0
        assert len(proc.stdout.strip()) > 10
