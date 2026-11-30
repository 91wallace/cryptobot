# Phase 8 Q10 Broad-Universe Momentum & Market Breadth Research

- **Dev:** `2021-06-01..2024-05-29` | **Embargo:** 30d | **Purged Val:** `2024-06-29..2025-05-29` | **Holdout:** `>= 2025-05-30 (UNTOUCHED)`
- **Active Hypotheses Tested:** 66 (`11` strategies x `3` PIT universe sizes `15/30/50` x `2` cadences `W/M`)
- **Prefix-Invariance Causality:** `all_causal = True`
- **Val Beat EW-PIT Sharpe:** 25 / 66 | **Val Beat BTC B&H Sharpe:** 3 / 66
- **Val Excess BY-FDR (m=66) <= 0.10:** 0 | **Qualified Candidates:** 0
- **Overall Classification:** **`EDGE_NOT_DEMONSTRATED`**

## Subfamily Summary (Purged+Embargoed Val)

| Subfamily | Best Hypothesis | Dev 1x Sharpe | Val 1.5x Sharpe | Val 1x CAGR% | Val 1x MaxDD% | Beat EW-PIT | Beat BTC B&H | BY Excess<=0.10 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `Q10_A_CSMOM` | `H_P8_Q10_A1_CSMOM_30D_TOP20_N15_M` | 0.255 | 1.336 | 124.30% | -47.05% | 7/12 | 0/12 | 0 |
| `Q10_B_ROTATION` | `H_P8_Q10_B1_ROTATION_TOP3_N15_W` | 0.128 | 0.937 | 62.06% | -38.94% | 3/12 | 0/12 | 0 |
| `Q10_C_BREADTH` | `H_P8_Q10_C2_BREADTH_MOM30_EWPIT_N15_M` | 0.090 | 1.768 | 106.78% | -24.21% | 4/18 | 2/18 | 0 |
| `Q10_D_DIV_TSMOM` | `H_P8_Q10_D2_DIV_TSMOM_60D_INVVOL_N15_W` | -0.058 | 1.127 | 48.69% | -22.61% | 10/12 | 0/12 | 0 |
| `Q10_E_DUAL_MOM` | `H_P8_Q10_E1_DUAL_MOM_30D_TOP20_N15_M` | -0.008 | 1.463 | 127.07% | -28.49% | 1/12 | 1/12 | 0 |

## Top 10 Hypotheses by Val 1.5x Cost-Stressed Sharpe

| Hypothesis | Dev 1x Sh | Val 1x Sh | Val 1.5x Sh | Val 2x Sh | Val CAGR% | Val MaxDD% | Turn/yr | BY Excess q(66) | Qualifies |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `H_P8_Q10_C2_BREADTH_MOM30_EWPIT_N15_M` | 0.090 | 1.781 | 1.768 | 1.755 | 106.78% | -24.21% | 4.74 | 1.0000 | `False` |
| `H_P8_Q10_E1_DUAL_MOM_30D_TOP20_N15_M` | -0.008 | 1.479 | 1.463 | 1.447 | 127.07% | -28.49% | 9.84 | 1.0000 | `False` |
| `H_P8_Q10_C2_BREADTH_MOM30_EWPIT_N30_M` | 0.271 | 1.464 | 1.452 | 1.441 | 80.95% | -30.50% | 4.32 | 1.0000 | `False` |
| `H_P8_Q10_A1_CSMOM_30D_TOP20_N15_M` | 0.255 | 1.364 | 1.336 | 1.308 | 124.30% | -47.05% | 19.31 | 1.0000 | `False` |
| `H_P8_Q10_C1_BREADTH_EMA50_BTC_N15_M` | 0.520 | 1.238 | 1.208 | 1.179 | 30.86% | -12.80% | 5.46 | 1.0000 | `False` |
| `H_P8_Q10_C1_BREADTH_EMA50_BTC_N30_M` | 0.496 | 1.238 | 1.208 | 1.179 | 30.86% | -12.80% | 5.46 | 1.0000 | `False` |
| `H_P8_Q10_D2_DIV_TSMOM_60D_INVVOL_N15_W` | -0.058 | 1.167 | 1.127 | 1.087 | 48.69% | -22.61% | 13.03 | 1.0000 | `False` |
| `H_P8_Q10_B1_ROTATION_TOP3_N15_W` | 0.128 | 0.978 | 0.937 | 0.896 | 62.06% | -38.94% | 28.71 | 1.0000 | `False` |
| `H_P8_Q10_D1_DIV_TSMOM_30D_EWPIT_N15_M` | 0.029 | 0.905 | 0.885 | 0.865 | 33.27% | -30.44% | 6.47 | 1.0000 | `False` |
| `H_P8_Q10_A1_CSMOM_30D_TOP20_N15_W` | 0.705 | 0.939 | 0.879 | 0.819 | 55.77% | -56.82% | 40.94 | 1.0000 | `False` |
