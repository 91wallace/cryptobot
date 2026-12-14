"""CryptoBot Quant Research Lab — Phase 3: Prospective Confirmation & Capital Efficiency."""

from __future__ import annotations

BASELINE_COMMIT = "a09fb82"
PHASE1_COMMIT = "437d402"
# Exact verifiable UTC commit timestamp of Phase 2 freeze (a09fb82: 2026-11-29T10:27:27-03:00)
PROSPECTIVE_FREEZE_UTC = "2026-11-29T13:27:27+00:00"

FROZEN_TSMOM_CANDIDATES = {
    "TSM-A": {
        "phase1_experiment_id": "246074d1fdd93670",
        "variant": "TSM01_CLASSIC",
        "asset": "SOL",
        "market": "spot",
        "symbol": "SOL/USDT",
        "exchange": "binance",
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
        "symbol": "BTC/USDT",
        "exchange": "binance",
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
        "symbol": "SOL/USDT:USDT",
        "exchange": "binanceusdm",
        "timeframe": "1d",
        "lookback": 30,
        "allow_short": True,
        "target_ann_vol": 0.10,
        "vol_floor": 0.10,
        "max_lev": 1.5,
    },
}

FROZEN_CARRY_CANDIDATES = {
    "ETH": {"phase1_experiment_id": "3ee068f60e61601f", "role": "PRIMARY", "ma_steps": 21, "threshold_bps": 1.0},
    "SOL": {"phase1_experiment_id": "0d4edf13e027104c", "role": "PRIMARY", "ma_steps": 21, "threshold_bps": 1.0},
    "BTC": {"phase1_experiment_id": "3c0653a7eb0c7065", "role": "EXPLORATORY_SECONDARY", "ma_steps": 21, "threshold_bps": 1.0},
}
