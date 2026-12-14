# CryptoBot Quant Research Lab — Handoff Consolidado (Ondas 1–3)

- **Gerado em (UTC):** 2026-11-29T12:55:39.744208+00:00
- **Famílias Registradas:** 8 (`Q01` a `Q08`)
- **Total de Experimentos Registrados:** 346
- **Distribuição por Família:** `{"Q03_CSMOM": 8, "Q02_MEAN_REVERSION": 36, "Q01_TSMOM": 264, "Q04_STAT_ARB": 8, "Q05_FUNDING_CARRY": 12, "Q06_VOL_RISK_PREMIUM": 1, "Q08_OFI": 1, "Q07_LIQUIDITY_SWEEP": 16}`
- **Distribuição por Classificação:** `{"EDGE_NOT_DEMONSTRATED": 238, "INCONCLUSIVE": 63, "CONTROL": 40, "PROMISING_RESEARCH": 3, "DATA_INSUFFICIENT": 2}`

## Top 20 Hipóteses Globais (com qFDR Global)

| Família | Variante | Ativo | Mkt | TF | Net% | CAGR% | Sharpe | MaxDD% | qFDR_Fam | qFDR_Glob | Classificação |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Q05_FUNDING_CARRY | CARRY_MA21_THR1.0bps | ETH | spot_perp_basis | 8h | 3.6365 | 1.0262 | 3.0675 | -0.6406 | 0.013005 | 0.05491 | PROMISING_RESEARCH |
| Q05_FUNDING_CARRY | CARRY_MA21_THR1.0bps | SOL | spot_perp_basis | 8h | 4.2108 | 1.1931 | 2.8106 | -0.9733 | 0.014824 | 0.078668 | PROMISING_RESEARCH |
| Q05_FUNDING_CARRY | CARRY_MA21_THR1.0bps | BTC | spot_perp_basis | 8h | 2.9864 | 0.8446 | 2.5815 | -0.7199 | 0.024831 | 0.133438 | PROMISING_RESEARCH |
| Q01_TSMOM | TSM01_CLASSIC | SOL | spot | 1d | 897.4572 | 92.979 | 1.3383 | -50.4172 | 0.290289 | 0.155512 | INCONCLUSIVE |
| Q01_TSMOM | TSM06_LONG_ONLY | SOL | spot | 1d | 897.4572 | 92.979 | 1.3383 | -50.4172 | 0.290289 | 0.155512 | INCONCLUSIVE |
| Q01_TSMOM | TSM01_CLASSIC | BTC | spot | 1d | 302.5727 | 48.8951 | 1.2772 | -28.0028 | 0.25592 | 0.130245 | INCONCLUSIVE |
| Q01_TSMOM | TSM03_VOL_SCALING | SOL | perp | 1d | 49.5787 | 12.1973 | 1.1778 | -13.3587 | 0.401271 | 0.217833 | INCONCLUSIVE |
| Q01_TSMOM | TSM03_VOL_SCALING | SOL | perp | 1d | 117.2497 | 24.8279 | 1.1731 | -25.7944 | 0.401271 | 0.217833 | INCONCLUSIVE |
| Q01_TSMOM | TSM01_CLASSIC | BTC | spot | 1d | 210.3974 | 38.2302 | 1.0428 | -27.7182 | 0.478165 | 0.26721 | INCONCLUSIVE |
| Q01_TSMOM | TSM01_CLASSIC | SOL | perp | 1d | 425.9456 | 60.7177 | 0.9891 | -73.7305 | 0.478165 | 0.26721 | INCONCLUSIVE |
| Q01_TSMOM | TSM07_LONG_SHORT | SOL | perp | 1d | 425.9456 | 60.7177 | 0.9891 | -73.7305 | 0.478165 | 0.26721 | INCONCLUSIVE |
| Q01_TSMOM | TSM01_CLASSIC | SOL | spot | 1d | 323.5963 | 51.0773 | 0.9606 | -56.391 | 0.845227 | 0.472941 | INCONCLUSIVE |
| Q01_TSMOM | TSM01_CLASSIC | SOL | spot | 4h | 304.1724 | 49.0484 | 0.926 | -52.7446 | 0.854 | 0.503541 | INCONCLUSIVE |
| Q01_TSMOM | TSM01_CLASSIC | SOL | spot | 1d | 251.5162 | 43.2338 | 0.8933 | -56.2969 | 0.845227 | 0.482987 | INCONCLUSIVE |
| Q01_TSMOM | TSM02_NEUTRAL_ZONE | ETH | perp | 1d | 204.0971 | 37.4224 | 0.8311 | -48.0327 | 0.862273 | 0.539883 | INCONCLUSIVE |
| Q01_TSMOM | TSM01_CLASSIC | BTC | spot | 1d | 124.4745 | 26.0006 | 0.8272 | -33.7883 | 0.862273 | 0.530814 | INCONCLUSIVE |
| Q01_TSMOM | TSM06_LONG_ONLY | BTC | spot | 1d | 124.4745 | 26.0006 | 0.8272 | -33.7883 | 0.862273 | 0.530814 | INCONCLUSIVE |
| Q01_TSMOM | TSM01_CLASSIC | SOL | spot | 4h | 223.1183 | 39.8141 | 0.8244 | -67.1977 | 0.862273 | 0.62836 | INCONCLUSIVE |
| Q01_TSMOM | TSM05_EMA200_CONFIRM | ETH | perp | 4h | 210.9696 | 38.2913 | 0.8201 | -63.4962 | 0.854 | 0.490089 | INCONCLUSIVE |
| Q01_TSMOM | TSM02_NEUTRAL_ZONE | SOL | perp | 1d | 196.4102 | 36.4204 | 0.8138 | -80.883 | 0.845227 | 0.482987 | INCONCLUSIVE |

## Resumo das Demais Famílias (Q02–Q08)

### Q02 — Mean Reversion (Onda 1)
| Asset | TF | Win | Net% | Sharpe | MaxDD% | q_FDR | Classificação |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BNB | 1d | 48 | -15.6536 | 0.1023 | -68.8575 | 0.961355 | EDGE_NOT_DEMONSTRATED |
| BTC | 1d | 48 | -20.6075 | 0.0164 | -56.1014 | 0.980234 | EDGE_NOT_DEMONSTRATED |
| SOL | 1d | 48 | -70.7583 | 0.0116 | -89.4687 | 0.980234 | EDGE_NOT_DEMONSTRATED |
| BNB | 1d | 24 | -32.8097 | -0.059 | -70.1807 | 0.961355 | EDGE_NOT_DEMONSTRATED |
| BNB | 4h | 24 | -34.0168 | -0.0655 | -57.2115 | 0.961355 | EDGE_NOT_DEMONSTRATED |

### Q03 — Cross-Sectional Momentum (Onda 1)
| Variante | TF | Net% | Sharpe | MaxDD% | q_FDR | Classificação |
| --- | --- | --- | --- | --- | --- | --- |
| CSMOM_L180_daily | 4h | 30.8281 | 0.3925 | -56.8746 | 0.931483 | EDGE_NOT_DEMONSTRATED |
| CSMOM_L42_daily | 4h | 27.1591 | 0.3703 | -35.0688 | 0.931483 | EDGE_NOT_DEMONSTRATED |
| CSMOM_L7_daily | 1d | 26.3494 | 0.3658 | -33.7583 | 0.931483 | EDGE_NOT_DEMONSTRATED |
| CSMOM_L30_daily | 1d | 17.7553 | 0.3113 | -58.676 | 0.931483 | EDGE_NOT_DEMONSTRATED |
| CSMOM_L84_daily | 4h | 9.4918 | 0.2564 | -41.6266 | 0.931483 | EDGE_NOT_DEMONSTRATED |

### Q04 — Statistical Arbitrage (Onda 2)
| Par | TF | ADF p | Net% | Sharpe | MaxDD% | q_FDR | Classificação |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SOL/BTC | 4h | 0.0 | -0.2006 | 0.1246 | -41.6286 | 0.908393 | EDGE_NOT_DEMONSTRATED |
| SOL/BTC | 1d | 0.0012 | -11.3123 | -0.0319 | -44.3244 | 0.958114 | EDGE_NOT_DEMONSTRATED |
| BNB/ETH | 4h | 0.0 | -19.1212 | -0.2574 | -31.2777 | 0.847116 | EDGE_NOT_DEMONSTRATED |
| SOL/ETH | 1d | 0.0013 | -42.6828 | -0.4868 | -66.1379 | 0.626728 | EDGE_NOT_DEMONSTRATED |
| BNB/ETH | 1d | 0.0 | -27.1453 | -0.5043 | -48.0161 | 0.626728 | EDGE_NOT_DEMONSTRATED |

### Q05 — Funding Rate Carry (Onda 2)
| Variante | Asset | Ativo% | Net% | CAGR% | Sharpe | MaxDD% | q_FDR | Classificação |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| CARRY_MA21_THR1.0bps | ETH | 15.06 | 3.6365 | 1.0262 | 3.0675 | -0.6406 | 0.013005 | PROMISING_RESEARCH |
| CARRY_MA21_THR1.0bps | SOL | 15.29 | 4.2108 | 1.1931 | 2.8106 | -0.9733 | 0.014824 | PROMISING_RESEARCH |
| CARRY_MA21_THR1.0bps | BTC | 13.75 | 2.9864 | 0.8446 | 2.5815 | -0.7199 | 0.024831 | PROMISING_RESEARCH |
| CARRY_MA21_THR1.0bps | BNB | 9.26 | -0.012 | -0.0034 | -0.0082 | -0.8202 | 0.991136 | EDGE_NOT_DEMONSTRATED |
| CARRY_MA9_THR0.5bps | BNB | 12.97 | -1.9295 | -0.5553 | -1.1954 | -2.1699 | 0.104989 | EDGE_NOT_DEMONSTRATED |
| CARRY_MA9_THR0.5bps | ETH | 58.14 | -4.7148 | -1.3709 | -1.6653 | -9.9724 | 0.06412 | EDGE_NOT_DEMONSTRATED |

### Q06 — Volatility Risk Premium (Onda 3)
- **Status:** `DATA_INSUFFICIENT` — Historical options Implied Volatility surface and Greeks (e.g., Deribit historical options chain) are absent in local datasets and CCXT KuCoin/Binance spot/perp feeds.

### Q07 — Liquidity Sweep Reversal (Onda 3)
| Asset | TF | SwingW | Net% | Sharpe | MaxDD% | q_FDR | Classificação |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | 4h | 20 | -9.6218 | 0.1329 | -67.1912 | 0.8066 | EDGE_NOT_DEMONSTRATED |
| ETH | 4h | 48 | -36.5332 | -0.2474 | -63.461 | 0.667313 | EDGE_NOT_DEMONSTRATED |
| BNB | 4h | 48 | -40.2401 | -0.3526 | -58.2391 | 0.551262 | EDGE_NOT_DEMONSTRATED |
| SOL | 4h | 48 | -72.6678 | -0.377 | -85.9774 | 0.551262 | EDGE_NOT_DEMONSTRATED |
| BTC | 4h | 20 | -50.5764 | -0.4951 | -63.3752 | 0.461229 | EDGE_NOT_DEMONSTRATED |

### Q08 — Order Flow Imbalance (Onda 3)
- **Status:** `DATA_INSUFFICIENT` — Available L2 capture covers only 121.12s (48 trades) on SOLUSDTM; statistically insufficient for OFI edge inference across regimes and assets.

## Governança Operacional
- Grid Expert: intacto e sem interrupção.
- Apex Dinamics e Fimathe: não reabertos.
- Ordens reais e paper trading automático: não executados.
