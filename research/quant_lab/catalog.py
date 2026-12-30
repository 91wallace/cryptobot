"""Strategy family catalog, pre-registered experimental budgets, classification enums & priority log."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List

from research.quant_lab import ARTIFACTS_DIR


class HypothesisStatus(str, Enum):
    """Official hypothesis classification labels (Section 16)."""

    DATA_INSUFFICIENT = "DATA_INSUFFICIENT"
    EDGE_NOT_DEMONSTRATED = "EDGE_NOT_DEMONSTRATED"
    INCONCLUSIVE = "INCONCLUSIVE"
    PROMISING_RESEARCH = "PROMISING_RESEARCH"
    ROBUST_CANDIDATE = "ROBUST_CANDIDATE"
    READY_FOR_PAPER_VALIDATION = "READY_FOR_PAPER_VALIDATION"


@dataclass(frozen=True)
class FamilySpec:
    family_id: str
    wave: int
    name: str
    economic_hypothesis: str
    markets: List[str]
    timeframes: List[str]
    max_budget_experiments: int
    priority_rank: int
    references: List[str] = field(default_factory=list)
    notes: str = ""


FAMILY_CATALOG: Dict[str, FamilySpec] = {
    "Q01_TSMOM": FamilySpec(
        family_id="Q01_TSMOM",
        wave=1,
        name="Time-Series Momentum",
        economic_hypothesis=(
            "Past log-returns of an instrument exhibit directional persistence over specific horizons "
            "due to underreaction, slow institutional diffusion, and behavioral trend extrapolation."
        ),
        markets=["spot", "perp"],
        timeframes=["1h", "4h", "1d"],
        max_budget_experiments=220,
        priority_rank=1,
        references=[
            "Moskowitz, Ooi & Pedersen (2012) Time Series Momentum, JFE 104(2):228-250 (doi:10.1016/j.jfineco.2011.11.003)",
            "Liu & Tsyvinski (2018) Risks and Returns of Cryptocurrency, NBER w24877",
        ],
        notes="Distinguishes academic baseline reproduction (1d, 30-365d, L/S vol-scaled) from crypto adaptations (1h/4h, L-only Spot, EMA confirmation, operational stops).",
    ),
    "Q02_MEAN_REVERSION": FamilySpec(
        family_id="Q02_MEAN_REVERSION",
        wave=1,
        name="Mean Reversion",
        economic_hypothesis=(
            "Short-term price dislocations beyond local volatility bands revert toward rolling equilibrium "
            "once temporary liquidity shocks subside."
        ),
        markets=["perp", "spot"],
        timeframes=["1h", "4h", "1d"],
        max_budget_experiments=40,
        priority_rank=2,
        references=["Lo & MacKinlay (1990); Short-horizon crypto contrarian microstructure"],
    ),
    "Q03_CSMOM": FamilySpec(
        family_id="Q03_CSMOM",
        wave=1,
        name="Cross-Sectional Momentum",
        economic_hypothesis=(
            "Relative winners across BTC/ETH/SOL/BNB outperform relative laggards over multi-day to multi-week "
            "horizons on a market-neutral basis."
        ),
        markets=["perp"],
        timeframes=["4h", "1d"],
        max_budget_experiments=32,
        priority_rank=3,
        references=["Jegadeesh & Titman (1993); Liu & Tsyvinski (2018) Crypto Momentum"],
    ),
    "Q04_STAT_ARB": FamilySpec(
        family_id="Q04_STAT_ARB",
        wave=2,
        name="Statistical Arbitrage",
        economic_hypothesis=(
            "Cointegrated crypto pairs (ETH/BTC, SOL/ETH, BNB/ETH, SOL/BTC) exhibit mean-reverting "
            "residual spreads around causal hedge ratios."
        ),
        markets=["perp"],
        timeframes=["4h", "1d"],
        max_budget_experiments=24,
        priority_rank=4,
        references=["Gatev, Goetzmann & Rouwenhorst (2006); Avellaneda & Lee (2010)"],
    ),
    "Q05_FUNDING_CARRY": FamilySpec(
        family_id="Q05_FUNDING_CARRY",
        wave=2,
        name="Funding Rate Carry",
        economic_hypothesis=(
            "Persistent positive perpetual funding rates compensate delta-neutral Spot-Long/Perp-Short "
            "carry positions above round-trip execution fees."
        ),
        markets=["spot_perp_basis"],
        timeframes=["8h_funding"],
        max_budget_experiments=24,
        priority_rank=5,
        references=["Perpetual Futures arbitrage & funding persistence in crypto derivatives"],
    ),
    "Q06_VOL_RISK_PREMIUM": FamilySpec(
        family_id="Q06_VOL_RISK_PREMIUM",
        wave=3,
        name="Volatility Risk Premium",
        economic_hypothesis=(
            "Implied volatility in crypto options systematically exceeds subsequent realized volatility, "
            "creating a harvestable VRP via delta-hedged short options."
        ),
        markets=["options_iv_surface"],
        timeframes=["1d"],
        max_budget_experiments=8,
        priority_rank=6,
        notes="Requires historical options IV surface (e.g., Deribit IV/Greeks). Cannot be tested honestly with OHLCV-only data.",
    ),
    "Q07_LIQUIDITY_SWEEP": FamilySpec(
        family_id="Q07_LIQUIDITY_SWEEP",
        wave=3,
        name="Liquidity Sweep Reversal",
        economic_hypothesis=(
            "Stop-run sweeps past prior swing highs/lows followed by immediate candle reclaim reflect "
            "exhausted forced flow and short-horizon mean reversion."
        ),
        markets=["perp"],
        timeframes=["1h", "4h"],
        max_budget_experiments=24,
        priority_rank=7,
        notes="OHLCV proxy study only; true L2 stop-cascade confirmation flagged as a limitation.",
    ),
    "Q08_OFI": FamilySpec(
        family_id="Q08_OFI",
        wave=3,
        name="Order Flow Imbalance",
        economic_hypothesis=(
            "Signed order book depth changes (Cont-Kukanov-Stoikov OFI) predict short-horizon mid-price "
            "direction ahead of fee hurdles."
        ),
        markets=["perp_l2"],
        timeframes=["tick_l2"],
        max_budget_experiments=8,
        priority_rank=8,
        notes="Requires multi-week L2/trade captures across assets; data/hft_capture only holds ~121s of SOLUSDTM.",
    ),
    "Q11_LEAD_LAG": FamilySpec(
        family_id="Q11_LEAD_LAG", wave=4, name="Cross-Asset Lead-Lag",
        economic_hypothesis="BTC price discovery may precede follower repricing by a measurable interval after controlling for follower momentum, dynamic beta and execution costs.",
        markets=["spot", "perp"], timeframes=["1m", "5m", "15m", "1h", "4h"],
        max_budget_experiments=40, priority_rank=9,
        notes="Exploratory only; Q11 intraday pilot currently has no cost-positive candidate. Complementary modules remain optional.",
    ),
    "Q12_ADAPTIVE_GRID": FamilySpec(
        family_id="Q12_ADAPTIVE_GRID", wave=4, name="Economic Adaptive Grid",
        economic_hypothesis="Causal regime and exposure controls may improve net grid expectancy by reducing adverse inventory and unproductive cycles after execution costs.",
        markets=["perp"], timeframes=["15m"], max_budget_experiments=12, priority_rank=10,
        notes="Experimental OHLCV engine is not Paper Runner v15 parity. Q12 ATR p80 did not beat the reference in the later historical block; four-asset WF multi-regime selector underperformed the best test control on all four assets. No promotion.",
    ),
    "Q14_VOLUME_PROFILE": FamilySpec(
        family_id="Q14_VOLUME_PROFILE", wave=5, name="Volume Profile",
        economic_hypothesis="Causal prior-session volume concentration levels (POC/value area/nodes) may identify acceptance and rejection zones with net tradable responses.",
        markets=["spot", "perp"], timeframes=["1h"], max_budget_experiments=6, priority_rank=11,
        notes="Used prior rolling-24h 1m aggTrades-derived VWAP/volume profile. The 27-pair pilot was negative after costs for POC/LVN cases; individual aggTrade rows were not retained, so within-minute price distribution is blurred. No promotion.",
    ),
    "Q15_ANCHORED_VWAP": FamilySpec(
        family_id="Q15_ANCHORED_VWAP", wave=5, name="Anchored VWAP",
        economic_hypothesis="Causal daily/weekly/event-anchored volume-weighted prices and dispersion bands may provide lower-turnover reversion or reclaim signals beyond own-price controls.",
        markets=["spot", "perp"], timeframes=["1h"], max_budget_experiments=9, priority_rank=12,
        notes="Daily/weekly/event VWAP and volume-weighted bands use only completed aggTrades-derived minute bars. Five-month pilot was exploratory; sparse daily reversion and corrected weekly/event results did not establish an edge. No promotion.",
    ),
    "Q16_AUCTION_MARKET_THEORY": FamilySpec(
        family_id="Q16_AUCTION_MARKET_THEORY", wave=5, name="Auction Market Theory",
        economic_hypothesis="Acceptance outside prior value, rejection of value extremes, and expansion after balance may distinguish continuation from return-to-value behavior.",
        markets=["spot", "perp"], timeframes=["1h"], max_budget_experiments=9, priority_rank=13,
        notes="Reuses Q14 rolling profiles and Q15 causal VWAP features; acceptance/rejection/balance expansion did not demonstrate net edge in the fixed pilot. Minute VWAP bins approximate tick-level profiles.",
    ),
}

COMPLEMENTARY_RESEARCH_MODULES: Dict[str, Dict[str, Any]] = {
    "DEFI_ARBITRAGE_D01": {"method": "Public-price arbitrage across DEXes, pools, routes and chains; atomic execution when state-consistent simulation is available", "trigger": "New market data, complete historical pool states, atomic simulation, or materially different economic hypothesis", "status": "EDGE_NOT_DEMONSTRATED_IN_PILOT; RETAINED_NO_REPEAT_OF_SAME_QUOTES"},
    "DEFI_PANCAKE_V3_CLMM_D06": {"method": "Unhedged concentrated liquidity provision (CLMM V3) on PancakeSwap V3 blue-chip pools (USDT/BTCB 0.05% +-15%, USDT/WBNB 0.01% +-5%)", "trigger": "Kaggle 180d multi-regime study passed (27/100 variants positive alpha in H1 bull + H2 crash); prospective feeGrowthGlobal paper monitor next", "status": "READY_FOR_PAPER_VALIDATION; SEE_D06_STATUS_AND_DEFI_D06_CLMM_180D_REPORT"},
    "REGIME_SWITCHING": {"method": "Causal observable regime labels", "trigger": "Repeated candidate instability across volatility/trend regimes", "status": "PILOTED_Q12_WF_NO_ROBUST_INCREMENTAL_EDGE"},
    "HIDDEN_MARKOV_MODEL": {"method": "Small-state HMM only after simple regime baseline", "trigger": "Observable regime labels fail to capture persistent latent states", "status": "OPTIONAL_NOT_RUN_BATCH"},
    "BTC_SHOCK_RESPONSE": {"method": "Predeclared BTC shock event study with follower residual returns", "trigger": "Q11 lag regressions show stable conditional response", "status": "OPTIONAL_NOT_RUN_BATCH"},
    "DYNAMIC_BETA": {"method": "Causal rolling beta; compare static beta and own momentum", "trigger": "Incremental Q11 predictive evidence", "status": "OPTIONAL_NOT_RUN_BATCH"},
    "CALENDAR_ANOMALIES": {"method": "Few predeclared UTC weekday/hour effects with multiplicity correction", "trigger": "Residual periodicity after primary signal controls", "status": "OPTIONAL_NOT_RUN_BATCH"},
    "META_LABELING": {"method": "Outcome filter over a frozen primary signal, no new alpha search", "trigger": "Primary signal has positive gross and identifiable false positives", "status": "OPTIONAL_NOT_RUN_BATCH"},
    "VOLUME_PROFILE": {"method": "Rolling causal profile from Binance Vision aggTrades-derived 1m VWAP/volume; POC, 70% value area, HVN/LVN", "trigger": "Price acceptance/rejection levels may add a distinct auction-location signal", "status": "Q14_PILOTED_EDGE_NOT_DEMONSTRATED_APPROXIMATE_TRADE_DERIVED_BARS"},
    "CROSS_EXCHANGE_LEAD_LAG": {"method": "Timestamp-aligned exchange returns with venue-specific fees and latency", "trigger": "Single-venue Q11 signal survives costs", "status": "Q11_4H_PILOT_NEGATIVE; CLASSIC_LEAD_LAG_SUSPENDED"},
    "VOLATILITY_BREAKOUT": {"method": "Causal realized-volatility range breakout, fixed short pilot", "trigger": "Regime suspension suggests breakout periods drive grid losses", "status": "Q14_16_PILOT_AND_3Y_FIXED_REPLICATION_NEGATIVE_BTC_ETH_SOL"},
    "DYNAMIC_STRATEGY_ALLOCATION": {"method": "Simple bounded allocation between independently qualified strategies", "trigger": "At least two strategies qualify independently", "status": "OPTIONAL_NOT_RUN_BATCH"},
    "KALMAN_FILTER": {"method": "Causal state-space beta/trend estimate against rolling OLS baseline", "trigger": "Rolling OLS beta is unstable and incremental value is plausible", "status": "OPTIONAL_NOT_RUN_BATCH"},
    "FUTURES_TERM_STRUCTURE": {"method": "Timestamp-aligned dated-futures basis and roll curve versus spot/perpetual", "trigger": "Synchronized dated-contract history with funding, basis and execution costs is available", "status": "REGISTERED_DATA_NOT_ADEQUATE_FOR_PILOT"},
    "CROSS_EXCHANGE_FUNDING_DIVERGENCE": {"method": "Causal funding-rate spread with matched delta hedges and venue-specific costs", "trigger": "Comparable historical funding and executable spot/perpetual legs exist on two venues", "status": "REGISTERED_KUCOIN_HISTORICAL_FUNDING_UNAVAILABLE_IN_CACHE"},
    "ADAPTIVE_MARKET_MAKING": {"method": "Queue-aware quote placement and inventory control using historical L2", "trigger": "Sufficient synchronized depth/trade data and realistic queue replay are available", "status": "REGISTERED_L2_HISTORY_INSUFFICIENT"},
    "OPTIONS_RISK_PREMIUM": {"method": "Delta-hedged implied-versus-realized volatility premium with option surface and costs", "trigger": "Historical options IV/Greeks/quotes are available without paid data", "status": "REGISTERED_OPTIONS_SURFACE_UNAVAILABLE"},
}

# Pre-registered TSMOM parameter & variant budgets (Section 6 & 7)
TSMOM_LOOKBACKS: Dict[str, List[int]] = {
    "1h": [24, 72, 168],
    "4h": [42, 84, 180],
    "1d": [7, 14, 30, 90, 180, 365],
}

TSMOM_VARIANT_BUDGETS: Dict[str, Dict[str, Any]] = {
    "TSM01_CLASSIC": {
        "description": "Classic sign(ln(close[t]/close[t-L])) with fixed 1x exposure",
        "max_runs": 48,  # 4 assets * (3+3+6) representative across perp/spot
    },
    "TSM02_NEUTRAL_ZONE": {
        "description": "Causal vol-normalized neutral deadband z in {0.25, 0.50, 0.75} vs 0.0",
        "max_runs": 36,
    },
    "TSM03_VOL_SCALING": {
        "description": "Causal EWMA volatility scaling targeting 10% and 20% annual vol (with floor & margin cap)",
        "max_runs": 32,
    },
    "TSM04_MULTI_HORIZON": {
        "description": "Equal-weight short/medium/long horizon ensemble, consensus-proportional exposure",
        "max_runs": 24,
    },
    "TSM05_EMA_CONFIRM": {
        "description": "Momentum confirmed by EMA50 / EMA200 vs standalone EMA50 / EMA200",
        "max_runs": 32,
    },
    "TSM06_LONG_ONLY": {
        "description": "Long when momentum > 0, neutral when <= 0 (Spot primary reference)",
        "max_runs": 24,
    },
    "TSM07_LONG_SHORT": {
        "description": "Long/Short Perpetual Futures with funding, margin, liquidation & leg attribution",
        "max_runs": 24,
    },
    "TSM08_MULTI_ASSET": {
        "description": "Independent TSMOM combined across BTC/ETH/SOL/BNB (Equal Weight, Vol-Norm, Riskfolio HRP)",
        "max_runs": 16,
    },
}


class PriorityLogger:
    """Append-only logger recording dynamic research priority updates."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (ARTIFACTS_DIR / "priority_log.jsonl")
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(
        self,
        wave: int,
        family_id: str,
        action: str,
        reason: str,
        details: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        entry = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "wave": int(wave),
            "family_id": family_id,
            "action": action,
            "reason": reason,
            "details": details or {},
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry


def export_catalog_json(path: Path | None = None) -> Path:
    out = path or (ARTIFACTS_DIR / "catalog.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "families": {k: asdict(v) for k, v in FAMILY_CATALOG.items()},
        "complementary_research_modules": COMPLEMENTARY_RESEARCH_MODULES,
        "tsmom_lookbacks": TSMOM_LOOKBACKS,
        "tsmom_variant_budgets": TSMOM_VARIANT_BUDGETS,
        "classifications": [c.value for c in HypothesisStatus],
    }
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return out
