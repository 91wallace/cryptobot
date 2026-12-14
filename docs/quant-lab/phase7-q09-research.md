# Phase 7 Q09 Derivatives Positioning Alpha Research

- **Dev Window:** `2022-01-01..2024-05-29` | **Embargo:** 7d | **Purged Val Window:** `2024-06-06..2025-05-29` | **Holdout:** `>= 2025-05-30 (UNTOUCHED)`
- **Active Hypotheses Tested:** 264 (11 factors x 4 assets x 2 primary TFs x 3 horizons) | **Q09-09 Liquidation Slots:** 24 (`DATA_INSUFFICIENT`) | **1h Diagnostic:** 44
- **Val Same Pre-Registered Direction:** 126 / 264 (Dev+Val same: 85)
- **Val HAC p < 0.05:** 31 | **Coherent BH (m=264) q <= 0.10:** 17 | **Coherent Dependent BY (m=264) q <= 0.10:** 0 | **Holm p <= 0.10:** 0
- **Qualified Candidates:** 0 | **Overall Classification:** **`EDGE_NOT_DEMONSTRATED`**

## Results by Asset (Purged+Embargoed Val)

| Asset | Tested | Same Pre-Reg Dir | HAC p<0.05 | BY q<=0.10 (m=264) | Net 1x > 0 bps | Max |Partial IC| |
|---|---:|---:|---:|---:|---:|---:|
| BTC | 66 | 31 | 13 | 0 | 25 | 0.10598 |
| ETH | 66 | 38 | 6 | 0 | 27 | 0.14656 |
| SOL | 66 | 24 | 2 | 0 | 22 | 0.13547 |
| BNB | 66 | 33 | 10 | 0 | 25 | 0.20226 |

## Results by Horizon (Purged+Embargoed Val)

| Horizon | Tested | Same Pre-Reg Dir | HAC p<0.05 | BY q<=0.10 (m=264) | Net 1x > 0 bps |
|---|---:|---:|---:|---:|---:|
| 24h | 88 | 42 | 6 | 0 | 30 |
| 72h | 88 | 43 | 11 | 0 | 38 |
| 168h | 88 | 41 | 14 | 0 | 31 |

## Top 5 VectorBT Portfolio Screenings vs Benchmarks (Val)

| Hypothesis | Val IC | Val Partial IC | Val BY q(264) | VBT 1x Ret% / Sharpe | VBT 1.5x Sharpe | B&H Ret% / Sharpe | EMA50 Sharpe | Qualifies NT |
|---|---:|---:|---:|---|---:|---|---:|---|
| `H_P7_Q09_12_COMPOSITE_POSITIONING_BNB_1d_h7` | 0.1342 | 0.2023 | 1.0000 | 1.53% / 0.18 | 0.07 | -5.23% / 0.15 | 0.28 | `False` |
| `H_P7_Q09_12_COMPOSITE_POSITIONING_BNB_4h_h42` | 0.1482 | 0.1337 | 1.0000 | 0.15% / 0.13 | -0.46 | -3.34% / 0.15 | 0.86 | `False` |
| `H_P7_Q09_05_FUNDING_COND_CONTINUATION_BNB_4h_h42` | 0.1514 | 0.1326 | 1.0000 | -58.09% / -2.10 | -2.70 | -3.34% / 0.15 | 0.86 | `False` |
| `H_P7_Q09_04_FUNDING_EXTREME_REVERSAL_SOL_1d_h1` | 0.0998 | 0.1116 | 1.0000 | -48.90% / -2.34 | -2.41 | -2.23% / 0.41 | 0.59 | `False` |
| `H_P7_Q09_05_FUNDING_COND_CONTINUATION_BNB_4h_h18` | 0.1153 | 0.1052 | 1.0000 | -58.09% / -2.10 | -2.70 | -3.34% / 0.15 | 0.86 | `False` |
