"""CryptoBot Quant Research Lab — Phase 2: Deep Validation of TSMOM & Funding Carry."""

from __future__ import annotations

BASELINE_COMMIT = "437d402"

FROZEN_CARRY_CONFIG = {
    "variant": "CARRY_MA21_THR1.0bps",
    "ma_steps_8h": 21,
    "threshold_bps": 1.0,
    "primary_assets": ["ETH", "SOL"],
    "secondary_assets": ["BTC"],
}

FROZEN_TSMOM_CANDIDATES = {
    "TSM-A": {
        "phase1_experiment_id": "246074d1fdd93670",
        "variant": "TSM01_CLASSIC",
        "asset": "SOL",
        "market": "spot",
        "timeframe": "1d",
        "lookback": 30,
        "allow_short": False,
        "exposure": 1.0,
    },
    "TSM-B": {
        "phase1_experiment_id": "a17e135e4f334065",
        "variant": "TSM01_CLASSIC",
        "asset": "BTC",
        "market": "spot",
        "timeframe": "1d",
        "lookback": 365,
        "allow_short": False,
        "exposure": 1.0,
    },
    "TSM-C": {
        "phase1_experiment_id": "654e280fa939d4e3",
        "variant": "TSM03_VOL_SCALING",
        "asset": "SOL",
        "market": "perp",
        "timeframe": "1d",
        "lookback": 30,
        "allow_short": True,
        "target_ann_vol": 0.10,
        "vol_floor": 0.10,
        "max_lev": 1.5,
    },
}
