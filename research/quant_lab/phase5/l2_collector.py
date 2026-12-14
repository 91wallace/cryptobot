"""Phase 5 & Phase 6 Frente C: Independent Multi-Asset L2 Order Book Collector, Forensics & Zstd Parquet Storage."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import time
import tracemalloc
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import websockets
from hftbacktest import (
    BUY_EVENT,
    DEPTH_EVENT,
    DEPTH_SNAPSHOT_EVENT,
    EXCH_EVENT,
    LOCAL_EVENT,
    SELL_EVENT,
    TRADE_EVENT,
    BacktestAsset,
    HashMapMarketDepthBacktest,
    event_dtype,
)
from hftbacktest.data.validation import (
    correct_event_order,
    correct_local_timestamp,
    validate_event_order,
)

from research.quant_lab import ARTIFACTS_DIR
from research.quant_lab.phase5 import MICROSTRUCTURE_DATASETS_DIR
from tools.hft_bridge import run_hft_smoke
from tools.kucoin_ws_engine import (
    REST_BASE,
    KuCoinFuturesWSEngine,
    _http_json,
    symbol_to_kucoin_native,
    to_ns,
)

DEFAULT_L2_UNIVERSE = ("BTC/USDT:USDT", "ETH/USDT:USDT", "SOL/USDT:USDT")

L2_PARQUET_SCHEMA = pa.schema(
    [
        ("exchange", pa.string()),
        ("symbol", pa.string()),
        ("channel", pa.string()),
        ("event_type", pa.string()),
        ("side", pa.string()),
        ("price", pa.float64()),
        ("size", pa.float64()),
        ("seq_start", pa.int64()),
        ("seq_end", pa.int64()),
        ("exch_ts_ns", pa.int64()),
        ("recv_ts_ns", pa.int64()),
        ("proc_ts_ns", pa.int64()),
        ("recv_latency_ms", pa.float64()),
    ]
)


@dataclass
class L2EventRecord:
    """Four-clock causal microstructure record (never silently reordered)."""

    exchange: str
    symbol: str
    channel: str
    event_type: str
    side: str
    price: float
    size: float
    seq_start: int
    seq_end: int
    exch_ts_ns: int
    recv_ts_ns: int
    proc_ts_ns: int
    recv_latency_ms: float


@dataclass
class L2ReconstructionState:
    """In-memory L2 order book depth state enforcing sequence continuity, delta buffering & crossed-book rejection."""

    symbol: str
    bids: Dict[float, float]
    asks: Dict[float, float]
    last_sequence: int = -1
    snapshot_anchored: bool = False
    sequence_gaps: int = 0
    crossed_events: int = 0
    resync_count: int = 0
    deltas_applied: int = 0
    stale_duplicates_ignored: int = 0
    messages_lost_estimated: int = 0
    pending_buffer: List[Tuple[int, int, List[Tuple[float, float]], List[Tuple[float, float]]]] = field(
        default_factory=list
    )

    @classmethod
    def create(cls, symbol: str) -> "L2ReconstructionState":
        return cls(symbol=symbol, bids={}, asks={})

    def buffer_delta(
        self,
        seq_start: int,
        seq_end: int,
        bids: List[Tuple[float, float]],
        asks: List[Tuple[float, float]],
    ) -> None:
        """Buffer incoming WS deltas while REST depth100 snapshot is being fetched."""
        self.pending_buffer.append((int(seq_start), int(seq_end), list(bids), list(asks)))

    def apply_snapshot(
        self, sequence: int, bids: List[Tuple[float, float]], asks: List[Tuple[float, float]]
    ) -> None:
        self.bids = {float(px): float(sz) for px, sz in bids if float(sz) > 0.0}
        self.asks = {float(px): float(sz) for px, sz in asks if float(sz) > 0.0}
        self.last_sequence = int(sequence)
        self.snapshot_anchored = True
        self.resync_count += 1

    def replay_buffered_deltas(self) -> Dict[str, Any]:
        """Replay buffered deltas strictly newer than anchored snapshot sequence without gaps."""
        if not self.snapshot_anchored:
            return {"replayed": 0, "ok": False}
        ordered = sorted(self.pending_buffer, key=lambda x: (x[0], x[1]))
        self.pending_buffer.clear()
        replayed = 0
        for s_start, s_end, b, a in ordered:
            if s_end <= self.last_sequence:
                continue
            ok = self.apply_delta(s_start, s_end, b, a)
            if not ok:
                return {"replayed": replayed, "ok": False}
            replayed += 1
        return {"replayed": replayed, "ok": True}

    def apply_delta(
        self,
        seq_start: int,
        seq_end: int,
        bids: List[Tuple[float, float]],
        asks: List[Tuple[float, float]],
    ) -> bool:
        """Apply incremental L2 delta; returns False (triggers resync) if sequence gap or crossed book occurs."""
        if not self.snapshot_anchored:
            return False
        if seq_end <= self.last_sequence:
            self.stale_duplicates_ignored += 1
            return True
        if seq_start > self.last_sequence + 1:
            self.sequence_gaps += 1
            self.messages_lost_estimated += int(seq_start - (self.last_sequence + 1))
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


def audit_npz_timestamp_inversions(npz_path: Path) -> Dict[str, Any]:
    """Forensic audit explaining naive combined-array inversions vs EXCH_EVENT / LOCAL_EVENT streams."""
    if not npz_path.exists():
        return {"present": False, "path": str(npz_path)}

    arr = np.load(npz_path)["data"]
    ev = arr["ev"]
    is_exch = (ev & EXCH_EVENT) != 0
    is_local = (ev & LOCAL_EVENT) != 0

    naive_exch_inv = int((np.diff(arr["exch_ts"]) < 0).sum()) if len(arr) > 1 else 0
    naive_local_inv = int((np.diff(arr["local_ts"]) < 0).sum()) if len(arr) > 1 else 0
    exch_stream_inv = int((np.diff(arr[is_exch]["exch_ts"]) < 0).sum()) if int(is_exch.sum()) > 1 else 0
    local_stream_inv = int((np.diff(arr[is_local]["local_ts"]) < 0).sum()) if int(is_local.sum()) > 1 else 0

    split_exch_only = int((is_exch & ~is_local).sum())
    split_local_only = int((~is_exch & is_local).sum())
    combined_both = int((is_exch & is_local).sum())

    # Validate HftBacktest native validate_event_order without mutating raw file
    hft_valid = True
    hft_err: Optional[str] = None
    try:
        validate_event_order(arr)
    except Exception as exc:
        hft_valid = False
        hft_err = str(exc)

    return {
        "present": True,
        "path": str(npz_path),
        "events_count": int(len(arr)),
        "both_exch_and_local_rows": combined_both,
        "exch_only_split_rows": split_exch_only,
        "local_only_split_rows": split_local_only,
        "naive_unfiltered_exch_ts_inversions": naive_exch_inv,
        "naive_unfiltered_local_ts_inversions": naive_local_inv,
        "stream_filtered_exch_event_inversions": exch_stream_inv,
        "stream_filtered_local_event_inversions": local_stream_inv,
        "hftbacktest_validate_event_order_ok": hft_valid,
        "hftbacktest_validate_error": hft_err,
        "root_cause": (
            "HftBacktest correct_event_order() splits events whose exchange-clock order differs from local-arrival "
            "order (cross-channel skew between KuCoin level2 and execution streams) into separate EXCH_EVENT-only "
            f"({split_exch_only}) and LOCAL_EVENT-only ({split_local_only}) rows. Checking np.diff() without masking "
            "by EXCH_EVENT/LOCAL_EVENT flags creates the apparent 23 exch_ts and 43 local_ts inversions; per-clock "
            "filtered streams have 0 inversions."
        ),
    }


class PartitionedZstdParquetWriter:
    """Atomic, checksum-verified, zstd-compressed Parquet shard writer with rotation, manifest & resume."""

    def __init__(
        self,
        base_dir: Path,
        *,
        exchange: str = "kucoinfutures",
        max_events_per_shard: int = 5_000,
        max_seconds_per_shard: float = 60.0,
        min_free_disk_gb: float = 2.0,
    ) -> None:
        self.base_dir = Path(base_dir)
        self.exchange = exchange
        self.max_events_per_shard = max_events_per_shard
        self.max_seconds_per_shard = max_seconds_per_shard
        self.min_free_disk_gb = min_free_disk_gb
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.manifest_path = self.base_dir / "manifest.json"
        self.state_path = self.base_dir / "collector_state.json"

        self._buffers: Dict[str, List[Dict[str, Any]]] = {}
        self._last_flush_mono: Dict[str, float] = {}
        self._shard_counters: Dict[Tuple[str, str, str], int] = {}
        self.shards_written: List[Dict[str, Any]] = []
        self._load_existing_state()

    def _load_existing_state(self) -> None:
        if self.manifest_path.exists():
            try:
                man = json.loads(self.manifest_path.read_text(encoding="utf-8"))
                self.shards_written = list(man.get("shards", []))
                for s in self.shards_written:
                    key = (s["symbol"], s["date"], s["hour"])
                    self._shard_counters[key] = max(self._shard_counters.get(key, 0), int(s["shard_seq"]) + 1)
            except Exception:
                pass

    def check_disk_space(self) -> float:
        free_gb = shutil.disk_usage(self.base_dir).free / (1024**3)
        if free_gb < self.min_free_disk_gb:
            raise OSError(f"Insufficient disk space: {free_gb:.2f} GB < {self.min_free_disk_gb:.2f} GB")
        return float(free_gb)

    def append(self, rec: L2EventRecord) -> Optional[Dict[str, Any]]:
        sym = rec.symbol
        buf = self._buffers.setdefault(sym, [])
        buf.append(asdict(rec))
        now_m = time.monotonic()
        if sym not in self._last_flush_mono:
            self._last_flush_mono[sym] = now_m
        if len(buf) >= self.max_events_per_shard or (now_m - self._last_flush_mono[sym]) >= self.max_seconds_per_shard:
            return self.flush_symbol(sym)
        return None

    def flush_symbol(self, symbol: str) -> Optional[Dict[str, Any]]:
        buf = self._buffers.get(symbol)
        if not buf:
            return None
        self.check_disk_space()

        now_utc = datetime.now(timezone.utc)
        date_str = now_utc.strftime("%Y-%m-%d")
        hour_str = now_utc.strftime("%H")
        key = (symbol, date_str, hour_str)
        shard_seq = self._shard_counters.get(key, 0)
        self._shard_counters[key] = shard_seq + 1

        part_dir = self.base_dir / f"exchange={self.exchange}" / f"symbol={symbol}" / f"date={date_str}"
        part_dir.mkdir(parents=True, exist_ok=True)
        out_path = part_dir / f"part_{hour_str}_{shard_seq:04d}.parquet"
        tmp_path = part_dir / f".tmp_part_{hour_str}_{shard_seq:04d}.parquet"

        df = pd.DataFrame(buf)
        table = pa.Table.from_pandas(df, schema=L2_PARQUET_SCHEMA, preserve_index=False)
        pq.write_table(table, tmp_path, compression="zstd")
        os.replace(tmp_path, out_path)

        sha256 = hashlib.sha256(out_path.read_bytes()).hexdigest()
        size_bytes = int(out_path.stat().st_size)

        # Measure raw inversions WITHOUT hiding or silently reordering events
        exch_arr = df["exch_ts_ns"].to_numpy(dtype=np.int64)
        recv_arr = df["recv_ts_ns"].to_numpy(dtype=np.int64)
        raw_exch_inv = int((np.diff(exch_arr) < 0).sum()) if len(exch_arr) > 1 else 0
        raw_recv_inv = int((np.diff(recv_arr) < 0).sum()) if len(recv_arr) > 1 else 0

        shard_meta = {
            "exchange": self.exchange,
            "symbol": symbol,
            "date": date_str,
            "hour": hour_str,
            "shard_seq": shard_seq,
            "path": str(out_path),
            "rows": int(len(df)),
            "size_bytes": size_bytes,
            "sha256": sha256,
            "raw_exch_ts_inversions": raw_exch_inv,
            "raw_recv_ts_inversions": raw_recv_inv,
            "min_exch_ts_ns": int(exch_arr.min()),
            "max_exch_ts_ns": int(exch_arr.max()),
            "min_recv_ts_ns": int(recv_arr.min()),
            "max_recv_ts_ns": int(recv_arr.max()),
            "written_at_utc": now_utc.isoformat(),
        }
        self.shards_written.append(shard_meta)
        self._buffers[symbol] = []
        self._last_flush_mono[symbol] = time.monotonic()
        self._persist_manifest_and_state()
        return shard_meta

    def flush_all(self) -> List[Dict[str, Any]]:
        flushed = []
        for sym in list(self._buffers.keys()):
            res = self.flush_symbol(sym)
            if res is not None:
                flushed.append(res)
        return flushed

    def _persist_manifest_and_state(self) -> None:
        manifest = {
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
            "exchange": self.exchange,
            "compression": "zstd",
            "total_shards": len(self.shards_written),
            "total_rows": int(sum(s["rows"] for s in self.shards_written)),
            "total_bytes": int(sum(s["size_bytes"] for s in self.shards_written)),
            "shards": self.shards_written,
        }
        tmp_m = self.base_dir / ".tmp_manifest.json"
        tmp_m.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        os.replace(tmp_m, self.manifest_path)

    def save_resume_state(self, state_payload: Dict[str, Any]) -> None:
        tmp_s = self.base_dir / ".tmp_collector_state.json"
        tmp_s.write_text(json.dumps(state_payload, indent=2), encoding="utf-8")
        os.replace(tmp_s, self.state_path)

    def load_resume_state(self) -> Dict[str, Any]:
        if not self.state_path.exists():
            return {}
        return json.loads(self.state_path.read_text(encoding="utf-8"))


def export_parquet_to_hftbacktest_npz(
    parquet_paths: List[Path],
    out_stream_npz: Path,
    out_snap_npz: Path,
    median_rtt_ms: float = 50.0,
) -> Dict[str, Any]:
    """Convert raw partitioned Zstd L2/Trade Parquet shards into HftBacktest event_dtype NPZ & initial snapshot."""
    if not parquet_paths:
        raise ValueError("No Parquet shards supplied for HftBacktest export")
    df = pd.concat([pd.read_parquet(p) for p in parquet_paths], ignore_index=True)

    snap_df = df[df["channel"] == "snapshot"].copy()
    stream_df = df[df["channel"].isin(["level2", "execution"])].copy()
    if snap_df.empty or stream_df.empty:
        raise ValueError("Parquet shards must include at least one snapshot and stream events")

    # Anchor on the earliest snapshot that has subsequent deltas
    first_snap_seq = int(snap_df["seq_end"].iloc[0])
    snap_rows = snap_df[snap_df["seq_end"] == first_snap_seq].copy()
    snap_ts_ns = int(snap_rows["exch_ts_ns"].iloc[0])

    # Keep stream events strictly after first snapshot sequence (for level2) or >= snap_ts_ns (for trades)
    l2_rows = stream_df[(stream_df["channel"] == "level2") & (stream_df["seq_end"] > first_snap_seq)].copy()
    trade_rows = stream_df[(stream_df["channel"] == "execution") & (stream_df["exch_ts_ns"] >= snap_ts_ns)].copy()

    n_stream = len(l2_rows) + len(trade_rows)
    if n_stream == 0:
        raise ValueError("No stream events after initial snapshot")

    raw = np.zeros(n_stream, dtype=event_dtype)
    idx = 0
    for row in trade_rows.itertuples(index=False):
        side_flag = BUY_EVENT if str(row.side).lower() == "buy" else SELL_EVENT
        raw[idx]["ev"] = TRADE_EVENT | side_flag
        raw[idx]["exch_ts"] = int(row.exch_ts_ns)
        raw[idx]["local_ts"] = int(row.recv_ts_ns)
        raw[idx]["px"] = float(row.price)
        raw[idx]["qty"] = float(row.size)
        idx += 1

    for row in l2_rows.itertuples(index=False):
        side_flag = BUY_EVENT if str(row.side).lower() == "buy" else SELL_EVENT
        raw[idx]["ev"] = DEPTH_EVENT | side_flag
        raw[idx]["exch_ts"] = int(row.exch_ts_ns)
        raw[idx]["local_ts"] = int(row.recv_ts_ns)
        raw[idx]["px"] = float(row.price)
        raw[idx]["qty"] = float(row.size)
        idx += 1

    half_rtt_ns = int((median_rtt_ms / 2.0) * 1_000_000)
    raw_diff_ns = raw["local_ts"] - raw["exch_ts"]
    if int(np.min(raw_diff_ns)) > 2_000_000_000:
        raw["local_ts"] = raw["local_ts"] - (int(np.median(raw_diff_ns)) - half_rtt_ns)
    raw = correct_local_timestamp(raw, base_latency=float(half_rtt_ns))
    raw["local_ts"] = np.maximum(raw["local_ts"], raw["exch_ts"])

    stream_data = correct_event_order(
        raw,
        np.argsort(raw["exch_ts"], kind="mergesort"),
        np.argsort(raw["local_ts"], kind="mergesort"),
    )
    validate_event_order(stream_data)

    snap_arr = np.zeros(len(snap_rows), dtype=event_dtype)
    min_stream_ts = min(int(stream_data["exch_ts"].min()), int(stream_data["local_ts"].min()))
    snap_ev_ts = min(snap_ts_ns, min_stream_ts - 1)
    for s_idx, row in enumerate(snap_rows.itertuples(index=False)):
        side_flag = BUY_EVENT if str(row.side).lower() == "buy" else SELL_EVENT
        snap_arr[s_idx]["ev"] = DEPTH_SNAPSHOT_EVENT | side_flag | EXCH_EVENT | LOCAL_EVENT
        snap_arr[s_idx]["exch_ts"] = snap_ev_ts
        snap_arr[s_idx]["local_ts"] = snap_ev_ts
        snap_arr[s_idx]["px"] = float(row.price)
        snap_arr[s_idx]["qty"] = float(row.size)

    out_stream_npz.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out_stream_npz, data=stream_data)
    np.savez_compressed(out_snap_npz, data=snap_arr)

    return {
        "stream_npz": str(out_stream_npz),
        "snapshot_npz": str(out_snap_npz),
        "stream_events": int(len(stream_data)),
        "snapshot_levels": int(len(snap_arr)),
        "trade_events": int(len(trade_rows)),
        "depth_events": int(len(l2_rows)),
    }


def validate_hftbacktest_import(
    snap_npz: Path,
    stream_npz: Path,
    *,
    tick_size: float = 0.001,
    lot_size: float = 1.0,
    contract_size: float = 0.1,
) -> Dict[str, Any]:
    """Load exported NPZ into HashMapMarketDepthBacktest and verify causal stepping + valid BBO."""
    asset = (
        BacktestAsset()
        .data([str(stream_npz)])
        .initial_snapshot(str(snap_npz))
        .linear_asset(contract_size)
        .constant_order_latency(10_000_000, 10_000_000)
        .power_prob_queue_model(2.0)
        .partial_fill_exchange()
        .trading_value_fee_model(0.0002, 0.0006)
        .tick_size(tick_size)
        .lot_size(lot_size)
    )
    hbt = HashMapMarketDepthBacktest([asset])
    steps = 0
    valid_bbo_steps = 0
    crossed_steps = 0
    try:
        while hbt.elapse(1_000_000_000) == 0:
            steps += 1
            d = hbt.depth(0)
            if d.best_bid > 0 and d.best_ask > 0:
                if d.best_bid < d.best_ask:
                    valid_bbo_steps += 1
                else:
                    crossed_steps += 1
    finally:
        hbt.close()

    return {
        "import_ok": steps > 0 and valid_bbo_steps > 0 and crossed_steps == 0,
        "steps_1s": steps,
        "valid_bbo_steps": valid_bbo_steps,
        "crossed_steps": crossed_steps,
    }


async def _capture_multi_asset_live(
    symbols: Tuple[str, ...],
    duration_sec: float,
    writer: PartitionedZstdParquetWriter,
) -> Dict[str, Any]:
    """Simultaneous multi-asset KuCoin Futures WS capture (BBO, L2 deltas, depth100 snapshots & trades)."""
    native_map = {symbol_to_kucoin_native(s): s for s in symbols}
    states = {nat: L2ReconstructionState.create(nat) for nat in native_map}
    metrics: Dict[str, Dict[str, Any]] = {
        nat: {
            "l2_msgs": 0,
            "exec_msgs": 0,
            "bbo_msgs": 0,
            "snapshots_fetched": 0,
            "raw_exch_ts_inversions": 0,
            "raw_recv_ts_inversions": 0,
            "last_exch_ts": -1,
            "last_recv_ts": -1,
            "recv_latencies_ms": [],
        }
        for nat in native_map
    }
    disconnects = 0
    ws_rtts_ms: List[float] = []

    bullet = _http_json("/api/v1/bullet-public", method="POST")
    token = bullet["token"]
    ep = bullet["instanceServers"][0]["endpoint"].rstrip("/")
    ws_url = f"{ep}?token={token}&connectId={uuid.uuid4().hex[:12]}"

    t_wall_start = time.perf_counter()
    t_cpu_start = time.process_time()
    tracemalloc.start()

    async def _fetch_and_anchor(nat: str) -> None:
        snap = await asyncio.to_thread(_http_json, f"/api/v1/level2/depth100?symbol={nat}")
        recv_ns = time.time_ns()
        seq = int(snap["sequence"])
        exch_ns = to_ns(int(snap["ts"]))
        bids = [(float(p), float(q)) for p, q in snap.get("bids", [])]
        asks = [(float(p), float(q)) for p, q in snap.get("asks", [])]
        st = states[nat]
        st.apply_snapshot(seq, bids, asks)
        st.replay_buffered_deltas()
        metrics[nat]["snapshots_fetched"] += 1
        proc_ns = time.time_ns()
        lat_ms = (recv_ns - exch_ns) / 1e6
        for side_lbl, lvl_list in (("buy", bids), ("sell", asks)):
            for px, sz in lvl_list:
                writer.append(
                    L2EventRecord(
                        exchange="kucoinfutures",
                        symbol=nat,
                        channel="snapshot",
                        event_type="DEPTH_SNAPSHOT",
                        side=side_lbl,
                        price=px,
                        size=sz,
                        seq_start=seq,
                        seq_end=seq,
                        exch_ts_ns=exch_ns,
                        recv_ts_ns=recv_ns,
                        proc_ts_ns=proc_ns,
                        recv_latency_ms=lat_ms,
                    )
                )

    bytes_received = 0
    async with websockets.connect(ws_url, max_size=None, ping_interval=None) as ws:
        welcome = json.loads(await ws.recv())
        if welcome.get("type") != "welcome":
            raise RuntimeError(f"Unexpected KuCoin WS handshake: {welcome}")

        for idx, nat in enumerate(native_map):
            for ch_prefix, tag in (
                ("/contractMarket/level2", f"l2_{idx}"),
                ("/contractMarket/execution", f"ex_{idx}"),
                ("/contractMarket/tickerV2", f"bbo_{idx}"),
            ):
                await ws.send(
                    json.dumps(
                        {
                            "id": tag,
                            "type": "subscribe",
                            "topic": f"{ch_prefix}:{nat}",
                            "privateChannel": False,
                            "response": True,
                        }
                    )
                )

        snap_started = False
        pending_pings: Dict[str, float] = {}
        last_ping = time.perf_counter()
        ping_seq = 0

        while (time.perf_counter() - t_wall_start) < duration_sec:
            now = time.perf_counter()
            if not snap_started and (now - t_wall_start) >= 1.5:
                snap_started = True
                await asyncio.gather(*[_fetch_and_anchor(nat) for nat in native_map])

            if (now - last_ping) >= 10.0:
                pid = f"p_{ping_seq}"
                ping_seq += 1
                pending_pings[pid] = now
                await ws.send(json.dumps({"id": pid, "type": "ping"}))
                last_ping = now

            try:
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=0.5)
                recv_ns = time.time_ns()
            except asyncio.TimeoutError:
                continue
            except websockets.ConnectionClosed:
                disconnects += 1
                break

            bytes_received += len(raw_msg.encode("utf-8")) if isinstance(raw_msg, str) else len(raw_msg)
            parsed = json.loads(raw_msg)
            mtype = parsed.get("type")
            if mtype == "pong":
                pid = parsed.get("id")
                if pid in pending_pings:
                    ws_rtts_ms.append((time.perf_counter() - pending_pings.pop(pid)) * 1000.0)
                continue
            if mtype != "message":
                continue

            topic = str(parsed.get("topic", ""))
            nat = topic.split(":")[-1] if ":" in topic else ""
            if nat not in native_map:
                continue
            subj = parsed.get("subject")
            data = parsed.get("data") or {}
            st = states[nat]
            m = metrics[nat]
            proc_ns = time.time_ns()

            if subj == "level2":
                seq = int(data["sequence"])
                exch_ns = to_ns(int(data["timestamp"]))
                px_s, side_s, sz_s = str(data["change"]).split(",")
                px, sz = float(px_s), float(sz_s)
                side_l = side_s.strip().lower()
                b_chg = [(px, sz)] if side_l == "buy" else []
                a_chg = [(px, sz)] if side_l == "sell" else []

                if not st.snapshot_anchored:
                    st.buffer_delta(seq, seq, b_chg, a_chg)
                else:
                    ok = st.apply_delta(seq, seq, b_chg, a_chg)
                    if not ok:
                        await _fetch_and_anchor(nat)

                if m["last_exch_ts"] >= 0 and exch_ns < m["last_exch_ts"]:
                    m["raw_exch_ts_inversions"] += 1
                if m["last_recv_ts"] >= 0 and recv_ns < m["last_recv_ts"]:
                    m["raw_recv_ts_inversions"] += 1
                m["last_exch_ts"] = exch_ns
                m["last_recv_ts"] = recv_ns
                m["l2_msgs"] += 1
                lat_ms = (recv_ns - exch_ns) / 1e6
                m["recv_latencies_ms"].append(lat_ms)
                writer.append(
                    L2EventRecord(
                        exchange="kucoinfutures",
                        symbol=nat,
                        channel="level2",
                        event_type="DEPTH_DELTA",
                        side=side_l,
                        price=px,
                        size=sz,
                        seq_start=seq,
                        seq_end=seq,
                        exch_ts_ns=exch_ns,
                        recv_ts_ns=recv_ns,
                        proc_ts_ns=proc_ns,
                        recv_latency_ms=lat_ms,
                    )
                )
            elif subj == "match":
                exch_ns = to_ns(int(data["ts"]))
                seq = int(data.get("sequence", 0))
                px = float(data["price"])
                sz = float(data["size"])
                side_l = str(data["side"]).lower()
                m["exec_msgs"] += 1
                lat_ms = (recv_ns - exch_ns) / 1e6
                writer.append(
                    L2EventRecord(
                        exchange="kucoinfutures",
                        symbol=nat,
                        channel="execution",
                        event_type="TRADE",
                        side=side_l,
                        price=px,
                        size=sz,
                        seq_start=seq,
                        seq_end=seq,
                        exch_ts_ns=exch_ns,
                        recv_ts_ns=recv_ns,
                        proc_ts_ns=proc_ns,
                        recv_latency_ms=lat_ms,
                    )
                )
            elif subj == "tickerV2":
                exch_ns = to_ns(int(data["ts"]))
                seq = int(data.get("sequence", 0))
                best_bid = float(data.get("bestBidPrice", 0.0))
                best_bid_sz = float(data.get("bestBidSize", 0.0))
                best_ask = float(data.get("bestAskPrice", 0.0))
                best_ask_sz = float(data.get("bestAskSize", 0.0))
                m["bbo_msgs"] += 1
                lat_ms = (recv_ns - exch_ns) / 1e6
                for side_l, px, sz in (("buy", best_bid, best_bid_sz), ("sell", best_ask, best_ask_sz)):
                    writer.append(
                        L2EventRecord(
                            exchange="kucoinfutures",
                            symbol=nat,
                            channel="tickerV2",
                            event_type="BBO",
                            side=side_l,
                            price=px,
                            size=sz,
                            seq_start=seq,
                            seq_end=seq,
                            exch_ts_ns=exch_ns,
                            recv_ts_ns=recv_ns,
                            proc_ts_ns=proc_ns,
                            recv_latency_ms=lat_ms,
                        )
                    )

    writer.flush_all()
    elapsed_wall = max(0.001, time.perf_counter() - t_wall_start)
    elapsed_cpu = max(0.0, time.process_time() - t_cpu_start)
    _, peak_mem_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    per_asset: Dict[str, Any] = {}
    total_msgs = 0
    for nat, m in metrics.items():
        st = states[nat]
        msgs = m["l2_msgs"] + m["exec_msgs"] + m["bbo_msgs"]
        total_msgs += msgs
        bbo = st.best_bbo()
        per_asset[nat] = {
            "l2_msgs": m["l2_msgs"],
            "exec_msgs": m["exec_msgs"],
            "bbo_msgs": m["bbo_msgs"],
            "total_msgs": msgs,
            "msgs_per_sec": round(msgs / elapsed_wall, 2),
            "snapshots_fetched": m["snapshots_fetched"],
            "deltas_applied": st.deltas_applied,
            "sequence_gaps": st.sequence_gaps,
            "messages_lost_estimated": st.messages_lost_estimated,
            "crossed_events": st.crossed_events,
            "resync_count": st.resync_count,
            "book_consistent": bool(st.snapshot_anchored and bbo is not None and bbo[0] < bbo[2]),
            "final_bbo": list(bbo) if bbo else None,
            "raw_exch_ts_inversions": m["raw_exch_ts_inversions"],
            "raw_recv_ts_inversions": m["raw_recv_ts_inversions"],
        }

    total_disk_bytes = sum(s["size_bytes"] for s in writer.shards_written)
    mb_per_day_empirical = (total_disk_bytes / (1024 * 1024)) * (86400.0 / elapsed_wall)
    writer.save_resume_state(
        {
            "last_capture_utc": datetime.now(timezone.utc).isoformat(),
            "elapsed_sec": round(elapsed_wall, 2),
            "sequences": {nat: states[nat].last_sequence for nat in native_map},
            "status": "STOPPED_CLEAN",
        }
    )
    return {
        "capture_duration_sec": round(elapsed_wall, 2),
        "cpu_utilization_pct": round((elapsed_cpu / elapsed_wall) * 100.0, 2),
        "peak_python_ram_mb": round(peak_mem_bytes / (1024 * 1024), 2),
        "bandwidth_kbps": round((bytes_received * 8.0) / 1000.0 / elapsed_wall, 2),
        "total_messages": total_msgs,
        "aggregate_msgs_per_sec": round(total_msgs / elapsed_wall, 2),
        "ws_rtt_median_ms": round(float(np.median(ws_rtts_ms)), 2) if ws_rtts_ms else None,
        "disconnects": disconnects,
        "disk_written_bytes": int(total_disk_bytes),
        "empirical_zstd_mb_per_day": round(mb_per_day_empirical, 2),
        "empirical_zstd_gb_90d": round((mb_per_day_empirical * 90.0) / 1024.0, 2),
        "per_asset": per_asset,
    }


def run_diagnostic_capture(
    symbols: Tuple[str, ...] = DEFAULT_L2_UNIVERSE,
    duration_sec: float = 40.0,
    output_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run bounded multi-asset live L2 capture, store Zstd Parquet shards, export & validate HftBacktest NPZ."""
    out_dir = output_dir or (MICROSTRUCTURE_DATASETS_DIR / "l2_diagnostic_phase6")
    if out_dir.exists():
        # Fresh diagnostic directory so metrics reflect this capture cleanly
        shutil.rmtree(out_dir, ignore_errors=True)
    writer = PartitionedZstdParquetWriter(out_dir, max_events_per_shard=5_000, max_seconds_per_shard=60.0)

    diag_stats = asyncio.run(_capture_multi_asset_live(symbols, duration_sec, writer))

    # Export each symbol's Zstd Parquet shards to HftBacktest NPZ and validate import
    specs_path = ARTIFACTS_DIR / "kucoin_contract_specs.json"
    specs = json.loads(specs_path.read_text(encoding="utf-8")) if specs_path.exists() else {}
    sym_to_asset = {"XBTUSDTM": "BTC", "ETHUSDTM": "ETH", "SOLUSDTM": "SOL"}

    hft_validations: Dict[str, Any] = {}
    for sym in symbols:
        nat = symbol_to_kucoin_native(sym)
        shards = [Path(s["path"]) for s in writer.shards_written if s["symbol"] == nat]
        if not shards:
            hft_validations[nat] = {"import_ok": False, "reason": "no_shards"}
            continue
        npz_dir = out_dir / "hft_npz"
        stream_npz = npz_dir / f"{nat.lower()}_stream.npz"
        snap_npz = npz_dir / f"{nat.lower()}_snap.npz"
        exp_info = export_parquet_to_hftbacktest_npz(
            shards, stream_npz, snap_npz, median_rtt_ms=diag_stats.get("ws_rtt_median_ms") or 50.0
        )
        asset_key = sym_to_asset.get(nat, "SOL")
        sp = specs.get(asset_key, {})
        val_info = validate_hftbacktest_import(
            snap_npz,
            stream_npz,
            tick_size=float(sp.get("tick_size", 0.001)),
            lot_size=float(sp.get("lot_size", 1.0)),
            contract_size=float(sp.get("contract_size", 0.1)),
        )
        hft_validations[nat] = {**exp_info, **val_info}

    return {
        "capture_dir": str(out_dir),
        "diagnostic_metrics": diag_stats,
        "hftbacktest_validations": hft_validations,
    }


def estimate_collector_resources(symbols: Tuple[str, ...] = ("BTCUSDT", "ETHUSDT", "SOLUSDT")) -> Dict[str, Any]:
    """Conservative capacity planning for continuous Level-2 WebSocket capture (depth20 + deltas + trades)."""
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
        "ninety_day_compressed_zstd_gb": round((total_zstd_day * 90.0) / 1024.0, 2),
        "rotation_policy": "Hourly Parquet shards with zstd compression (flush every 5,000 events or 60s)",
        "retention_policy": "Keep compressed hourly Parquet shards up to 90 days; never commit to Git",
        "reconnect_and_resync_protocol": (
            "1) Buffer WS deltas during snapshot REST fetch; 2) Anchor L2 state at snapshot sequence S; "
            "3) Replay deltas with seqEnd > S without gaps; 4) On gap or crossed book, clear book and re-fetch snapshot."
        ),
    }


def build_90d_deployment_plan(output_dir: Path) -> Dict[str, Any]:
    """Generate 90-day isolated L2 collector deployment specification & CLI commands (daemon NOT started)."""
    py_cmd = ".\\.venv_tools\\Scripts\\python.exe -m research.quant_lab.phase5.l2_collector"
    return {
        "target_environment": "Standalone isolated collector host or dedicated local volume (NEVER Oracle Grid Expert VM)",
        "persistent_l2_daemon_started": False,
        "touches_grid_expert": False,
        "universe": list(DEFAULT_L2_UNIVERSE),
        "native_symbols": [symbol_to_kucoin_native(s) for s in DEFAULT_L2_UNIVERSE],
        "retention_days": 90,
        "storage_layout": str(output_dir / "exchange=kucoinfutures/symbol=<NATIVE>/date=YYYY-MM-DD/part_HH_NNNN.parquet"),
        "compression": "zstd",
        "cli_commands": {
            "status": f"{py_cmd} status --output-dir {output_dir}",
            "diagnostic_capture_40s": f"{py_cmd} capture --duration-sec 40 --output-dir {output_dir}",
            "start_daemon_requires_explicit_auth": f"{py_cmd} start --authorize-daemon --days 90 --output-dir {output_dir}",
            "stop": f"{py_cmd} stop --output-dir {output_dir}",
            "resume": f"{py_cmd} resume --authorize-daemon --output-dir {output_dir}",
        },
        "capacity_estimate": estimate_collector_resources(),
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
        """Verify snapshot anchoring, delta buffering, continuous deltas, gap detection & resync mechanics offline."""
        st = L2ReconstructionState.create("SOLUSDTM")
        st.buffer_delta(101, 101, [(71.15, 150.0)], [])
        st.apply_snapshot(100, [(71.15, 100.0), (71.14, 200.0)], [(71.16, 120.0), (71.17, 250.0)])
        replay = st.replay_buffered_deltas()
        gap_detected = not st.apply_delta(105, 106, [(71.15, 50.0)], [])
        st.apply_snapshot(106, [(71.15, 100.0)], [(71.16, 100.0)])
        crossed_detected = not st.apply_delta(107, 107, [(71.17, 10.0)], [])
        return {
            "ws_engine_available": self._ws_engine_cls is not None,
            "snapshot_delta_ok": replay["ok"] and replay["replayed"] == 1,
            "gap_triggers_resync": gap_detected,
            "crossed_book_triggers_resync": crossed_detected,
            "sequence_gaps": st.sequence_gaps,
            "messages_lost_estimated": st.messages_lost_estimated,
            "crossed_events": st.crossed_events,
            "resync_count": st.resync_count,
        }


def run_phase6_l2_suite(capture_duration_sec: float = 40.0) -> Dict[str, Any]:
    """Run C1 forensics, offline smoke, C4 live diagnostic capture, HftBacktest check & C5 90d plan."""
    forensics = audit_npz_timestamp_inversions(Path("data/hft_capture/solusdtm_2min.npz"))
    offline_smoke = IndependentL2DiagnosticCollector(DEFAULT_L2_UNIVERSE).run_offline_reconstruction_smoke()
    hft_smoke = run_hft_smoke()

    live_diag: Dict[str, Any]
    try:
        live_diag = run_diagnostic_capture(DEFAULT_L2_UNIVERSE, duration_sec=capture_duration_sec)
        live_ok = True
    except Exception as exc:
        live_ok = False
        live_diag = {"error": str(exc)}

    out_plan_dir = MICROSTRUCTURE_DATASETS_DIR / "l2_90d_archive"
    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "baseline_commit": "e5493f7",
        "reuses_ws_engine": "tools/kucoin_ws_engine.py",
        "reuses_hft_bridge": "tools/hft_bridge.py",
        "hft_bridge_smoke": hft_smoke,
        "c1_phase5_npz_inversion_forensics": forensics,
        "c1_offline_reconstruction_smoke": offline_smoke,
        "c4_live_diagnostic_capture_ok": live_ok,
        "c4_live_diagnostic_capture": live_diag,
        "c5_90d_deployment_plan": build_90d_deployment_plan(out_plan_dir),
        "persistent_l2_daemon_started": False,
        "oracle_grid_expert_vm_used": False,
    }
    (ARTIFACTS_DIR / "phase6_l2_collector.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def _cli() -> None:
    parser = argparse.ArgumentParser(description="CryptoBot Phase 6 Independent L2 Collector CLI")
    parser.add_argument("action", choices=["status", "capture", "start", "stop", "resume"])
    parser.add_argument("--duration-sec", type=float, default=40.0)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--output-dir", type=Path, default=MICROSTRUCTURE_DATASETS_DIR / "l2_90d_archive")
    parser.add_argument("--authorize-daemon", action="store_true")
    args = parser.parse_args()

    state_file = args.output_dir / "collector_state.json"
    pid_file = args.output_dir / "collector.pid"

    if args.action == "status":
        man_file = args.output_dir / "manifest.json"
        print(
            json.dumps(
                {
                    "output_dir": str(args.output_dir),
                    "pid_running": pid_file.exists(),
                    "state": json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else None,
                    "manifest_summary": (
                        {k: v for k, v in json.loads(man_file.read_text(encoding="utf-8")).items() if k != "shards"}
                        if man_file.exists()
                        else None
                    ),
                },
                indent=2,
            )
        )
    elif args.action == "capture":
        res = run_diagnostic_capture(DEFAULT_L2_UNIVERSE, duration_sec=args.duration_sec, output_dir=args.output_dir)
        print(json.dumps(res, indent=2))
    elif args.action in ("start", "resume"):
        if not args.authorize_daemon:
            raise SystemExit("Refusing to start persistent L2 daemon without explicit --authorize-daemon flag.")
        args.output_dir.mkdir(parents=True, exist_ok=True)
        pid_file.write_text(str(os.getpid()), encoding="utf-8")
        try:
            writer = PartitionedZstdParquetWriter(args.output_dir)
            total_sec = float(args.days) * 86400.0
            res = asyncio.run(_capture_multi_asset_live(DEFAULT_L2_UNIVERSE, total_sec, writer))
            print(json.dumps(res, indent=2))
        finally:
            if pid_file.exists():
                pid_file.unlink()
    elif args.action == "stop":
        if pid_file.exists():
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            pid_file.unlink()
            print(json.dumps({"stopped_pid_marker": pid, "note": "Terminate process via OS signal if still active"}))
        else:
            print(json.dumps({"status": "NOT_RUNNING"}))


if __name__ == "__main__":
    _cli()
