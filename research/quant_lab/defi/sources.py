"""Free public data adapters for early DeFi research; no signing or execution."""

from __future__ import annotations

import hashlib
import json
import time
from collections import OrderedDict
from typing import Any, Dict, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class DataSourceError(RuntimeError):
    pass


class JsonHttpClient:
    def __init__(self, user_agent: str = "CryptoBot-DeFi-Research/0.1", timeout: float = 12.0,
                 min_interval_seconds: float = 0.0, cache_ttl_seconds: float = 0.0):
        self.user_agent = user_agent
        self.timeout = timeout
        self.min_interval_seconds = min_interval_seconds
        self.cache_ttl_seconds = cache_ttl_seconds
        self._last_request_at = 0.0
        self._cache: OrderedDict[str, tuple[float, Dict[str, Any]]] = OrderedDict()

    def get(self, url: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if params:
            url += ("&" if "?" in url else "?") + urlencode(params)
        return self._request(url)

    def post(self, url: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request = Request(url, data=data, headers={"Content-Type": "application/json"})
        return self._request(request)

    def _request(self, request: Any) -> Dict[str, Any]:
        if isinstance(request, str):
            request = Request(request)
        body_hash = hashlib.sha256(request.data).hexdigest() if getattr(request, "data", None) else ""
        cache_key = f"{request.get_method()}:{request.full_url}:{body_hash}"
        cached = self._cache.get(cache_key)
        now = time.monotonic()
        if cached and now - cached[0] < self.cache_ttl_seconds:
            result = dict(cached[1])
            result["_cache_hit"] = True
            return result
        wait = self.min_interval_seconds - (now - self._last_request_at)
        if wait > 0:
            time.sleep(wait)
        request.add_header("Accept", "application/json")
        request.add_header("User-Agent", self.user_agent)
        started = time.perf_counter()
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                self._last_request_at = time.monotonic()
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                parsed = json.loads(body.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise DataSourceError("Expected a JSON object response")
                parsed["_http_status"] = response.status
                parsed["_latency_ms"] = round(elapsed_ms, 3)
                parsed["_retrieved_at_epoch_ms"] = int(time.time() * 1000)
                parsed["_cache_hit"] = False
                if self.cache_ttl_seconds > 0:
                    self._cache[cache_key] = (time.monotonic(), dict(parsed))
                    while len(self._cache) > 256:
                        self._cache.popitem(last=False)
                return parsed
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            raise DataSourceError("GET/POST failed: {}".format(exc)) from exc


class GeckoTerminal:
    BASE = "https://api.geckoterminal.com/api/v2"

    def __init__(self, client: Optional[JsonHttpClient] = None):
        # Public beta API documents 30 calls/min. Stay below the published limit;
        # share the same client across a sample to enforce the pacing and cache.
        self.client = client or JsonHttpClient(min_interval_seconds=2.1, cache_ttl_seconds=5.0)

    def new_pools(self, network: str, page: int = 1) -> Dict[str, Any]:
        return self.client.get("{}/networks/{}/new_pools".format(self.BASE, network), {"page": page})

    def trending_pools(self, network: str, page: int = 1) -> Dict[str, Any]:
        return self.client.get("{}/networks/{}/trending_pools".format(self.BASE, network), {"page": page})

    def pool(self, network: str, address: str) -> Dict[str, Any]:
        return self.client.get("{}/networks/{}/pools/{}".format(self.BASE, network, address))

    def pool_ohlcv(self, network: str, address: str, timeframe: str = "minute", limit: int = 1000) -> Dict[str, Any]:
        return self.client.get(
            "{}/networks/{}/pools/{}/ohlcv/{}".format(self.BASE, network, address, timeframe),
            {"aggregate": 1, "limit": limit, "currency": "usd"},
        )

    def pools(self, network: str, page: int = 1) -> Dict[str, Any]:
        return self.client.get("{}/networks/{}/pools".format(self.BASE, network), {"page": page})


class JupiterQuote:
    BASE = "https://api.jup.ag/swap/v2/order"
    SOL = "So11111111111111111111111111111111111111112"
    USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

    def __init__(self, client: Optional[JsonHttpClient] = None):
        # Keyless requests are documented at 0.5 req/s.
        self.client = client or JsonHttpClient(min_interval_seconds=2.1, cache_ttl_seconds=3.0)

    def quote(self, input_mint: str, output_mint: str, amount_raw: int) -> Dict[str, Any]:
        return self.client.get(self.BASE, {
            "inputMint": input_mint,
            "outputMint": output_mint,
            "amount": amount_raw,
        })

    def quote_v1(self, input_mint: str, output_mint: str, amount_raw: int,
                 dexes: Optional[str] = None) -> Dict[str, Any]:
        """Legacy venue-filterable quote endpoint for independent route diagnostics."""
        params: Dict[str, Any] = {
            "inputMint": input_mint, "outputMint": output_mint,
            "amount": amount_raw, "slippageBps": 50, "instructionVersion": "V2",
        }
        if dexes:
            params["dexes"] = dexes
        return self.client.get("https://api.jup.ag/swap/v1/quote", params)


class BnbRpc:
    URL = "https://bsc-dataseed-public.bnbchain.org"

    def __init__(self, client: Optional[JsonHttpClient] = None):
        self.client = client or JsonHttpClient()

    def chain_id(self) -> int:
        response = self.client.post(self.URL, {"jsonrpc": "2.0", "method": "eth_chainId", "params": [], "id": 1})
        if "error" in response or "result" not in response:
            raise DataSourceError("Invalid eth_chainId response")
        return int(response["result"], 16)

    def call(self, to: str, data: str, block: str = "latest") -> Dict[str, Any]:
        """Read-only eth_call; never signs or broadcasts a transaction."""
        return self.client.post(self.URL, {
            "jsonrpc": "2.0", "method": "eth_call",
            "params": [{"to": to, "data": data}, block], "id": 1,
        })

    def gas_price_wei(self) -> int:
        response = self.client.post(self.URL, {"jsonrpc": "2.0", "method": "eth_gasPrice", "params": [], "id": 1})
        if "error" in response or "result" not in response:
            raise DataSourceError("Invalid eth_gasPrice response")
        return int(response["result"], 16)

    def batch(self, calls: list[Dict[str, Any]], raise_on_item_error: bool = True) -> list[Dict[str, Any]]:
        """Submit read-only JSON-RPC requests as one HTTP batch (not an atomic EVM call)."""
        if not calls:
            return []
        payload = [dict(call, jsonrpc="2.0", id=i + 1) for i, call in enumerate(calls)]
        data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        request = Request(
            self.URL,
            data=data,
            headers={"Content-Type": "application/json", "User-Agent": self.client.user_agent},
        )
        try:
            with urlopen(request, timeout=self.client.timeout) as response:
                rows = json.loads(response.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
            raise DataSourceError("RPC batch failed: {}".format(exc)) from exc
        if not isinstance(rows, list):
            raise DataSourceError("RPC batch response was not an array")
        by_id: Dict[int, Dict[str, Any]] = {}
        expected_ids = set(range(1, len(calls) + 1))
        for row in rows:
            if not isinstance(row, dict):
                raise DataSourceError("RPC batch item was not an object")
            rid = row.get("id")
            if not isinstance(rid, int) or rid not in expected_ids:
                raise DataSourceError("Unexpected RPC batch item id: {}".format(rid))
            if rid in by_id:
                raise DataSourceError("Duplicate RPC batch item id: {}".format(rid))
            if raise_on_item_error and "error" in row:
                raise DataSourceError("RPC batch item {} error: {}".format(rid, row["error"]))
            by_id[rid] = row
        missing = expected_ids - set(by_id)
        if missing:
            raise DataSourceError("Missing RPC batch item ids: {}".format(sorted(missing)))
        return [by_id[i] for i in range(1, len(calls) + 1)]

