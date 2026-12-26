"""Bounded read-only raw event collector for launch research.

No keys, signing, transaction submission, or persistent service. Raw chain events
are stored in SQLite with receive/process clocks; economic decoding is separate.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import time
from urllib.request import Request, urlopen
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import websockets

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB = ROOT / "research" / "quant_lab" / "artifacts" / "defi" / "onchain_events.sqlite"
PUMP_FUN = "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P"
FOUR_MEME_TOKEN_MANAGER_2 = "0x5c952063c7fc8610FFDB798152D69F0B9550762b"
PANCAKE_V2_FACTORY = "0xca143ce32fe78f1f7019d7d551a6402fc5350c73"
PANCAKE_V3_FACTORY = "0x0bfbcf9fa4f9c56b0f40a671ad40e0805a091865"
MAX_CAPTURE_SECONDS = 900
DEFAULT_MAX_EVENTS_PER_NETWORK = 5000


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def connect_db(path: str | Path) -> sqlite3.Connection:
    db_path = Path(path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY,
            network TEXT NOT NULL,
            event_id TEXT NOT NULL,
            event_time_utc TEXT,
            received_at_utc TEXT NOT NULL,
            processed_at_utc TEXT NOT NULL,
            block_or_slot INTEGER,
            contract_or_program TEXT,
            signature TEXT,
            event_kind TEXT,
            raw_json TEXT NOT NULL,
            UNIQUE(network, event_id)
        );
        CREATE INDEX IF NOT EXISTS events_time_idx ON events(network, event_time_utc, received_at_utc);
        CREATE TABLE IF NOT EXISTS checkpoints (
            network TEXT PRIMARY KEY,
            last_event_id TEXT,
            last_position INTEGER,
            updated_at_utc TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS collection_gaps (
            id INTEGER PRIMARY KEY,
            network TEXT NOT NULL,
            detected_at_utc TEXT NOT NULL,
            reason TEXT NOT NULL,
            detail TEXT
        );
        CREATE TABLE IF NOT EXISTS capture_runs (
            run_id TEXT PRIMARY KEY,
            network TEXT NOT NULL,
            started_at_utc TEXT NOT NULL,
            stopped_at_utc TEXT,
            status TEXT NOT NULL,
            detail TEXT
        );
    """)
    conn.commit()
    return conn


def normalize_solana_notification(message: dict[str, Any], received_at: str | None = None) -> dict[str, Any] | None:
    """Normalize a logsSubscribe notification without inventing event time."""
    params = message.get("params", {})
    result = params.get("result", {})
    context = result.get("context", {})
    value = result.get("value", {})
    signature = value.get("signature")
    if not signature:
        return None
    slot = context.get("slot")
    return {
        "network": "solana", "event_id": signature, "event_time_utc": None,
        "received_at_utc": received_at or utc_now(), "processed_at_utc": utc_now(),
        "position": slot, "contract_or_program": PUMP_FUN,
        "signature": signature, "event_kind": "transaction_logs",
        "raw": {"err": value.get("err"), "logs": value.get("logs", []), "slot": slot},
    }


def normalize_bsc_log(log: dict[str, Any], received_at: str | None = None) -> dict[str, Any] | None:
    tx_hash = log.get("transactionHash")
    log_index = log.get("logIndex")
    if not tx_hash or log_index is None:
        return None
    block = log.get("blockNumber")
    contract = log.get("address")
    return {
        "network": "bsc", "event_id": "{}:{}".format(tx_hash, log_index),
        "event_time_utc": None, "received_at_utc": received_at or utc_now(),
        "processed_at_utc": utc_now(),
        "position": int(block, 16) if isinstance(block, str) else block,
        "contract_or_program": contract, "signature": tx_hash,
        "event_kind": "contract_log", "raw": log,
    }


def append_event(conn: sqlite3.Connection, row: dict[str, Any]) -> bool:
    """Idempotently persist a normalized event; return whether it was new."""
    cursor = conn.execute("""INSERT OR IGNORE INTO events
        (network,event_id,event_time_utc,received_at_utc,processed_at_utc,
         block_or_slot,contract_or_program,signature,event_kind,raw_json)
        VALUES (?,?,?,?,?,?,?,?,?,?)""", (
        row["network"], row["event_id"], row.get("event_time_utc"),
        row["received_at_utc"], row["processed_at_utc"], row.get("position"),
        row.get("contract_or_program"), row.get("signature"), row.get("event_kind"),
        json.dumps(row.get("raw", {}), separators=(",", ":"), sort_keys=True),
    ))
    if cursor.rowcount:
        conn.execute("""INSERT INTO checkpoints(network,last_event_id,last_position,updated_at_utc)
            VALUES(?,?,?,?) ON CONFLICT(network) DO UPDATE SET
            last_event_id=excluded.last_event_id,last_position=excluded.last_position,
            updated_at_utc=excluded.updated_at_utc""",
            (row["network"], row["event_id"], row.get("position"), utc_now()))
    return bool(cursor.rowcount)


def events_chronological(conn: sqlite3.Connection, network: str) -> list[tuple[Any, ...]]:
    """Return decoded-time events first, then unresolved rows ordered by chain position."""
    return conn.execute("""SELECT event_id,event_time_utc,received_at_utc,block_or_slot,raw_json
        FROM events WHERE network=?
        ORDER BY event_time_utc IS NULL,event_time_utc,block_or_slot,id,event_id""", (network,)).fetchall()


def record_gap(conn: sqlite3.Connection, network: str, reason: str, detail: str = "") -> None:
    conn.execute("INSERT INTO collection_gaps(network,detected_at_utc,reason,detail) VALUES(?,?,?,?)",
                 (network, utc_now(), reason, detail[:2000]))
    conn.commit()


def record_run_gaps(conn: sqlite3.Connection, network: str) -> int:
    """Persist unobserved intervals between prior capture windows (idempotent)."""
    runs = conn.execute("SELECT started_at_utc,stopped_at_utc FROM capture_runs WHERE network=? AND stopped_at_utc IS NOT NULL ORDER BY started_at_utc",
                        (network,)).fetchall()
    inserted = 0
    for previous, current in zip(runs, runs[1:]):
        detail = "unobserved interval {} to {}".format(previous[1], current[0])
        exists = conn.execute("SELECT 1 FROM collection_gaps WHERE network=? AND reason='between_capture_runs' AND detail=?",
                              (network, detail)).fetchone()
        if not exists:
            conn.execute("INSERT INTO collection_gaps(network,detected_at_utc,reason,detail) VALUES(?,?,?,?)",
                         (network, utc_now(), "between_capture_runs", detail))
            inserted += 1
    conn.commit()
    return inserted


async def collect_solana(conn: sqlite3.Connection, seconds: int, endpoint: str, max_events: int) -> int:
    received_count = 0
    async with websockets.connect(endpoint, open_timeout=8, close_timeout=3, ping_interval=20,
                                  max_size=2**20) as ws:
        await ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "logsSubscribe",
                                  "params": [{"mentions": [PUMP_FUN]}, {"commitment": "confirmed"}]}))
        ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=8))
        if ack.get("error"):
            raise RuntimeError("Solana subscription rejected: {}".format(ack["error"]))
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=min(10, max(0.1, deadline-time.monotonic())))
            except asyncio.TimeoutError:
                continue
            received_at = utc_now()
            message = json.loads(raw)
            row = normalize_solana_notification(message, received_at)
            if row:
                append_event(conn, row)
                received_count += 1
                if received_count % 25 == 0:
                    conn.commit()
                if received_count >= max_events:
                    break
        conn.commit()
    return received_count


async def collect_bsc(conn: sqlite3.Connection, seconds: int, endpoint: str, max_events: int) -> int:
    addresses = [FOUR_MEME_TOKEN_MANAGER_2, PANCAKE_V2_FACTORY, PANCAKE_V3_FACTORY]
    received_count = 0
    async with websockets.connect(endpoint, open_timeout=8, close_timeout=3, ping_interval=20,
                                  max_size=2**20) as ws:
        await ws.send(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "eth_subscribe",
                                  "params": ["logs", {"address": addresses}]}))
        ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=8))
        if ack.get("error"):
            raise RuntimeError("BSC subscription rejected: {}".format(ack["error"]))
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=min(10, max(0.1, deadline-time.monotonic())))
            except asyncio.TimeoutError:
                continue
            received_at = utc_now()
            message = json.loads(raw)
            log = message.get("params", {}).get("result", {})
            row = normalize_bsc_log(log, received_at)
            if row:
                append_event(conn, row)
                received_count += 1
                if received_count % 25 == 0:
                    conn.commit()
                if received_count >= max_events:
                    break
        conn.commit()
    return received_count


def _rpc_batch(url: str, payload: list[dict[str, Any]]) -> list[dict[str, Any]]:
    request = Request(url, data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json", "User-Agent": "CryptoBot-OnChain-Research/0.1"})
    with urlopen(request, timeout=15) as response:
        body = json.loads(response.read().decode("utf-8"))
    if not isinstance(body, list):
        raise RuntimeError("RPC batch endpoint did not return an array")
    return body


def enrich_event_times(conn: sqlite3.Connection, network: str, limit: int = 100) -> int:
    """Resolve bounded unique slot/block timestamps using public read-only RPC."""
    rows = conn.execute("SELECT DISTINCT block_or_slot FROM events WHERE network=? AND event_time_utc IS NULL AND block_or_slot IS NOT NULL ORDER BY block_or_slot DESC LIMIT ?",
                        (network, limit)).fetchall()
    if not rows:
        return 0
    url = ("https://api.mainnet-beta.solana.com" if network == "solana"
           else "https://bsc-dataseed-public.bnbchain.org")
    payload = []
    for index, (position,) in enumerate(rows):
        method = "getBlockTime" if network == "solana" else "eth_getBlockByNumber"
        params = [position] if network == "solana" else [hex(position), False]
        payload.append({"jsonrpc": "2.0", "id": index + 1, "method": method, "params": params})
    try:
        results = _rpc_batch(url, payload)
    except Exception as exc:
        record_gap(conn, network, "event_time_enrichment_failed", "{}: {}".format(type(exc).__name__, exc))
        return 0
    positions = {index + 1: position for index, (position,) in enumerate(rows)}
    updated = 0
    for result in results:
        position = positions.get(result.get("id"))
        value = result.get("result")
        timestamp = value if network == "solana" else value.get("timestamp") if isinstance(value, dict) else None
        try:
            epoch = int(timestamp, 16) if network == "bsc" and timestamp is not None else int(timestamp)
            event_time = datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="milliseconds")
        except (TypeError, ValueError, OSError):
            continue
        cursor = conn.execute("UPDATE events SET event_time_utc=? WHERE network=? AND block_or_slot=? AND event_time_utc IS NULL",
                              (event_time, network, position))
        updated += cursor.rowcount
    conn.commit()
    return updated


async def _run_network_capture(
    conn: sqlite3.Connection,
    name: str,
    seconds: int,
    max_events_per_network: int,
) -> dict[str, Any]:
    started = utc_now()
    run_id = "{}-{}".format(name, int(time.time() * 1000))
    record_run_gaps(conn, name)
    previous_stop = conn.execute(
        "SELECT stopped_at_utc FROM capture_runs WHERE network=? AND stopped_at_utc IS NOT NULL ORDER BY stopped_at_utc DESC LIMIT 1",
        (name,),
    ).fetchone()
    if previous_stop and previous_stop[0] < started:
        record_gap(
            conn,
            name,
            "between_capture_runs",
            "unobserved interval {} to {}".format(previous_stop[0], started),
        )
    conn.execute(
        "INSERT INTO capture_runs VALUES(?,?,?,?,?,?)",
        (run_id, name, started, None, "RUNNING", None),
    )
    conn.commit()
    try:
        endpoint = (
            os.environ.get("CRYPTOBOT_SOLANA_WS", "wss://api.mainnet-beta.solana.com")
            if name == "solana"
            else os.environ.get("CRYPTOBOT_BSC_WS", "wss://bsc-rpc.publicnode.com")
        )
        count = await (
            collect_solana(conn, seconds, endpoint, max_events_per_network)
            if name == "solana"
            else collect_bsc(conn, seconds, endpoint, max_events_per_network)
        )
        status = "CAPPED" if count >= max_events_per_network else "COMPLETE"
        detail = None
        enriched = enrich_event_times(conn, name)
    except Exception as exc:  # keep failure visible and allow the other network to run
        count, status, detail, enriched = 0, "FAILED", "{}: {}".format(type(exc).__name__, exc), 0
        record_gap(conn, name, "capture_error", detail)
    except asyncio.CancelledError:
        stopped = utc_now()
        conn.execute(
            "UPDATE capture_runs SET stopped_at_utc=?,status=?,detail=? WHERE run_id=?",
            (stopped, "INTERRUPTED", "capture cancelled; next run will start at live head", run_id),
        )
        record_gap(conn, name, "capture_interrupted", "capture stopped at {}".format(stopped))
        conn.commit()
        raise
    conn.execute(
        "UPDATE capture_runs SET stopped_at_utc=?,status=?,detail=? WHERE run_id=?",
        (utc_now(), status, detail, run_id),
    )
    conn.commit()
    return {
        "events_received": count,
        "event_times_resolved": enriched,
        "status": status,
        "detail": detail,
    }


async def run_capture(network: str, seconds: int, db_path: str | Path,
                      max_events_per_network: int = DEFAULT_MAX_EVENTS_PER_NETWORK) -> dict[str, Any]:
    if seconds < 1 or seconds > MAX_CAPTURE_SECONDS:
        raise ValueError("duration must be 1..{} seconds".format(MAX_CAPTURE_SECONDS))
    if max_events_per_network < 1 or max_events_per_network > 100000:
        raise ValueError("max events must be 1..100000 per network")
    conn = connect_db(db_path)
    networks = ["solana", "bsc"] if network == "both" else [network]
    try:
        coros = [_run_network_capture(conn, name, seconds, max_events_per_network) for name in networks]
        outputs = await asyncio.gather(*coros)
        results = dict(zip(networks, outputs))
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    finally:
        conn.close()
    return {"db": str(db_path), "requested_seconds_per_network": seconds,
            "network_results": results, "unique_events_total": total}


def inspect_db(path: str | Path) -> dict[str, Any]:
    db_path = Path(path)
    if not db_path.exists():
        return {
            "db_exists": False,
            "events_by_network": [],
            "gaps_by_network": [],
            "raw_payload_stats_by_network": [],
            "sqlite_integrity_check": "MISSING_DB",
            "file_bytes": {suffix: 0 for suffix in ("", "-wal", "-shm")},
            "total_file_bytes": 0,
        }
    conn = sqlite3.connect(f"file:{db_path.resolve()}?mode=ro", uri=True)
    try:
        counts = conn.execute("SELECT network,COUNT(*),MIN(received_at_utc),MAX(received_at_utc) FROM events GROUP BY network").fetchall()
        gaps = conn.execute("SELECT network,COUNT(*) FROM collection_gaps GROUP BY network").fetchall()
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        samples = conn.execute("""SELECT network,COUNT(*),SUM(length(raw_json)),AVG(length(raw_json)),
            SUM(event_time_utc IS NULL),MIN(received_at_utc),MAX(received_at_utc)
            FROM events GROUP BY network""").fetchall()
    finally:
        conn.close()
    file_sizes = {suffix: (Path(str(db_path) + suffix).stat().st_size if Path(str(db_path) + suffix).exists() else 0)
                  for suffix in ("", "-wal", "-shm")}
    return {"db_exists": True, "events_by_network": counts, "gaps_by_network": gaps,
            "raw_payload_stats_by_network": samples, "sqlite_integrity_check": integrity,
            "file_bytes": file_sizes, "total_file_bytes": sum(file_sizes.values())}


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    capture = sub.add_parser("capture", help="bounded raw-event WebSocket capture")
    capture.add_argument("--network", choices=["solana", "bsc", "both"], default="both")
    capture.add_argument("--seconds", type=int, default=60)
    capture.add_argument("--max-events-per-network", type=int, default=DEFAULT_MAX_EVENTS_PER_NETWORK)
    capture.add_argument("--db", default=str(DEFAULT_DB))
    status = sub.add_parser("status", help="show local database counts")
    status.add_argument("--db", default=str(DEFAULT_DB))
    args = parser.parse_args(argv)
    if args.command == "capture":
        result = asyncio.run(run_capture(args.network, args.seconds, args.db, args.max_events_per_network))
    else:
        result = inspect_db(args.db)
    print(json.dumps(result, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
