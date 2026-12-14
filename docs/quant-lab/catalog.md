# CryptoBot Quant Research Lab — Catálogo, Dados & Governança

**Gerado em (UTC):** 2026-11-29T12:52:38.095589+00:00

## 1. Famílias Registradas (3 Ondas)

| Family ID | Wave | Nome | Mercados | Timeframes | Orçamento Máx. | Prioridade |
| --- | --- | --- | --- | --- | --- | --- |
| Q01_TSMOM | 1 | Time-Series Momentum | spot, perp | 1h, 4h, 1d | 220 | 1 |
| Q02_MEAN_REVERSION | 1 | Mean Reversion | perp, spot | 1h, 4h, 1d | 40 | 2 |
| Q03_CSMOM | 1 | Cross-Sectional Momentum | perp | 4h, 1d | 32 | 3 |
| Q04_STAT_ARB | 2 | Statistical Arbitrage | perp | 4h, 1d | 24 | 4 |
| Q05_FUNDING_CARRY | 2 | Funding Rate Carry | spot_perp_basis | 8h_funding | 24 | 5 |
| Q06_VOL_RISK_PREMIUM | 3 | Volatility Risk Premium | options_iv_surface | 1d | 8 | 6 |
| Q07_LIQUIDITY_SWEEP | 3 | Liquidity Sweep Reversal | perp | 1h, 4h | 24 | 7 |
| Q08_OFI | 3 | Order Flow Imbalance | perp_l2 | tick_l2 | 8 | 8 |

## 2. Especificações Operacionais KuCoin Futures

| Ativo | Contrato | Contract Size | Lot Size | Tick Size | Min Amount | Max Lev | Taker Fee | Maker Fee |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BNB | BNBUSDTM | 0.01 | 1 | 0.01 | 1.0 | 75 | 0.0006 | 0.0002 |
| BTC | XBTUSDTM | 0.001 | 1 | 0.1 | 1.0 | 125 | 0.0006 | 0.0002 |
| ETH | ETHUSDTM | 0.01 | 1 | 0.01 | 1.0 | 100 | 0.0006 | 0.0002 |
| SOL | SOLUSDTM | 0.1 | 1 | 0.001 | 1.0 | 75 | 0.0006 | 0.0002 |

## 3. Manifesto de Datasets Imutáveis & Governança de Holdout (50% Dev / 20% Val / 30% Holdout)

| Dataset | Fonte | Linhas | Início | Fim Dev+Val (70%) | Holdout Selado (30%) | Gaps | Sobrepõe Pesquisa Prévia |
| --- | --- | --- | --- | --- | --- | --- | --- |
| binance_spot_BNB_1d | binance | 1826 | 2021-11-29 | 2025-05-29 | 2025-05-30..2026-11-28 | 0 | YES |
| binance_spot_BNB_1h | binance | 43800 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 1 | YES |
| binance_spot_BNB_4h | binance | 10951 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binance_spot_BTC_1d | binance | 1826 | 2021-11-29 | 2025-05-29 | 2025-05-30..2026-11-28 | 0 | YES |
| binance_spot_BTC_1h | binance | 43800 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 1 | YES |
| binance_spot_BTC_4h | binance | 10951 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binance_spot_ETH_1d | binance | 1826 | 2021-11-29 | 2025-05-29 | 2025-05-30..2026-11-28 | 0 | YES |
| binance_spot_ETH_1h | binance | 43800 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 1 | YES |
| binance_spot_ETH_4h | binance | 10951 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binance_spot_SOL_1d | binance | 1826 | 2021-11-29 | 2025-05-29 | 2025-05-30..2026-11-28 | 0 | YES |
| binance_spot_SOL_1h | binance | 43800 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 1 | YES |
| binance_spot_SOL_4h | binance | 10951 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binanceusdm_funding_BNB_8h | binanceusdm | 5475 | 2021-11-30 | - | 2026-11-29 | 0 | YES |
| binanceusdm_funding_BTC_8h | binanceusdm | 5475 | 2021-11-30 | - | 2026-11-29 | 0 | YES |
| binanceusdm_funding_ETH_8h | binanceusdm | 5475 | 2021-11-30 | - | 2026-11-29 | 0 | YES |
| binanceusdm_funding_SOL_8h | binanceusdm | 5550 | 2021-11-30 | - | 2026-11-29 | 0 | YES |
| binanceusdm_perp_BNB_1d | binanceusdm | 1826 | 2021-11-29 | 2025-05-29 | 2025-05-30..2026-11-28 | 0 | YES |
| binanceusdm_perp_BNB_1h | binanceusdm | 43801 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binanceusdm_perp_BNB_4h | binanceusdm | 10951 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binanceusdm_perp_BTC_1d | binanceusdm | 1826 | 2021-11-29 | 2025-05-29 | 2025-05-30..2026-11-28 | 0 | YES |
| binanceusdm_perp_BTC_1h | binanceusdm | 43801 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binanceusdm_perp_BTC_4h | binanceusdm | 10951 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binanceusdm_perp_ETH_1d | binanceusdm | 1826 | 2021-11-29 | 2025-05-29 | 2025-05-30..2026-11-28 | 0 | YES |
| binanceusdm_perp_ETH_1h | binanceusdm | 43801 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binanceusdm_perp_ETH_4h | binanceusdm | 10951 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binanceusdm_perp_SOL_1d | binanceusdm | 1826 | 2021-11-29 | 2025-05-29 | 2025-05-30..2026-11-28 | 0 | YES |
| binanceusdm_perp_SOL_1h | binanceusdm | 43801 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| binanceusdm_perp_SOL_4h | binanceusdm | 10951 | 2021-11-30 | 2025-05-30 | 2025-05-30..2026-11-29 | 0 | YES |
| kucoinfutures_perp_BNB_1d | kucoinfutures | 731 | 2024-11-28 | 2026-04-22 | 2026-04-23..2026-11-28 | 0 | YES |
| kucoinfutures_perp_BNB_4h | kucoinfutures | 2400 | 2024-11-29 | 2025-09-05 | 2025-09-05..2026-01-03 | 0 | YES |
| kucoinfutures_perp_BTC_1d | kucoinfutures | 731 | 2024-11-28 | 2026-04-22 | 2026-04-23..2026-11-28 | 0 | YES |
| kucoinfutures_perp_BTC_4h | kucoinfutures | 2400 | 2024-11-29 | 2025-09-05 | 2025-09-05..2026-01-03 | 0 | YES |
| kucoinfutures_perp_ETH_1d | kucoinfutures | 731 | 2024-11-28 | 2026-04-22 | 2026-04-23..2026-11-28 | 0 | YES |
| kucoinfutures_perp_ETH_4h | kucoinfutures | 2400 | 2024-11-29 | 2025-09-05 | 2025-09-05..2026-01-03 | 0 | YES |
| kucoinfutures_perp_SOL_1d | kucoinfutures | 731 | 2024-11-28 | 2026-04-22 | 2026-04-23..2026-11-28 | 0 | YES |
| kucoinfutures_perp_SOL_4h | kucoinfutures | 2400 | 2024-11-29 | 2025-09-05 | 2025-09-05..2026-01-03 | 0 | YES |

> **Nota de Exposição Prévia:** O bloco histórico recente (`2024-06-11..2026-11-28`) foi examinado por Grid Expert / Apex / Fimathe. Datas prospectivas (`> 2026-11-29`) permanecem reservadas como holdout genuinamente independente.

## 4. Log Dinâmico de Prioridades

| Timestamp UTC | Onda | Família/Etapa | Ação | Motivo |
| --- | --- | --- | --- | --- |
| 2026-11-29T12:52:36 | 0 | SHARED_INFRA | START | Build immutable datasets, KuCoin specs & manifest |
| 2026-11-29T12:52:38 | 1 | WAVE_1 | START | Launch Q01_TSMOM, Q02_MEAN_REVERSION, Q03_CSMOM in parallel |
| 2026-11-29T12:53:28 | 1 | Q03_CSMOM | COMPLETE | Q03_CSMOM finished Wave 1 execution |
| 2026-11-29T12:53:32 | 1 | Q02_MEAN_REVERSION | COMPLETE | Q02_MEAN_REVERSION finished Wave 1 execution |
| 2026-11-29T12:55:33 | 1 | Q01_TSMOM | COMPLETE | Q01_TSMOM finished Wave 1 execution |
| 2026-11-29T12:55:33 | 2 | WAVE_2 | START | Launch Q04_STAT_ARB and Q05_FUNDING_CARRY in parallel |
| 2026-11-29T12:55:35 | 2 | Q04_STAT_ARB | COMPLETE | Q04_STAT_ARB finished Wave 2 execution |
| 2026-11-29T12:55:35 | 2 | Q05_FUNDING_CARRY | COMPLETE | Q05_FUNDING_CARRY finished Wave 2 execution |
| 2026-11-29T12:55:35 | 3 | WAVE_3 | START | Launch Q06_VOL_RISK_PREMIUM, Q07_LIQUIDITY_SWEEP, Q08_OFI in parallel |
| 2026-11-29T12:55:35 | 3 | Q06_VOL_RISK_PREMIUM | COMPLETE | Q06_VOL_RISK_PREMIUM finished Wave 3 execution |
| 2026-11-29T12:55:35 | 3 | Q08_OFI | COMPLETE | Q08_OFI finished Wave 3 execution |
| 2026-11-29T12:55:39 | 3 | Q07_LIQUIDITY_SWEEP | COMPLETE | Q07_LIQUIDITY_SWEEP finished Wave 3 execution |
