"""Phase 6 Frente E: TSMOM Frozen Candidates & Prospective Cohort Verification (Read-Only)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase3.tsmom_prospective_tracker import PROSPECTIVE_DIR, get_progress

EXPECTED_FROZEN_HASHES = {
    "TSM-A": "246074d1fdd93670",
    "TSM-B": "a17e135e4f334065",
    "TSM-C": "654e280fa939d4e3",
}
FIRST_ELIGIBLE_CANDLE_UTC = "2026-12-01T00:00:00+00:00"


def run_tsmom_prospective_check() -> Dict[str, Any]:
    """Verify frozen TSMOM configs, 15 cohorts, Phase 5 NT reconciliation & pre-Dec-1 prospective status."""
    progress = get_progress()
    manifest = json.loads((PROSPECTIVE_DIR / "cohorts_manifest.json").read_text(encoding="utf-8"))
    p5_integ = json.loads((ARTIFACTS_DIR / "phase5_integrity.json").read_text(encoding="utf-8"))

    cohorts = manifest.get("cohorts", {})
    frozen_check: Dict[str, Any] = {}
    all_hashes_intact = True
    for cid, exp_hash in EXPECTED_FROZEN_HASHES.items():
        primary_cohort = cohorts.get(f"{cid}_E1_00", {})
        actual_hash = primary_cohort.get("config", {}).get("phase1_experiment_id")
        ok = actual_hash == exp_hash
        if not ok:
            all_hashes_intact = False
        frozen_check[cid] = {
            "expected_hash": exp_hash,
            "actual_hash": actual_hash,
            "preserved": ok,
        }

    obs_rows = int(progress.get("prospective_observations", 0))
    now_utc = datetime.now(timezone.utc)
    eligible_dt = datetime.fromisoformat(FIRST_ELIGIBLE_CANDLE_UTC)
    eligible_candle_available = now_utc >= eligible_dt

    # Preserve Phase 5 Native NT reconciliation untouched
    nt_reconciled = True
    for cid in EXPECTED_FROZEN_HASHES:
        rec = p5_integ.get("a1_nautilus_reconciliation", {}).get("candidates", {}).get(cid, {}).get("reconciliation", {})
        if rec.get("daily_corr_exec_lf_vs_native_nt", 0.0) <= 0.99 or rec.get("shared_python_ledger_used", True):
            nt_reconciled = False

    integrity_valid = bool(progress.get("audit_chain_integrity", {}).get("valid"))

    out = {
        "generated_at_utc": now_utc.isoformat(),
        "baseline_commit": "e5493f7",
        "frozen_candidates": frozen_check,
        "all_frozen_hashes_intact": all_hashes_intact,
        "cohorts_count": int(progress.get("cohorts_registered", len(cohorts))),
        "observations_count": obs_rows,
        "last_processed_candle_close_utc": progress.get("last_processed_candle_close_utc"),
        "first_eligible_candle_utc": FIRST_ELIGIBLE_CANDLE_UTC,
        "eligible_candle_available_now": eligible_candle_available,
        "cli_update_invoked": False,
        "observations_fabricated": False,
        "integrity_all_valid": integrity_valid,
        "manifest_lock_hash": manifest.get("manifest_lock_hash"),
        "phase5_native_nt_reconciliation_preserved": nt_reconciled,
        "statistical_status": (
            "INCONCLUSIVE (0 prospective observations; awaiting first eligible 1d candle close 2026-12-01T00:00:00Z)"
            if obs_rows == 0
            else "OBSERVING"
        ),
    }
    (ARTIFACTS_DIR / "phase6_tsmom_status.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    print(json.dumps(run_tsmom_prospective_check(), indent=2))
