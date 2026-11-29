# Phase 6 Trade Flow Confirmatory Report (Q08-A)

- **Expanded Pre-Holdout Window:** `2024-12-01` to `2025-05-29` (180 days, strictly `< 2025-05-30T00:00:00Z`)
- **Pilot Window (Separated):** `2025-04-01` to `2025-04-30` (30 days)
- **Independent Non-Pilot Window:** `2024-12-01..2025-03-31` + `2025-05-01..2025-05-29` (150 days)
- **Primary Reference:** `H_P5_TF_BTCUSDT_5m_F06_AGGR_PERSISTENCE_h3`

## Non-Pilot (150d) Confirmatory Summary Across 17 Frozen Hypotheses

- **Matching Frozen Direction:** 16 / 17
- **HAC p < 0.05:** 11 / 17
- **BH-FDR (m=17) q <= 0.10:** 11 / 17
- **BY-FDR (m=17, dependent) q <= 0.10:** 9 / 17
- **Statistically Confirmed (Pre-Registered Criteria):** 2 / 17
- **Taker Net Expectancy > 0 bps:** 0 / 17

## Frozen 17 Hypotheses: Pilot (30d) vs Non-Pilot (150d)

| Hypothesis | Dir | Pilot IC | Non-Pilot IC | Non-Pilot Partial IC | HAC p | BY q(17) | Non-Pilot Gross (bps) | Non-Pilot Net Taker (bps) | Months Same Sign |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `H_P5_TF_BTCUSDT_5m_F06_AGGR_PERSISTENCE_h3` | REVERSAL | -0.04859 | -0.02956 | -0.01688 | 0.008662 | 0.06331 | 0.46 | -3.48 | 6/6 |
| `H_P5_TF_SOLUSDT_1m_F01_TFI_h15` | REVERSAL | -0.02266 | -0.01081 | -0.00281 | 0.000577 | 0.00675 | 0.99 | -8.10 | 6/6 |
| `H_P5_TF_BTCUSDT_1m_F01_TFI_h15` | REVERSAL | -0.02321 | -0.01735 | -0.00677 | 0.000530 | 0.00675 | 0.12 | -6.36 | 6/6 |
| `H_P5_TF_SOLUSDT_1m_F06_AGGR_PERSISTENCE_h5` | REVERSAL | -0.03363 | -0.01736 | -0.00767 | 0.000013 | 0.00038 | 0.56 | -6.54 | 6/6 |
| `H_P5_TF_BTCUSDT_1m_F06_AGGR_PERSISTENCE_h5` | REVERSAL | -0.02804 | -0.02363 | -0.00942 | 0.000244 | 0.00476 | 0.28 | -4.72 | 6/6 |
| `H_P5_TF_BTCUSDT_1m_F02_CVD_h5` | REVERSAL | -0.03385 | -0.03490 | -0.01680 | 0.000004 | 0.00023 | 0.18 | -3.46 | 6/6 |
| `H_P5_TF_BTCUSDT_1m_F09_APPARENT_ABSORPTION_PROXY_h15` | REVERSAL | -0.02006 | -0.01333 | -0.00516 | 0.014785 | 0.09606 | 0.13 | -6.35 | 6/6 |
| `H_P5_TF_BTCUSDT_1m_F06_AGGR_PERSISTENCE_h15` | REVERSAL | -0.02879 | -0.02353 | -0.00884 | 0.005859 | 0.04894 | 0.44 | -5.49 | 6/6 |
| `H_P5_TF_BTCUSDT_15m_F09_APPARENT_ABSORPTION_PROXY_h4` | REVERSAL | -0.04799 | -0.01696 | -0.00671 | 0.948523 | 1.00000 | 0.04 | -6.54 | 6/6 |
| `H_P5_TF_SOLUSDT_1m_F02_CVD_h5` | REVERSAL | -0.03369 | -0.01997 | -0.00673 | 0.001985 | 0.01935 | 0.33 | -4.71 | 6/6 |
| `H_P5_TF_SOLUSDT_1m_F03_REL_AGGR_VOL_h15` | REVERSAL | -0.02369 | -0.01290 | -0.00616 | 0.117560 | 0.54219 | 1.01 | -8.10 | 6/6 |
| `H_P5_TF_BTCUSDT_5m_F09_APPARENT_ABSORPTION_PROXY_h3` | REVERSAL | -0.03168 | -0.02230 | -0.01647 | 0.025421 | 0.13513 | 0.11 | -6.37 | 6/6 |
| `H_P5_TF_ETHUSDT_1m_F08_FLOW_PRICE_IMPACT_h5` | CONTINUATION | 0.01758 | 0.00147 | 0.00198 | 0.385339 | 1.00000 | 0.14 | -1.93 | 5/6 |
| `H_P5_TF_BTCUSDT_5m_F09_APPARENT_ABSORPTION_PROXY_h12` | REVERSAL | -0.02781 | -0.01395 | -0.00801 | 0.250199 | 1.00000 | -1.20 | -7.62 | 6/6 |
| `H_P5_TF_BTCUSDT_5m_F01_TFI_h12` | REVERSAL | -0.02992 | -0.01936 | -0.01011 | 0.120543 | 0.54219 | -1.05 | -7.50 | 6/6 |
| `H_P5_TF_BTCUSDT_1m_F03_REL_AGGR_VOL_h15` | REVERSAL | -0.02480 | -0.02102 | -0.00819 | 0.021361 | 0.12490 | 0.12 | -6.37 | 6/6 |
| `H_P5_TF_ETHUSDT_1m_F10_EXTREME_FLOW_REV_h5` | REVERSAL | -0.01097 | 0.00300 | 0.01726 | 0.537665 | 1.00000 | -0.09 | -0.43 | 1/6 |
