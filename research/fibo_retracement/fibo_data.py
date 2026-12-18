"""Data loading, validation and alignment for the Fibonacci study.

Candles are aligned to the complete UTC time grid of the study period.  A bar
that is absent from the raw file is kept as a NaN row with ``present=False`` so
that every downstream component can reason about gaps explicitly instead of
silently shifting bar indices.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd

OHLCV_COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]


# ---------------------------------------------------------------------------
# Containers
# ---------------------------------------------------------------------------
@dataclass
class Bars:
    """OHLCV series aligned to a complete, regular UTC grid."""

    pair: str
    timeframe: str
    tf_ms: int
    ts: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    present: np.ndarray

    def __len__(self) -> int:
        return int(self.ts.shape[0])

    @property
    def n(self) -> int:
        return len(self)

    @property
    def end_ms(self) -> int:
        return int(self.ts[-1]) if self.n else 0

    def has_gap(self, a: int, b: int) -> bool:
        """True if any grid slot in the inclusive range ``[a, b]`` is missing."""
        if b < a:
            return False
        a = max(0, a)
        b = min(self.n - 1, b)
        if b < a:
            return False
        return bool(np.any(~self.present[a : b + 1]))

    def gap_count(self, a: int, b: int) -> int:
        if b < a:
            return 0
        a = max(0, a)
        b = min(self.n - 1, b)
        if b < a:
            return 0
        return int(np.sum(~self.present[a : b + 1]))

    def ts_to_index(self, timestamp: int) -> Optional[int]:
        if not self.n:
            return None
        rel = timestamp - int(self.ts[0])
        if rel < 0 or rel % self.tf_ms:
            return None
        idx = rel // self.tf_ms
        return int(idx) if 0 <= idx < self.n else None


@dataclass
class FundingSeries:
    pair: str
    ts: np.ndarray
    rate: np.ndarray
    interval_ms: int = 8 * 60 * 60 * 1000

    def _rates_by_ts(self) -> Dict[int, float]:
        return {int(t): float(r) for t, r in zip(self.ts, self.rate)}

    def rate_at(self, timestamp: int) -> Optional[float]:
        pos = np.searchsorted(self.ts, timestamp)
        if pos < len(self.ts) and int(self.ts[pos]) == int(timestamp):
            return float(self.rate[pos])
        return None

    def cuts_in_window(self, start_ms: int, end_ms: int) -> np.ndarray:
        """Real settlement timestamps in ``(start_ms, end_ms]``."""
        lo = int(np.searchsorted(self.ts, start_ms, side="right"))
        hi = int(np.searchsorted(self.ts, end_ms, side="right"))
        return self.ts[lo:hi]

    def missing_in_window(self, start_ms: int, end_ms: int) -> List[int]:
        """Settlement timestamps apparently absent from the file.

        The exchange settlement grid is never assumed: gaps are detected from
        the file itself (consecutive timestamps further apart than 1.5x the
        contract's funding interval) plus the head/tail of the requested window.
        """
        step = int(self.interval_ms)
        if step <= 0:
            return []
        missing: List[int] = []
        for a, b in zip(self.ts[:-1], self.ts[1:]):
            if int(b) - int(a) > step * 1.5:
                k = int(a) + step
                while k < int(b):
                    if start_ms < k <= end_ms:
                        missing.append(k)
                    k += step
        if len(self.ts):
            k = int(self.ts[-1]) + step
            while k <= end_ms:
                missing.append(k)
                k += step
            k = int(self.ts[0]) - step
            head: List[int] = []
            while k > start_ms:
                head.append(k)
                k -= step
            missing = list(reversed(head)) + missing
        return missing

    def coverage(self, start_ms: int, end_ms: int) -> Tuple[int, int, float]:
        present = len(self.cuts_in_window(start_ms, end_ms))
        missing = len(self.missing_in_window(start_ms, end_ms))
        expected = present + missing
        pct = present / expected if expected else 1.0
        return expected, present, pct


@dataclass
class ContractMeta:
    pair: str
    symbol: str
    tick_size: float
    lot_size: float
    multiplier: float
    max_leverage: float
    maker_fee: float
    taker_fee: float
    maintain_margin: float
    mmr_tiers: List[Dict[str, float]] = field(default_factory=list)
    min_contracts: float = 1.0
    max_leverage_limit: float = 0.0
    funding_interval_ms: int = 8 * 60 * 60 * 1000

    def mmr_for_notional(self, notional: float) -> float:
        """Maintenance margin rate of the risk tier containing ``notional``."""
        if not self.mmr_tiers:
            return float(self.maintain_margin)
        for tier in self.mmr_tiers:
            lo = float(tier.get("min_risk_limit", 0.0))
            hi = float(tier.get("max_risk_limit", float("inf")))
            if lo < notional <= hi:
                return float(tier.get("maintain_margin", self.maintain_margin))
        # Above the last tier: use the most conservative (highest) mmr.
        return float(max(t.get("maintain_margin", self.maintain_margin) for t in self.mmr_tiers))


# ---------------------------------------------------------------------------
# Candles
# ---------------------------------------------------------------------------
def _empty_grid(n: int) -> np.ndarray:
    arr = np.full(n, np.nan, dtype=np.float64)
    return arr


def build_bars(
    df: pd.DataFrame,
    pair: str,
    timeframe: str,
    tf_ms: int,
    start_ms: int,
    end_ms: int,
) -> Tuple[Bars, Dict[str, float]]:
    """Clean a raw candle frame and align it to the full study grid.

    Returns the aligned ``Bars`` plus a quality record.  ``end_ms`` is the open
    timestamp of the last *closed* bar; later (forming) bars are dropped.
    """
    quality: Dict[str, float] = {
        "rows_raw": int(len(df)),
        "duplicates_removed": 0,
        "out_of_order_fixed": 0,
        "forming_dropped": 0,
        "off_grid_dropped": 0,
        "invalid_ohlc_dropped": 0,
    }
    work = df.copy()
    for col in OHLCV_COLUMNS:
        if col not in work.columns:
            raise ValueError(f"{pair} {timeframe}: missing column {col}")
    work = work[OHLCV_COLUMNS].apply(pd.to_numeric, errors="coerce")
    work = work.dropna(subset=["timestamp"])
    work["timestamp"] = work["timestamp"].astype("int64")

    # Out-of-order bars in the raw file (count before sorting).
    if len(work) > 1:
        quality["out_of_order_fixed"] = int(np.sum(np.diff(work["timestamp"].to_numpy()) < 0))

    # Duplicates: keep the last retransmission of each timestamp (file order),
    # then sort the surviving bars.
    dup_mask = work["timestamp"].duplicated(keep="last")
    quality["duplicates_removed"] = int(dup_mask.sum())
    work = work.loc[~dup_mask].sort_values("timestamp")

    # Off-grid timestamps cannot be placed on the study grid.
    off_grid = (work["timestamp"] % tf_ms) != 0
    quality["off_grid_dropped"] = int(off_grid.sum())
    work = work.loc[~off_grid]

    # Forming / future bars.
    too_late = work["timestamp"] > end_ms
    quality["forming_dropped"] = int(too_late.sum())
    work = work.loc[~too_late]
    work = work.loc[work["timestamp"] >= start_ms]

    # Invalid OHLC rows.
    o = work["open"].to_numpy(dtype=float)
    h = work["high"].to_numpy(dtype=float)
    l = work["low"].to_numpy(dtype=float)
    c = work["close"].to_numpy(dtype=float)
    v = work["volume"].to_numpy(dtype=float)
    finite = np.isfinite(o) & np.isfinite(h) & np.isfinite(l) & np.isfinite(c)
    positive = (o > 0) & (h > 0) & (l > 0) & (c > 0)
    consistent = (h >= l) & (h >= np.maximum(o, c)) & (l <= np.minimum(o, c))
    valid = finite & positive & consistent & np.isfinite(v) & (v >= 0)
    quality["invalid_ohlc_dropped"] = int(np.sum(~valid))
    work = work.loc[valid]

    n_expected = int((end_ms - start_ms) // tf_ms) + 1
    ts = np.arange(start_ms, end_ms + 1, tf_ms, dtype=np.int64)
    pos = ((work["timestamp"].to_numpy(dtype=np.int64) - start_ms) // tf_ms).astype(np.int64)

    open_ = _empty_grid(n_expected)
    high_ = _empty_grid(n_expected)
    low_ = _empty_grid(n_expected)
    close_ = _empty_grid(n_expected)
    vol_ = _empty_grid(n_expected)
    present = np.zeros(n_expected, dtype=bool)
    open_[pos] = work["open"].to_numpy(dtype=float)
    high_[pos] = work["high"].to_numpy(dtype=float)
    low_[pos] = work["low"].to_numpy(dtype=float)
    close_[pos] = work["close"].to_numpy(dtype=float)
    vol_[pos] = work["volume"].to_numpy(dtype=float)
    present[pos] = True

    bars = Bars(pair, timeframe, tf_ms, ts, open_, high_, low_, close_, vol_, present)

    missing = int(np.sum(~present))
    quality.update(
        {
            "n_bars": int(present.sum()),
            "n_expected": n_expected,
            "missing": missing,
            "missing_pct": missing / n_expected if n_expected else 0.0,
            "max_gap_bars": _max_missing_run(present),
            "zero_volume": int(np.sum(present & (vol_ == 0))),
            "flat_bars": int(
                np.sum(
                    present
                    & (open_ == high_)
                    & (high_ == low_)
                    & (low_ == close_)
                )
            ),
        }
    )
    quality["excluded"] = bool(quality["missing_pct"] > 0.005)
    return bars, quality


def _max_missing_run(present: np.ndarray) -> int:
    best = run = 0
    for ok in present:
        if ok:
            run = 0
        else:
            run += 1
            best = max(best, run)
    return int(best)


def load_candles_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


# ---------------------------------------------------------------------------
# Funding
# ---------------------------------------------------------------------------
def build_funding(df: pd.DataFrame, pair: str, interval_ms: int) -> Tuple[FundingSeries, Dict[str, float]]:
    quality: Dict[str, float] = {"funding_rows_raw": int(len(df)), "funding_duplicates": 0}
    work = df.copy()
    if "timestamp" not in work.columns:
        if "timepoint" in work.columns:
            work = work.rename(columns={"timepoint": "timestamp"})
        else:
            raise ValueError(f"{pair}: funding file without timestamp column")
    if "fundingRate" in work.columns and "rate" not in work.columns:
        work = work.rename(columns={"fundingRate": "rate"})
    work = work[["timestamp", "rate"]].apply(pd.to_numeric, errors="coerce").dropna()
    work["timestamp"] = work["timestamp"].astype("int64")
    work = work.sort_values("timestamp")
    dup = work["timestamp"].duplicated(keep="last")
    quality["funding_duplicates"] = int(dup.sum())
    work = work.loc[~dup]
    series = FundingSeries(
        pair=pair,
        ts=work["timestamp"].to_numpy(dtype=np.int64),
        rate=work["rate"].to_numpy(dtype=float),
        interval_ms=interval_ms,
    )
    return series, quality


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------
def load_contract_meta(path: Path, pair: str) -> ContractMeta:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return ContractMeta(
        pair=pair,
        symbol=raw.get("symbol", ""),
        tick_size=float(raw["tick_size"]),
        lot_size=float(raw["lot_size"]),
        multiplier=float(raw["multiplier"]),
        max_leverage=float(raw.get("max_leverage", 0.0)),
        maker_fee=float(raw.get("maker_fee", 0.0002)),
        taker_fee=float(raw.get("taker_fee", 0.0006)),
        maintain_margin=float(raw.get("maintain_margin", 0.0)),
        mmr_tiers=list(raw.get("mmr_tiers", [])),
        min_contracts=float(raw.get("min_contracts", raw["lot_size"])),
        max_leverage_limit=float(raw.get("max_leverage_limit", 0.0)),
        funding_interval_ms=int(raw.get("funding_interval_ms", 8 * 60 * 60 * 1000)),
    )


# ---------------------------------------------------------------------------
# Period helpers
# ---------------------------------------------------------------------------
def iso_to_ms(value: str) -> int:
    dt = pd.Timestamp(value)
    if dt.tzinfo is None:
        dt = dt.tz_localize("UTC")
    else:
        dt = dt.tz_convert("UTC")
    return int(dt.value // 1_000_000)


def ms_to_iso(value: int) -> str:
    return pd.Timestamp(int(value), unit="ms", tz="UTC").strftime("%Y-%m-%dT%H:%M:%SZ")


def last_closed_bar_open(now_ms: int, tf_ms: int) -> int:
    return int((now_ms // tf_ms) * tf_ms - tf_ms)
