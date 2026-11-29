"""CryptoBot Quant Research Lab — Phase 6: Execution Alpha & Microstructure Validation."""

from __future__ import annotations

from research.quant_lab import ARTIFACTS_DIR, DATASETS_DIR, PROJECT_ROOT
from research.quant_lab.phase5 import (
    DEV_VAL_CUTOFF_UTC,
    HOLDOUT_START_UTC,
    MICROSTRUCTURE_CONSERVATIVE_COSTS,
    MICROSTRUCTURE_DATASETS_DIR,
    PILOT_DEV_END_DATE,
    PILOT_END_DATE,
    PILOT_START_DATE,
    PILOT_SYMBOLS,
    PILOT_VAL_START_DATE,
)

PHASE6_BASELINE_COMMIT = "e5493f7"
PHASE6_REPORTS_DIR = PROJECT_ROOT / "docs" / "quant-lab"

# Strictly authorized 6-month pre-holdout window (< 2025-05-30T00:00:00+00:00)
EXPANDED_START_DATE = "2024-12-01"
EXPANDED_END_DATE = "2025-05-29"
PRE_PILOT_RANGE = ("2024-12-01", "2025-03-31")
PILOT_RANGE = (PILOT_START_DATE, PILOT_END_DATE)
POST_PILOT_RANGE = ("2025-05-01", "2025-05-29")

REFERENCE_HYPOTHESIS_ID = "H_P5_TF_BTCUSDT_5m_F06_AGGR_PERSISTENCE_h3"

# Pre-registered execution & fee specifications per symbol (aligned with KuCoin/Binance conservative microstructure)
EXECUTION_COSTS = {
    "BTCUSDT": {
        **MICROSTRUCTURE_CONSERVATIVE_COSTS["BTCUSDT"],
        "maker_fee": 0.0002,
        "tick_size": 0.1,
        "lot_size": 1.0,
        "contract_size": 0.001,
    },
    "ETHUSDT": {
        **MICROSTRUCTURE_CONSERVATIVE_COSTS["ETHUSDT"],
        "maker_fee": 0.0002,
        "tick_size": 0.01,
        "lot_size": 1.0,
        "contract_size": 0.01,
    },
    "SOLUSDT": {
        **MICROSTRUCTURE_CONSERVATIVE_COSTS["SOLUSDT"],
        "maker_fee": 0.0002,
        "tick_size": 0.001,
        "lot_size": 1.0,
        "contract_size": 0.1,
    },
}

PRE_REGISTERED_CONFIRMATORY_CRITERIA = {
    "frozen_direction_immutable": True,
    "require_same_sign_non_pilot": True,
    "max_non_pilot_hac_p_value": 0.05,
    "max_non_pilot_by_fdr_q": 0.10,
    "min_abs_partial_ic_vs_ohlcv": 0.015,
    "min_non_pilot_expectancy_per_signal_bps": 0.0,
    "include_unfilled_signals_in_expectancy": True,
    "never_convert_e4_unfilled_to_taker": True,
}

__all__ = [
    "ARTIFACTS_DIR",
    "DATASETS_DIR",
    "DEV_VAL_CUTOFF_UTC",
    "EXECUTION_COSTS",
    "EXPANDED_END_DATE",
    "EXPANDED_START_DATE",
    "HOLDOUT_START_UTC",
    "MICROSTRUCTURE_CONSERVATIVE_COSTS",
    "MICROSTRUCTURE_DATASETS_DIR",
    "PHASE6_BASELINE_COMMIT",
    "PHASE6_REPORTS_DIR",
    "PILOT_DEV_END_DATE",
    "PILOT_END_DATE",
    "PILOT_RANGE",
    "PILOT_START_DATE",
    "PILOT_SYMBOLS",
    "PILOT_VAL_START_DATE",
    "POST_PILOT_RANGE",
    "PRE_PILOT_RANGE",
    "PRE_REGISTERED_CONFIRMATORY_CRITERIA",
    "PROJECT_ROOT",
    "REFERENCE_HYPOTHESIS_ID",
]
