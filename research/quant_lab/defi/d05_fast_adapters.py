"""Read-only live discovery, quote, and on-chain inspection adapters for D05_FAST.

Zero wallets, private keys, signing, or transaction broadcast.
Zero dependency on websockets.
"""
from __future__ import annotations

import json
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from research.quant_lab.defi.amm_observation_collector import _normalize_address

USER_AGENT_D05_FAST = "CryptoBot-D05-Fast/1.0"
GECKO_NEW_POOLS_URL = "https://api.geckoterminal.com/api/v2/networks/{network}/new_pools"
JUPITER_ORDER_URL = "https://api.jup.ag/swap/v2/order"
DEFAULT_SOLANA_RPC = "https://api.mainnet-beta.solana.com"
DEFAULT_BSC_RPCS = (
    "https://bsc-dataseed-public.bnbchain.org",
    "https://bsc-rpc.publicnode.com",
)

SOLANA_USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
SOLANA_WSOL = "So11111111111111111111111111111111111111112"
SPL_TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

PANCAKE_ROUTER_V2 = "0x10ED43C718714eb63d5aA57B78B54704E256024E"
PANCAKE_QUOTER_V2 = "0xB048Bbc1Ee6b733FFfCFb9e9CeF7375518e25997"
BSC_WBNB = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
BSC_USDT = "0x55d398326f99059ff775485246999027b3197955"
BSC_USDC = "0x8ac76a51cc950d9822d68b83fe1ad97b32cd580d"
BSC_BUSD = "0xe9e7cea3dedca5984780bafc599bd69add087d56"
BSC_USD1 = "0x8d0d000ee44948fc98c9b98a4fa4921476f08b0d"
BSC_STABLE_QUOTES = {BSC_USDT, BSC_USDC, BSC_BUSD, BSC_USD1}

PANCAKE_V2_DEX_IDS = {"pancakeswap_v2", "pancakeswap-v2-bsc", "pancakeswap"}
PANCAKE_V3_DEX_IDS = {"pancakeswap_v3", "pancakeswap-v3-bsc", "pancakeswap-v3"}

SELECTOR_GET_AMOUNTS_OUT = "d06ca61f"
SELECTOR_QUOTE_EXACT_INPUT_SINGLE = "c6a5026a"
SELECTOR_DECIMALS = "313ce567"
SELECTOR_FEE = "ddca3f43"
SELECTOR_GET_RESERVES = "0902f1ac"
SELECTOR_LIQUIDITY = "1a686502"
SELECTOR_BALANCE_OF = "70a08231"
SELECTOR_TRANSFER = "a9059cbb"
OZ_ERC7201_BALANCE_SLOT = 0x52C63247E1F47DB19D5CE0460030C497F017CA4CE2756B0753F18053FDC09400

JUPITER_NO_ROUTE_CODES = {
    "COULD_NOT_FIND_ANY_ROUTE",
    "TOKEN_NOT_TRADABLE",
    "ROUTE_PLAN_DOES_NOT_CONSUME_ALL_THE_AMOUNT",
    "NO_ROUTES_FOUND",
}

_KECCAK_RC = (
    0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
    0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x0000000000008009,
    0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
    0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
    0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
    0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008,
)
_KECCAK_RHO = (0, 1, 62, 28, 27, 36, 44, 6, 55, 20, 3, 10, 43, 25, 39, 41, 45, 15, 21, 8, 18, 2, 61, 56, 14)


def keccak256(data: bytes) -> bytes:
    """Pure-Python Keccak-256 (original Ethereum/EVM padding 0x01)."""
    def _rol(x: int, n: int) -> int:
        return ((x << n) | (x >> (64 - n))) & 0xFFFFFFFFFFFFFFFF

    rate = 136
    padded = bytearray(data)
    padded.append(0x01)
    while len(padded) % rate != 0:
        padded.append(0x00)
    padded[-1] |= 0x80
    state = [0] * 25
    for off in range(0, len(padded), rate):
        for i in range(17):
            state[i] ^= int.from_bytes(padded[off + 8 * i : off + 8 * i + 8], "little")
        for r in range(24):
            c = [state[x] ^ state[x + 5] ^ state[x + 10] ^ state[x + 15] ^ state[x + 20] for x in range(5)]
            d = [c[(x - 1) % 5] ^ _rol(c[(x + 1) % 5], 1) for x in range(5)]
            state = [state[i] ^ d[i % 5] for i in range(25)]
            b = [0] * 25
            for x in range(5):
                for y in range(5):
                    b[y + 5 * ((2 * x + 3 * y) % 5)] = _rol(state[x + 5 * y], _KECCAK_RHO[x + 5 * y])
            for x in range(5):
                for y in range(5):
                    state[x + 5 * y] = b[x + 5 * y] ^ ((~b[(x + 1) % 5 + 5 * y]) & b[(x + 2) % 5 + 5 * y])
            state[0] ^= _KECCAK_RC[r]
    return b"".join(state[i].to_bytes(8, "little") for i in range(4))


def _word_int(value: int) -> str:
    return format(int(value), "064x")


def _word_address(value: str) -> str:
    return value.lower().removeprefix("0x").rjust(64, "0")


def _decode_words(result_hex: str) -> List[int]:
    raw = result_hex.removeprefix("0x")
    return [int(raw[i : i + 64], 16) for i in range(0, len(raw), 64) if len(raw[i : i + 64]) == 64]


def _extract_gecko_token_id(pool: Dict[str, Any], rel_name: str, network: str) -> str:
    raw_id = ((pool.get("relationships") or {}).get(rel_name, {}).get("data") or {}).get("id") or ""
    token = raw_id.split("_", 1)[-1] if "_" in raw_id else raw_id
    return _normalize_address(token, network=network) if token else ""


def parse_gecko_pool_summary(pool: Dict[str, Any], network: str) -> Dict[str, Any]:
    attrs = pool.get("attributes") or {}
    rels = pool.get("relationships") or {}
    raw_addr = attrs.get("address") or pool.get("id") or ""
    return {
        "network": network,
        "pool_address": _normalize_address(str(raw_addr), network=network),
        "name": str(attrs.get("name") or ""),
        "pool_created_at": attrs.get("pool_created_at"),
        "dex_id": str(((rels.get("dex") or {}).get("data") or {}).get("id") or ""),
        "base_token": _extract_gecko_token_id(pool, "base_token", network),
        "quote_token": _extract_gecko_token_id(pool, "quote_token", network),
        "base_token_price_usd": attrs.get("base_token_price_usd"),
        "quote_token_price_usd": attrs.get("quote_token_price_usd"),
        "reserve_in_usd": attrs.get("reserve_in_usd"),
    }


def classify_bsc_dex(dex_id: str) -> str:
    clean = (dex_id or "").strip().lower()
    if clean in PANCAKE_V2_DEX_IDS:
        return "pancakeswap_v2"
    if clean in PANCAKE_V3_DEX_IDS:
        return "pancakeswap_v3"
    return "unsupported_venue"


def classify_jupiter_error(
    http_status: Optional[int],
    body_text: str,
    had_t0_route: bool = False,
) -> str:
    """Strictly separate liquidity/route failures from transport/rate-limit errors."""
    if http_status == 400:
        upper = (body_text or "").upper()
        if any(code in upper for code in JUPITER_NO_ROUTE_CODES) or "NOT A VALID TOKEN MINT" in upper or "INSUFFICIENT" in upper:
            return "post_discovery_invalidated" if had_t0_route else "no_route_or_illiquid"
        return "post_discovery_invalidated" if had_t0_route else "no_route_or_illiquid"
    if http_status in (429, 500, 502, 503, 504) or http_status is None:
        return "quote_tech_error"
    return "quote_tech_error"


def parse_solana_mint_account_info(rpc_response: Dict[str, Any]) -> Dict[str, Any]:
    """Parse getAccountInfo(encoding='jsonParsed') on a Solana token mint."""
    value = (rpc_response.get("result") or {}).get("value")
    if not isinstance(value, dict):
        return {"ok": False, "error": "MINT_ACCOUNT_NOT_FOUND"}

    owner = str(value.get("owner") or "")
    token_program = (
        "Token-2022"
        if owner == TOKEN_2022_PROGRAM
        else ("SPL" if owner == SPL_TOKEN_PROGRAM else owner or "UNKNOWN")
    )
    parsed = ((value.get("data") or {}).get("parsed") or {})
    info = parsed.get("info") if isinstance(parsed, dict) else {}
    if not isinstance(info, dict):
        info = {}

    freeze_authority_active = info.get("freezeAuthority") is not None
    mint_authority_active = info.get("mintAuthority") is not None
    decimals = info.get("decimals")

    transfer_fee_bps: Optional[int] = None
    transfer_fee_authority_active = False
    permanent_delegate = False
    transfer_hook = False
    non_transferable = False

    for ext in info.get("extensions") or []:
        if not isinstance(ext, dict):
            continue
        ext_name = ext.get("extension")
        state = ext.get("state") or {}
        if ext_name == "transferFeeConfig" and isinstance(state, dict):
            fee_cfg = state.get("newerTransferFee") or state.get("olderTransferFee") or {}
            if isinstance(fee_cfg, dict) and fee_cfg.get("transferFeeBasisPoints") is not None:
                try:
                    transfer_fee_bps = int(fee_cfg["transferFeeBasisPoints"])
                except (TypeError, ValueError):
                    pass
            transfer_fee_authority_active = bool(
                state.get("transferFeeConfigAuthority") or state.get("withdrawWithheldAuthority")
            )
        elif ext_name == "permanentDelegate" and isinstance(state, dict):
            permanent_delegate = bool(state.get("delegate"))
        elif ext_name == "transferHook" and isinstance(state, dict):
            transfer_hook = bool(state.get("programId"))
        elif ext_name == "nonTransferable":
            non_transferable = True

    return {
        "ok": True,
        "token_program": token_program,
        "decimals": decimals,
        "freeze_authority_active": freeze_authority_active,
        "mint_authority_active": mint_authority_active,
        "transfer_fee_bps": transfer_fee_bps,
        "transfer_fee_authority_active": transfer_fee_authority_active,
        "permanent_delegate": permanent_delegate,
        "transfer_hook": transfer_hook,
        "non_transferable": non_transferable,
    }


def is_solana_mechanics_restricted(
    mint_info: Optional[Dict[str, Any]],
    sell_failed: bool = False,
    abusive_fee_bps: int = 500,
) -> bool:
    """Return True when Token-2022/SPL mechanics block transfers or impose abusive fees."""
    if not mint_info or not mint_info.get("ok"):
        return False
    if mint_info.get("non_transferable"):
        return True
    fee_bps = mint_info.get("transfer_fee_bps")
    if fee_bps is not None and int(fee_bps) >= abusive_fee_bps:
        return True
    if sell_failed and (
        mint_info.get("freeze_authority_active")
        or mint_info.get("transfer_hook")
        or mint_info.get("permanent_delegate")
        or (fee_bps is not None and int(fee_bps) > 0)
    ):
        return True
    return False


class GeckoDiscoveryClient:
    """Single-page, zero-retry GeckoTerminal new_pools discovery client."""

    def __init__(self, timeout_seconds: float = 10.0, user_agent: str = USER_AGENT_D05_FAST):
        self.timeout_seconds = timeout_seconds
        self.user_agent = user_agent

    def fetch_new_pools_page1(self, network: str) -> Dict[str, Any]:
        url = f"{GECKO_NEW_POOLS_URL.format(network=network)}?page=1"
        req = Request(
            url,
            headers={"Accept": "application/json", "User-Agent": self.user_agent},
        )
        t0 = time.perf_counter()
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                body = resp.read().decode("utf-8")
                parsed = json.loads(body)
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                rows = parsed.get("data") if isinstance(parsed, dict) else None
                if not isinstance(rows, list):
                    return {
                        "ok": False,
                        "failure_class": "radar_unavailable",
                        "http_status": resp.status,
                        "error": "INVALID_PAYLOAD_DATA_NOT_LIST",
                        "latency_ms": latency_ms,
                    }
                return {
                    "ok": True,
                    "http_status": resp.status,
                    "latency_ms": latency_ms,
                    "pools": rows,
                }
        except HTTPError as exc:
            return {
                "ok": False,
                "failure_class": "radar_unavailable",
                "http_status": exc.code,
                "error": f"HTTP {exc.code}",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            return {
                "ok": False,
                "failure_class": "radar_unavailable",
                "http_status": None,
                "error": f"{type(exc).__name__}: {exc}",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }


class TokenBucketPacer:
    """Start-to-start pacer keeping request rate strictly below max_rpm."""

    def __init__(self, max_rpm: int = 20):
        self.min_interval = 60.0 / float(max(1, max_rpm))
        self.next_allowed_mono = 0.0
        self.ratelimit_reset_epoch: Optional[float] = None
        self.ratelimit_remaining: Optional[int] = None

    def wait_slot(self, remaining_ttl_seconds: Optional[float] = None) -> bool:
        """Sleep until next allowed slot; return False if waiting would exceed remaining TTL."""
        now_m = time.monotonic()
        wait_s = max(0.0, self.next_allowed_mono - now_m)
        if self.ratelimit_remaining is not None and self.ratelimit_remaining <= 1 and self.ratelimit_reset_epoch:
            reset_wait = max(0.0, self.ratelimit_reset_epoch - time.time())
            wait_s = max(wait_s, min(reset_wait, 15.0))
        if remaining_ttl_seconds is not None and wait_s >= remaining_ttl_seconds:
            return False
        if wait_s > 0:
            time.sleep(wait_s)
        self.next_allowed_mono = time.monotonic() + self.min_interval
        return True

    def update_from_headers(self, headers: Any) -> None:
        if not headers:
            return
        rem = headers.get("x-ratelimit-remaining")
        rst = headers.get("x-ratelimit-reset")
        try:
            if rem is not None:
                self.ratelimit_remaining = int(rem)
        except (TypeError, ValueError):
            pass
        try:
            if rst is not None:
                self.ratelimit_reset_epoch = float(rst)
        except (TypeError, ValueError):
            pass


class SolanaLiveAdapter:
    """Jupiter /swap/v2/order + Solana JSON-RPC read-only inspection adapter."""

    def __init__(
        self,
        rpc_url: str = DEFAULT_SOLANA_RPC,
        timeout_seconds: float = 10.0,
        max_rpm: int = 20,
    ):
        self.rpc_url = rpc_url
        self.timeout_seconds = timeout_seconds
        self.pacer = TokenBucketPacer(max_rpm=max_rpm)

    def _jupiter_order(
        self,
        input_mint: str,
        output_mint: str,
        amount_raw: int,
        had_t0_route: bool = False,
        remaining_ttl_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        if not self.pacer.wait_slot(remaining_ttl_seconds=remaining_ttl_seconds):
            return {"ok": False, "failure_class": "schedule_drift_expired", "error": "PACER_EXCEEDS_TTL"}

        url = f"{JUPITER_ORDER_URL}?" + urlencode({
            "inputMint": input_mint,
            "outputMint": output_mint,
            "amount": int(amount_raw),
        })
        req = Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT_D05_FAST})
        t0 = time.perf_counter()
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                self.pacer.update_from_headers(resp.headers)
                data = json.loads(resp.read().decode("utf-8"))
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                out_amt = int(data.get("outAmount") or 0)
                if out_amt <= 0:
                    fc = "post_discovery_invalidated" if had_t0_route else "no_route_or_illiquid"
                    return {"ok": False, "failure_class": fc, "http_status": resp.status, "latency_ms": latency_ms}
                return {
                    "ok": True,
                    "http_status": resp.status,
                    "latency_ms": latency_ms,
                    "in_amount": int(data.get("inAmount") or amount_raw),
                    "out_amount": out_amt,
                    "other_amount_threshold": int(data.get("otherAmountThreshold") or out_amt),
                    "price_impact_pct": data.get("priceImpactPct"),
                    "route_labels": [
                        (s.get("swapInfo") or {}).get("label", "?")
                        for s in (data.get("routePlan") or [])
                    ],
                }
        except HTTPError as exc:
            self.pacer.update_from_headers(exc.headers)
            body = exc.read().decode("utf-8", errors="replace")[:300]
            fc = classify_jupiter_error(exc.code, body, had_t0_route=had_t0_route)
            return {
                "ok": False,
                "failure_class": fc,
                "http_status": exc.code,
                "error": body,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            return {
                "ok": False,
                "failure_class": "quote_tech_error",
                "http_status": None,
                "error": f"{type(exc).__name__}: {exc}",
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            }

    def inspect_mint(self, mint: str) -> Dict[str, Any]:
        req = Request(
            self.rpc_url,
            data=json.dumps({
                "jsonrpc": "2.0",
                "id": 1,
                "method": "getAccountInfo",
                "params": [mint, {"encoding": "jsonParsed"}],
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT_D05_FAST},
        )
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                parsed = json.loads(resp.read().decode("utf-8"))
            return parse_solana_mint_account_info(parsed)
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}

    def quote_buy_and_sell(
        self,
        pool: Dict[str, Any],
        notional_usd: float = 10.0,
        had_t0_route: bool = False,
        mint_info: Optional[Dict[str, Any]] = None,
        remaining_ttl_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        base_mint = pool.get("base_token") or ""
        if not base_mint:
            return {"ok": False, "failure_class": "no_route_or_illiquid", "error": "MISSING_BASE_MINT"}

        amount_usdc = int(round(notional_usd * 1_000_000))
        buy = self._jupiter_order(
            SOLANA_USDC,
            base_mint,
            amount_usdc,
            had_t0_route=had_t0_route,
            remaining_ttl_seconds=remaining_ttl_seconds,
        )
        if not buy.get("ok"):
            if buy.get("failure_class") == "no_route_or_illiquid" and is_solana_mechanics_restricted(mint_info, sell_failed=False):
                buy["failure_class"] = "token_mechanics_restricted"
            return {"ok": False, "leg": "buy", "failure_class": buy["failure_class"], "buy": buy}

        exact_tokens = int(buy["out_amount"])
        sell = self._jupiter_order(
            base_mint,
            SOLANA_USDC,
            exact_tokens,
            had_t0_route=had_t0_route,
            remaining_ttl_seconds=remaining_ttl_seconds,
        )
        if not sell.get("ok"):
            fc = sell["failure_class"]
            if fc in ("no_route_or_illiquid", "post_discovery_invalidated") and is_solana_mechanics_restricted(mint_info, sell_failed=True):
                fc = "token_mechanics_restricted"
            return {"ok": False, "leg": "sell", "failure_class": fc, "buy": buy, "sell": sell}

        return {
            "ok": True,
            "buy": buy,
            "sell": sell,
            "gross_return_ratio": round(sell["out_amount"] / float(amount_usdc), 6),
        }


class BscLiveAdapter:
    """PancakeSwap V2/V3 quote + stateOverride sell-check adapter (read-only)."""

    def __init__(
        self,
        rpc_urls: Tuple[str, ...] = DEFAULT_BSC_RPCS,
        timeout_seconds: float = 10.0,
        max_rpm: int = 20,
        probe_state_override: bool = True,
    ):
        self.rpc_urls = list(rpc_urls)
        self.active_rpc_url = self.rpc_urls[0]
        self.timeout_seconds = timeout_seconds
        self.pacer = TokenBucketPacer(max_rpm=max_rpm)
        self.state_override_supported: Optional[bool] = None
        self._decimals_cache: Dict[str, int] = {
            BSC_WBNB: 18,
            BSC_USDT: 18,
            BSC_USDC: 18,
            BSC_BUSD: 18,
            BSC_USD1: 18,
        }
        self._fee_tier_cache: Dict[str, int] = {}
        if probe_state_override:
            self.probe_state_override_support()

    def _post_rpc(self, payload: Any, url: Optional[str] = None) -> Tuple[bool, Any, Optional[str]]:
        target = url or self.active_rpc_url
        req = Request(
            target,
            data=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT_D05_FAST},
        )
        try:
            with urlopen(req, timeout=self.timeout_seconds) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return True, data, None
        except HTTPError as exc:
            return False, None, f"HTTP {exc.code}"
        except (URLError, TimeoutError, OSError, ValueError) as exc:
            return False, None, f"{type(exc).__name__}: {exc}"

    def probe_state_override_support(self) -> bool:
        dummy = "0x000000000000000000000000000000000000dEaD"
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "eth_call",
            "params": [
                {"to": dummy, "data": "0x"},
                "latest",
                {dummy: {"code": "0x602a60005260206000f3"}},
            ],
        }
        for url in self.rpc_urls:
            ok, data, _ = self._post_rpc(payload, url=url)
            if ok and isinstance(data, dict) and data.get("result"):
                try:
                    if int(data["result"], 16) == 42:
                        self.active_rpc_url = url
                        self.state_override_supported = True
                        return True
                except ValueError:
                    pass
        self.state_override_supported = False
        return False

    def _eth_call(
        self,
        to: str,
        data: str,
        sender: Optional[str] = None,
        state_override: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        call_obj: Dict[str, Any] = {"to": to, "data": data}
        if sender:
            call_obj["from"] = sender
        params: List[Any] = [call_obj, "latest"]
        if state_override is not None:
            params.append(state_override)
        ok, resp, err = self._post_rpc({"jsonrpc": "2.0", "id": 1, "method": "eth_call", "params": params})
        if not ok or not isinstance(resp, dict):
            return {"ok": False, "transport_error": True, "error": err or "INVALID_RPC_RESPONSE"}
        if "error" in resp:
            return {"ok": False, "transport_error": False, "rpc_error": resp["error"]}
        return {"ok": True, "result": str(resp.get("result") or "0x")}

    def _get_decimals(self, token: str) -> int:
        clean = token.lower()
        if clean in self._decimals_cache:
            return self._decimals_cache[clean]
        res = self._eth_call(clean, "0x" + SELECTOR_DECIMALS)
        if res.get("ok"):
            try:
                dec = int(res["result"], 16)
                if 0 <= dec <= 36:
                    self._decimals_cache[clean] = dec
                    return dec
            except ValueError:
                pass
        return 18

    def _get_v3_fee_tier(self, pool_address: str) -> Optional[int]:
        clean = pool_address.lower()
        if clean in self._fee_tier_cache:
            return self._fee_tier_cache[clean]
        res = self._eth_call(clean, "0x" + SELECTOR_FEE)
        if res.get("ok"):
            try:
                fee = int(res["result"], 16)
                if fee > 0:
                    self._fee_tier_cache[clean] = fee
                    return fee
            except ValueError:
                pass
        return None

    def _check_pool_reserves_or_liquidity(self, pool_address: str, venue: str) -> Tuple[bool, str]:
        if venue == "pancakeswap_v2":
            res = self._eth_call(pool_address, "0x" + SELECTOR_GET_RESERVES)
            if not res.get("ok"):
                return False, "RESERVES_CALL_FAILED"
            words = _decode_words(res["result"])
            if len(words) >= 2 and words[0] > 0 and words[1] > 0:
                return True, "RESERVES_NON_ZERO"
            return False, "RESERVES_ZERO"
        res = self._eth_call(pool_address, "0x" + SELECTOR_LIQUIDITY)
        if not res.get("ok"):
            return False, "LIQUIDITY_CALL_FAILED"
        try:
            liq = int(res["result"], 16)
        except ValueError:
            return False, "LIQUIDITY_DECODE_ERROR"
        return (liq > 0), ("LIQUIDITY_NON_ZERO" if liq > 0 else "LIQUIDITY_ZERO")

    def simulate_sell_transfer(
        self,
        pool_address: str,
        token: str,
        amount_raw: int,
        venue: str,
    ) -> Dict[str, Any]:
        """Simulate sell transfer via stateOverride when supported; fall back to pool reserves."""
        if not self.state_override_supported:
            has_liq, detail = self._check_pool_reserves_or_liquidity(pool_address, venue)
            return {
                "sell_sim_mode": "unsupported_on_rpc",
                "sell_ok": has_liq,
                "detail": detail,
                "restricted": False,
            }

        caller = "0x000000000000000000000000000000000000cafe"
        amt = max(1, int(amount_raw))
        amt_hex = "0x" + _word_int(amt)
        bal_data = "0x" + SELECTOR_BALANCE_OF + _word_address(caller)
        slots = list(range(0, 16)) + [OZ_ERC7201_BALANCE_SLOT]
        batch = []
        for idx, slot in enumerate(slots):
            key_bytes = bytes.fromhex(_word_address(caller)) + slot.to_bytes(32, "big")
            slot_hex = "0x" + keccak256(key_bytes).hex()
            batch.append({
                "jsonrpc": "2.0",
                "id": idx + 1,
                "method": "eth_call",
                "params": [{"to": token, "data": bal_data}, "latest", {token: {"stateDiff": {slot_hex: amt_hex}}}],
            })
        ok, resp, _ = self._post_rpc(batch)
        found_slot: Optional[int] = None
        if ok and isinstance(resp, list):
            for row in resp:
                if isinstance(row, dict) and row.get("result"):
                    try:
                        if int(row["result"], 16) > 0:
                            found_slot = slots[int(row["id"]) - 1]
                            break
                    except (ValueError, IndexError, TypeError):
                        pass

        if found_slot is None:
            has_liq, detail = self._check_pool_reserves_or_liquidity(pool_address, venue)
            return {
                "sell_sim_mode": "state_override_slot_unresolved_reserves_fallback",
                "sell_ok": has_liq,
                "detail": detail,
                "restricted": False,
            }

        slot_hex = "0x" + keccak256(bytes.fromhex(_word_address(caller)) + found_slot.to_bytes(32, "big")).hex()
        tx_data = "0x" + SELECTOR_TRANSFER + _word_address(pool_address) + _word_int(amt)
        sim = self._eth_call(
            token,
            tx_data,
            sender=caller,
            state_override={
                token: {"stateDiff": {slot_hex: amt_hex}},
                caller: {"balance": "0x8ac7230489e80000"},
            },
        )
        if not sim.get("ok"):
            if sim.get("transport_error"):
                return {
                    "sell_sim_mode": "state_override_transport_error",
                    "sell_ok": False,
                    "transport_error": True,
                    "detail": sim.get("error"),
                    "restricted": False,
                }
            return {
                "sell_sim_mode": "state_override_transfer_reverted",
                "sell_ok": False,
                "restricted": True,
                "detail": str(sim.get("rpc_error")),
            }

        raw_ret = sim.get("result", "0x")
        if raw_ret not in ("0x", ""):
            try:
                if int(raw_ret, 16) == 0:
                    return {
                        "sell_sim_mode": "state_override_transfer_returned_false",
                        "sell_ok": False,
                        "restricted": True,
                        "detail": "ERC20 transfer returned false",
                    }
            except ValueError:
                pass

        return {
            "sell_sim_mode": "state_override_transfer_ok",
            "sell_ok": True,
            "restricted": False,
            "slot": str(found_slot),
        }

    def _quote_v2(self, token_in: str, token_out: str, amount_in: int) -> Dict[str, Any]:
        data = "0x" + SELECTOR_GET_AMOUNTS_OUT + _word_int(amount_in) + _word_int(64) + _word_int(2) + _word_address(token_in) + _word_address(token_out)
        res = self._eth_call(PANCAKE_ROUTER_V2, data)
        if not res.get("ok"):
            return res
        words = _decode_words(res["result"])
        if len(words) < 4 or words[-1] <= 0:
            return {"ok": False, "transport_error": False, "rpc_error": "EMPTY_AMOUNTS_OUT"}
        return {"ok": True, "out_amount": words[-1]}

    def _quote_v3(self, token_in: str, token_out: str, amount_in: int, fee: int) -> Dict[str, Any]:
        data = "0x" + SELECTOR_QUOTE_EXACT_INPUT_SINGLE + "".join([
            _word_address(token_in),
            _word_address(token_out),
            _word_int(amount_in),
            _word_int(fee),
            _word_int(0),
        ])
        res = self._eth_call(PANCAKE_QUOTER_V2, data)
        if not res.get("ok"):
            return res
        words = _decode_words(res["result"])
        if len(words) < 1 or words[0] <= 0:
            return {"ok": False, "transport_error": False, "rpc_error": "EMPTY_QUOTER_V2_OUT"}
        return {"ok": True, "out_amount": words[0], "gas_estimate": words[3] if len(words) >= 4 else None}

    def _classify_revert(
        self,
        pool_address: str,
        venue: str,
        had_t0_route: bool,
        buy_passed: bool = False,
    ) -> str:
        has_liq, _ = self._check_pool_reserves_or_liquidity(pool_address, venue)
        if had_t0_route and not has_liq:
            return "post_discovery_invalidated"
        if buy_passed and has_liq:
            return "token_mechanics_restricted"
        return "post_discovery_invalidated" if had_t0_route else "no_route_or_illiquid"

    def quote_buy_and_sell(
        self,
        pool: Dict[str, Any],
        notional_usd: float = 10.0,
        had_t0_route: bool = False,
        remaining_ttl_seconds: Optional[float] = None,
    ) -> Dict[str, Any]:
        venue = classify_bsc_dex(str(pool.get("dex_id") or ""))
        if venue == "unsupported_venue":
            return {
                "ok": False,
                "failure_class": "unsupported_venue",
                "dex_id": pool.get("dex_id"),
            }

        if not self.pacer.wait_slot(remaining_ttl_seconds=remaining_ttl_seconds):
            return {"ok": False, "failure_class": "schedule_drift_expired", "error": "PACER_EXCEEDS_TTL"}

        pool_addr = str(pool.get("pool_address") or "").lower()
        base_token = str(pool.get("base_token") or "").lower()
        quote_token = str(pool.get("quote_token") or "").lower() or BSC_WBNB
        if not pool_addr or not base_token:
            return {"ok": False, "failure_class": "no_route_or_illiquid", "error": "MISSING_BSC_POOL_OR_TOKEN"}

        quote_dec = self._get_decimals(quote_token)
        try:
            q_price = float(pool.get("quote_token_price_usd") or 0.0)
        except (TypeError, ValueError):
            q_price = 0.0
        if q_price <= 0:
            if quote_token in BSC_STABLE_QUOTES:
                q_price = 1.0
            else:
                return {"ok": False, "failure_class": "quote_tech_error", "error": "MISSING_QUOTE_USD_PRICE"}

        amount_in = max(1, int(round((notional_usd / q_price) * (10 ** quote_dec))))

        fee_tier: Optional[int] = None
        if venue == "pancakeswap_v3":
            fee_tier = self._get_v3_fee_tier(pool_addr)
            if fee_tier is None:
                return {"ok": False, "failure_class": "no_route_or_illiquid", "error": "V3_FEE_TIER_UNAVAILABLE"}

        t0 = time.perf_counter()
        buy = (
            self._quote_v2(quote_token, base_token, amount_in)
            if venue == "pancakeswap_v2"
            else self._quote_v3(quote_token, base_token, amount_in, fee_tier or 2500)
        )
        if not buy.get("ok"):
            if buy.get("transport_error"):
                return {"ok": False, "leg": "buy", "failure_class": "quote_tech_error", "buy": buy}
            fc = self._classify_revert(pool_addr, venue, had_t0_route, buy_passed=False)
            return {"ok": False, "leg": "buy", "failure_class": fc, "buy": buy}

        exact_tokens = int(buy["out_amount"])
        sell = (
            self._quote_v2(base_token, quote_token, exact_tokens)
            if venue == "pancakeswap_v2"
            else self._quote_v3(base_token, quote_token, exact_tokens, fee_tier or 2500)
        )
        if not sell.get("ok"):
            if sell.get("transport_error"):
                return {"ok": False, "leg": "sell", "failure_class": "quote_tech_error", "buy": buy, "sell": sell}
            fc = self._classify_revert(pool_addr, venue, had_t0_route, buy_passed=True)
            return {"ok": False, "leg": "sell", "failure_class": fc, "buy": buy, "sell": sell}

        sell_sim = self.simulate_sell_transfer(pool_addr, base_token, exact_tokens, venue)
        if sell_sim.get("transport_error"):
            return {"ok": False, "leg": "sell_sim", "failure_class": "quote_tech_error", "sell_sim": sell_sim}
        if sell_sim.get("restricted"):
            return {"ok": False, "leg": "sell_sim", "failure_class": "token_mechanics_restricted", "buy": buy, "sell": sell, "sell_sim": sell_sim}
        if not sell_sim.get("sell_ok"):
            fc = "post_discovery_invalidated" if had_t0_route else "no_route_or_illiquid"
            return {"ok": False, "leg": "sell_sim", "failure_class": fc, "buy": buy, "sell": sell, "sell_sim": sell_sim}

        return {
            "ok": True,
            "venue": venue,
            "fee_tier": fee_tier,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "in_amount": amount_in,
            "buy": buy,
            "sell": sell,
            "sell_sim": sell_sim,
            "gross_return_ratio": round(sell["out_amount"] / float(amount_in), 6),
        }
