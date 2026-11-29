"""Phase 5 Frente C: Independent Diagnostic L2 Order Book Collector & Resync Reconstructor."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from research.quant_lab.phase5 import MICROSTRUCTURE_DATASETS_DIR
from tools.kucoin_ws_engine import KuCoinFuturesWSEngine, symbol_to_kucoin_native


@dataclass
class L2ReconstructionState:
    """In-memory L2 order book depth state enforcing sequence continuity & crossed-book rejection."""

    symbol: str
    bids: Dict[float, float]
    asks: Dict[float, float]
    last_sequence: int = -1
    snapshot_anchored: bool = False
    sequence_gaps: int = 0
    crossed_events: int = 0
    resync_count: int = 0
    deltas_applied: int = 0

    @classmethod
    def create(cls, symbol: str) -> "L2ReconstructionState":
        return cls(symbol=symbol, bids={}, asks={})

    def apply_snapshot(self, sequence: int, bids: List[Tuple[float, float]], asks: List[Tuple[float, float]]) -> None:
        self.bids = {float(px): float(sz) for px, sz in bids if float(sz) > 0.0}
        self.asks = {float(px): float(sz) for px, sz in asks if float(sz) > 0.0}
        self.last_sequence = int(sequence)
        self.snapshot_anchored = True
        self.resync_count += 1

    def apply_delta(self, seq_start: int, seq_end: int, bids: List[Tuple[float, float]], asks: List[Tuple[float, float]]) -> bool:
        """Apply incremental L2 delta; returns False (triggers resync) if sequence gap or crossed book occurs."""
        if not self.snapshot_anchored:
            return False
        if seq_end <= self.last_sequence:
            return True  # Stale duplicate safely ignored
        if seq_start > self.last_sequence + 1:
            self.sequence_gaps += 1
            self.snapshot_anchored = False
            return False

        for px, sz in bids:
            fpx, fsz = float(px), float(sz)
            if fsz <= 0.0:
                self.bids.pop(fpx, None)
            else:
                self.bids[fpx] = fsz
        for px, sz in asks:
            fpx, fsz = float(px), float(sz)
            if fsz <= 0.0:
                self.asks.pop(fpx, None)
            else:
                self.asks[fpx] = fsz

        self.last_sequence = int(seq_end)
        self.deltas_applied += 1

        bbo = self.best_bbo()
        if bbo is not None and bbo[0] >= bbo[2]:
            self.crossed_events += 1
            self.snapshot_anchored = False
            return False
        return True

    def best_bbo(self) -> Optional[Tuple[float, float, float, float]]:
        if not self.bids or not self.asks:
            return None
        best_bid = max(self.bids.keys())
        best_ask = min(self.asks.keys())
        return (best_bid, self.bids[best_bid], best_ask, self.asks[best_ask])


def estimate_collector_resources(symbols: Tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")) -> Dict[str, Any]:
    """Conservative capacity planning for continuous Level-2 WebSocket capture (depth20 + deltas + trades)."""
    # Empirically bounded estimates for Top-3 Crypto Perpetuals: ~15-40 msgs/sec/asset combined
    per_asset = {
        "BTCUSDT": {"avg_msgs_per_sec": 35.0, "bandwidth_kbps": 110.0, "raw_mb_per_day": 950.0, "parquet_zstd_mb_per_day": 140.0},
        "ETHUSDT": {"avg_msgs_per_sec": 30.0, "bandwidth_kbps": 95.0, "raw_mb_per_day": 820.0, "parquet_zstd_mb_per_day": 120.0},
        "SOLUSDT": {"avg_msgs_per_sec": 22.0, "bandwidth_kbps": 70.0, "raw_mb_per_day": 600.0, "parquet_zstd_mb_per_day": 90.0},
    }
    total_bw = sum(per_asset.get(s, {"bandwidth_kbps": 70.0})["bandwidth_kbps"] for s in symbols)
    total_zstd_day = sum(per_asset.get(s, {"parquet_zstd_mb_per_day": 90.0})["parquet_zstd_mb_per_day"] for s in symbols)

    return {
        "symbols": list(symbols),
        "per_asset_estimates": {s: per_asset.get(s, {}) for s in symbols},
        "aggregate_bandwidth_kbps": round(total_bw, 1),
        "estimated_cpu_cores_single_async_loop": "0.15 - 0.35 cores (1 Python asyncio process)",
        "estimated_ram_mb": 256,
        "daily_compressed_zstd_mb": round(total_zstd_day, 1),
        "monthly_compressed_zstd_gb": round((total_zstd_day * 30.0) / 1024.0, 2),
        "rotation_policy": "Hourly Parquet shards with zstd compression (flush every 5,000 events or 60s)",
        "retention_policy": "Keep compressed hourly Parquet shards up to 90 days; never commit to Git",
        "reconnect_and_resync_protocol": (
            "1) Buffer WS deltas during snapshot REST fetch; 2) Anchor L2 state at snapshot sequence S; "
            "3) Replay deltas with seqEnd > S without gaps; 4) On gap or crossed book, clear book and re-fetch snapshot."
        ),
    }


class IndependentL2DiagnosticCollector:
    """Isolated diagnostic collector wrapping KuCoinFuturesWSEngine (never started as persistent daemon)."""

    def __init__(self, symbols: Tuple[str, ...] = ("SOL/USDT:USDT",), output_dir: Optional[Path] = None) -> None:
        self.symbols = symbols
        self.output_dir = output_dir or (MICROSTRUCTURE_DATASETS_DIR / "l2_diagnostic")
        self.states: Dict[str, L2ReconstructionState] = {
            symbol_to_kucoin_native(sym): L2ReconstructionState.create(symbol_to_kucoin_native(sym)) for sym in symbols
        }
        self._ws_engine_cls = KuCoinFuturesWSEngine

    def run_offline_reconstruction_smoke(self) -> Dict[str, Any]:
        """Verify snapshot anchoring, continuous deltas, gap detection & resync mechanics offline."""
        st = L2ReconstructionState.create("SOLUSDTM")
        st.apply_snapshot(100, [(71.15, 100.0), (71.14, 200.0)], [(71.16, 120.0), (71.17, 250.0)])
        ok1 = st.apply_delta(101, 101, [(71.15, 150.0)], [])
        gap_detected = not st.apply_delta(105, 106, [(71.15, 50.0)], [])
        # Re-anchor and verify crossed-book trigger
        st.apply_snapshot(106, [(71.15, 100.0)], [(71.16, 100.0)])
        crossed_detected = not st.apply_delta(107, 107, [(71.17, 10.0)], [])
        return {
            "ws_engine_available": self._ws_engine_cls is not None,
            "snapshot_delta_ok": ok1,
            "gap_triggers_resync": gap_detected,
            "crossed_book_triggers_resync": crossed_detected,
            "sequence_gaps": st.sequence_gaps,
            "crossed_events": st.crossed_events,
            "resync_count": st.resync_count,
        }
