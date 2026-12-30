"""Unit tests for D05_FAST adapters, persistence, --resume, and offline --dry-run."""
from __future__ import annotations

import io
import json
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from research.quant_lab.defi.d05_fast_adapters import (
    BSC_WBNB,
    PANCAKE_QUOTER_V2,
    PANCAKE_ROUTER_V2,
    SPL_TOKEN_PROGRAM,
    TOKEN_2022_PROGRAM,
    BscLiveAdapter,
    SolanaLiveAdapter,
    classify_bsc_dex,
    classify_jupiter_error,
    is_solana_mechanics_restricted,
    parse_solana_mint_account_info,
)
from research.quant_lab.defi.run_d05_fast_collector import (
    CollectorConfig,
    D05_BASE_EXPECTED_SHA256,
    D05FastCollector,
    SimulatedClock,
    main as collector_main,
    run_offline_dry_run,
)


def _abi_uint(val: int) -> str:
    return f"{int(val):064x}"


class _FakeHttpResponse:
    def __init__(self, payload: dict, status: int = 200, headers: dict | None = None):
        self._body = json.dumps(payload).encode("utf-8")
        self.status = status
        msg = Message()
        for k, v in (headers or {}).items():
            msg[k] = str(v)
        self.headers = msg

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class TestD05FastAdapters(unittest.TestCase):
    def test_jupiter_error_mapping(self) -> None:
        self.assertEqual(
            classify_jupiter_error(400, '{"errorCode":"COULD_NOT_FIND_ANY_ROUTE"}', had_t0_route=False),
            "no_route_or_illiquid",
        )
        self.assertEqual(
            classify_jupiter_error(400, '{"errorCode":"TOKEN_NOT_TRADABLE"}', had_t0_route=False),
            "no_route_or_illiquid",
        )
        self.assertEqual(
            classify_jupiter_error(400, '{"errorCode":"ROUTE_PLAN_DOES_NOT_CONSUME_ALL_THE_AMOUNT"}', had_t0_route=True),
            "post_discovery_invalidated",
        )
        self.assertEqual(classify_jupiter_error(429, "Too Many Requests", had_t0_route=False), "quote_tech_error")
        self.assertEqual(classify_jupiter_error(503, "Service Unavailable", had_t0_route=True), "quote_tech_error")
        self.assertEqual(classify_jupiter_error(None, "TimeoutError", had_t0_route=False), "quote_tech_error")

    def test_solana_adapter_buy_and_sell_roundtrip_and_400_mapping(self) -> None:
        adapter = SolanaLiveAdapter(max_rpm=1000)
        pool = {"pool_address": "PoolSol1", "base_token": "MintAbc1111111111111111111111111111111111"}

        responses = [
            _FakeHttpResponse(
                {"inAmount": "10000000", "outAmount": "500000", "otherAmountThreshold": "495000", "routePlan": []},
                headers={"x-ratelimit-remaining": "15", "x-ratelimit-reset": "9999999999"},
            ),
            _FakeHttpResponse(
                {"inAmount": "500000", "outAmount": "9800000", "otherAmountThreshold": "9700000", "routePlan": []},
                headers={"x-ratelimit-remaining": "14"},
            ),
        ]
        with patch("research.quant_lab.defi.d05_fast_adapters.urlopen", side_effect=responses):
            res = adapter.quote_buy_and_sell(pool, notional_usd=10.0, had_t0_route=False)

        self.assertTrue(res["ok"])
        self.assertEqual(res["buy"]["out_amount"], 500000)
        self.assertEqual(res["sell"]["in_amount"], 500000)
        self.assertAlmostEqual(res["gross_return_ratio"], 0.98, places=6)
        self.assertEqual(adapter.pacer.ratelimit_remaining, 14)

        http_400 = HTTPError(
            url="https://api.jup.ag/swap/v2/order",
            code=400,
            msg="Bad Request",
            hdrs=Message(),
            fp=io.BytesIO(b'{"errorCode":"COULD_NOT_FIND_ANY_ROUTE"}'),
        )
        with patch("research.quant_lab.defi.d05_fast_adapters.urlopen", side_effect=http_400):
            err_res = adapter.quote_buy_and_sell(pool, notional_usd=10.0, had_t0_route=False)
        self.assertFalse(err_res["ok"])
        self.assertEqual(err_res["failure_class"], "no_route_or_illiquid")

    def test_parse_solana_mint_spl_vs_token2022(self) -> None:
        spl_resp = {
            "result": {
                "value": {
                    "owner": SPL_TOKEN_PROGRAM,
                    "data": {
                        "parsed": {
                            "type": "mint",
                            "info": {
                                "decimals": 6,
                                "freezeAuthority": "FreezeAuthPubkey111",
                                "mintAuthority": None,
                            },
                        }
                    },
                }
            }
        }
        spl_parsed = parse_solana_mint_account_info(spl_resp)
        self.assertTrue(spl_parsed["ok"])
        self.assertEqual(spl_parsed["token_program"], "SPL")
        self.assertTrue(spl_parsed["freeze_authority_active"])
        self.assertFalse(spl_parsed["mint_authority_active"])
        self.assertFalse(is_solana_mechanics_restricted(spl_parsed, sell_failed=False))
        self.assertTrue(is_solana_mechanics_restricted(spl_parsed, sell_failed=True))

        t22_resp = {
            "result": {
                "value": {
                    "owner": TOKEN_2022_PROGRAM,
                    "data": {
                        "parsed": {
                            "type": "mint",
                            "info": {
                                "decimals": 9,
                                "freezeAuthority": None,
                                "mintAuthority": "MintAuth222",
                                "extensions": [
                                    {
                                        "extension": "transferFeeConfig",
                                        "state": {
                                            "transferFeeConfigAuthority": "FeeAuth333",
                                            "newerTransferFee": {"transferFeeBasisPoints": 750},
                                        },
                                    },
                                    {"extension": "permanentDelegate", "state": {"delegate": "Del444"}},
                                    {"extension": "nonTransferable", "state": {}},
                                ],
                            },
                        }
                    },
                }
            }
        }
        t22_parsed = parse_solana_mint_account_info(t22_resp)
        self.assertEqual(t22_parsed["token_program"], "Token-2022")
        self.assertEqual(t22_parsed["transfer_fee_bps"], 750)
        self.assertTrue(t22_parsed["transfer_fee_authority_active"])
        self.assertTrue(t22_parsed["permanent_delegate"])
        self.assertTrue(t22_parsed["non_transferable"])
        self.assertTrue(is_solana_mechanics_restricted(t22_parsed, sell_failed=False))

    def test_bsc_routing_and_state_override_sell_check(self) -> None:
        self.assertEqual(classify_bsc_dex("pancakeswap_v2"), "pancakeswap_v2")
        self.assertEqual(classify_bsc_dex("pancakeswap-v3-bsc"), "pancakeswap_v3")
        self.assertEqual(classify_bsc_dex("four-meme"), "unsupported_venue")
        self.assertEqual(classify_bsc_dex("uniswap_v3"), "unsupported_venue")

        adapter = BscLiveAdapter(max_rpm=1000, probe_state_override=False)
        adapter.state_override_supported = True

        pool_unsupported = {"pool_address": "0x" + "1" * 40, "dex_id": "thena-v1"}
        res_unsup = adapter.quote_buy_and_sell(pool_unsupported, notional_usd=10.0)
        self.assertFalse(res_unsup["ok"])
        self.assertEqual(res_unsup["failure_class"], "unsupported_venue")

        # V2 quote roundtrip with stateOverride transfer revert -> token_mechanics_restricted
        token = "0x" + "2" * 40
        pool_v2 = {
            "pool_address": "0x" + "3" * 40,
            "dex_id": "pancakeswap_v2",
            "base_token": token,
            "quote_token": BSC_WBNB,
            "quote_token_price_usd": "600.0",
        }
        adapter._decimals_cache[token] = 18

        def fake_post_rpc_honeypot(payload, url=None):
            if isinstance(payload, list):
                # balanceOf stateOverride slot batch -> hit slot id=1 (slot 0)
                return True, [{"jsonrpc": "2.0", "id": 1, "result": "0x" + _abi_uint(1000)}], None
            params = payload["params"]
            to_addr = params[0]["to"].lower()
            data_hex = params[0]["data"]
            if to_addr == PANCAKE_ROUTER_V2.lower() and data_hex.startswith("0xd06ca61f"):
                # getAmountsOut returns 2-element dynamic array: offset(32), len(2), in, out
                res_hex = "0x" + _abi_uint(64) + _abi_uint(2) + _abi_uint(16666666666666666) + _abi_uint(5000)
                return True, {"jsonrpc": "2.0", "id": 1, "result": res_hex}, None
            if to_addr == token and data_hex.startswith("0xa9059cbb"):
                return True, {"jsonrpc": "2.0", "id": 1, "error": {"code": 3, "message": "execution reverted: TRANSFER_LOCKED"}}, None
            return True, {"jsonrpc": "2.0", "id": 1, "result": "0x"}, None

        with patch.object(adapter, "_post_rpc", side_effect=fake_post_rpc_honeypot):
            honey_res = adapter.quote_buy_and_sell(pool_v2, notional_usd=10.0, had_t0_route=False)
        self.assertFalse(honey_res["ok"])
        self.assertEqual(honey_res["leg"], "sell_sim")
        self.assertEqual(honey_res["failure_class"], "token_mechanics_restricted")

        # V3 pool routing uses fee() and Quoter V2 quoteExactInputSingle
        pool_v3 = {
            "pool_address": "0x" + "4" * 40,
            "dex_id": "pancakeswap_v3",
            "base_token": token,
            "quote_token": BSC_WBNB,
            "quote_token_price_usd": "600.0",
        }
        seen_quoter_calls = []

        def fake_post_rpc_v3_ok(payload, url=None):
            if isinstance(payload, list):
                return True, [{"jsonrpc": "2.0", "id": 2, "result": "0x" + _abi_uint(777)}], None
            params = payload["params"]
            to_addr = params[0]["to"].lower()
            data_hex = params[0]["data"]
            if to_addr == pool_v3["pool_address"] and data_hex.startswith("0xddca3f43"):
                return True, {"jsonrpc": "2.0", "id": 1, "result": "0x" + _abi_uint(2500)}, None
            if to_addr == PANCAKE_QUOTER_V2.lower() and data_hex.startswith("0xc6a5026a"):
                seen_quoter_calls.append(data_hex)
                out_amt = 999999 if len(seen_quoter_calls) == 1 else 16500000000000000
                return True, {"jsonrpc": "2.0", "id": 1, "result": "0x" + _abi_uint(out_amt)}, None
            if to_addr == token and data_hex.startswith("0xa9059cbb"):
                return True, {"jsonrpc": "2.0", "id": 1, "result": "0x" + _abi_uint(1)}, None
            return True, {"jsonrpc": "2.0", "id": 1, "result": "0x"}, None

        with patch.object(adapter, "_post_rpc", side_effect=fake_post_rpc_v3_ok):
            v3_res = adapter.quote_buy_and_sell(pool_v3, notional_usd=10.0, had_t0_route=False)
        self.assertTrue(v3_res["ok"])
        self.assertEqual(v3_res["venue"], "pancakeswap_v3")
        self.assertEqual(v3_res["fee_tier"], 2500)
        self.assertEqual(len(seen_quoter_calls), 2)
        self.assertEqual(v3_res["sell_sim"]["sell_sim_mode"], "state_override_transfer_ok")


class TestD05FastCollector(unittest.TestCase):
    def test_live_requires_confirm_live_flag(self) -> None:
        with self.assertRaises(SystemExit) as ctx:
            collector_main(["--live"])
        self.assertEqual(ctx.exception.code, 2)

    def test_priority_retry_ttl_and_resume_no_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run_state_test"
            clock = SimulatedClock()
            cfg = CollectorConfig(
                admission_seconds=180,
                drain_seconds=1200,
                cycle_seconds=60,
                stagger_seconds=30,
                quote_timeout_seconds=10.0,
            )

            sol_attempts = {}
            execution_order = []

            def disc_fn(network: str):
                if network == "solana":
                    return {
                        "ok": True,
                        "latency_ms": 12.0,
                        "pools": [
                            {
                                "attributes": {"address": "SolPoolA", "name": "A/SOL", "pool_created_at": "2026-12-26T00:00:00Z"},
                                "relationships": {
                                    "dex": {"data": {"id": "raydium"}},
                                    "base_token": {"data": {"id": "solana_MintA"}},
                                    "quote_token": {"data": {"id": "solana_So11111111111111111111111111111111111111112"}},
                                },
                            }
                        ],
                    }
                return {"ok": True, "latency_ms": 10.0, "pools": []}

            def sol_quote_fn(pool, horizon, had_t0, mint_info, rem_ttl):
                execution_order.append(horizon)
                key = (pool["pool_address"], horizon)
                sol_attempts[key] = sol_attempts.get(key, 0) + 1
                # At horizon=0, fail once with quote_tech_error -> must retry immediately once and pass!
                if horizon == 0 and sol_attempts[key] == 1:
                    clock.sleep(2.0)
                    return {"ok": False, "leg": "buy", "failure_class": "quote_tech_error"}
                # At horizon=5, exceed TTL -> schedule_drift_expired
                if horizon == 5:
                    clock.sleep(46.0)
                    return {"ok": True, "gross_return_ratio": 0.99}
                clock.sleep(1.0)
                return {"ok": True, "gross_return_ratio": 0.995}

            c1 = D05FastCollector(
                run_dir=run_dir,
                discovery_fn=disc_fn,
                solana_quote_fn=sol_quote_fn,
                solana_inspect_fn=lambda mint: {"ok": True, "token_program": "SPL"},
                bsc_quote_fn=lambda p, h, t0, r: {"ok": True, "gross_return_ratio": 1.0},
                bsc_state_override_supported=True,
                config=cfg,
                clock=clock,
                mode="dry-run",
            )
            c1.initialize_or_resume(resume=False)
            c1.run(stop_after_seconds=90.0)

            c2 = D05FastCollector(
                run_dir=run_dir,
                discovery_fn=disc_fn,
                solana_quote_fn=sol_quote_fn,
                solana_inspect_fn=lambda mint: {"ok": True, "token_program": "SPL"},
                bsc_quote_fn=lambda p, h, t0, r: {"ok": True, "gross_return_ratio": 1.0},
                bsc_state_override_supported=True,
                config=cfg,
                clock=clock,
                mode="dry-run",
            )
            c2.initialize_or_resume(resume=True)
            summary = c2.run()

            self.assertEqual(summary["resume_count"], 1)
            self.assertEqual(summary["pools_admitted_by_network"]["solana"], 1)
            self.assertEqual(sol_attempts[("SolPoolA", 0)], 2)
            self.assertEqual(execution_order[0], 0)
            self.assertEqual(execution_order[1], 0)
            self.assertEqual(summary["failure_counts"]["schedule_drift_expired"], 1)
            self.assertEqual(summary["phase"], "COMPLETED")

    def test_offline_dry_run_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            summary = run_offline_dry_run(run_dir=Path(tmp) / "dry_run")
            self.assertEqual(summary["phase"], "COMPLETED")
            self.assertEqual(summary["resume_count"], 1)
            self.assertGreaterEqual(summary["blocked_exits_by_network"]["bsc"], 1)
            self.assertGreaterEqual(summary["failure_counts"]["unsupported_venue"], 1)
            self.assertGreaterEqual(summary["failure_counts"]["schedule_drift_expired"], 1)
            manifest = json.loads((Path(tmp) / "dry_run" / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["d05_base_preregister_sha256"], D05_BASE_EXPECTED_SHA256)
            self.assertTrue(manifest["d05_base_preregister_untouched"])

    def test_smoke_cap_five_pools_per_network(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "smoke5"
            clock = SimulatedClock()
            cfg = CollectorConfig(
                admission_seconds=3600,
                drain_seconds=120,
                cycle_seconds=60,
                stagger_seconds=30,
                horizons_minutes=(0, 1),
                max_pools_per_network=5,
            )
            counters = {"solana": 0, "bsc": 0}

            def disc_fn(network: str):
                counters[network] += 1
                idx = counters[network]
                addr = f"SolPool{idx}Smoke" if network == "solana" else f"0xpool{idx:038x}"
                return {
                    "ok": True,
                    "latency_ms": 10.0,
                    "pools": [{
                        "attributes": {"address": addr, "name": f"TOK{idx}", "pool_created_at": "2026-12-26T00:00:00Z"},
                        "relationships": {
                            "dex": {"data": {"id": "pumpswap" if network == "solana" else "pancakeswap_v2"}},
                            "base_token": {"data": {"id": f"{network}_Base{idx}"}},
                            "quote_token": {"data": {"id": f"{network}_Quote"}},
                        },
                    }],
                }

            c = D05FastCollector(
                run_dir=run_dir,
                discovery_fn=disc_fn,
                solana_quote_fn=lambda p, h, t0, m, r: {"ok": True, "gross_return_ratio": 0.99},
                solana_inspect_fn=lambda mint: {"ok": True, "token_program": "SPL"},
                bsc_quote_fn=lambda p, h, t0, r: {"ok": True, "gross_return_ratio": 0.99},
                bsc_state_override_supported=True,
                config=cfg,
                clock=clock,
                mode="dry-run",
            )
            c.initialize_or_resume(resume=False)
            summary = c.run()
            self.assertEqual(summary["phase"], "COMPLETED")
            self.assertEqual(summary["pools_admitted_by_network"], {"solana": 5, "bsc": 5})
            self.assertEqual(summary["job_status_counts"].get("completed"), 20)


if __name__ == "__main__":
    unittest.main()
