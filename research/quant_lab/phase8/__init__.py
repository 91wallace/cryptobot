"""CryptoBot Quant Research Lab — Phase 8: Q10 Broad-Universe Momentum & Market Breadth."""

from __future__ import annotations

from research.quant_lab import ARTIFACTS_DIR, DATASETS_DIR, PROJECT_ROOT
from research.quant_lab.phase5 import HOLDOUT_START_UTC

PHASE8_BASELINE_COMMIT = "80ed05a"
PHASE8_REPORTS_DIR = PROJECT_ROOT / "docs" / "quant-lab"
BROAD_UNIVERSE_DIR = DATASETS_DIR / "broad_spot_1d"

DATA_START_DATE = "2021-01-01"
DATA_END_DATE = "2025-05-29"
DEV_START_UTC = "2021-06-01T00:00:00+00:00"
DEV_END_UTC = "2024-05-29T23:59:59+00:00"
EMBARGO_DAYS = 30
VAL_START_UTC = "2024-06-29T00:00:00+00:00"
VAL_END_UTC = "2025-05-29T23:59:59+00:00"

UNIVERSE_SIZES = (15, 30, 50)
REBALANCE_CADENCES = ("W", "M")

# Spot long-only conservative costs: 10 bps fee + 5 bps half-spread + 10 bps slippage = 25 bps one-way
SPOT_ONE_WAY_COST_1X = 0.0025
COST_STRESS_MULTIPLIERS = (1.0, 1.5, 2.0)
DELISTING_HAIRCUT = 0.05  # 5% forced exit penalty if a held asset delists

DELISTED_COLLAPSED_SYMBOLS = (
    "LUNAUSDT",
    "FTTUSDT",
    "WAVESUSDT",
    "XMRUSDT",
    "OMGUSDT",
    "SRMUSDT",
    "MATICUSDT",
)

# Pre-registered 11 strategies across Q10-A..Q10-E (tested x 3 universe sizes x 2 cadences = 66 active hypotheses)
Q10_STRATEGIES_SPEC = [
    {"strategy_id": "Q10_A1_CSMOM_30D_TOP20", "family": "Q10_A_CSMOM", "desc": "Cross-sectional 30d momentum, long top 20% equal-weight", "lookback": 30, "top_frac": 0.20},
    {"strategy_id": "Q10_A2_CSMOM_90D_VOLADJ_TOP20", "family": "Q10_A_CSMOM", "desc": "Cross-sectional 90d vol-adjusted momentum, long top 20% inv-vol", "lookback": 90, "top_frac": 0.20},
    {"strategy_id": "Q10_B1_ROTATION_TOP3", "family": "Q10_B_ROTATION", "desc": "Asset rotation: top 3 of PIT universe by 60d momentum, 20% vol-trend filter (>0)", "lookback": 60, "top_k": 3},
    {"strategy_id": "Q10_B2_ROTATION_TOP5", "family": "Q10_B_ROTATION", "desc": "Asset rotation: top 5 of PIT universe by 90d momentum (strictly positive only)", "lookback": 90, "top_k": 5},
    {"strategy_id": "Q10_C1_BREADTH_EMA50_BTC", "family": "Q10_C_BREADTH", "desc": "Market Breadth (% > EMA50 >= 50%) timing 100% BTC Spot vs Cash", "threshold": 0.50},
    {"strategy_id": "Q10_C2_BREADTH_MOM30_EWPIT", "family": "Q10_C_BREADTH", "desc": "Market Breadth (% ret_30d > 0 >= 50%) timing Equal-Weight PIT basket vs Cash", "threshold": 0.50},
    {"strategy_id": "Q10_C3_BREADTH_REGIME_ALLOC", "family": "Q10_C_BREADTH", "desc": "Continuous Breadth (% > EMA50) linear allocation [0..1] to EW PIT basket", "threshold": 0.0},
    {"strategy_id": "Q10_D1_DIV_TSMOM_30D_EWPIT", "family": "Q10_D_DIV_TSMOM", "desc": "Diversified TSMOM (ret_30d > 0) equal-weight across qualifying PIT assets (idle in Cash)", "lookback": 30},
    {"strategy_id": "Q10_D2_DIV_TSMOM_60D_INVVOL", "family": "Q10_D_DIV_TSMOM", "desc": "Diversified TSMOM (ret_60d > 0) inverse-vol weighted across qualifying PIT assets (idle in Cash)", "lookback": 60},
    {"strategy_id": "Q10_E1_DUAL_MOM_30D_TOP20", "family": "Q10_E_DUAL_MOM", "desc": "Dual Momentum: 30d top 20% cross-sectional filtered by abs_mom > 0 & Breadth >= 40%", "lookback": 30, "top_frac": 0.20},
    {"strategy_id": "Q10_E2_DUAL_MOM_90D_TOP25", "family": "Q10_E_DUAL_MOM", "desc": "Dual Momentum: 90d top 25% cross-sectional filtered by abs_mom > 0", "lookback": 90, "top_frac": 0.25},
]

PRE_REGISTERED_Q10_GATE = {
    "active_family_size": len(Q10_STRATEGIES_SPEC) * len(UNIVERSE_SIZES) * len(REBALANCE_CADENCES),  # 11 * 3 * 2 = 66
    "min_dev_sharpe_1x": 0.75,
    "min_val_sharpe_1_5x": 0.75,
    "max_val_by_fdr_q": 0.10,
    "min_val_excess_sharpe_vs_ew_pit": 0.0,
    "min_val_excess_sharpe_vs_btc_bh": 0.0,
    "min_val_max_drawdown_pct": -40.0,
}

__all__ = [
    "ARTIFACTS_DIR",
    "BROAD_UNIVERSE_DIR",
    "COST_STRESS_MULTIPLIERS",
    "DATA_END_DATE",
    "DATA_START_DATE",
    "DATASETS_DIR",
    "DELISTED_COLLAPSED_SYMBOLS",
    "DELISTING_HAIRCUT",
    "DEV_END_UTC",
    "DEV_START_UTC",
    "EMBARGO_DAYS",
    "HOLDOUT_START_UTC",
    "PHASE8_BASELINE_COMMIT",
    "PHASE8_REPORTS_DIR",
    "PRE_REGISTERED_Q10_GATE",
    "PROJECT_ROOT",
    "Q10_STRATEGIES_SPEC",
    "REBALANCE_CADENCES",
    "SPOT_ONE_WAY_COST_1X",
    "UNIVERSE_SIZES",
    "VAL_END_UTC",
    "VAL_START_UTC",
]
