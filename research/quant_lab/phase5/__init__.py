"""CryptoBot Quant Research Lab — Phase 5: Market Microstructure Research."""

from __future__ import annotations

from research.quant_lab import ARTIFACTS_DIR, DATASETS_DIR, PROJECT_ROOT

PHASE5_BASELINE_COMMIT = "2750d77"
PHASE5_REPORTS_DIR = PROJECT_ROOT / "docs" / "quant-lab"
MICROSTRUCTURE_DATASETS_DIR = DATASETS_DIR / "microstructure"

DEV_VAL_CUTOFF_UTC = "2025-05-29T23:59:59+00:00"
HOLDOUT_START_UTC = "2025-05-30T00:00:00+00:00"

# Strictly inside authorized Dev+Val (<= 2025-05-29)
PILOT_START_DATE = "2025-04-01"
PILOT_END_DATE = "2025-04-30"
PILOT_DEV_END_DATE = "2025-04-20"
PILOT_VAL_START_DATE = "2025-04-21"
PILOT_SYMBOLS = ("BTCUSDT", "ETHUSDT", "SOLUSDT")

BINANCE_VISION_UM_AGGTRADES_URL = (
    "https://data.binance.vision/data/futures/um/daily/aggTrades/{symbol}/{symbol}-aggTrades-{date_str}.zip"
)
BINANCE_VISION_UM_CHECKSUM_URL = (
    "https://data.binance.vision/data/futures/um/daily/aggTrades/{symbol}/{symbol}-aggTrades-{date_str}.zip.CHECKSUM"
)

TRADE_FLOW_TFS = ("1m", "5m", "15m", "1h")
PRE_REGISTERED_TF_HORIZONS = {
    "1m": (5, 15),       # 5m, 15m
    "5m": (3, 12),       # 15m, 1h
    "15m": (4, 16),      # 1h, 4h
    "1h": (4,),          # 4h
}

MICROSTRUCTURE_CONSERVATIVE_COSTS = {
    "BTCUSDT": {"taker_fee": 0.0005, "half_spread": 0.00005, "slippage": 0.00010, "funding_per_8h": 0.0001},
    "ETHUSDT": {"taker_fee": 0.0005, "half_spread": 0.00008, "slippage": 0.00012, "funding_per_8h": 0.0001},
    "SOLUSDT": {"taker_fee": 0.0006, "half_spread": 0.00012, "slippage": 0.00020, "funding_per_8h": 0.0001},
}
