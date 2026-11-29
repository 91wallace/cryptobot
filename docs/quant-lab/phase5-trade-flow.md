# Phase 5 — `Q08-A` Trade Flow Imbalance Research Report

- **Generated UTC:** `2026-11-29T14:40:12.128541+00:00`
- **Pilot Window (Strictly inside Dev+Val < 2025-05-30):** `2025-04-01 .. 2025-04-30`
- **Internal Split:** `pilot_dev <= 2025-04-20`, `pilot_val >= 2025-04-21`
- **Overall Classification:** **`EDGE_NOT_DEMONSTRATED`**

## 1. Ingestion Pilot Manifest (Binance Vision UM Futures `aggTrades`)

| Symbol | Days (SHA-256 Verified) | 1m Bars | AggTrades | Individual Trades (`last-first+1`) | Parquet Size (MB) | Max Trade Gap (s) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| `BTCUSDT` | 30/30 | 43,200 | 47,606,423 | 111,109,359 | 4.311 | 8.54 |
| `ETHUSDT` | 30/30 | 43,200 | 49,782,773 | 150,572,518 | 5.001 | 7.57 |
| `SOLUSDT` | 30/30 | 43,200 | 14,748,455 | 81,978,564 | 4.107 | 53.03 |

## 2. Pre-Registered Budget, Causality & Cumulative BH-FDR

- **Pre-Registered Tests:** `210` (`10` factors x `7` coherent TF-horizon pairs x `3` symbols)
- **Excluded Control Benchmarks:** `105` (`C01..C04` OHLCV + `C05_RANDOM_MATCHED`)
- **Cumulative BH-FDR Denominator:** `447` (prior) + `210` (Phase 5) = **`657`**
- **Family BH-FDR Significant (`q <= 0.10`):** `17`
- **Cumulative BH-FDR Significant (`q <= 0.10`):** `17`
- **Continuation (`IC > 0`) vs Reversal (`IC < 0`):** `50` / `160`
- **Qualified (`q_cum <= 0.10` AND positive conservative net expectancy AND Dev/Val sign match):** **`0`**
- **Prefix-Invariance Checkframes Passed:** `True`

## 3. Top 15 Trade Flow Hypotheses by |Spearman IC|

| Hypothesis ID | Spearman IC | Partial IC (vs OHLCV) | Delta R^2 | HAC t-stat | p-value | q_FDR (Cum) | Net Trade (bps) | Regime |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `H_P5_TF_ETHUSDT_1h_F08_FLOW_PRICE_IMPACT_h4` | -0.10139 | -0.12809 | 0.009699 | -1.26 | 0.2071 | 0.7304 | +13.50 | `REVERSAL` |
| `H_P5_TF_BTCUSDT_15m_F02_CVD_h16` | -0.07235 | -0.05333 | 0.003218 | -1.35 | 0.1781 | 0.6831 | +4.34 | `REVERSAL` |
| `H_P5_TF_ETHUSDT_1h_F06_AGGR_PERSISTENCE_h4` | -0.06188 | -0.07306 | 0.002136 | -0.56 | 0.5789 | 0.9414 | +9.56 | `REVERSAL` |
| `H_P5_TF_BTCUSDT_1h_F07_PRICE_FLOW_DIV_h4` | -0.05608 | -0.05161 | 0.010004 | -1.59 | 0.1123 | 0.5271 | +4.80 | `REVERSAL` |
| `H_P5_TF_SOLUSDT_5m_F08_FLOW_PRICE_IMPACT_h12` | +0.05526 | +0.06330 | 0.005388 | +2.14 | 0.0326 | 0.2431 | -1.10 | `CONTINUATION` |
| `H_P5_TF_SOLUSDT_15m_F02_CVD_h4` | -0.04920 | -0.04344 | 0.001365 | -0.81 | 0.4165 | 0.8736 | -4.52 | `REVERSAL` |
| `H_P5_TF_BTCUSDT_5m_F06_AGGR_PERSISTENCE_h3` | -0.04859 | -0.04231 | 0.001500 | -3.44 | 0.0006 | 0.0164 | -2.71 | `REVERSAL` |
| `H_P5_TF_BTCUSDT_15m_F09_APPARENT_ABSORPTION_PROXY_h4` | -0.04799 | -0.04241 | 0.001487 | -2.89 | 0.0039 | 0.0673 | -3.94 | `REVERSAL` |
| `H_P5_TF_BTCUSDT_5m_F07_PRICE_FLOW_DIV_h12` | -0.04790 | -0.05933 | 0.000804 | -1.07 | 0.2859 | 0.8098 | -6.17 | `REVERSAL` |
| `H_P5_TF_BTCUSDT_5m_F06_AGGR_PERSISTENCE_h12` | -0.04585 | -0.04177 | 0.001047 | -1.96 | 0.0495 | 0.3197 | -5.45 | `REVERSAL` |
| `H_P5_TF_SOLUSDT_15m_F06_AGGR_PERSISTENCE_h16` | -0.04474 | -0.04272 | 0.002537 | -1.38 | 0.1681 | 0.6708 | +9.71 | `REVERSAL` |
| `H_P5_TF_BTCUSDT_1h_F03_REL_AGGR_VOL_h4` | -0.04472 | -0.02542 | 0.000223 | +0.26 | 0.7924 | 0.9979 | -10.99 | `REVERSAL` |
| `H_P5_TF_BTCUSDT_15m_F01_TFI_h4` | -0.04437 | -0.02599 | 0.000669 | -2.18 | 0.0295 | 0.2337 | -3.92 | `REVERSAL` |
| `H_P5_TF_ETHUSDT_15m_F08_FLOW_PRICE_IMPACT_h16` | -0.04425 | -0.14070 | 0.004746 | +0.04 | 0.9660 | 0.9998 | -2.55 | `REVERSAL` |
| `H_P5_TF_SOLUSDT_15m_F02_CVD_h16` | -0.04369 | -0.04474 | 0.004258 | -1.65 | 0.0997 | 0.5076 | +15.14 | `REVERSAL` |

## 4. VectorBT Diagnostic Screening (Top 5 Partial IC)

| Hypothesis | Direction | Spearman IC | Cum q_FDR | VectorBT Net Return % | MaxDD % | Trades |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| `H_P5_TF_ETHUSDT_15m_F08_FLOW_PRICE_IMPACT_h16` | CONTINUATION | -0.04425 | 0.9998 | -32.14% | -35.22% | 553 |
| `H_P5_TF_ETHUSDT_1h_F08_FLOW_PRICE_IMPACT_h4` | REVERSAL | -0.10139 | 0.7304 | -11.75% | -24.41% | 151 |
| `H_P5_TF_ETHUSDT_1h_F06_AGGR_PERSISTENCE_h4` | REVERSAL | -0.06188 | 0.9414 | -19.66% | -23.73% | 125 |
| `H_P5_TF_SOLUSDT_5m_F08_FLOW_PRICE_IMPACT_h12` | CONTINUATION | +0.05526 | 0.2431 | -77.23% | -77.58% | 1660 |
| `H_P5_TF_ETHUSDT_15m_F08_FLOW_PRICE_IMPACT_h4` | CONTINUATION | -0.02284 | 0.9985 | -32.14% | -35.22% | 553 |
