"""Phase 14.3: Continuous KuCoin Futures WebSocket Market Data Engine with REST fallback & latency telemetry."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
import time
import urllib.request
import uuid
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple

import pandas as pd
import websockets

_ROOT_DIR = Path(__file__).resolve().parent.parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from tools.market import get_exchange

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


def to_ms(ts: int) -> int:
    """Convert Unix timestamp in s, ms, us, or ns to milliseconds."""
    return to_ns(ts) // 1_000_000


def _http_json(path: str, method: str = "GET", timeout: float = 10.0) -> Any:
    url = f"{REST_BASE}{path}"
    data = b"" if method == "POST" else None
    req = urllib.request.Request(url, data=data, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if payload.get("code") != "200000":
        raise RuntimeError(f"KuCoin Futures API error on {path}: {payload}")
    return payload["data"]


def symbol_to_kucoin_native(symbol: str) -> str:
    """Convert CCXT symbol (e.g. SOL/USDT:USDT or BTC/USDT:USDT) to KuCoin native id (SOLUSDTM / XBTUSDTM)."""
    base = symbol.split("/")[0].upper()
    if base == "BTC":
        base = "XBT"
    return f"{base}USDTM"


def _rows_to_ohlcv_df(rows: List[list]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.dropna(subset=["timestamp"]).drop_duplicates(subset=["timestamp"], keep="last").sort_values("timestamp")
    return df.set_index("timestamp", drop=False)


def _merge_ohlcv_dfs(base_df: Optional[pd.DataFrame], new_df: pd.DataFrame, max_bars: int) -> pd.DataFrame:
    frames = [d for d in (base_df, new_df) if d is not None and not d.empty]
    if not frames:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])
    merged = pd.concat(frames, ignore_index=True)
    merged["timestamp"] = pd.to_datetime(merged["timestamp"], utc=True)
    merged = (
        merged.dropna(subset=["timestamp"])
        .drop_duplicates(subset=["timestamp"], keep="last")
        .sort_values("timestamp")
    )
    if len(merged) > max_bars:
        merged = merged.iloc[-max_bars:]
    return merged.set_index("timestamp", drop=False)


def _fetch_ohlcv_window(
    ex: Any,
    symbol: str,
    timeframe: str,
    *,
    required_bars: int,
    cached_df: Optional[pd.DataFrame] = None,
    batch_limit: int = 200,
    max_pages: int = 10,
) -> pd.DataFrame:
    """Fetch paginated OHLCV up to `now` with deduplication, ordering, and gap recovery."""
    tf_sec = 900 if timeframe == "15m" else 14400 if timeframe == "4h" else int(ex.parse_timeframe(timeframe))
    tf_ms = tf_sec * 1000
    now_ms = int(time.time() * 1000)

    # Incremental recovery when cache already has sufficient history; otherwise full window backfill.
    if cached_df is not None and len(cached_df) >= required_bars:
        last_cached_ms = int(pd.to_datetime(cached_df["timestamp"].iloc[-1], utc=True).timestamp() * 1000)
        since = max(0, last_cached_ms - 2 * tf_ms)
    else:
        since = max(0, now_ms - required_bars * tf_ms)

    all_rows: List[list] = []
    pages = 0
    while since < now_ms and pages < max_pages:
        pages += 1
        batch = ex.fetch_ohlcv(symbol, timeframe=timeframe, since=since, limit=batch_limit)
        if not batch:
            break
        all_rows.extend(batch)
        last_batch_ms = int(batch[-1][0])
        next_since = last_batch_ms + tf_ms
        if next_since <= since:
            break
        since = next_since
        if len(batch) < batch_limit and next_since >= now_ms - tf_ms:
            break

    new_df = _rows_to_ohlcv_df(all_rows)
    return _merge_ohlcv_dfs(cached_df, new_df, max_bars=max(required_bars + 50, 300))


class KuCoinFuturesWSEngine:
    """
    Continuous WebSocket data consumer for KuCoin Futures public channels:
    - /contractMarket/execution:{sym} (trades)
    - /contractMarket/tickerV2:{sym} (BBO)
    - /contractMarket/level2:{sym} (L2 order book deltas + depth100 snapshot resync)
    - /contract/instrument:{sym} (mark price & funding rate)
    Provides auto-reconnect, JSON heartbeat, dedupe, sequence gap detection, backpressure & REST fallback.
    """

    def __init__(
        self,
        symbol: str = "SOL/USDT:USDT",
        *,
        cursor_path: Optional[Path] = None,
        max_trade_queue: int = 10_000,
        stale_threshold_sec: float = 30.0,
    ) -> None:
        self.symbol = symbol
        self.native_symbol = symbol_to_kucoin_native(symbol)
        self.cursor_path = cursor_path
        self.max_trade_queue = max_trade_queue
        self.stale_threshold_sec = stale_threshold_sec

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._ccxt_ex: Any = None

        # Book & ticker state
        self._bids: Dict[float, float] = {}
        self._asks: Dict[float, float] = {}
        self._l2_seq: int = 0
        self._book_synced: bool = False
        self._resyncing: bool = False
        self._l2_pending_buf: Deque[Tuple[int, str]] = deque(maxlen=5000)
        self.best_bid: Optional[float] = None
        self.best_bid_size: Optional[float] = None
        self.best_ask: Optional[float] = None
        self.best_ask_size: Optional[float] = None
        self.mark_price: Optional[float] = None
        self.funding_rate: Optional[float] = None

        # Trade buffer with bounded backpressure & deduplication
        self._trades_buf: Deque[Dict[str, Any]] = deque(maxlen=max_trade_queue)
        self._seen_trade_ids: Deque[str] = deque(maxlen=2000)
        self._seen_trade_set: set = set()
        self.last_trade_ts_ms: int = 0
        self.last_trade_seq: int = 0

        # Health, gaps & latency metrics
        self.connected: bool = False
        self.reconnect_count: int = 0
        self.trades_received_total: int = 0
        self.events_dropped_total: int = 0
        self.l2_resyncs_total: int = 0
        self.initial_snapshots_total: int = 0
        self.l2_real_gaps_total: int = 0
        self.l2_preventive_resyncs_total: int = 0
        self.l2_book_resets_total: int = 0
        self.duplicate_events_total: int = 0
        self.out_of_order_events_total: int = 0
        self.delayed_events_total: int = 0
        self.data_gaps: List[Dict[str, Any]] = []
        self.ws_ping_rtts_ms: Deque[float] = deque(maxlen=120)
        self.event_recv_delays_ms: Deque[float] = deque(maxlen=500)
        self.last_event_wall_ms: int = 0
        self.last_error: Optional[str] = None
        self.started_utc: Optional[str] = None

        self._load_cursor()

    @property
    def is_book_consistent(self) -> bool:
        with self._lock:
            return bool(
                self._book_synced
                and not self._resyncing
                and self._bids
                and self._asks
                and self.best_bid is not None
                and self.best_ask is not None
                and self.best_bid > 0
                and self.best_ask > self.best_bid
            )

    def _get_ccxt(self) -> Any:
        if self._ccxt_ex is None:
            self._ccxt_ex = get_exchange("kucoinfutures")
        return self._ccxt_ex

    def _load_cursor(self) -> None:
        if self.cursor_path and self.cursor_path.exists():
            try:
                doc = json.loads(self.cursor_path.read_text(encoding="utf-8"))
                self.last_trade_ts_ms = int(doc.get("last_trade_ts_ms", 0))
                self.last_trade_seq = int(doc.get("last_trade_seq", 0))
                for tid in doc.get("seen_trade_ids", [])[-1000:]:
                    self._seen_trade_ids.append(str(tid))
                    self._seen_trade_set.add(str(tid))
            except Exception:
                pass

    def save_cursor(self) -> None:
        if not self.cursor_path:
            return
        try:
            self.cursor_path.parent.mkdir(parents=True, exist_ok=True)
            with self._lock:
                payload = {
                    "symbol": self.symbol,
                    "native_symbol": self.native_symbol,
                    "last_trade_ts_ms": self.last_trade_ts_ms,
                    "last_trade_seq": self.last_trade_seq,
                    "l2_seq": self._l2_seq,
                    "seen_trade_ids": list(self._seen_trade_ids)[-500:],
                    "saved_utc": datetime.now(timezone.utc).isoformat(),
                }
            tmp = self.cursor_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(self.cursor_path)
        except Exception:
            pass

    def _record_gap(self, reason: str, details: Dict[str, Any]) -> None:
        entry = {
            "ts_utc": datetime.now(timezone.utc).isoformat(),
            "reason": reason,
            **details,
        }
        self.data_gaps.append(entry)
        if len(self.data_gaps) > 200:
            self.data_gaps = self.data_gaps[-200:]

    @staticmethod
    def _apply_change_to_maps(
        bids: Dict[float, float], asks: Dict[float, float], change_str: str
    ) -> None:
        px_s, side_s, sz_s = str(change_str).split(",")
        px = float(px_s)
        sz = float(sz_s)
        if px <= 0.0:
            return
        book = bids if side_s.strip().lower() == "buy" else asks
        if sz <= 0.0:
            book.pop(px, None)
        else:
            book[px] = sz

    def _update_bbo_locked(self) -> None:
        if self._bids:
            bb = max(self._bids)
            self.best_bid = bb
            self.best_bid_size = self._bids[bb]
        if self._asks:
            ba = min(self._asks)
            self.best_ask = ba
            self.best_ask_size = self._asks[ba]

    def _resync_order_book_sync(self, *, is_initial: bool = False, is_preventive: bool = False) -> bool:
        snap = _http_json(f"/api/v1/level2/depth100?symbol={self.native_symbol}")
        contract = _http_json(f"/api/v1/contracts/{self.native_symbol}")
        with self._lock:
            new_bids = {float(px): float(sz) for px, sz in snap.get("bids", []) if float(px) > 0 and float(sz) > 0}
            new_asks = {float(px): float(sz) for px, sz in snap.get("asks", []) if float(px) > 0 and float(sz) > 0}
            snap_seq = int(snap.get("sequence", 0))

            # Deduplicate & order buffered deltas accumulated while REST snapshot was in flight
            dedup_deltas: Dict[int, str] = {}
            for d_seq, d_change in self._l2_pending_buf:
                if d_seq in dedup_deltas:
                    self.duplicate_events_total += 1
                else:
                    dedup_deltas[d_seq] = d_change
            self._l2_pending_buf.clear()

            for d_seq in sorted(dedup_deltas):
                if d_seq <= snap_seq:
                    continue
                if d_seq > snap_seq + 1:
                    self.l2_book_resets_total += 1
                    self._book_synced = False
                    self._resyncing = True
                    self._record_gap("l2_calibration_gap", {"snap_seq": snap_seq, "first_delta_seq": d_seq})
                    if contract.get("fundingFeeRate") is not None:
                        self.funding_rate = float(contract["fundingFeeRate"])
                    if contract.get("markPrice") is not None and self.mark_price is None:
                        self.mark_price = float(contract["markPrice"])
                    return False
                self._apply_change_to_maps(new_bids, new_asks, dedup_deltas[d_seq])
                snap_seq = d_seq

            self._bids = new_bids
            self._asks = new_asks
            self._l2_seq = snap_seq
            self._book_synced = True
            self._resyncing = False
            self.l2_resyncs_total += 1
            if is_initial:
                self.initial_snapshots_total += 1
            elif is_preventive:
                self.l2_preventive_resyncs_total += 1
            if contract.get("fundingFeeRate") is not None:
                self.funding_rate = float(contract["fundingFeeRate"])
            if contract.get("markPrice") is not None and self.mark_price is None:
                self.mark_price = float(contract["markPrice"])
            self._update_bbo_locked()
            return True

    def _handle_message(self, raw_msg: str, recv_wall_ms: int) -> bool:
        """Process one incoming WS message. Returns True if L2 resync should be scheduled."""
        msg = json.loads(raw_msg)
        mtype = msg.get("type")
        if mtype == "pong":
            return False
        if mtype != "message":
            return False

        subj = msg.get("subject")
        data = msg.get("data") or {}
        need_resync = False

        with self._lock:
            self.last_event_wall_ms = recv_wall_ms

            if subj == "match":
                ts_ms = to_ms(int(data.get("ts", recv_wall_ms)))
                tid = str(data.get("tradeId") or f"{ts_ms}_{data.get('price')}_{data.get('size')}")
                seq = int(data.get("sequence", 0))
                delay = float(recv_wall_ms - ts_ms)
                if delay > 5000.0:
                    self.delayed_events_total += 1
                if -5000.0 < delay < 60_000.0:
                    self.event_recv_delays_ms.append(delay)

                if tid in self._seen_trade_set:
                    self.duplicate_events_total += 1
                    self.events_dropped_total += 1
                    return False

                # NOTE: KuCoin Futures /contractMarket/execution uses global matching-engine sequence;
                # non-adjacent positive deltas across contracts/channels are normal, only backward seq is out-of-order.
                if self.last_trade_seq > 0 and seq > 0 and seq < self.last_trade_seq:
                    self.out_of_order_events_total += 1
                if len(self._trades_buf) >= self.max_trade_queue:
                    self.events_dropped_total += 1

                if len(self._seen_trade_ids) == self._seen_trade_ids.maxlen:
                    evicted = self._seen_trade_ids.popleft()
                    self._seen_trade_set.discard(evicted)
                self._seen_trade_ids.append(tid)
                self._seen_trade_set.add(tid)

                px = float(data["price"])
                sz = float(data["size"])
                side = str(data.get("side", "buy")).lower()
                self._trades_buf.append({
                    "id": tid,
                    "sequence": seq,
                    "timestamp": ts_ms,
                    "price": px,
                    "amount": sz,
                    "side": side,
                    "recv_ms": recv_wall_ms,
                })
                self.trades_received_total += 1
                self.last_trade_ts_ms = max(self.last_trade_ts_ms, ts_ms)
                if seq > self.last_trade_seq:
                    self.last_trade_seq = seq

            elif subj == "tickerV2":
                bb = float(data.get("bestBidPrice") or 0.0)
                ba = float(data.get("bestAskPrice") or 0.0)
                if bb > 0 and ba > bb:
                    self.best_bid = bb
                    self.best_bid_size = float(data.get("bestBidSize") or 0.0)
                    self.best_ask = ba
                    self.best_ask_size = float(data.get("bestAskSize") or 0.0)
                ts_ms = to_ms(int(data.get("ts", recv_wall_ms)))
                delay = float(recv_wall_ms - ts_ms)
                if -5000.0 < delay < 60_000.0:
                    self.event_recv_delays_ms.append(delay)

            elif subj == "level2":
                seq = int(data.get("sequence", 0))
                change_str = str(data.get("change", ""))
                ts_val = data.get("timestamp")
                if ts_val is not None:
                    l2_delay = float(recv_wall_ms - to_ms(int(ts_val)))
                    if l2_delay > 5000.0:
                        self.delayed_events_total += 1

                if self._resyncing or not self._book_synced:
                    self._l2_pending_buf.append((seq, change_str))
                    return False

                if seq == self._l2_seq:
                    self.duplicate_events_total += 1
                    return False
                if seq < self._l2_seq:
                    self.out_of_order_events_total += 1
                    return False
                if self._l2_seq > 0 and seq > self._l2_seq + 1:
                    self.l2_real_gaps_total += 1
                    self._record_gap("l2_sequence_gap", {"prev_seq": self._l2_seq, "new_seq": seq})
                    self._book_synced = False
                    self._resyncing = True
                    self._l2_pending_buf.clear()
                    self._l2_pending_buf.append((seq, change_str))
                    need_resync = True
                else:
                    self._l2_seq = seq
                    self._apply_change_to_maps(self._bids, self._asks, change_str)
                    self._update_bbo_locked()

            elif subj in ("mark.index.price", "funding.rate"):
                if "markPrice" in data:
                    self.mark_price = float(data["markPrice"])
                if "granularity" in data and "value" in data and subj == "funding.rate":
                    self.funding_rate = float(data["value"])

        return need_resync

    async def _ws_loop(self) -> None:
        backoff = 1.0
        while not self._stop_event.is_set():
            disconnected_at = time.time()
            try:
                bullet = await asyncio.to_thread(_http_json, "/api/v1/bullet-public", "POST")
                token = bullet["token"]
                ep = bullet["instanceServers"][0]["endpoint"].rstrip("/")
                url = f"{ep}?token={token}&connectId={uuid.uuid4().hex[:10]}"

                async with websockets.connect(url, max_size=None, ping_interval=None) as ws:
                    welcome = json.loads(await ws.recv())
                    if welcome.get("type") != "welcome":
                        raise RuntimeError(f"Unexpected WS welcome: {welcome}")

                    with self._lock:
                        self._book_synced = False
                        self._resyncing = True
                        self._l2_pending_buf.clear()

                    for idx, topic in enumerate([
                        f"/contractMarket/execution:{self.native_symbol}",
                        f"/contractMarket/tickerV2:{self.native_symbol}",
                        f"/contractMarket/level2:{self.native_symbol}",
                        f"/contract/instrument:{self.native_symbol}",
                    ]):
                        await ws.send(json.dumps({
                            "id": f"sub_{idx}",
                            "type": "subscribe",
                            "topic": topic,
                            "privateChannel": False,
                            "response": True,
                        }))

                    resync_task: Optional[asyncio.Task] = None

                    async def _resync_bg(is_initial: bool, is_preventive: bool = False) -> None:
                        for attempt in range(4):
                            if self._stop_event.is_set():
                                return
                            if attempt > 0:
                                await asyncio.sleep(0.3)
                            ok = await asyncio.to_thread(
                                self._resync_order_book_sync,
                                is_initial=(is_initial and self.initial_snapshots_total == 0),
                                is_preventive=(is_preventive or (attempt > 0 and self.initial_snapshots_total > 0)),
                            )
                            if ok:
                                return

                    resync_task = asyncio.create_task(_resync_bg(is_initial=True))
                    with self._lock:
                        self.connected = True
                        self.last_error = None
                    backoff = 1.0

                    last_ping_sent = 0.0
                    pending_pings: Dict[str, float] = {}
                    ping_seq = 0

                    try:
                        while not self._stop_event.is_set():
                            now_p = time.perf_counter()
                            if (now_p - last_ping_sent) >= 12.0:
                                pid = f"p_{ping_seq}"
                                ping_seq += 1
                                pending_pings[pid] = now_p
                                await ws.send(json.dumps({"id": pid, "type": "ping"}))
                                last_ping_sent = now_p

                            try:
                                raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                                recv_wall_ms = int(time.time() * 1000)
                            except asyncio.TimeoutError:
                                if pending_pings and (time.perf_counter() - max(pending_pings.values())) > 12.0:
                                    raise TimeoutError("KuCoin WS heartbeat pong timeout")
                                continue

                            parsed_type = json.loads(raw)
                            if parsed_type.get("type") == "pong":
                                pid = str(parsed_type.get("id"))
                                t_sent = pending_pings.pop(pid, None)
                                if t_sent is not None:
                                    rtt_ms = round((time.perf_counter() - t_sent) * 1000.0, 2)
                                    with self._lock:
                                        self.ws_ping_rtts_ms.append(rtt_ms)
                                continue

                            need_resync = self._handle_message(raw, recv_wall_ms)
                            if need_resync and (resync_task is None or resync_task.done()):
                                resync_task = asyncio.create_task(_resync_bg(is_initial=False))
                    finally:
                        if resync_task is not None and not resync_task.done():
                            resync_task.cancel()

            except Exception as exc:
                with self._lock:
                    self.connected = False
                    self.reconnect_count += 1
                    self.last_error = str(exc)
                    self._record_gap("ws_disconnect", {"error": str(exc), "down_sec": round(time.time() - disconnected_at, 2)})
                self.save_cursor()
                if not self._stop_event.is_set():
                    await asyncio.sleep(backoff)
                    backoff = min(30.0, backoff * 2.0)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self.started_utc = datetime.now(timezone.utc).isoformat()
        self._thread = threading.Thread(target=lambda: asyncio.run(self._ws_loop()), name="kucoin-ws-engine", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5.0)
        self.save_cursor()

    def is_stale(self, max_stale_sec: Optional[float] = None) -> bool:
        thresh = max_stale_sec if max_stale_sec is not None else self.stale_threshold_sec
        with self._lock:
            if self.last_event_wall_ms <= 0:
                return True
            age_sec = (time.time() * 1000.0 - self.last_event_wall_ms) / 1000.0
            return age_sec > thresh

    def drain_trades(self) -> List[Dict[str, Any]]:
        """Consume all accumulated fresh trades in strict chronological order."""
        with self._lock:
            items = list(self._trades_buf)
            self._trades_buf.clear()
        items.sort(key=lambda t: (int(t["timestamp"]), int(t.get("sequence", 0))))
        return items

    def depth_at_price(self, side: str, price: float, tol: float = 0.00051) -> float:
        """Return current visible L2 book quantity near `price` for side ('buy'|'sell')."""
        with self._lock:
            book = self._bids if side == "buy" else self._asks
            if price in book:
                return float(book[price])
            best = 0.0
            for px, sz in book.items():
                if abs(px - price) <= tol:
                    best += float(sz)
            return best

    def get_snapshot_and_candles(
        self,
        *,
        force_rest_trades: bool = False,
        last_4h_refresh_ts: float = 0.0,
        cached_4h_df: Optional[pd.DataFrame] = None,
        cached_15m_df: Optional[pd.DataFrame] = None,
    ) -> Tuple[Dict[str, Any], pd.DataFrame, pd.DataFrame]:
        """Return market snapshot + closed candles using WS state and paginated CCXT REST fallback."""
        t0 = time.perf_counter()
        ex = self._get_ccxt()

        # Always refresh 15m candles (paginated/incremental within KuCoin 200-bar cap)
        try:
            df_15m = _fetch_ohlcv_window(
                ex, self.symbol, "15m", required_bars=200, cached_df=cached_15m_df, batch_limit=200
            )
        except Exception:
            df_15m = cached_15m_df if cached_15m_df is not None else _rows_to_ohlcv_df([])

        # Refresh 4h candles if missing, >=10m since last refresh, or latest 4h bar is older than 4h+5m
        need_4h_refresh = cached_4h_df is None or cached_4h_df.empty or (time.time() - last_4h_refresh_ts) >= 600.0
        if not need_4h_refresh and cached_4h_df is not None and not cached_4h_df.empty:
            last_4h_ts = pd.to_datetime(cached_4h_df["timestamp"].iloc[-1], utc=True)
            if (datetime.now(timezone.utc) - last_4h_ts).total_seconds() > (4 * 3600 + 300):
                need_4h_refresh = True

        if need_4h_refresh:
            try:
                df_4h = _fetch_ohlcv_window(
                    ex, self.symbol, "4h", required_bars=270, cached_df=cached_4h_df, batch_limit=200
                )
            except Exception:
                df_4h = cached_4h_df if cached_4h_df is not None else _rows_to_ohlcv_df([])
        else:
            df_4h = cached_4h_df

        trades = self.drain_trades()
        ws_stale = self.is_stale()

        with self._lock:
            bb = self.best_bid
            ba = self.best_ask
            bbs = self.best_bid_size
            bas = self.best_ask_size
            mark = self.mark_price
            fund = self.funding_rate
            ws_conn = self.connected
            ws_rtt = round(sum(self.ws_ping_rtts_ms) / len(self.ws_ping_rtts_ms), 2) if self.ws_ping_rtts_ms else None
            recv_delay = round(sum(self.event_recv_delays_ms) / len(self.event_recv_delays_ms), 2) if self.event_recv_delays_ms else None
            bids_snap = dict(self._bids)
            asks_snap = dict(self._asks)

        used_rest_fallback = False
        if force_rest_trades or not ws_conn or ws_stale or bb is None or ba is None:
            used_rest_fallback = True
            ticker = ex.fetch_ticker(self.symbol)
            ob = ex.fetch_order_book(self.symbol, limit=20)
            bb = float(ob["bids"][0][0]) if ob.get("bids") else float(ticker["bid"] or ticker["last"])
            ba = float(ob["asks"][0][0]) if ob.get("asks") else float(ticker["ask"] or ticker["last"])
            bbs = float(ob["bids"][0][1]) if ob.get("bids") else 0.0
            bas = float(ob["asks"][0][1]) if ob.get("asks") else 0.0
            mark = float(ticker["last"])
            bids_snap = {float(p): float(q) for p, q in ob.get("bids", [])}
            asks_snap = {float(p): float(q) for p, q in ob.get("asks", [])}
            rest_trades = ex.fetch_trades(self.symbol, limit=100)
            trades = sorted(rest_trades, key=lambda x: int(x.get("timestamp", 0)))

        if mark is None and bb is not None and ba is not None:
            mark = 0.5 * (bb + ba)

        rest_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        spread_pct = ((ba - bb) / bb) * 100.0 if (bb and ba and bb > 0) else 0.0

        snap = {
            "source": "rest_fallback" if used_rest_fallback else "websocket",
            "ws_connected": ws_conn,
            "ws_stale": ws_stale,
            "mark_price": mark,
            "best_bid": bb,
            "best_bid_size": bbs,
            "best_ask": ba,
            "best_ask_size": bas,
            "spread_pct": round(spread_pct, 4),
            "funding_rate": fund,
            "network_rtt_ms": ws_rtt,
            "event_recv_delay_ms": recv_delay,
            "rest_fetch_ms": rest_ms,
            "trades": trades,
            "bids_book": bids_snap,
            "asks_book": asks_snap,
            "trades_received_total": self.trades_received_total,
            "events_dropped_total": self.events_dropped_total,
            "reconnect_count": self.reconnect_count,
            "initial_snapshots_total": self.initial_snapshots_total,
            "l2_real_gaps_total": self.l2_real_gaps_total,
            "l2_preventive_resyncs_total": self.l2_preventive_resyncs_total,
            "l2_book_resets_total": self.l2_book_resets_total,
            "l2_resyncs_total": self.l2_resyncs_total,
            "duplicate_events_total": self.duplicate_events_total,
            "out_of_order_events_total": self.out_of_order_events_total,
            "delayed_events_total": self.delayed_events_total,
            "book_consistent": self.is_book_consistent,
            "data_gaps_count": self.l2_real_gaps_total,
        }
        return snap, df_15m, df_4h


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description="KuCoin Futures WS Market Data Engine smoke check.")
    parser.add_argument("--symbol", default="SOL/USDT:USDT")
    parser.add_argument("--smoke", type=float, default=15.0)
    args = parser.parse_args()

    eng = KuCoinFuturesWSEngine(symbol=args.symbol)
    eng.start()
    time.sleep(args.smoke)
    snap, df_15m, df_4h = eng.get_snapshot_and_candles()
    eng.stop()
    out = {k: v for k, v in snap.items() if k not in ("trades", "bids_book", "asks_book")}
    out["trades_drained"] = len(snap["trades"])
    out["book_levels"] = {"bids": len(snap["bids_book"]), "asks": len(snap["asks_book"])}
    out["bars_15m"] = len(df_15m)
    out["bars_4h"] = len(df_4h)
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
