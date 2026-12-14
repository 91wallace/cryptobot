"""Capture 2 minutes of KuCoin Futures L2 order book & tick trades into HftBacktest and Parquet formats."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np
import polars as pl
import websockets

from hftbacktest import (
    BUY_EVENT,
    DEPTH_EVENT,
    DEPTH_SNAPSHOT_EVENT,
    EXCH_EVENT,
    LOCAL_EVENT,
    SELL_EVENT,
    TRADE_EVENT,
    event_dtype,
)
from hftbacktest.data.validation import (
    correct_event_order,
    correct_local_timestamp,
    validate_event_order,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

REST_BASE = "https://api-futures.kucoin.com"


def to_ns(ts: int) -> int:
    """Convert Unix timestamp in s, ms, us, or ns to nanoseconds."""
    val = int(ts)
    digits = len(str(abs(val)))
    if digits <= 10:
        return val * 1_000_000_000
    if digits <= 13:
        return val * 1_000_000
    if digits <= 16:
        return val * 1_000
    return val


def _http_json(path: str, method: str = "GET") -> Dict[str, Any]:
    url = f"{REST_BASE}{path}"
    data = b"" if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method)
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("code") != "200000":
        raise RuntimeError(f"KuCoin API error on {path}: {payload}")
    return payload["data"]


def probe_rest_latency(pings: int = 5) -> Dict[str, float]:
    """Measure REST RTT against KuCoin Futures timestamp endpoint."""
    rtts: List[float] = []
    for _ in range(pings):
        t0 = time.perf_counter()
        _http_json("/api/v1/timestamp")
        rtts.append((time.perf_counter() - t0) * 1000.0)
    arr = np.array(rtts, dtype=np.float64)
    return {
        "samples_ms": [round(x, 2) for x in rtts],
        "min_ms": round(float(np.min(arr)), 2),
        "median_ms": round(float(np.median(arr)), 2),
        "max_ms": round(float(np.max(arr)), 2),
    }


def fetch_contract_specs(symbol: str) -> Dict[str, Any]:
    """Fetch contract metadata from KuCoin Futures."""
    data = _http_json(f"/api/v1/contracts/{symbol}")
    return {
        "symbol": data["symbol"],
        "tickSize": float(data["tickSize"]),
        "lotSize": float(data["lotSize"]),
        "multiplier": float(data["multiplier"]),
        "makerFeeRate": float(data["makerFeeRate"]),
        "takerFeeRate": float(data["takerFeeRate"]),
        "markPrice": float(data["markPrice"]),
        "turnoverOf24h": float(data["turnoverOf24h"]),
    }


async def capture_stream_and_snapshot(
    symbol: str,
    duration_sec: float,
) -> Tuple[Dict[str, Any], List[Tuple[int, Dict[str, Any]]], List[Tuple[int, Dict[str, Any]]], List[float]]:
    """Connect to KuCoin Futures WS, buffer L2/execution, fetch depth100, and capture duration_sec."""
    bullet = _http_json("/api/v1/bullet-public", method="POST")
    token = bullet["token"]
    server = bullet["instanceServers"][0]
    ep = server["endpoint"].rstrip("/")
    connect_id = uuid.uuid4().hex[:12]
    ws_url = f"{ep}?token={token}&connectId={connect_id}"

    l2_msgs: List[Tuple[int, Dict[str, Any]]] = []
    match_msgs: List[Tuple[int, Dict[str, Any]]] = []
    ws_rtts_ms: List[float] = []
    pending_pings: Dict[str, float] = {}

    async with websockets.connect(ws_url, max_size=None, ping_interval=None) as ws:
        welcome = json.loads(await ws.recv())
        if welcome.get("type") != "welcome":
            raise RuntimeError(f"Unexpected WS handshake message: {welcome}")

        # Initial WS ping RTT before subscribing
        ping_id = "ping_0"
        pending_pings[ping_id] = time.perf_counter()
        await ws.send(json.dumps({"id": ping_id, "type": "ping"}))
        while ping_id in pending_pings:
            msg = json.loads(await ws.recv())
            if msg.get("type") == "pong" and msg.get("id") in pending_pings:
                t_sent = pending_pings.pop(msg["id"])
                ws_rtts_ms.append(round((time.perf_counter() - t_sent) * 1000.0, 2))

        # Subscribe to L2 order book deltas and public match stream
        await ws.send(
            json.dumps(
                {
                    "id": "sub_l2",
                    "type": "subscribe",
                    "topic": f"/contractMarket/level2:{symbol}",
                    "privateChannel": False,
                    "response": True,
                }
            )
        )
        await ws.send(
            json.dumps(
                {
                    "id": "sub_exec",
                    "type": "subscribe",
                    "topic": f"/contractMarket/execution:{symbol}",
                    "privateChannel": False,
                    "response": True,
                }
            )
        )

        snap_task: asyncio.Task[Dict[str, Any]] | None = None
        snapshot_data: Dict[str, Any] | None = None
        start_buf = time.perf_counter()
        post_snap_start: float | None = None
        last_ping_sent = time.perf_counter()
        ping_seq = 1
        last_progress_sec = -1

        while True:
            now = time.perf_counter()

            # Trigger depth100 snapshot after ~1.5s of WS buffering so deltas cover snapshot seq
            if snap_task is None and (now - start_buf) >= 1.5:
                snap_task = asyncio.create_task(
                    asyncio.to_thread(_http_json, f"/api/v1/level2/depth100?symbol={symbol}")
                )

            if snap_task is not None and snap_task.done() and snapshot_data is None:
                snapshot_data = snap_task.result()
                post_snap_start = time.perf_counter()
                print(
                    f"[CAPTURE] Snapshot depth100 obtido: seq={snapshot_data['sequence']}, "
                    f"bids={len(snapshot_data['bids'])}, asks={len(snapshot_data['asks'])}"
                )

            if post_snap_start is not None:
                elapsed = now - post_snap_start
                elapsed_int = int(elapsed // 20)
                if elapsed_int > last_progress_sec and elapsed > 0:
                    last_progress_sec = elapsed_int
                    print(
                        f"[CAPTURE] {elapsed:.0f}s / {duration_sec:.0f}s | "
                        f"L2={len(l2_msgs)} | Trades={len(match_msgs)} | "
                        f"WS_RTT_med={np.median(ws_rtts_ms):.1f}ms"
                    )
                if elapsed >= duration_sec:
                    break

            # Keep KuCoin WS alive (< 18s pingInterval) and keep measuring WS RTT
            if (now - last_ping_sent) >= 12.0:
                pid = f"ping_{ping_seq}"
                ping_seq += 1
                pending_pings[pid] = time.perf_counter()
                await ws.send(json.dumps({"id": pid, "type": "ping"}))
                last_ping_sent = now

            try:
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=0.5)
                local_ns = time.time_ns()
            except asyncio.TimeoutError:
                continue

            parsed = json.loads(raw_msg)
            mtype = parsed.get("type")
            if mtype == "pong":
                pid = parsed.get("id")
                if pid in pending_pings:
                    t_sent = pending_pings.pop(pid)
                    ws_rtts_ms.append(round((time.perf_counter() - t_sent) * 1000.0, 2))
                continue
            if mtype != "message":
                continue

            subj = parsed.get("subject")
            data = parsed.get("data") or {}
            if subj == "level2":
                l2_msgs.append((local_ns, data))
            elif subj == "match":
                match_msgs.append((local_ns, data))

    if snapshot_data is None:
        raise RuntimeError("Snapshot depth100 was not captured.")

    return snapshot_data, l2_msgs, match_msgs, ws_rtts_ms


def build_hft_arrays(
    snapshot_data: Dict[str, Any],
    l2_msgs: List[Tuple[int, Dict[str, Any]]],
    match_msgs: List[Tuple[int, Dict[str, Any]]],
    median_ws_rtt_ms: float,
) -> Tuple[np.ndarray, np.ndarray, List[Tuple[int, Dict[str, Any]]], List[Tuple[int, Dict[str, Any]]], Dict[str, Any]]:
    """Filter sequence >= snapshot, handle clock skew, order events, and validate."""
    snap_seq = int(snapshot_data["sequence"])
    snap_ts_ns = to_ns(int(snapshot_data["ts"]))

    filtered_l2 = [
        (loc_ns, d)
        for loc_ns, d in l2_msgs
        if int(d["sequence"]) > snap_seq
    ]
    filtered_l2.sort(key=lambda item: int(item[1]["sequence"]))

    filtered_matches = [
        (loc_ns, d)
        for loc_ns, d in match_msgs
        if to_ns(int(d["ts"])) >= snap_ts_ns
    ]
    filtered_matches.sort(key=lambda item: (to_ns(int(item[1]["ts"])), int(item[1].get("sequence", 0))))

    total_events = len(filtered_matches) + len(filtered_l2)
    if total_events == 0:
        raise RuntimeError("No stream events after snapshot synchronization.")

    raw = np.zeros(total_events, dtype=event_dtype)

    # Place TRADE_EVENT rows BEFORE DEPTH_EVENT rows so mergesort keeps trades first at equal timestamps.
    idx = 0
    for loc_ns, d in filtered_matches:
        side = str(d["side"]).lower()
        side_flag = BUY_EVENT if side == "buy" else SELL_EVENT
        raw[idx]["ev"] = TRADE_EVENT | side_flag
        raw[idx]["exch_ts"] = to_ns(int(d["ts"]))
        raw[idx]["local_ts"] = loc_ns
        raw[idx]["px"] = float(d["price"])
        raw[idx]["qty"] = float(d["size"])
        idx += 1

    for loc_ns, d in filtered_l2:
        px_str, side_str, sz_str = str(d["change"]).split(",")
        side = side_str.strip().lower()
        side_flag = BUY_EVENT if side == "buy" else SELL_EVENT
        raw[idx]["ev"] = DEPTH_EVENT | side_flag
        raw[idx]["exch_ts"] = to_ns(int(d["timestamp"]))
        raw[idx]["local_ts"] = loc_ns
        raw[idx]["px"] = float(px_str)
        raw[idx]["qty"] = float(sz_str)
        idx += 1

    raw_diff_ns = raw["local_ts"] - raw["exch_ts"]
    raw_feed_lat_stats = {
        "min_ms": round(float(np.min(raw_diff_ns) / 1e6), 2),
        "median_ms": round(float(np.median(raw_diff_ns) / 1e6), 2),
        "max_ms": round(float(np.max(raw_diff_ns) / 1e6), 2),
    }

    half_ws_rtt_ns = int((median_ws_rtt_ms / 2.0) * 1_000_000)

    # Shift excessive positive clock skew (> 2s) while preserving real arrival jitter
    if int(np.min(raw_diff_ns)) > 2_000_000_000:
        median_diff_ns = int(np.median(raw_diff_ns))
        raw["local_ts"] = raw["local_ts"] - (median_diff_ns - half_ws_rtt_ns)

    raw = correct_local_timestamp(raw, base_latency=float(half_ws_rtt_ns))
    raw["local_ts"] = np.maximum(raw["local_ts"], raw["exch_ts"])

    adj_diff_ns = raw["local_ts"] - raw["exch_ts"]
    adj_feed_lat_stats = {
        "min_ms": round(float(np.min(adj_diff_ns) / 1e6), 2),
        "median_ms": round(float(np.median(adj_diff_ns) / 1e6), 2),
        "max_ms": round(float(np.max(adj_diff_ns) / 1e6), 2),
    }

    data = correct_event_order(
        raw,
        np.argsort(raw["exch_ts"], kind="mergesort"),
        np.argsort(raw["local_ts"], kind="mergesort"),
    )
    validate_event_order(data)

    # Build initial snapshot array ensuring snapshot precedes every stream event
    bids = snapshot_data["bids"]
    asks = snapshot_data["asks"]
    snap_arr = np.zeros(len(bids) + len(asks), dtype=event_dtype)
    min_stream_ts = min(int(data["exch_ts"].min()), int(data["local_ts"].min()))
    snap_ev_ts = min(snap_ts_ns, min_stream_ts - 1)

    s_idx = 0
    for px, qty in bids:
        snap_arr[s_idx]["ev"] = DEPTH_SNAPSHOT_EVENT | BUY_EVENT | EXCH_EVENT | LOCAL_EVENT
        snap_arr[s_idx]["exch_ts"] = snap_ev_ts
        snap_arr[s_idx]["local_ts"] = snap_ev_ts
        snap_arr[s_idx]["px"] = float(px)
        snap_arr[s_idx]["qty"] = float(qty)
        s_idx += 1

    for px, qty in asks:
        snap_arr[s_idx]["ev"] = DEPTH_SNAPSHOT_EVENT | SELL_EVENT | EXCH_EVENT | LOCAL_EVENT
        snap_arr[s_idx]["exch_ts"] = snap_ev_ts
        snap_arr[s_idx]["local_ts"] = snap_ev_ts
        snap_arr[s_idx]["px"] = float(px)
        snap_arr[s_idx]["qty"] = float(qty)
        s_idx += 1

    lat_diag = {
        "raw_feed_latency": raw_feed_lat_stats,
        "adjusted_feed_latency": adj_feed_lat_stats,
    }
    return snap_arr, data, filtered_l2, filtered_matches, lat_diag


def reconstruct_bbo_and_trades(
    snapshot_data: Dict[str, Any],
    filtered_l2: List[Tuple[int, Dict[str, Any]]],
    filtered_matches: List[Tuple[int, Dict[str, Any]]],
    tick_size: float,
) -> Tuple[pl.DataFrame, pl.DataFrame, Dict[str, Any]]:
    """Replay snapshot + L2 deltas to produce BBO QuoteTicks, TradeTicks, and spread stats."""
    bids: Dict[float, float] = {}
    asks: Dict[float, float] = {}
    for px, qty in snapshot_data["bids"]:
        q = float(qty)
        if q > 0:
            bids[float(px)] = q
    for px, qty in snapshot_data["asks"]:
        q = float(qty)
        if q > 0:
            asks[float(px)] = q

    best_bid = max(bids) if bids else 0.0
    best_ask = min(asks) if asks else 0.0
    best_bid_qty = bids.get(best_bid, 0.0)
    best_ask_qty = asks.get(best_ask, 0.0)

    snap_ts_ns = to_ns(int(snapshot_data["ts"]))
    bbo_rows: List[Tuple[int, float, float, float, float]] = []
    crossed_count = 0
    total_deltas = len(filtered_l2)

    if best_bid > 0 and best_ask > best_bid:
        bbo_rows.append((snap_ts_ns, best_bid, best_bid_qty, best_ask, best_ask_qty))

    prev_state = (best_bid, best_bid_qty, best_ask, best_ask_qty)
    prev_ts = snap_ts_ns

    for _loc_ns, d in filtered_l2:
        px_str, side_str, sz_str = str(d["change"]).split(",")
        px = float(px_str)
        sz = float(sz_str)
        side = side_str.strip().lower()
        ts_ns = max(prev_ts, to_ns(int(d["timestamp"])))
        prev_ts = ts_ns

        book = bids if side == "buy" else asks
        if sz <= 0.0:
            book.pop(px, None)
        else:
            book[px] = sz

        if not bids or not asks:
            crossed_count += 1
            continue

        cur_bid = max(bids)
        cur_ask = min(asks)
        if cur_bid <= 0.0 or cur_bid >= cur_ask:
            crossed_count += 1
            continue

        cur_state = (cur_bid, bids[cur_bid], cur_ask, asks[cur_ask])
        if cur_state != prev_state:
            bbo_rows.append((ts_ns, cur_state[0], cur_state[1], cur_state[2], cur_state[3]))
            prev_state = cur_state

    bbo_df = pl.DataFrame(
        bbo_rows,
        schema={
            "ts_ns": pl.Int64,
            "bid_px": pl.Float64,
            "bid_qty": pl.Float64,
            "ask_px": pl.Float64,
            "ask_qty": pl.Float64,
        },
        orient="row",
    )

    trade_rows = [
        (
            to_ns(int(d["ts"])),
            str(d["side"]).lower(),
            float(d["price"]),
            float(d["size"]),
        )
        for _loc_ns, d in filtered_matches
    ]
    trades_df = pl.DataFrame(
        trade_rows,
        schema={
            "ts_ns": pl.Int64,
            "side": pl.String,
            "px": pl.Float64,
            "qty": pl.Float64,
        },
        orient="row",
    )

    # Spread and price statistics from valid BBO updates
    bid_arr = bbo_df["bid_px"].to_numpy()
    ask_arr = bbo_df["ask_px"].to_numpy()
    mid_arr = (bid_arr + ask_arr) / 2.0
    spread_abs = ask_arr - bid_arr
    spread_ticks = np.round(spread_abs / tick_size).astype(np.float64)
    spread_bps = (spread_abs / mid_arr) * 10_000.0

    stats = {
        "bbo_updates": int(len(bbo_df)),
        "crossed_or_empty_states": int(crossed_count),
        "crossed_pct": round((crossed_count / max(1, total_deltas)) * 100.0, 4),
        "spread_ticks": {
            "min": round(float(np.min(spread_ticks)), 2),
            "median": round(float(np.median(spread_ticks)), 2),
            "mean": round(float(np.mean(spread_ticks)), 2),
            "p95": round(float(np.percentile(spread_ticks, 95)), 2),
        },
        "spread_bps": {
            "min": round(float(np.min(spread_bps)), 3),
            "median": round(float(np.median(spread_bps)), 3),
            "mean": round(float(np.mean(spread_bps)), 3),
            "p95": round(float(np.percentile(spread_bps, 95)), 3),
        },
        "mid_price": {
            "open": round(float(mid_arr[0]), 4),
            "high": round(float(np.max(mid_arr)), 4),
            "low": round(float(np.min(mid_arr)), 4),
            "close": round(float(mid_arr[-1]), 4),
            "range_bps": round(float((np.max(mid_arr) - np.min(mid_arr)) / mid_arr[0] * 10_000.0), 2),
        },
    }
    return bbo_df, trades_df, stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture 2m KuCoin Futures L2 + Trades for HFT backtests.")
    parser.add_argument("--symbol", default="SOLUSDTM")
    parser.add_argument("--duration", type=float, default=120.0)
    parser.add_argument("--out-dir", default="data/hft_capture")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = args.symbol.lower()

    print(f"=== KuCoin Futures L2 & Execution Capture: {args.symbol} ({args.duration:.0f}s) ===")
    rest_lat = probe_rest_latency(pings=5)
    print(f"[PROBE] REST RTT (ms): min={rest_lat['min_ms']} med={rest_lat['median_ms']} max={rest_lat['max_ms']}")

    specs = fetch_contract_specs(args.symbol)
    print(
        f"[CONTRACT] tick={specs['tickSize']} lot={specs['lotSize']} mult={specs['multiplier']} "
        f"maker={specs['makerFeeRate']*100:.3f}% taker={specs['takerFeeRate']*100:.3f}% "
        f"mark={specs['markPrice']}"
    )

    t_wall_start = time.time()
    snapshot_data, l2_msgs, match_msgs, ws_rtts_ms = asyncio.run(
        capture_stream_and_snapshot(args.symbol, args.duration)
    )
    t_wall_end = time.time()

    ws_arr = np.array(ws_rtts_ms, dtype=np.float64)
    ws_lat = {
        "samples_ms": ws_rtts_ms,
        "min_ms": round(float(np.min(ws_arr)), 2),
        "median_ms": round(float(np.median(ws_arr)), 2),
        "max_ms": round(float(np.max(ws_arr)), 2),
    }

    snap_arr, data, filtered_l2, filtered_matches, lat_diag = build_hft_arrays(
        snapshot_data=snapshot_data,
        l2_msgs=l2_msgs,
        match_msgs=match_msgs,
        median_ws_rtt_ms=ws_lat["median_ms"],
    )

    snap_path = out_dir / f"{slug}_snapshot.npz"
    stream_path = out_dir / f"{slug}_2min.npz"
    np.savez_compressed(snap_path, data=snap_arr)
    np.savez_compressed(stream_path, data=data)

    bbo_df, trades_df, book_stats = reconstruct_bbo_and_trades(
        snapshot_data=snapshot_data,
        filtered_l2=filtered_l2,
        filtered_matches=filtered_matches,
        tick_size=specs["tickSize"],
    )

    bbo_path = out_dir / f"{slug}_2min_bbo.parquet"
    trades_path = out_dir / f"{slug}_2min_trades.parquet"
    bbo_df.write_parquet(bbo_path)
    trades_df.write_parquet(trades_path)

    total_contracts = float(trades_df["qty"].sum()) if len(trades_df) > 0 else 0.0
    total_notional_usdt = (
        float((trades_df["px"] * trades_df["qty"] * specs["multiplier"]).sum())
        if len(trades_df) > 0
        else 0.0
    )
    stream_dur_s = (
        float(bbo_df["ts_ns"][-1] - bbo_df["ts_ns"][0]) / 1e9
        if len(bbo_df) >= 2
        else args.duration
    )

    metadata = {
        "symbol": args.symbol,
        "captured_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t_wall_start)),
        "wall_duration_s": round(t_wall_end - t_wall_start, 2),
        "stream_duration_s": round(stream_dur_s, 2),
        "snapshot_sequence": int(snapshot_data["sequence"]),
        "snapshot_ts_ns": to_ns(int(snapshot_data["ts"])),
        "contract": specs,
        "latency": {
            "local_rest_rtt": rest_lat,
            "local_ws_rtt": ws_lat,
            "oracle_vm_reference_rtt_ms": 300.0,
            "oracle_vm_measured_range_ms": [296.4, 304.8],
            **lat_diag,
        },
        "counts": {
            "raw_l2_deltas": len(l2_msgs),
            "filtered_l2_deltas": len(filtered_l2),
            "raw_trades": len(match_msgs),
            "filtered_trades": len(filtered_matches),
            "hft_event_rows": int(len(data)),
            "bbo_updates": book_stats["bbo_updates"],
            "l2_events_per_sec": round(len(filtered_l2) / max(1.0, stream_dur_s), 2),
            "trades_per_sec": round(len(filtered_matches) / max(1.0, stream_dur_s), 2),
        },
        "volume": {
            "contracts": total_contracts,
            "base_qty": round(total_contracts * specs["multiplier"], 4),
            "notional_usdt": round(total_notional_usdt, 2),
        },
        "microstructure": book_stats,
        "files": {
            "snapshot_npz": str(snap_path),
            "stream_npz": str(stream_path),
            "bbo_parquet": str(bbo_path),
            "trades_parquet": str(trades_path),
        },
    }

    meta_path = out_dir / "metadata.json"
    meta_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")

    print("\n=== RESUMO DA CAPTURA ===")
    print(f"Duracao util stream : {metadata['stream_duration_s']:.2f}s (wall {metadata['wall_duration_s']:.2f}s)")
    print(f"Eventos HftBacktest : {len(data)} (L2={len(filtered_l2)}, Trades={len(filtered_matches)}) | validate_event_order OK")
    print(f"BBO updates         : {book_stats['bbo_updates']} | Crossed={book_stats['crossed_pct']:.4f}%")
    print(f"Volume negociado    : {total_contracts:,.0f} contratos ({total_notional_usdt:,.2f} USDT)")
    print(f"Spread (ticks)      : min={book_stats['spread_ticks']['min']} med={book_stats['spread_ticks']['median']} mean={book_stats['spread_ticks']['mean']} p95={book_stats['spread_ticks']['p95']}")
    print(f"Spread (bps)        : min={book_stats['spread_bps']['min']} med={book_stats['spread_bps']['median']} mean={book_stats['spread_bps']['mean']} p95={book_stats['spread_bps']['p95']}")
    print(f"Mid Price           : O={book_stats['mid_price']['open']} H={book_stats['mid_price']['high']} L={book_stats['mid_price']['low']} C={book_stats['mid_price']['close']} (range={book_stats['mid_price']['range_bps']} bps)")
    print(f"WS Ping RTT (ms)    : min={ws_lat['min_ms']} med={ws_lat['median_ms']} max={ws_lat['max_ms']}")
    print(f"Arquivos salvos em  : {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
