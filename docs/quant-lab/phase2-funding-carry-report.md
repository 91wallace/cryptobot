# Fase 2 — Frente A: Funding Rate Carry (`CARRY_MA21_THR1.0bps`)

> **Nota HftBacktest:** HftBacktest not invoked for two-leg carry: local L2 capture covers only 121.12s of SOLUSDTM without synchronized Spot L2 orderbook.

## 1. Ledger Consolidado 1h Spot + Perp (Capital 1.000 USDT, Sem Duplicação)

| Ativo | Net% | CAGR% | Ret/Comm% | Sharpe (365d) | IntradayDD% | Ativo% | SpotPnL$ | PerpPnL$ | FundNet$ | Fees+Slip$ | MaxResDelta$ | qFDR_P2 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | 2.1327 | 0.6048 | 2.1804 | 1.8154 | -0.6874 | 15.06 | 267.9663 | -284.2503 | 54.4651 | 34.2646 | 1.4364 | 0.049635 |
| SOL | 3.0264 | 0.8555 | 3.0323 | 1.9194 | -1.0797 | 15.5 | 427.4712 | -444.0719 | 65.0544 | 37.4298 | 1.6985 | 0.049635 |
| BTC | 1.956 | 0.555 | 2.053 | 1.7625 | -0.7554 | 13.75 | 264.1066 | -277.111 | 46.9899 | 29.3953 | 1.4621 | 0.049635 |

## 2. Matriz de Eficiência de Capital (100 a 10.000 USDT)

| Ativo | Capital | Viável | Net% | CAGR% | Sharpe | IntradayDD% | LotRej | Excesso vs 4% APY |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | 100.0 | True | 2.7147 | 0.7682 | 2.6136 | -0.6623 | 0 | -11.9989 |
| ETH | 500.0 | True | 1.5837 | 0.45 | 1.3242 | -0.804 | 0 | -13.1299 |
| ETH | 1000.0 | True | 2.1327 | 0.6048 | 1.8154 | -0.6874 | 0 | -12.5809 |
| ETH | 5000.0 | True | 3.419 | 0.9652 | 2.7431 | -0.6949 | 0 | -11.2946 |
| ETH | 10000.0 | True | 3.447 | 0.973 | 2.7538 | -0.6993 | 0 | -11.2666 |
| SOL | 100.0 | True | -0.3124 | -0.0893 | -0.1659 | -1.4108 | 0 | -15.026 |
| SOL | 500.0 | True | 1.3213 | 0.3758 | 0.884 | -1.0767 | 0 | -13.3923 |
| SOL | 1000.0 | True | 3.0264 | 0.8555 | 1.9194 | -1.0797 | 0 | -11.6872 |
| SOL | 5000.0 | True | 3.1717 | 0.8961 | 1.9953 | -1.0759 | 0 | -11.5419 |
| SOL | 10000.0 | True | 3.1931 | 0.9021 | 2.0036 | -1.0761 | 0 | -11.5205 |
| BTC | 100.0 | False | 0.2512 | 0.0717 | 0.3694 | -0.5911 | 2820 | -14.4624 |
| BTC | 500.0 | True | 1.1479 | 0.3267 | 1.0415 | -0.8409 | 0 | -13.5657 |
| BTC | 1000.0 | True | 1.956 | 0.555 | 1.7625 | -0.7554 | 0 | -12.7576 |
| BTC | 5000.0 | True | 2.8831 | 0.8154 | 2.4143 | -0.7177 | 0 | -11.8305 |
| BTC | 10000.0 | True | 2.9371 | 0.8306 | 2.4323 | -0.7212 | 0 | -11.7765 |

## 3. Benchmarks & Controles (Caixa 0%, Caixa 4% APY, Carry Permanente, Aleatório Pareado)

| Ativo | CarryCond% | SharpeCond | CarryPerm% | SharpePerm | Cash4%Ref | RandMean% | RandP95_Sh | BeatsRand |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | 2.1327 | 1.8154 | 4.5311 | 2.9013 | 14.7136 | -1.6001 | -0.4311 | True |
| SOL | 3.0264 | 1.9194 | -100.0 | -0.7156 | 14.7136 | -21.3698 | -0.69 | True |
| BTC | 1.956 | 1.7625 | 3.8637 | 2.5522 | 14.7136 | -1.3633 | -0.0452 | True |

## 4. Execução Realista (1h Lag, Fill 80%, Falha de Perna, Cross Margin & Nautilus Two-Leg)

| Ativo | Cenário | Net% | Sharpe | IntradayDD% | MaxResDelta$ | Unwinds | Liquidado |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | SEQ_LAG_1H | -87.8951 | -5.4471 | -87.8974 | 492.3744 | 2318 | False |
| ETH | PARTIAL_FILL_80PCT | 1.9644 | 1.6362 | -0.6355 | 100.0927 | 0 | False |
| ETH | PERP_FAIL_ONCE | 2.1241 | 1.7899 | -0.7205 | 484.0803 | 1 | False |
| ETH | SPOT_FAIL_ONCE | 1.9742 | 1.5751 | -0.7949 | 483.868 | 1 | False |
| ETH | CROSS_MARGIN_MODE | 2.1327 | 1.8154 | -0.6874 | 1.4364 | 0 | False |
| SOL | SEQ_LAG_1H | -92.4425 | -4.1846 | -92.7312 | 527.098 | 2386 | False |
| SOL | PARTIAL_FILL_80PCT | 3.0156 | 1.8012 | -1.0215 | 102.144 | 0 | False |
| SOL | PERP_FAIL_ONCE | 3.5366 | 2.1925 | -1.1382 | 504.56 | 1 | False |
| SOL | SPOT_FAIL_ONCE | 2.4687 | 1.1153 | -1.7206 | 504.4172 | 1 | False |
| SOL | CROSS_MARGIN_MODE | 3.0264 | 1.9194 | -1.0797 | 1.6985 | 0 | False |
| BTC | SEQ_LAG_1H | -81.1392 | -5.3264 | -81.1392 | 489.716 | 1900 | False |
| BTC | PARTIAL_FILL_80PCT | 1.7994 | 1.536 | -0.8034 | 98.7147 | 0 | False |
| BTC | PERP_FAIL_ONCE | 1.801 | 1.5603 | -0.8225 | 461.7818 | 1 | False |
| BTC | SPOT_FAIL_ONCE | 1.8045 | 1.5287 | -0.8856 | 461.687 | 1 | False |
| BTC | CROSS_MARGIN_MODE | 1.956 | 1.7625 | -0.7554 | 1.4621 | 0 | False |

### Validação Two-Leg NautilusTrader

| Ativo | Status | Spot Bars | Perp Bars | Total Orders Filled |
| --- | --- | --- | --- | --- |
| ETH | OK | 30659 | 30659 | 40 |
| SOL | OK | 14335 | 14335 | 18 |

## 5. Testes de Estresse (Histórico Observado vs Sintético)

| Ativo | Categoria | Cenário | Net% | IntradayDD% | FundNet$ | Liquidado |
| --- | --- | --- | --- | --- | --- | --- |
| ETH | HISTORICAL_OBSERVED | 2022_MAY_DEC_FTX_BEAR | 0.0 | 0.0 | 0.0 | False |
| ETH | SYNTHETIC_STRESS | FUNDING_MINUS_25PCT | 0.4752 | -0.7817 | 40.5487 | False |
| ETH | SYNTHETIC_STRESS | FUNDING_MINUS_50PCT | -0.832 | -0.9415 | 26.8062 | False |
| ETH | SYNTHETIC_STRESS | FUNDING_MINUS_75PCT | -1.9766 | -1.9893 | 13.3362 | False |
| ETH | SYNTHETIC_STRESS | FUNDING_INVERTED | -8.3216 | -8.3216 | -51.5581 | False |
| ETH | SYNTHETIC_STRESS | COSTS_1_5X | -0.0022 | -1.21 | 53.8903 | False |
| ETH | SYNTHETIC_STRESS | COSTS_2_0X | -1.3655 | -1.8495 | 53.4424 | False |
| ETH | SYNTHETIC_STRESS | COSTS_3_0X | -4.0333 | -4.0333 | 52.3962 | False |
| ETH | SYNTHETIC_STRESS | BASIS_SHOCK_PLUS_150BPS | 2.1327 | -0.6874 | 54.4651 | False |
| ETH | SYNTHETIC_STRESS | BASIS_SHOCK_PLUS_300BPS | 2.1327 | -0.6874 | 54.4651 | False |
| ETH | SYNTHETIC_STRESS | EXCHANGE_OUTAGE_24H | 2.1327 | -0.6874 | 54.4651 | False |
| ETH | SYNTHETIC_STRESS | MARGIN_HAIRCUT_50PCT | 0.7741 | -0.4293 | 26.3113 | False |
| ETH | SYNTHETIC_STRESS | BORROW_COST_5PCT_APY | 0.5592 | -0.8604 | 54.0702 | False |
| SOL | HISTORICAL_OBSERVED | 2022_MAY_DEC_FTX_BEAR | 0.0 | 0.0 | 0.0 | False |
| SOL | SYNTHETIC_STRESS | FUNDING_MINUS_25PCT | 1.4264 | -1.2256 | 48.3533 | False |
| SOL | SYNTHETIC_STRESS | FUNDING_MINUS_50PCT | -0.058 | -1.4001 | 32.1093 | False |
| SOL | SYNTHETIC_STRESS | FUNDING_MINUS_75PCT | -1.8309 | -1.9021 | 15.9478 | False |
| SOL | SYNTHETIC_STRESS | FUNDING_INVERTED | -9.7127 | -9.7127 | -60.9743 | False |
| SOL | SYNTHETIC_STRESS | COSTS_1_5X | 1.1748 | -1.9826 | 64.3467 | False |
| SOL | SYNTHETIC_STRESS | COSTS_2_0X | -0.7215 | -2.8759 | 63.5913 | False |
| SOL | SYNTHETIC_STRESS | COSTS_3_0X | -4.1421 | -4.8789 | 62.1144 | False |
| SOL | SYNTHETIC_STRESS | BASIS_SHOCK_PLUS_150BPS | 3.0264 | -1.0797 | 65.0544 | False |
| SOL | SYNTHETIC_STRESS | BASIS_SHOCK_PLUS_300BPS | 3.0264 | -1.0797 | 65.0544 | False |
| SOL | SYNTHETIC_STRESS | EXCHANGE_OUTAGE_24H | 3.0291 | -1.0771 | 65.0413 | False |
| SOL | SYNTHETIC_STRESS | MARGIN_HAIRCUT_50PCT | 0.645 | -0.545 | 31.7063 | False |
| SOL | SYNTHETIC_STRESS | BORROW_COST_5PCT_APY | 1.6926 | -1.3387 | 64.6197 | False |
| BTC | HISTORICAL_OBSERVED | 2022_MAY_DEC_FTX_BEAR | 0.0 | 0.0 | 0.0 | False |
| BTC | SYNTHETIC_STRESS | FUNDING_MINUS_25PCT | 0.176 | -0.8182 | 35.0143 | False |
| BTC | SYNTHETIC_STRESS | FUNDING_MINUS_50PCT | -0.9734 | -1.0449 | 23.0512 | False |
| BTC | SYNTHETIC_STRESS | FUNDING_MINUS_75PCT | -2.6278 | -2.6278 | 11.4271 | False |
| BTC | SYNTHETIC_STRESS | FUNDING_INVERTED | -7.3202 | -7.3202 | -43.9595 | False |
| BTC | SYNTHETIC_STRESS | COSTS_1_5X | -0.5045 | -1.2554 | 46.296 | False |
| BTC | SYNTHETIC_STRESS | COSTS_2_0X | -2.1124 | -2.1124 | 45.8687 | False |
| BTC | SYNTHETIC_STRESS | COSTS_3_0X | -6.3514 | -6.5027 | 43.9798 | False |
| BTC | SYNTHETIC_STRESS | BASIS_SHOCK_PLUS_150BPS | 1.956 | -0.7554 | 46.9899 | False |
| BTC | SYNTHETIC_STRESS | BASIS_SHOCK_PLUS_300BPS | 1.956 | -0.7554 | 46.9899 | False |
| BTC | SYNTHETIC_STRESS | EXCHANGE_OUTAGE_24H | 1.956 | -0.7554 | 46.9899 | False |
| BTC | SYNTHETIC_STRESS | MARGIN_HAIRCUT_50PCT | 0.6589 | -0.4169 | 20.7568 | False |
| BTC | SYNTHETIC_STRESS | BORROW_COST_5PCT_APY | 0.4439 | -0.8894 | 46.7053 | False |

## 6. Portfólio Funding Carry (A7)

| Portfólio | Pesos | Net% | CAGR% | Sharpe (365d) | MaxDD% | p_value |
| --- | --- | --- | --- | --- | --- | --- |
| ETH_ISOLATED | "ETH" | 2.1327 | 0.6048 | 1.8154 | -0.6528 | 0.039023 |
| SOL_ISOLATED | "SOL" | 3.0264 | 0.8555 | 1.9194 | -1.0048 | 0.027054 |
| BTC_ISOLATED_SECONDARY | "BTC" | 1.956 | 0.555 | 1.7625 | -0.7318 | 0.049635 |
| ETH_SOL_EQUAL_WEIGHT | {"ETH": 0.5, "SOL": 0.5} | 2.5794 | 0.7303 | 2.2091 | -0.8015 | 0.02479 |
| ETH_SOL_CAUSAL_RISK_PARITY | {"mean_ETH": 0.5134, "mean_SOL": 0.4866} | 2.6061 | 0.7378 | 2.2351 | -0.7598 | 0.021237 |
| ETH_SOL_RISKFOLIO_HRP_VAL_OOS | {"ETH": 0.684753, "SOL": 0.315247} | 3.0166 | 1.7128 | 4.1916 | -0.2488 | 0.00352 |
