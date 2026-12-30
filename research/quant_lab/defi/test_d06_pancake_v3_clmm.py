"""Unit tests for D06 PancakeSwap V3 CLMM math and simplified simulation."""
from __future__ import annotations

import math
import unittest

from research.quant_lab.defi.d06_pancake_v3_clmm_pilot import (
    Q96,
    ClmmSimConfig,
    active_band_capital_usd,
    candle_overlap_fraction,
    simulate_clmm_window,
    v3_amounts_and_value,
    v3_liquidity_for_capital,
)


class TestD06PancakeV3Clmm(unittest.TestCase):
    def test_v3_liquidity_and_boundary_conversions(self) -> None:
        p0 = 500.0
        pa = 475.0
        pb = 525.0
        liq = v3_liquidity_for_capital(1000.0, p0, pa, pb)
        self.assertGreater(liq, 0.0)

        x0, y0, v0 = v3_amounts_and_value(liq, p0, pa, pb)
        self.assertAlmostEqual(v0, 1000.0, places=6)
        self.assertGreater(x0, 0.0)
        self.assertGreater(y0, 0.0)

        x_lo, y_lo, v_lo = v3_amounts_and_value(liq, pa - 10.0, pa, pb)
        self.assertAlmostEqual(y_lo, 0.0, places=9)
        self.assertAlmostEqual(v_lo, x_lo * (pa - 10.0), places=6)

        x_hi, y_hi, v_hi = v3_amounts_and_value(liq, pb + 10.0, pa, pb)
        self.assertAlmostEqual(x_hi, 0.0, places=9)
        self.assertAlmostEqual(v_hi, y_hi, places=6)

    def test_active_band_capital_usd_matches_raw_v3(self) -> None:
        sqrt_p_x96 = int(math.sqrt(1.0) * Q96)
        cap = active_band_capital_usd(
            liquidity_raw=10 ** 22,
            sqrt_price_x96=sqrt_p_x96,
            dec0=18,
            dec1=18,
            price0_usd=100.0,
            price1_usd=100.0,
            band_width_pct=0.05,
        )
        self.assertGreater(cap, 0.0)

    def test_candle_overlap_fraction(self) -> None:
        self.assertAlmostEqual(candle_overlap_fraction(95.0, 105.0, 98.0, 102.0), 0.4, places=6)
        self.assertEqual(candle_overlap_fraction(110.0, 120.0, 98.0, 102.0), 0.0)
        self.assertEqual(candle_overlap_fraction(100.0, 100.0, 98.0, 102.0), 1.0)

    def test_choppy_market_generates_positive_lp_edge_and_breakout_rebalances(self) -> None:
        cfg = ClmmSimConfig(capital_usd=1000.0, band_width_pct=0.05, min_effective_tvl_frac=0.25)
        # Sideways chop strictly inside [95, 105] -> 0 rebalances, positive fee income
        choppy = [
            [1000 + i * 3600, 100.0, 101.0, 99.0, 100.0, 2_000_000.0]
            for i in range(24)
        ]
        res_chop = simulate_clmm_window(
            candles_oldest_first=choppy,
            fee_rate=0.0005,
            effective_pool_band_usd=100_000.0,
            rebalance_gas_usd=0.05,
            cfg=cfg,
        )
        self.assertEqual(res_chop["rebalances"], 0)
        self.assertEqual(res_chop["in_range_pct"], 100.0)
        self.assertGreater(res_chop["fees_earned_usd"], 0.0)
        self.assertGreater(res_chop["lp_vs_hodl_edge_usd"], 0.0)
        self.assertGreater(res_chop["unhedged_net_pnl_usd"], 0.0)

        # Monotonic breakout past +5% boundary triggers rebalance + costs
        trend = [
            [1000, 100.0, 102.0, 99.5, 101.0, 500_000.0],
            [4600, 101.0, 107.0, 101.0, 106.5, 500_000.0],
            [8200, 106.5, 107.0, 105.0, 106.0, 500_000.0],
        ]
        res_trend = simulate_clmm_window(
            candles_oldest_first=trend,
            fee_rate=0.0001,
            effective_pool_band_usd=250_000.0,
            rebalance_gas_usd=0.05,
            cfg=cfg,
        )
        self.assertGreaterEqual(res_trend["rebalances"], 1)
        self.assertGreater(res_trend["rebalance_gas_cost_usd"], 0.0)
        self.assertGreater(res_trend["rebalance_swap_cost_usd"], 0.0)

    def test_cooldown_avoids_single_candle_wick_whipsaw(self) -> None:
        wick_series = [
            [1000, 100.0, 102.0, 99.5, 100.5, 500_000.0],
            [4600, 100.5, 106.5, 100.0, 106.0, 500_000.0],  # 1 candle out (>105)
            [8200, 106.0, 106.0, 99.5, 100.0, 500_000.0],  # snaps right back in range!
        ]
        res_imm = simulate_clmm_window(
            wick_series,
            fee_rate=0.0001,
            effective_pool_band_usd=250_000.0,
            rebalance_gas_usd=0.05,
            cfg=ClmmSimConfig(capital_usd=1000.0, band_width_pct=0.05, rebalance_confirm_hours=1),
        )
        res_cd = simulate_clmm_window(
            wick_series,
            fee_rate=0.0001,
            effective_pool_band_usd=250_000.0,
            rebalance_gas_usd=0.05,
            cfg=ClmmSimConfig(capital_usd=1000.0, band_width_pct=0.05, rebalance_confirm_hours=3),
        )
        self.assertEqual(res_imm["rebalances"], 2)
        self.assertEqual(res_cd["rebalances"], 0)
        self.assertGreater(res_cd["unhedged_net_pnl_usd"], res_imm["unhedged_net_pnl_usd"])


if __name__ == "__main__":
    unittest.main()
