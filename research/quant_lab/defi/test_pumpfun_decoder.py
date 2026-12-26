import base64
import struct
import unittest

from research.quant_lab.defi.pumpfun_decoder import (
    BONDING_CURVE_DISCRIMINATOR,
    PUMP_FUN_PROGRAM,
    decode_bonding_curve_account,
    decode_pumpfun_create_tx,
    decode_pumpfun_trade_tx,
    summarize_mint_cohort,
)


def _make_curve_b64(v_tok_ui=1_000_000_000, v_sol=32.0, r_tok_ui=720_000_000, r_sol=2.0, complete=False) -> str:
    payload = BONDING_CURVE_DISCRIMINATOR + struct.pack(
        "<QQQQQ?",
        int(v_tok_ui * 1_000_000),
        int(v_sol * 1_000_000_000),
        int(r_tok_ui * 1_000_000),
        int(r_sol * 1_000_000_000),
        1_000_000_000 * 1_000_000,
        complete,
    ) + (b"\x00" * 150)
    return base64.b64encode(payload).decode("ascii")


class PumpFunDecoderTests(unittest.TestCase):
    def test_decode_bonding_curve_account_valid_and_invalid(self):
        b64 = _make_curve_b64(v_tok_ui=950_000_000, v_sol=35.0, r_tok_ui=670_000_000, r_sol=5.0, complete=False)
        decoded = decode_bonding_curve_account(b64)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded["virtual_sol_reserves"], 35.0)
        self.assertEqual(decoded["real_sol_reserves"], 5.0)
        self.assertFalse(decoded["complete"])
        self.assertAlmostEqual(decoded["progress_pct"], round(5.0 / 85.0 * 100.0, 2), places=2)

        self.assertIsNone(decode_bonding_curve_account(b"\x00" * 60))
        self.assertIsNone(decode_bonding_curve_account(BONDING_CURVE_DISCRIMINATOR + b"\x00" * 10))

        # Zero-lamport Mayhem/custom curve guard: r_sol=5.32 but account only holds rent (0.00086 SOL)
        mayhem = decode_bonding_curve_account(_make_curve_b64(r_sol=5.32), account_lamports=860_050)
        self.assertIsNotNone(mayhem)
        self.assertEqual(mayhem["real_sol_reserves"], 0.0)

    def test_decode_create_tx_with_dev_buy(self):
        creator = "CreatorWallet111"
        curve = "CurvePDA111"
        mint = "MintAddress111pump"
        tx = {
            "slot": 123,
            "blockTime": 1_735_000_000,
            "transaction": {"message": {"accountKeys": [{"pubkey": creator}, {"pubkey": curve}]}},
            "meta": {
                "err": None,
                "logMessages": [
                    f"Program {PUMP_FUN_PROGRAM} invoke [1]",
                    "Program log: Instruction: CreateV2",
                    "Program log: Instruction: Buy",
                ],
                "preBalances": [1_000_000_000, 0],
                "postBalances": [790_000_000, 200_000_000],
                "postTokenBalances": [
                    {"mint": mint, "owner": curve, "uiTokenAmount": {"uiAmount": 990_000_000.0}},
                    {"mint": mint, "owner": creator, "uiTokenAmount": {"uiAmount": 10_000_000.0}},
                ],
            },
        }
        info = decode_pumpfun_create_tx(tx)
        self.assertIsNotNone(info)
        self.assertEqual(info["mint"], mint)
        self.assertEqual(info["creator"], creator)
        self.assertEqual(info["curve_pda"], curve)
        self.assertEqual(info["creator_initial_tokens"], 10_000_000.0)
        self.assertAlmostEqual(info["creator_initial_sol_spent"], 0.21, places=4)

    def test_trade_decoder_and_cohort_summary_exclude_creator_failures_and_transfers(self):
        creator = "Creator1"
        curve = "Curve1"
        mint = "Mint1pump"
        create_info = {
            "mint": mint,
            "creator": creator,
            "curve_pda": curve,
            "creator_initial_sol_spent": 0.5,
        }

        def make_tx(actor, tok_pre, tok_post, sol_pre, sol_post, instr="Buy", err=None, with_pump=True):
            logs = ([f"Program {PUMP_FUN_PROGRAM} invoke [1]"] if with_pump else []) + [
                f"Program log: Instruction: {instr}"
            ]
            return {
                "blockTime": 1_735_000_010,
                "transaction": {"message": {"accountKeys": [{"pubkey": actor}, {"pubkey": curve}]}},
                "meta": {
                    "err": err,
                    "logMessages": logs,
                    "preBalances": [int(sol_pre * 1e9), 1_000_000_000],
                    "postBalances": [int(sol_post * 1e9), 1_000_000_000],
                    "preTokenBalances": [{"mint": mint, "owner": actor, "uiTokenAmount": {"uiAmount": tok_pre}}],
                    "postTokenBalances": [{"mint": mint, "owner": actor, "uiTokenAmount": {"uiAmount": tok_post}}],
                },
            }

        raw_txs = [
            # Creator self-buy -> excluded from unique_buyers
            make_tx(creator, 0, 5_000_000, 5.0, 4.5, "Buy"),
            # 5 distinct external buyers (one buys twice -> still 5 unique buyers)
            make_tx("BuyerA", 0, 2_000_000, 2.0, 1.5, "Buy"),
            make_tx("BuyerA", 2_000_000, 3_000_000, 1.5, 1.2, "Buy"),
            make_tx("BuyerB", 0, 2_500_000, 2.0, 1.4, "Buy"),
            make_tx("BuyerC", 0, 2_500_000, 2.0, 1.4, "Buy"),
            make_tx("BuyerD", 0, 2_500_000, 2.0, 1.4, "Buy"),
            make_tx("BuyerE", 0, 2_500_000, 2.0, 1.4, "Buy"),
            # Failed tx -> ignored from valid trades & buyers
            make_tx("BuyerF", 0, 1_000_000, 2.0, 1.8, "Buy", err={"InstructionError": [0, "Custom"]}),
            # Plain transfer (no Pump.fun program) -> classified TRANSFER, not BUY
            make_tx("TransferRecipient", 0, 1_000_000, 1.0, 0.99999, "Transfer", with_pump=False),
            # Seller
            make_tx("BuyerB", 2_500_000, 500_000, 1.4, 1.8, "Sell"),
        ]

        decoded = [decode_pumpfun_trade_tx(tx, mint, curve) for tx in raw_txs]
        self.assertEqual(decoded[7]["kind"], "FAILED")
        self.assertEqual(decoded[8]["kind"], "TRANSFER")
        self.assertEqual(decoded[9]["kind"], "SELL")

        curve_state = decode_bonding_curve_account(_make_curve_b64(r_sol=3.2))
        summary = summarize_mint_cohort(create_info, curve_state, decoded)
        self.assertEqual(summary["unique_buyers"], 5)
        self.assertEqual(summary["unique_sellers"], 1)
        self.assertEqual(summary["failed_tx_count"], 1)
        self.assertFalse(summary["creator_sold"])
        self.assertEqual(summary["real_sol_reserves"], 3.2)
        self.assertAlmostEqual(summary["external_sol_inflow"], 2.7, places=4)

    def test_routed_v2_trade_with_loaded_addresses_and_curve_sol_counterparty(self):
        curve = "7SmpPRMXuw"
        mint = "MintRoutedPump"
        relayer = "FHpcNSe6tb"
        trader = "8MN3qDnVAi"
        tx = {
            "blockTime": 1_798_260_790,
            "transaction": {"message": {"accountKeys": [relayer, curve]}},
            "meta": {
                "err": None,
                "loadedAddresses": {"writable": [trader], "readonly": []},
                "logMessages": [
                    f"Program {PUMP_FUN_PROGRAM} invoke [2]",
                    "Program log: Instruction: SellV2",
                ],
                "preBalances": [1_000_000_000, 4_442_000_000, 0],
                "postBalances": [999_995_000, 4_425_000_000, 0],
                "preTokenBalances": [
                    {"mint": mint, "owner": trader, "uiTokenAmount": {"uiAmount": 40_052_699.0}},
                    {"mint": mint, "owner": curve, "uiTokenAmount": {"uiAmount": 910_159_768.0}},
                ],
                "postTokenBalances": [
                    {"mint": mint, "owner": trader, "uiTokenAmount": {"uiAmount": 39_541_849.0}},
                    {"mint": mint, "owner": curve, "uiTokenAmount": {"uiAmount": 910_670_617.0}},
                ],
            },
        }
        decoded = decode_pumpfun_trade_tx(tx, mint, curve)
        self.assertEqual(decoded["kind"], "SELL")
        self.assertEqual(decoded["actor"], trader)
        self.assertAlmostEqual(decoded["sol_delta"], 0.017, places=4)

    def test_composite_multi_buyer_transaction_credits_all_buyers(self):
        creator = "CreatorX"
        curve = "CurveX"
        mint = "MintComposite"
        tx = {
            "blockTime": 1_798_260_900,
            "transaction": {"message": {"accountKeys": [creator, "Buyer1", "Buyer2", curve]}},
            "meta": {
                "err": None,
                "logMessages": [
                    f"Program {PUMP_FUN_PROGRAM} invoke [1]",
                    "Program log: Instruction: Buy",
                ],
                "preBalances": [5_000_000_000, 2_000_000_000, 2_000_000_000, 1_000_000_000],
                "postBalances": [4_999_990_000, 1_500_000_000, 1_200_000_000, 2_300_000_000],
                "preTokenBalances": [
                    {"mint": mint, "owner": curve, "uiTokenAmount": {"amount": "900000000000000", "decimals": 6}},
                ],
                "postTokenBalances": [
                    {"mint": mint, "owner": curve, "uiTokenAmount": {"amount": "850000000000000", "decimals": 6}},
                    {"mint": mint, "owner": "Buyer1", "uiTokenAmount": {"amount": "20000000000000", "decimals": 6}},
                    {"mint": mint, "owner": "Buyer2", "uiTokenAmount": {"amount": "30000000000000", "decimals": 6}},
                ],
            },
        }
        decoded = decode_pumpfun_trade_tx(tx, mint, curve)
        self.assertEqual(len(decoded["participants"]), 2)
        summary = summarize_mint_cohort(
            {"mint": mint, "creator": creator, "curve_pda": curve, "creator_initial_sol_spent": 0.0},
            None,
            [decoded],
            sample_complete=True,
        )
        self.assertEqual(summary["unique_buyers"], 2)
        self.assertTrue(summary["sample_complete"])


if __name__ == "__main__":
    unittest.main()
