"""Live read-only CLI radar for DeFi token launches (strict <= 3 min window).

Monitors Solana (Pump.fun) and BSC (Four.meme, PancakeSwap V2/V3) via public
on-chain WebSockets. Filters strictly for creation events in memory and lists
only tokens whose age is at most 180 seconds (3 minutes).

No private keys, signing, transaction submission, or persistent database writes.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Optional
from urllib.request import Request, urlopen

import websockets

from research.quant_lab.defi.onchain_data_engine import (
    FOUR_MEME_TOKEN_MANAGER_2,
    PANCAKE_V2_FACTORY,
    PANCAKE_V3_FACTORY,
    PUMP_FUN,
)
from research.quant_lab.defi.pumpfun_decoder import decode_pumpfun_create_tx

MAX_AGE_HARD_LIMIT_SECONDS = 180  # Hard ceiling: 3 minutes

PAIR_CREATED_TOPIC = (
    "0x0d3648bd0f6ba80134a33ba9275ac585d9d315f0ad8355cddefde31afa28d0e9"
)
POOL_CREATED_TOPIC = (
    "0x783cca1c0412dd0d695e784568c96da2e9c22ff989357a2e8b1d9b2b4e6b7118"
)
FOUR_MEME_TOKEN_CREATE_TOPIC = (
    "0x396d5e902b675b032348d3d2e9517ee8f0c4a926603fbc075d3d282ff00cad20"
)

BSC_QUOTE_TOKENS = {
    "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c",  # WBNB
    "0x55d398326f99059ff775485246999027b3197955",  # USDT
    "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d",  # USDC
    "0xe9e7cea3dedca5984780bafc599bd69add087d56",  # BUSD
    "0x8d0d000ee44948fc98c9b98a4fa4921476f08b0d",  # USD1
}

SOLANA_QUOTE_MINTS = {
    "So11111111111111111111111111111111111111112",
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",
}

DEFAULT_SOLANA_WS = "wss://api.mainnet-beta.solana.com"
DEFAULT_SOLANA_RPC = "https://api.mainnet-beta.solana.com"
DEFAULT_BSC_WS = "wss://bsc-rpc.publicnode.com"
DEFAULT_BSC_RPC = "https://bsc-dataseed-public.bnbchain.org"


@dataclass
class LaunchEvent:
    event_id: str
    network: str
    venue: str
    token: str
    symbol: str
    name: str
    pair_or_tx: str
    block_or_slot: Optional[int]
    received_at_epoch: float
    event_time_epoch: Optional[float] = None

    @property
    def effective_time_epoch(self) -> float:
        return (
            self.event_time_epoch
            if self.event_time_epoch is not None
            else self.received_at_epoch
        )

    @property
    def time_source(self) -> str:
        return "chain" if self.event_time_epoch is not None else "rx"

    def age_seconds(self, now_epoch: float) -> float:
        return max(0.0, now_epoch - self.effective_time_epoch)


class LaunchWindow:
    """In-memory sliding window enforcing a hard <= 180s launch age ceiling."""

    def __init__(self, max_age_seconds: int = MAX_AGE_HARD_LIMIT_SECONDS, min_age_seconds: int = 0):
        if max_age_seconds < 1 or max_age_seconds > MAX_AGE_HARD_LIMIT_SECONDS:
            raise ValueError(
                f"max_age_seconds must be in 1..{MAX_AGE_HARD_LIMIT_SECONDS} (got {max_age_seconds})"
            )
        if min_age_seconds < 0 or min_age_seconds >= max_age_seconds:
            raise ValueError(
                f"min_age_seconds must satisfy 0 <= min_age < max_age (got {min_age_seconds}, {max_age_seconds})"
            )
        self.max_age_seconds = max_age_seconds
        self.min_age_seconds = min_age_seconds
        self._items: dict[str, LaunchEvent] = {}

    def add(self, event: LaunchEvent, now_epoch: Optional[float] = None) -> bool:
        now = time.time() if now_epoch is None else now_epoch
        if (now - event.effective_time_epoch) > self.max_age_seconds:
            return False
        if event.event_id in self._items:
            return False
        self._items[event.event_id] = event
        return True

    def update_event_time(
        self, event_id: str, event_time_epoch: float, now_epoch: Optional[float] = None
    ) -> None:
        item = self._items.get(event_id)
        if item is None:
            return
        item.event_time_epoch = event_time_epoch
        now = time.time() if now_epoch is None else now_epoch
        if (now - item.effective_time_epoch) > self.max_age_seconds:
            self._items.pop(event_id, None)

    def update_token(self, event_id: str, token: str, symbol: str = "", name: str = "") -> None:
        item = self._items.get(event_id)
        if item is None:
            return
        if token:
            item.token = token
        if symbol:
            item.symbol = symbol
        if name:
            item.name = name

    def prune(self, now_epoch: Optional[float] = None) -> int:
        now = time.time() if now_epoch is None else now_epoch
        expired = [
            key
            for key, item in self._items.items()
            if (now - item.effective_time_epoch) > self.max_age_seconds
        ]
        for key in expired:
            self._items.pop(key, None)
        return len(expired)

    def visible(
        self,
        now_epoch: Optional[float] = None,
        limit: int = 30,
        require_chain_time: bool = False,
    ) -> list[LaunchEvent]:
        now = time.time() if now_epoch is None else now_epoch
        self.prune(now)
        eligible = [
            item
            for item in self._items.values()
            if (not require_chain_time or item.event_time_epoch is not None)
            and self.min_age_seconds <= (now - item.effective_time_epoch) <= self.max_age_seconds
        ]
        eligible.sort(key=lambda item: item.effective_time_epoch, reverse=True)
        return eligible[:limit]

    def unresolved_count(self) -> int:
        return sum(1 for item in self._items.values() if item.event_time_epoch is None)

    def __len__(self) -> int:
        return len(self._items)


def is_solana_pumpfun_create(logs: list[str], err: Any) -> bool:
    """Return True only when logs indicate a successful Pump.fun token creation."""
    if err is not None or not logs:
        return False
    mentions_pump = any(PUMP_FUN in line for line in logs)
    if not mentions_pump:
        return False
    for line in logs:
        stripped = line.strip()
        if (
            stripped.endswith("Instruction: Create")
            or stripped.endswith("Instruction: CreateV2")
        ):
            return True
    return False


def _topic_to_address(topic: str) -> str:
    clean = topic.lower().removeprefix("0x")
    if len(clean) < 40:
        return ""
    return "0x" + clean[-40:]


def _decode_abi_word_address(data_hex: str, word_index: int) -> str:
    start = word_index * 64
    word = data_hex[start : start + 64]
    if len(word) < 64:
        return ""
    return "0x" + word[-40:].lower()


def _decode_abi_word_int(data_hex: str, word_index: int) -> Optional[int]:
    start = word_index * 64
    word = data_hex[start : start + 64]
    if len(word) < 64:
        return None
    try:
        return int(word, 16)
    except ValueError:
        return None


def _decode_abi_string(data_hex: str, offset_word_index: int) -> str:
    byte_offset = _decode_abi_word_int(data_hex, offset_word_index)
    if byte_offset is None:
        return ""
    hex_offset = byte_offset * 2
    if hex_offset + 64 > len(data_hex):
        return ""
    try:
        str_len = int(data_hex[hex_offset : hex_offset + 64], 16)
    except ValueError:
        return ""
    str_start = hex_offset + 64
    str_end = str_start + str_len * 2
    if str_len <= 0 or str_end > len(data_hex):
        return ""
    try:
        raw = bytes.fromhex(data_hex[str_start:str_end])
        return raw.decode("utf-8", errors="replace").strip()
    except ValueError:
        return ""


def _pick_launched_bsc_token(token0: str, token1: str) -> str:
    t0 = token0.lower()
    t1 = token1.lower()
    if t0 in BSC_QUOTE_TOKENS and t1 not in BSC_QUOTE_TOKENS:
        return t1
    if t1 in BSC_QUOTE_TOKENS and t0 not in BSC_QUOTE_TOKENS:
        return t0
    return t0 or t1


def decode_bsc_launch_log(log: dict[str, Any], received_at_epoch: float) -> Optional[LaunchEvent]:
    """Decode a BSC creation log (Four.meme / PancakeSwap V2 / V3) into a LaunchEvent."""
    topics = [str(t).lower() for t in (log.get("topics") or [])]
    if not topics:
        return None
    topic0 = topics[0]
    tx_hash = str(log.get("transactionHash") or "")
    log_index = str(log.get("logIndex") or "0x0")
    if not tx_hash:
        return None
    block_raw = log.get("blockNumber")
    try:
        block_num = int(block_raw, 16) if isinstance(block_raw, str) else int(block_raw)
    except (TypeError, ValueError):
        block_num = None
    data_hex = str(log.get("data") or "0x").lower().removeprefix("0x")
    event_id = f"bsc:{tx_hash}:{log_index}"

    if topic0 == PAIR_CREATED_TOPIC and len(topics) >= 3:
        token0 = _topic_to_address(topics[1])
        token1 = _topic_to_address(topics[2])
        pair = _decode_abi_word_address(data_hex, 0) or tx_hash
        return LaunchEvent(
            event_id=event_id,
            network="bsc",
            venue="pancakeswap_v2",
            token=_pick_launched_bsc_token(token0, token1),
            symbol="",
            name="",
            pair_or_tx=pair,
            block_or_slot=block_num,
            received_at_epoch=received_at_epoch,
        )

    if topic0 == POOL_CREATED_TOPIC and len(topics) >= 3:
        token0 = _topic_to_address(topics[1])
        token1 = _topic_to_address(topics[2])
        pool = _decode_abi_word_address(data_hex, 1) or tx_hash
        return LaunchEvent(
            event_id=event_id,
            network="bsc",
            venue="pancakeswap_v3",
            token=_pick_launched_bsc_token(token0, token1),
            symbol="",
            name="",
            pair_or_tx=pool,
            block_or_slot=block_num,
            received_at_epoch=received_at_epoch,
        )

    if topic0 == FOUR_MEME_TOKEN_CREATE_TOPIC:
        # TokenCreate(address creator, address token, uint256 requestId,
        #             string name, string symbol, uint256 totalSupply,
        #             uint256 launchTime, uint256 launchFee)
        token = _decode_abi_word_address(data_hex, 1)
        name = _decode_abi_string(data_hex, 3)
        symbol = _decode_abi_string(data_hex, 4)
        launch_time = _decode_abi_word_int(data_hex, 6)
        event_time = (
            float(launch_time)
            if launch_time is not None and 1_600_000_000 <= launch_time <= 2_500_000_000
            else None
        )
        return LaunchEvent(
            event_id=event_id,
            network="bsc",
            venue="four.meme",
            token=token or "pending",
            symbol=symbol,
            name=name,
            pair_or_tx=tx_hash,
            block_or_slot=block_num,
            received_at_epoch=received_at_epoch,
            event_time_epoch=event_time,
        )

    return None


def decode_solana_launch_notification(
    message: dict[str, Any], received_at_epoch: float
) -> Optional[LaunchEvent]:
    """Decode a Solana logsSubscribe notification if it is a Pump.fun creation."""
    params = message.get("params")
    if not isinstance(params, dict):
        return None
    result = params.get("result")
    if not isinstance(result, dict):
        return None
    value = result.get("value")
    if not isinstance(value, dict):
        return None
    signature = value.get("signature")
    if not signature:
        return None
    logs = value.get("logs") or []
    if not is_solana_pumpfun_create(logs, value.get("err")):
        return None
    slot = (result.get("context") or {}).get("slot")
    return LaunchEvent(
        event_id=f"solana:{signature}",
        network="solana",
        venue="pump.fun",
        token="resolving...",
        symbol="",
        name="",
        pair_or_tx=signature,
        block_or_slot=slot,
        received_at_epoch=received_at_epoch,
    )


def _rpc_post_sync(url: str, payload: dict[str, Any], timeout: float = 8.0) -> dict[str, Any]:
    req = Request(
        url,
        data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "CryptoBot-Launch-Radar/0.1",
        },
    )
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _extract_solana_mint_from_tx(tx_result: dict[str, Any]) -> str:
    meta = tx_result.get("meta") or {}
    for bal in meta.get("postTokenBalances") or []:
        mint = str(bal.get("mint") or "")
        if mint and mint not in SOLANA_QUOTE_MINTS:
            return mint
    return ""


class LiveLaunchRadar:
    def __init__(
        self,
        networks: list[str],
        max_age_seconds: int = MAX_AGE_HARD_LIMIT_SECONDS,
        min_age_seconds: int = 0,
        refresh_seconds: float = 1.0,
        limit: int = 25,
        enrich: bool = True,
        no_clear: bool = False,
        require_chain_time: bool = False,
        max_pending_enrich: int = 64,
    ):
        self.networks = networks
        self.window = LaunchWindow(
            max_age_seconds=max_age_seconds,
            min_age_seconds=min_age_seconds,
        )
        self.refresh_seconds = refresh_seconds
        self.limit = limit
        self.enrich = enrich
        self.no_clear = no_clear
        self.require_chain_time = require_chain_time
        self.max_pending_enrich = max_pending_enrich
        self.status: dict[str, str] = {net: "connecting" for net in networks}
        self.raw_seen: dict[str, int] = {net: 0 for net in networks}
        self.launches_detected: dict[str, int] = {net: 0 for net in networks}
        self.rpc_errors: dict[str, int] = {net: 0 for net in networks}
        self.enrich_dropped: int = 0
        self._enrich_tasks: set[asyncio.Task[Any]] = set()
        self._slot_time_cache: dict[int, float] = {}
        self._block_time_cache: dict[int, float] = {}
        self._rpc_sem = asyncio.Semaphore(3)
        self._stop = asyncio.Event()
        self.solana_ws = os.environ.get("CRYPTOBOT_SOLANA_WS", DEFAULT_SOLANA_WS)
        self.solana_rpc = os.environ.get("CRYPTOBOT_SOLANA_RPC", DEFAULT_SOLANA_RPC)
        self.bsc_ws = os.environ.get("CRYPTOBOT_BSC_WS", DEFAULT_BSC_WS)
        self.bsc_rpc = os.environ.get("CRYPTOBOT_BSC_RPC", DEFAULT_BSC_RPC)

    def _spawn_enrich(self, coro: Any) -> None:
        if len(self._enrich_tasks) >= self.max_pending_enrich:
            coro.close()
            self.enrich_dropped += 1
            return
        task = asyncio.create_task(coro)
        self._enrich_tasks.add(task)
        task.add_done_callback(self._enrich_tasks.discard)

    async def _enrich_solana(self, event: LaunchEvent) -> None:
        if not self.enrich:
            return
        async with self._rpc_sem:
            resolved_time = False
            try:
                resp = await asyncio.to_thread(
                    _rpc_post_sync,
                    self.solana_rpc,
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "getTransaction",
                        "params": [
                            event.pair_or_tx,
                            {
                                "encoding": "jsonParsed",
                                "commitment": "confirmed",
                                "maxSupportedTransactionVersion": 1,
                            },
                        ],
                    },
                )
                tx_result = resp.get("result")
                if isinstance(tx_result, dict):
                    created = decode_pumpfun_create_tx(tx_result)
                    bt = (created or {}).get("block_time") or tx_result.get("blockTime")
                    if isinstance(bt, (int, float)):
                        if event.block_or_slot is not None:
                            self._slot_time_cache[event.block_or_slot] = float(bt)
                        self.window.update_event_time(event.event_id, float(bt))
                        resolved_time = True
                    mint = (created or {}).get("mint") or _extract_solana_mint_from_tx(tx_result)
                    if mint:
                        self.window.update_token(event.event_id, mint)
                elif resp.get("error"):
                    self.rpc_errors["solana"] += 1
            except Exception:
                self.rpc_errors["solana"] += 1

            if not resolved_time and event.block_or_slot is not None:
                cached = self._slot_time_cache.get(event.block_or_slot)
                if cached is not None:
                    self.window.update_event_time(event.event_id, cached)
                else:
                    try:
                        resp = await asyncio.to_thread(
                            _rpc_post_sync,
                            self.solana_rpc,
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "getBlockTime",
                                "params": [event.block_or_slot],
                            },
                        )
                        val = resp.get("result")
                        if isinstance(val, (int, float)):
                            self._slot_time_cache[event.block_or_slot] = float(val)
                            if len(self._slot_time_cache) > 512:
                                self._slot_time_cache.pop(next(iter(self._slot_time_cache)))
                            self.window.update_event_time(event.event_id, float(val))
                        elif resp.get("error"):
                            self.rpc_errors["solana"] += 1
                    except Exception:
                        self.rpc_errors["solana"] += 1

    async def _enrich_bsc(self, event: LaunchEvent) -> None:
        if not self.enrich or event.event_time_epoch is not None or event.block_or_slot is None:
            return
        async with self._rpc_sem:
            cached = self._block_time_cache.get(event.block_or_slot)
            if cached is not None:
                self.window.update_event_time(event.event_id, cached)
                return
            try:
                resp = await asyncio.to_thread(
                    _rpc_post_sync,
                    self.bsc_rpc,
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "eth_getBlockByNumber",
                        "params": [hex(event.block_or_slot), False],
                    },
                )
                block = resp.get("result")
                if isinstance(block, dict) and block.get("timestamp"):
                    ts = float(int(block["timestamp"], 16))
                    self._block_time_cache[event.block_or_slot] = ts
                    if len(self._block_time_cache) > 512:
                        self._block_time_cache.pop(next(iter(self._block_time_cache)))
                    self.window.update_event_time(event.event_id, ts)
                elif resp.get("error"):
                    self.rpc_errors["bsc"] += 1
            except Exception:
                self.rpc_errors["bsc"] += 1

    async def _listen_solana(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self.status["solana"] = "connecting"
                async with websockets.connect(
                    self.solana_ws,
                    open_timeout=10,
                    close_timeout=3,
                    ping_interval=20,
                    max_size=2**20,
                ) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "logsSubscribe",
                                "params": [
                                    {"mentions": [PUMP_FUN]},
                                    {"commitment": "confirmed"},
                                ],
                            }
                        )
                    )
                    ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                    if ack.get("error"):
                        raise RuntimeError(str(ack["error"]))
                    self.status["solana"] = "connected"
                    backoff = 1.0
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except asyncio.TimeoutError:
                            continue
                        self.raw_seen["solana"] += 1
                        now_epoch = time.time()
                        msg = json.loads(raw)
                        event = decode_solana_launch_notification(msg, now_epoch)
                        if event and self.window.add(event, now_epoch):
                            self.launches_detected["solana"] += 1
                            self._spawn_enrich(self._enrich_solana(event))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.status["solana"] = f"reconnecting ({type(exc).__name__})"
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2.0, 15.0)

    async def _listen_bsc(self) -> None:
        addresses = [FOUR_MEME_TOKEN_MANAGER_2, PANCAKE_V2_FACTORY, PANCAKE_V3_FACTORY]
        topics = [[PAIR_CREATED_TOPIC, POOL_CREATED_TOPIC, FOUR_MEME_TOKEN_CREATE_TOPIC]]
        backoff = 1.0
        while not self._stop.is_set():
            try:
                self.status["bsc"] = "connecting"
                async with websockets.connect(
                    self.bsc_ws,
                    open_timeout=10,
                    close_timeout=3,
                    ping_interval=20,
                    max_size=2**20,
                ) as ws:
                    await ws.send(
                        json.dumps(
                            {
                                "jsonrpc": "2.0",
                                "id": 1,
                                "method": "eth_subscribe",
                                "params": ["logs", {"address": addresses, "topics": topics}],
                            }
                        )
                    )
                    ack = json.loads(await asyncio.wait_for(ws.recv(), timeout=10))
                    if ack.get("error"):
                        raise RuntimeError(str(ack["error"]))
                    self.status["bsc"] = "connected"
                    backoff = 1.0
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except asyncio.TimeoutError:
                            continue
                        self.raw_seen["bsc"] += 1
                        now_epoch = time.time()
                        msg = json.loads(raw)
                        log = (msg.get("params") or {}).get("result")
                        if not isinstance(log, dict):
                            continue
                        event = decode_bsc_launch_log(log, now_epoch)
                        if event and self.window.add(event, now_epoch):
                            self.launches_detected["bsc"] += 1
                            self._spawn_enrich(self._enrich_bsc(event))
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.status["bsc"] = f"reconnecting ({type(exc).__name__})"
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2.0, 15.0)

    def render_table(self, now_epoch: Optional[float] = None) -> str:
        now = time.time() if now_epoch is None else now_epoch
        now_str = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        items = self.window.visible(
            now,
            limit=self.limit,
            require_chain_time=self.require_chain_time,
        )
        unresolved = self.window.unresolved_count()
        status_parts = [
            f"{net}={self.status[net]} (launches={self.launches_detected[net]}, msgs={self.raw_seen[net]}, rpc_err={self.rpc_errors[net]})"
            for net in self.networks
        ]
        lines = [
            f"DeFi Live Launch Radar | {now_str} | Janela: {self.window.min_age_seconds}s..{self.window.max_age_seconds}s (limite rigido <= 180s)",
            "Status: " + " | ".join(status_parts),
            f"Ativos na janela: {len(items)} (total em memoria: {len(self.window)}, sem_ts_cadeia={unresolved}, enrich_drop={self.enrich_dropped})",
            "-" * 116,
            f"{'AGE':>6}  {'SRC':<5}  {'NET':<6}  {'VENUE':<14}  {'SYMBOL/NAME':<18}  {'TOKEN':<44}  {'TX/PAIR':<14}",
            "-" * 116,
        ]
        if not items:
            lines.append("  (aguardando novos lancamentos dentro da janela de <= 3 minutos...)")
        else:
            for item in items:
                age_s = int(round(item.age_seconds(now)))
                age_txt = f"{age_s}s" if age_s < 60 else f"{age_s // 60}m{age_s % 60:02d}s"
                label = (
                    f"{item.symbol} {item.name}".strip()
                    if (item.symbol or item.name)
                    else "-"
                )[:18]
                token_txt = item.token[:44]
                ref_txt = item.pair_or_tx[:14]
                lines.append(
                    f"{age_txt:>6}  {item.time_source:<5}  {item.network:<6}  "
                    f"{item.venue:<14}  {label:<18}  {token_txt:<44}  {ref_txt:<14}"
                )
        return "\n".join(lines)

    async def _render_loop(self) -> None:
        while not self._stop.is_set():
            output = self.render_table()
            if not self.no_clear and sys.stdout.isatty():
                sys.stdout.write("\033[2J\033[H" + output + "\n")
            else:
                sys.stdout.write(output + "\n\n")
            sys.stdout.flush()
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.refresh_seconds)
            except asyncio.TimeoutError:
                pass

    async def run(self, duration_seconds: int = 0) -> None:
        tasks: list[asyncio.Task[Any]] = []
        if "solana" in self.networks:
            tasks.append(asyncio.create_task(self._listen_solana()))
        if "bsc" in self.networks:
            tasks.append(asyncio.create_task(self._listen_bsc()))
        render_task = asyncio.create_task(self._render_loop())
        tasks.append(render_task)
        try:
            if duration_seconds > 0:
                await asyncio.sleep(duration_seconds)
                self._stop.set()
            else:
                await asyncio.gather(*tasks)
        except (KeyboardInterrupt, asyncio.CancelledError):
            self._stop.set()
        finally:
            self._stop.set()
            pending_enrich = list(self._enrich_tasks)
            for task in tasks + pending_enrich:
                task.cancel()
            await asyncio.gather(*(tasks + pending_enrich), return_exceptions=True)
            if duration_seconds > 0:
                sys.stdout.write(self.render_table() + "\n")
                sys.stdout.flush()


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--network",
        choices=["both", "solana", "bsc"],
        default="both",
        help="Redes a monitorar (padrao: both = Solana + BSC).",
    )
    parser.add_argument(
        "--max-age",
        type=int,
        default=MAX_AGE_HARD_LIMIT_SECONDS,
        help="Idade maxima em segundos para listar (padrao e teto rigido: 180s = 3 min).",
    )
    parser.add_argument(
        "--min-age",
        type=int,
        default=0,
        help="Idade minima em segundos para listar (padrao: 0s).",
    )
    parser.add_argument(
        "--refresh",
        type=float,
        default=1.0,
        help="Intervalo de atualizacao da tabela no terminal em segundos (padrao: 1.0).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=25,
        help="Maximo de linhas exibidas na tabela (padrao: 25).",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=0,
        help="Encerra automaticamente apos N segundos (0 = roda ate Ctrl+C).",
    )
    parser.add_argument(
        "--no-enrich",
        action="store_true",
        help="Desativa enriquecimento RPC (blockTime/mint); usa apenas dados do WebSocket.",
    )
    parser.add_argument(
        "--no-clear",
        action="store_true",
        help="Nao limpa a tela entre atualizacoes.",
    )
    parser.add_argument(
        "--require-chain-time",
        action="store_true",
        help="Exibe apenas eventos cujo timestamp on-chain ja foi resolvido.",
    )
    args = parser.parse_args(argv)
    if args.max_age < 1 or args.max_age > MAX_AGE_HARD_LIMIT_SECONDS:
        parser.error(
            f"--max-age deve estar entre 1 e {MAX_AGE_HARD_LIMIT_SECONDS} segundos (maximo 3 minutos)."
        )
    if args.min_age < 0 or args.min_age >= args.max_age:
        parser.error("--min-age deve ser >= 0 e menor que --max-age.")
    if args.refresh <= 0:
        parser.error("--refresh deve ser maior que 0.")
    return args


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    networks = ["solana", "bsc"] if args.network == "both" else [args.network]
    radar = LiveLaunchRadar(
        networks=networks,
        max_age_seconds=args.max_age,
        min_age_seconds=args.min_age,
        refresh_seconds=args.refresh,
        limit=args.limit,
        enrich=not args.no_enrich,
        no_clear=args.no_clear,
        require_chain_time=args.require_chain_time,
    )
    try:
        asyncio.run(radar.run(duration_seconds=args.duration))
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
