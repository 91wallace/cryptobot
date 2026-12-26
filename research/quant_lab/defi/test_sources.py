import io
import json
import unittest
from unittest.mock import patch

from research.quant_lab.defi.sources import BnbRpc, DataSourceError, JsonHttpClient


class _FakeResponse:
    def __init__(self, payload, status=200):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class DeFiSourcesTests(unittest.TestCase):
    def test_post_cache_key_distinguishes_payloads_on_same_url(self):
        client = JsonHttpClient(min_interval_seconds=0.0, cache_ttl_seconds=60.0)
        calls = []

        def fake_urlopen(req, timeout=12.0):
            body = json.loads(req.data.decode("utf-8"))
            calls.append(body["method"])
            return _FakeResponse({"jsonrpc": "2.0", "id": 1, "result": body["method"]})

        with patch("research.quant_lab.defi.sources.urlopen", side_effect=fake_urlopen):
            r1 = client.post("https://example.invalid/rpc", {"jsonrpc": "2.0", "method": "eth_chainId", "id": 1})
            r2 = client.post("https://example.invalid/rpc", {"jsonrpc": "2.0", "method": "eth_gasPrice", "id": 1})
            r1_cached = client.post("https://example.invalid/rpc", {"jsonrpc": "2.0", "method": "eth_chainId", "id": 1})

        self.assertEqual(r1["result"], "eth_chainId")
        self.assertEqual(r2["result"], "eth_gasPrice")
        self.assertTrue(r1_cached["_cache_hit"])
        self.assertEqual(calls, ["eth_chainId", "eth_gasPrice"])

    def test_bnb_rpc_batch_validates_ids_and_item_errors(self):
        rpc = BnbRpc(JsonHttpClient(min_interval_seconds=0.0))

        with patch(
            "research.quant_lab.defi.sources.urlopen",
            return_value=_FakeResponse([{"id": 2, "result": "0x2"}, {"id": 1, "result": "0x1"}]),
        ):
            ordered = rpc.batch([{"method": "a"}, {"method": "b"}])
            self.assertEqual([row["id"] for row in ordered], [1, 2])

        with patch(
            "research.quant_lab.defi.sources.urlopen",
            return_value=_FakeResponse([{"id": 1, "result": "0x1"}]),
        ):
            with self.assertRaises(DataSourceError):
                rpc.batch([{"method": "a"}, {"method": "b"}])

        with patch(
            "research.quant_lab.defi.sources.urlopen",
            return_value=_FakeResponse([{"id": 1, "error": {"code": -32000, "message": "revert"}}]),
        ):
            with self.assertRaises(DataSourceError):
                rpc.batch([{"method": "a"}])


if __name__ == "__main__":
    unittest.main()
