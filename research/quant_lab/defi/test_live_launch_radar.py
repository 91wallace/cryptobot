import unittest

from research.quant_lab.defi.live_launch_radar import (
    FOUR_MEME_TOKEN_CREATE_TOPIC,
    MAX_AGE_HARD_LIMIT_SECONDS,
    PAIR_CREATED_TOPIC,
    POOL_CREATED_TOPIC,
    LaunchEvent,
    LaunchWindow,
    decode_bsc_launch_log,
    decode_solana_launch_notification,
    is_solana_pumpfun_create,
    parse_args,
)
from research.quant_lab.defi.onchain_data_engine import PUMP_FUN


def _abi_word_uint(value: int) -> str:
    return f"{value:064x}"


def _abi_word_addr(address: str) -> str:
    return address.lower().removeprefix("0x").rjust(64, "0")


def _abi_encode_string(text: str) -> str:
    raw = text.encode("utf-8")
    pad = (32 - (len(raw) % 32)) % 32
    return _abi_word_uint(len(raw)) + raw.hex() + ("00" * pad)


class LiveLaunchRadarTests(unittest.TestCase):
    def test_max_age_hard_limit_is_180_seconds(self):
        self.assertEqual(MAX_AGE_HARD_LIMIT_SECONDS, 180)
        with self.assertRaises(ValueError):
            LaunchWindow(max_age_seconds=181)
        with self.assertRaises(ValueError):
            LaunchWindow(max_age_seconds=0)
        with self.assertRaises(ValueError):
            LaunchWindow(max_age_seconds=60, min_age_seconds=60)

    def test_cli_rejects_max_age_above_180(self):
        with self.assertRaises(SystemExit):
            parse_args(["--max-age", "181"])
        args = parse_args(["--min-age", "30", "--max-age", "180"])
        self.assertEqual(args.min_age, 30)
        self.assertEqual(args.max_age, 180)

    def test_window_enforces_strict_3_minute_cutoff_and_pruning(self):
        window = LaunchWindow(max_age_seconds=180, min_age_seconds=0)
        now = 1_700_000_200.0
        fresh = LaunchEvent(
            event_id="solana:fresh",
            network="solana",
            venue="pump.fun",
            token="MintFresh",
            symbol="",
            name="",
            pair_or_tx="sig-fresh",
            block_or_slot=100,
            received_at_epoch=now - 30.0,
            event_time_epoch=now - 35.0,
        )
        boundary = LaunchEvent(
            event_id="bsc:boundary",
            network="bsc",
            venue="four.meme",
            token="0x1111111111111111111111111111111111111111",
            symbol="BND",
            name="Boundary",
            pair_or_tx="0xtx",
            block_or_slot=200,
            received_at_epoch=now - 180.0,
            event_time_epoch=now - 180.0,
        )
        stale = LaunchEvent(
            event_id="solana:stale",
            network="solana",
            venue="pump.fun",
            token="MintStale",
            symbol="",
            name="",
            pair_or_tx="sig-stale",
            block_or_slot=99,
            received_at_epoch=now - 5.0,
            event_time_epoch=now - 181.0,
        )
        self.assertTrue(window.add(fresh, now_epoch=now))
        self.assertTrue(window.add(boundary, now_epoch=now))
        self.assertFalse(window.add(stale, now_epoch=now))

        visible_ids = [e.event_id for e in window.visible(now_epoch=now)]
        self.assertEqual(visible_ids, ["solana:fresh", "bsc:boundary"])

        # Advance 1 second: boundary becomes 181s old and must be pruned.
        visible_after = [e.event_id for e in window.visible(now_epoch=now + 1.0)]
        self.assertEqual(visible_after, ["solana:fresh"])
        self.assertEqual(len(window), 1)

    def test_resolved_chain_time_drops_stale_event(self):
        window = LaunchWindow(max_age_seconds=180)
        now = 1_700_000_500.0
        ev = LaunchEvent(
            event_id="solana:delayed",
            network="solana",
            venue="pump.fun",
            token="resolving...",
            symbol="",
            name="",
            pair_or_tx="sig-delayed",
            block_or_slot=10,
            received_at_epoch=now - 2.0,
        )
        self.assertTrue(window.add(ev, now_epoch=now))
        # On-chain blockTime turns out to be 185s old -> must be evicted immediately.
        window.update_event_time("solana:delayed", now - 185.0, now_epoch=now)
        self.assertEqual(len(window), 0)

    def test_solana_pumpfun_create_filter(self):
        create_logs = [
            f"Program {PUMP_FUN} invoke [1]",
            "Program log: Instruction: Create",
            f"Program {PUMP_FUN} success",
        ]
        swap_logs = [
            f"Program {PUMP_FUN} invoke [1]",
            "Program log: Instruction: Buy",
            f"Program {PUMP_FUN} success",
        ]
        self.assertTrue(is_solana_pumpfun_create(create_logs, None))
        self.assertFalse(is_solana_pumpfun_create(create_logs, {"InstructionError": [0, "Custom"]}))
        self.assertFalse(is_solana_pumpfun_create(swap_logs, None))

        msg = {
            "params": {
                "result": {
                    "context": {"slot": 42},
                    "value": {"signature": "sig-create", "err": None, "logs": create_logs},
                }
            }
        }
        ev = decode_solana_launch_notification(msg, 1_700_000_000.0)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.network, "solana")
        self.assertEqual(ev.venue, "pump.fun")
        self.assertEqual(ev.block_or_slot, 42)

    def test_bsc_pancake_v2_and_v3_decoders(self):
        wbnb = "0xbb4cdb9cbd36b01bd1cbaebf2de08d9173bc095c"
        new_token = "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
        pair_addr = "0xbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"

        v2_log = {
            "transactionHash": "0xtxv2",
            "logIndex": "0x1",
            "blockNumber": "0x100",
            "topics": [
                PAIR_CREATED_TOPIC,
                "0x" + _abi_word_addr(wbnb),
                "0x" + _abi_word_addr(new_token),
            ],
            "data": "0x" + _abi_word_addr(pair_addr) + _abi_word_uint(1),
        }
        ev2 = decode_bsc_launch_log(v2_log, 1_700_000_000.0)
        self.assertIsNotNone(ev2)
        self.assertEqual(ev2.venue, "pancakeswap_v2")
        self.assertEqual(ev2.token, new_token)
        self.assertEqual(ev2.pair_or_tx, pair_addr)

        v3_log = {
            "transactionHash": "0xtxv3",
            "logIndex": "0x2",
            "blockNumber": "0x101",
            "topics": [
                POOL_CREATED_TOPIC,
                "0x" + _abi_word_addr(new_token),
                "0x" + _abi_word_addr(wbnb),
                "0x" + _abi_word_uint(2500),
            ],
            "data": "0x" + _abi_word_uint(50) + _abi_word_addr(pair_addr),
        }
        ev3 = decode_bsc_launch_log(v3_log, 1_700_000_000.0)
        self.assertIsNotNone(ev3)
        self.assertEqual(ev3.venue, "pancakeswap_v3")
        self.assertEqual(ev3.token, new_token)
        self.assertEqual(ev3.pair_or_tx, pair_addr)

    def test_bsc_four_meme_token_create_decoder(self):
        creator = "0x1111111111111111111111111111111111111111"
        token = "0x2222222222222222222222222222222222222222"
        name_enc = _abi_encode_string("Test Coin")
        sym_enc = _abi_encode_string("TST")
        # 8 head words = 256 bytes; name starts at 256, symbol starts after name
        name_offset = 8 * 32
        sym_offset = name_offset + (len(name_enc) // 2)
        launch_ts = 1_735_000_000
        data = (
            "0x"
            + _abi_word_addr(creator)
            + _abi_word_addr(token)
            + _abi_word_uint(7)
            + _abi_word_uint(name_offset)
            + _abi_word_uint(sym_offset)
            + _abi_word_uint(1_000_000_000)
            + _abi_word_uint(launch_ts)
            + _abi_word_uint(0)
            + name_enc
            + sym_enc
        )
        log = {
            "transactionHash": "0xtxfour",
            "logIndex": "0x0",
            "blockNumber": "0x200",
            "topics": [FOUR_MEME_TOKEN_CREATE_TOPIC],
            "data": data,
        }
        ev = decode_bsc_launch_log(log, 1_735_000_005.0)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.venue, "four.meme")
        self.assertEqual(ev.token, token)
        self.assertEqual(ev.name, "Test Coin")
        self.assertEqual(ev.symbol, "TST")
        self.assertEqual(ev.event_time_epoch, float(launch_ts))


    def test_window_require_chain_time_and_enrich_cap(self):
        from research.quant_lab.defi.live_launch_radar import LiveLaunchRadar

        window = LaunchWindow(max_age_seconds=180)
        now = 1_700_000_200.0
        rx_only = LaunchEvent(
            event_id="solana:rx",
            network="solana",
            venue="pump.fun",
            token="resolving...",
            symbol="",
            name="",
            pair_or_tx="sig-rx",
            block_or_slot=10,
            received_at_epoch=now - 2.0,
        )
        chained = LaunchEvent(
            event_id="solana:chain",
            network="solana",
            venue="pump.fun",
            token="MintChain",
            symbol="",
            name="",
            pair_or_tx="sig-chain",
            block_or_slot=11,
            received_at_epoch=now - 2.0,
            event_time_epoch=now - 4.0,
        )
        window.add(rx_only, now_epoch=now)
        window.add(chained, now_epoch=now)
        self.assertEqual(window.unresolved_count(), 1)
        self.assertEqual(
            [e.event_id for e in window.visible(now_epoch=now, require_chain_time=True)],
            ["solana:chain"],
        )

        radar = LiveLaunchRadar(networks=["solana"], max_pending_enrich=1)

        async def _dummy():
            await asyncio.sleep(0.05)

        async def _run():
            radar._spawn_enrich(_dummy())
            radar._spawn_enrich(_dummy())
            self.assertEqual(radar.enrich_dropped, 1)
            await asyncio.gather(*list(radar._enrich_tasks), return_exceptions=True)

        import asyncio

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
