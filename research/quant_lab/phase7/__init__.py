"""CryptoBot Quant Research Lab — Phase 7: Derivatives Positioning Alpha (Q09)."""

from __future__ import annotations

from research.quant_lab import ARTIFACTS_DIR, DATASETS_DIR, PROJECT_ROOT
from research.quant_lab.phase5 import HOLDOUT_START_UTC

PHASE7_BASELINE_COMMIT = "c174ea5"
PHASE7_REPORTS_DIR = PROJECT_ROOT / "docs" / "quant-lab"
DERIVATIVES_DATASETS_DIR = DATASETS_DIR / "derivatives_positioning"

Q09_UNIVERSE = ("BTC", "ETH", "SOL", "BNB")
ASSET_TO_SYMBOL = {
    "BTC": "BTCUSDT",
    "ETH": "ETHUSDT",
    "SOL": "SOLUSDT",
    "BNB": "BNBUSDT",
}

METRICS_START_DATE = "2022-01-01"
METRICS_END_DATE = "2025-05-29"
DEV_END_UTC = "2024-05-29T23:59:59+00:00"
EMBARGO_DAYS = 7
VAL_START_UTC = "2024-06-06T00:00:00+00:00"
VAL_END_UTC = "2025-05-29T23:59:59+00:00"

BINANCE_VISION_UM_METRICS_URL = (
    "https://data.binance.vision/data/futures/um/daily/metrics/{symbol}/{symbol}-metrics-{date_str}.zip"
)
BINANCE_VISION_UM_METRICS_CHECKSUM_URL = (
    "https://data.binance.vision/data/futures/um/daily/metrics/{symbol}/{symbol}-metrics-{date_str}.zip.CHECKSUM"
)

# Predictive horizons mapped to 24h, 3d, 7d across primary TFs (4h, 1d) and diagnostic TF (1h)
PRIMARY_TF_HORIZONS = {
    "4h": (6, 18, 42),   # 24h, 3d, 7d
    "1d": (1, 3, 7),     # 24h, 3d, 7d
}
DIAGNOSTIC_TF_HORIZONS = {
    "1h": (24,),         # 24h diagnostic only
}

Q09_COSTS = {
    "BTC": {"taker_fee": 0.0005, "half_spread": 0.00005, "slippage": 0.00010, "funding_per_8h": 0.0001},
    "ETH": {"taker_fee": 0.0005, "half_spread": 0.00008, "slippage": 0.00012, "funding_per_8h": 0.0001},
    "SOL": {"taker_fee": 0.0006, "half_spread": 0.00012, "slippage": 0.00020, "funding_per_8h": 0.0001},
    "BNB": {"taker_fee": 0.0006, "half_spread": 0.00012, "slippage": 0.00020, "funding_per_8h": 0.0001},
}

# Pre-registered hypotheses Q09-01 .. Q09-12 (directions frozen before running data)
Q09_HYPOTHESES_SPEC = [
    {
        "factor_id": "Q09_01_OI_TREND_EXPANSION",
        "name": "Expansão do Open Interest durante tendências",
        "formula": "sign(mom_3d) * z_30d(oi_pct_3d) * (oi_pct_3d > 0)",
        "pre_registered_direction": 1.0,  # Trend confirmation => continuation
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_02_OI_TREND_CONTRACTION",
        "name": "Contração do Open Interest durante tendências",
        "formula": "-sign(mom_3d) * z_30d(-oi_pct_3d) * (oi_pct_3d < 0)",
        "pre_registered_direction": 1.0,  # Short-covering / fragile rally exhaustion => reversal against trend
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_03_PRICE_OI_DIVERGENCE",
        "name": "Divergência entre preço e Open Interest",
        "formula": "z_30d(oi_pct_7d) - z_30d(ret_7d)",
        "pre_registered_direction": -1.0,  # OI buildup without price confirmation => crowding reversal
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_04_FUNDING_EXTREME_REVERSAL",
        "name": "Reversão após funding extremo",
        "formula": "-z_30d(funding_rate_8h) * (|z_30d(funding_rate_8h)| > 1.5)",
        "pre_registered_direction": 1.0,  # Fade extreme positive/negative funding crowding
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_05_FUNDING_COND_CONTINUATION",
        "name": "Continuação condicionada ao funding",
        "formula": "sign(mom_7d) * (|z_30d(funding_rate_8h)| <= 1.5) * clip(z_30d(mom_7d), -3, 3)",
        "pre_registered_direction": 1.0,  # Healthy momentum without crowded funding continues
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_06_BASIS_COMPRESSION_EXPANSION",
        "name": "Compressão e expansão do basis Spot/Perp",
        "formula": "-z_30d(basis_bps - ema_7d(basis_bps))",
        "pre_registered_direction": 1.0,  # Basis spike mean-reverts => negative basis deviation predicts recovery
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_07_DELEVERAGING_REVERSAL",
        "name": "Reversão após desalavancagem",
        "formula": "-sign(ret_24h) * max(0, -z_30d(oi_pct_24h)) * (z_30d(oi_pct_24h) < -1.5)",
        "pre_registered_direction": 1.0,  # Forced OI flush snaps back against the flush direction
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_08_DELEVERAGING_CONTINUATION",
        "name": "Continuação após desalavancagem",
        "formula": "sign(ret_24h) * max(0, -z_30d(oi_pct_24h)) * (z_30d(oi_pct_24h) < -1.5)",
        "pre_registered_direction": 1.0,  # Post-flush momentum drift along flush direction
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_09_EXTREME_LIQUIDATIONS",
        "name": "Liquidações extremas",
        "formula": "UNAVAILABLE (no free verifiable historical liquidation snapshot archive)",
        "pre_registered_direction": 1.0,
        "requires_liquidations": True,
    },
    {
        "factor_id": "Q09_10_OI_VOLUME_INTERACTION",
        "name": "Interação entre Open Interest e volume agressor",
        "formula": "z_30d(oi_pct_24h) * z_30d(taker_ls_vol_ratio - 1.0)",
        "pre_registered_direction": -1.0,  # Aggressive taker flow + rising OI => crowded imbalance reversal
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_11_FUNDING_MOMENTUM_INTERACTION",
        "name": "Interação entre funding e momentum",
        "formula": "z_30d(mom_7d) - z_30d(funding_rate_8h)",
        "pre_registered_direction": 1.0,  # Strong trend with under-crowded funding outperforms
        "requires_liquidations": False,
    },
    {
        "factor_id": "Q09_12_COMPOSITE_POSITIONING",
        "name": "Combinação simples de fatores de posicionamento",
        "formula": "0.35*(-z_30d(funding)) + 0.35*(-z_30d(basis_dev)) + 0.30*(-z_30d(toptrader_ls_ratio))",
        "pre_registered_direction": 1.0,  # Equal-risk contrarian crowding composite
        "requires_liquidations": False,
    },
]

ACTIVE_Q09_SPECS = [s for s in Q09_HYPOTHESES_SPEC if not s["requires_liquidations"]]

PRE_REGISTERED_Q09_GATE = {
    "coherent_family_size": len(ACTIVE_Q09_SPECS) * len(Q09_UNIVERSE) * sum(len(v) for v in PRIMARY_TF_HORIZONS.values()),  # 11*4*6 = 264
    "require_val_matches_prereg_direction": True,
    "require_val_matches_dev_direction": True,
    "max_val_by_fdr_q": 0.10,
    "min_abs_val_partial_ic_vs_ohlcv": 0.02,
    "min_val_net_expectancy_bps": 0.0,
    "min_val_vbt_sharpe_at_1_5x_cost": 0.50,
}

__all__ = [
    "ACTIVE_Q09_SPECS",
    "ARTIFACTS_DIR",
    "ASSET_TO_SYMBOL",
    "BINANCE_VISION_UM_METRICS_CHECKSUM_URL",
    "BINANCE_VISION_UM_METRICS_URL",
    "DATASETS_DIR",
    "DERIVATIVES_DATASETS_DIR",
    "DEV_END_UTC",
    "DIAGNOSTIC_TF_HORIZONS",
    "EMBARGO_DAYS",
    "HOLDOUT_START_UTC",
    "METRICS_END_DATE",
    "METRICS_START_DATE",
    "PHASE7_BASELINE_COMMIT",
    "PHASE7_REPORTS_DIR",
    "PRE_REGISTERED_Q09_GATE",
    "PRIMARY_TF_HORIZONS",
    "Q09_COSTS",
    "Q09_HYPOTHESES_SPEC",
    "Q09_UNIVERSE",
    "VAL_END_UTC",
    "VAL_START_UTC",
]
