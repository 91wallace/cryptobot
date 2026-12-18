"""Frozen specification for the KuCoin Futures Fibonacci-retracement study.

Everything in this module is fixed *before* the first run.  No parameter may be
tuned after looking at results: changing anything here changes ``spec_hash`` and
therefore the reproducibility record of the study.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Universe
# ---------------------------------------------------------------------------
PAIRS: Tuple[str, ...] = (
    "BTC/USDT:USDT",
    "ETH/USDT:USDT",
    "SOL/USDT:USDT",
    "XRP/USDT:USDT",
    "DOGE/USDT:USDT",
)

#: ccxt-style unified symbol -> KuCoin Futures contract symbol.
PAIR_SYMBOLS: Dict[str, str] = {
    "BTC/USDT:USDT": "XBTUSDTM",
    "ETH/USDT:USDT": "ETHUSDTM",
    "SOL/USDT:USDT": "SOLUSDTM",
    "XRP/USDT:USDT": "XRPUSDTM",
    "DOGE/USDT:USDT": "DOGEUSDTM",
}

TIMEFRAMES: Dict[str, int] = {
    "M15": 15 * 60 * 1000,
    "H1": 60 * 60 * 1000,
}

#: Study start (inclusive), UTC.  End = last closed bar available at run time.
PERIOD_START_MS: int = 1735689600000  # 2025-01-01 00:00:00 UTC
PERIOD_START_ISO: str = "2025-01-01T00:00:00Z"

# ---------------------------------------------------------------------------
# Swing / signal
# ---------------------------------------------------------------------------
FRACTAL_N: int = 5
CONFIRM_OFFSET: int = 5          # c = t + 5
ENTRY_DELAY: int = 1            # first order bar = t + 6
ORDER_TTL_BARS: int = 48        # valid t+6 .. t+53
INVALIDATION_LEVEL: float = 0.786
MAX_SWING_BARS: int = 60
ATR_PERIOD: int = 14

# ---------------------------------------------------------------------------
# Levels / targets
# ---------------------------------------------------------------------------
FIB_LEVELS: Tuple[float, ...] = (0.382, 0.5, 0.618)
PLACEBO_LEVELS: Tuple[float, ...] = (0.33, 0.44, 0.57, 0.67)
ALL_LEVELS: Tuple[float, ...] = (0.33, 0.382, 0.44, 0.5, 0.57, 0.618, 0.67)
TARGETS: Tuple[str, ...] = ("A", "B")
TARGET_B_EXTENSION: float = 1.272

LEVEL_TAGS: Dict[float, str] = {
    0.33: "033",
    0.382: "0382",
    0.44: "044",
    0.5: "050",
    0.57: "057",
    0.618: "0618",
    0.67: "067",
}

#: Neighbour map for the local-peak placebo diagnostic (Section 6.2).
LEVEL_NEIGHBOURS: Dict[float, Tuple[float, float]] = {
    0.382: (0.33, 0.44),
    0.5: (0.44, 0.57),
    0.618: (0.57, 0.67),
}

# ---------------------------------------------------------------------------
# Sizing / capital
# ---------------------------------------------------------------------------
CAPITAL_USDT: float = 10_000.0
RISK_PER_TRADE_USDT: float = 100.0
MAX_LEVERAGE: float = 5.0
MAX_NOTIONAL_USDT: float = CAPITAL_USDT * MAX_LEVERAGE

# ---------------------------------------------------------------------------
# Costs
# ---------------------------------------------------------------------------
MAKER_FEE: float = 0.0002
TAKER_FEE: float = 0.0006
SLIPPAGE: float = 0.0002            # 2 bps adverse on every taker leg
SLIPPAGE_S1: float = 0.0004         # S1 scenario: doubled
LIQUIDATION_FEE: float = TAKER_FEE  # fee charged on the notional at liquidation

# ---------------------------------------------------------------------------
# Scenarios (Block 1)
# ---------------------------------------------------------------------------
SCENARIOS: Dict[str, Dict[str, object]] = {
    "S0": {"slippage": SLIPPAGE, "target_taker": False},
    "S1": {"slippage": SLIPPAGE_S1, "target_taker": False},
    "S2": {"slippage": SLIPPAGE, "target_taker": True},
}

# ---------------------------------------------------------------------------
# Statistics
# ---------------------------------------------------------------------------
BOOTSTRAP_B: int = 10_000
BOOTSTRAP_SEED: int = 20250101
ALPHA: float = 0.05
HOLM_M: int = 12                   # 3 fib levels x 2 targets x 2 timeframes
PEAK_HOLM_M: int = 6                # per timeframe: 3 fib levels x 2 targets
N_TIME_BLOCKS: int = 6
G1_MIN_TRADES_BASKET: int = 250
G1_MIN_TRADES_PAIR: int = 40
G1_MIN_TRADES_BLOCK: int = 30
G3_MIN_E: float = 0.05
G8_MAX_DD: float = 0.20
G8_MIN_PF: float = 1.15
G8_MIN_CALMAR: float = 1.0
G8_MAX_AMBIGUOUS: float = 0.05
G9_MAX_MISSING_PCT: float = 0.005
G9_MIN_FUNDING_COVERAGE: float = 0.99
POWER_SE_THRESHOLD: float = 0.05    # H1 power exception: SE > 0.05R

#: Funding settlement grid used ONLY for coverage accounting (the applied
#: funding uses the real timestamps present in the downloaded file).
FUNDING_GRID_HOURS_UTC: Tuple[int, ...] = (0, 8, 16)


# ---------------------------------------------------------------------------
# Variants
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class VariantSpec:
    name: str
    kind: str                    # "fib" | "placebo" | "baseline"
    level: Optional[float]
    target: str                  # "A" | "B"
    baseline_requires_1r: bool = False

    @property
    def is_baseline(self) -> bool:
        return self.kind == "baseline"


def all_variants() -> List[VariantSpec]:
    out: List[VariantSpec] = []
    for level in ALL_LEVELS:
        kind = "fib" if level in FIB_LEVELS else "placebo"
        for target in TARGETS:
            out.append(
                VariantSpec(
                    name=f"{'F' if kind == 'fib' else 'P'}{LEVEL_TAGS[level]}_{target}",
                    kind=kind,
                    level=level,
                    target=target,
                )
            )
    out.extend(
        [
            VariantSpec("BASE_A", "baseline", None, "A"),
            VariantSpec("BASE_A_1R", "baseline", None, "A", baseline_requires_1r=True),
            VariantSpec("BASE_B", "baseline", None, "B"),
        ]
    )
    return out


VARIANT_NAMES: Tuple[str, ...] = tuple(v.name for v in all_variants())


def variant_by_name(name: str) -> VariantSpec:
    for variant in all_variants():
        if variant.name == name:
            return variant
    raise KeyError(name)


# ---------------------------------------------------------------------------
# Reproducibility
# ---------------------------------------------------------------------------
def spec_dict() -> Dict[str, object]:
    """Serialisable snapshot of every frozen parameter."""
    return {
        "pairs": list(PAIRS),
        "pair_symbols": PAIR_SYMBOLS,
        "timeframes_ms": TIMEFRAMES,
        "period_start_ms": PERIOD_START_MS,
        "fractal_n": FRACTAL_N,
        "confirm_offset": CONFIRM_OFFSET,
        "entry_delay": ENTRY_DELAY,
        "order_ttl_bars": ORDER_TTL_BARS,
        "invalidation_level": INVALIDATION_LEVEL,
        "max_swing_bars": MAX_SWING_BARS,
        "atr_period": ATR_PERIOD,
        "fib_levels": list(FIB_LEVELS),
        "placebo_levels": list(PLACEBO_LEVELS),
        "targets": list(TARGETS),
        "target_b_extension": TARGET_B_EXTENSION,
        "capital_usdt": CAPITAL_USDT,
        "risk_per_trade_usdt": RISK_PER_TRADE_USDT,
        "max_leverage": MAX_LEVERAGE,
        "maker_fee": MAKER_FEE,
        "taker_fee": TAKER_FEE,
        "slippage": SLIPPAGE,
        "scenarios": SCENARIOS,
        "bootstrap_b": BOOTSTRAP_B,
        "bootstrap_seed": BOOTSTRAP_SEED,
        "alpha": ALPHA,
        "holm_m": HOLM_M,
        "variants": VARIANT_NAMES,
    }


def spec_hash() -> str:
    payload = json.dumps(spec_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
