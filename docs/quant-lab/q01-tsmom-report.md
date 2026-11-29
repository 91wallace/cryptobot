# Q01 — Time-Series Momentum (TSMOM): Relatório Científico Completo

> Moskowitz, Ooi & Pedersen (2012) focuses on monthly/annual multi-asset futures with volatility scaling; this study separates that academic baseline (1d, 30-365d, L/S vol-scaled) from crypto adaptations (1h/4h, Spot L-only, EMA50/200 confirmation, ATR/Vol stops).

- **Total de linhas no Event Study:** 456
- **Total de simulações de variantes & controles:** 264

## 1. Event Study Causal (Top 25 por qFDR / IC)

| Asset | Mkt | TF | L | h | N | N_eff | IC_S | Persist. | Gross(bps) | Net1x(bps) | Long(bps) | Short(bps) | HAC t | q_FDR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| BNB | perp | 1h | 24 | 6 | 30611 | 9059.26 | -0.0755 | 0.4614 | -4.1 | -22.1 | -4.0 | -4.21 | -2.453 | 0.357169 |
| BNB | spot | 1h | 24 | 6 | 30421 | 8982.4 | -0.0743 | 0.457 | -3.92 | -29.92 | -4.11 | -3.72 | -2.334 | 0.357169 |
| BNB | perp | 1h | 24 | 3 | 30614 | 14445.62 | -0.0652 | 0.4669 | -2.17 | -20.17 | -2.12 | -2.23 | -2.279 | 0.357169 |
| BNB | spot | 1h | 24 | 3 | 30424 | 14320.92 | -0.0637 | 0.459 | -2.12 | -28.12 | -2.39 | -1.83 | -2.217 | 0.357169 |
| SOL | spot | 1d | 30 | 3 | 1245 | 564.76 | 0.0595 | 0.5349 | 102.78 | 74.78 | 108.08 | 97.97 | 2.663 | 0.357169 |
| SOL | perp | 1d | 30 | 3 | 1244 | 581.87 | 0.0576 | 0.5322 | 99.61 | 79.61 | 104.26 | 95.39 | 2.569 | 0.357169 |
| SOL | spot | 4h | 180 | 12 | 7472 | 972.22 | 0.0532 | 0.5219 | 63.07 | 35.07 | 65.26 | 61.05 | 2.608 | 0.357169 |
| SOL | perp | 4h | 180 | 12 | 7470 | 1037.22 | 0.0514 | 0.5229 | 59.75 | 39.75 | 61.79 | 57.86 | 2.501 | 0.357169 |
| SOL | spot | 1d | 30 | 1 | 1247 | 1200.67 | 0.0287 | 0.5004 | 38.73 | 10.73 | 40.35 | 37.26 | 2.59 | 0.357169 |
| SOL | perp | 1d | 30 | 1 | 1246 | 1213.31 | 0.0281 | 0.5024 | 39.62 | 19.62 | 41.02 | 38.34 | 2.627 | 0.357169 |
| SOL | spot | 4h | 180 | 6 | 7478 | 1811.22 | 0.027 | 0.5079 | 36.21 | 8.21 | 37.21 | 35.28 | 2.885 | 0.357169 |
| SOL | perp | 4h | 180 | 6 | 7476 | 1816.57 | 0.0264 | 0.5074 | 35.35 | 15.35 | 36.32 | 34.46 | 2.749 | 0.357169 |
| SOL | spot | 1h | 72 | 24 | 30516 | 2299.52 | 0.0231 | 0.5042 | 27.6 | -0.4 | 26.39 | 28.74 | 2.469 | 0.357169 |
| SOL | perp | 1h | 72 | 24 | 30554 | 2280.61 | 0.0214 | 0.5044 | 26.5 | 6.5 | 25.32 | 27.61 | 2.284 | 0.357169 |
| SOL | spot | 4h | 42 | 6 | 7610 | 1936.41 | 0.0192 | 0.506 | 27.19 | -0.81 | 26.66 | 27.7 | 2.24 | 0.357169 |
| SOL | spot | 1h | 168 | 24 | 30448 | 2060.9 | 0.0189 | 0.5076 | 28.49 | 0.49 | 27.67 | 29.28 | 2.416 | 0.357169 |
| SOL | spot | 4h | 180 | 3 | 7481 | 3005.12 | 0.0182 | 0.4995 | 16.46 | -11.54 | 16.8 | 16.15 | 2.434 | 0.357169 |
| SOL | perp | 1h | 168 | 24 | 30457 | 2056.69 | 0.0175 | 0.5075 | 28.11 | 8.11 | 27.4 | 28.78 | 2.303 | 0.357169 |
| SOL | perp | 4h | 180 | 3 | 7479 | 2979.81 | 0.0165 | 0.501 | 15.47 | -4.53 | 15.82 | 15.14 | 2.222 | 0.357169 |
| SOL | spot | 4h | 42 | 3 | 7613 | 3188.67 | 0.0156 | 0.5015 | 15.23 | -12.77 | 15.04 | 15.42 | 2.325 | 0.357169 |
| SOL | spot | 1h | 168 | 12 | 30460 | 3899.56 | 0.0145 | 0.5046 | 16.66 | -11.34 | 16.23 | 17.08 | 2.798 | 0.357169 |
| SOL | perp | 4h | 42 | 3 | 7615 | 3147.69 | 0.0143 | 0.5032 | 15.16 | -4.84 | 15.0 | 15.31 | 2.244 | 0.357169 |
| SOL | spot | 1h | 72 | 12 | 30528 | 4152.01 | 0.0132 | 0.4952 | 13.46 | -14.54 | 12.5 | 14.36 | 2.324 | 0.357169 |
| SOL | perp | 1h | 168 | 12 | 30469 | 3850.25 | 0.0131 | 0.5059 | 16.39 | -3.61 | 16.01 | 16.76 | 2.654 | 0.357169 |
| SOL | spot | 1h | 168 | 6 | 30466 | 7526.12 | 0.0068 | 0.5005 | 7.78 | -20.22 | 7.52 | 8.03 | 2.547 | 0.357169 |

## 2. Comparação de Variantes TSMOM (Melhor por Variante)

| Variante | Asset | Mkt | TF | Net% | CAGR% | Sharpe | Sortino | Calmar | MaxDD% | CostDrag%/yr | Ret/Exp% | q_FDR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM01_CADENCE | ETH | perp | 1d | 95.1713 | 21.0622 | 0.6223 | 0.6418 | 0.3115 | -67.6068 | 6.6197 | 98.5294 | 0.862273 |
| TSM01_CLASSIC | SOL | spot | 1d | 897.4572 | 92.979 | 1.3383 | 1.2279 | 1.8442 | -50.4172 | 11.3492 | 1930.8103 | 0.290289 |
| TSM02_NEUTRAL_ZONE | ETH | perp | 1d | 204.0971 | 37.4224 | 0.8311 | 0.7702 | 0.7791 | -48.0327 | 13.6411 | 328.0942 | 0.862273 |
| TSM03_VOL_SCALING | SOL | perp | 1d | 49.5787 | 12.1973 | 1.1778 | 1.3139 | 0.9131 | -13.3587 | 2.0016 | 464.1236 | 0.401271 |
| TSM04_MULTI_HORIZON | ETH | perp | 4h | 108.4793 | 23.3595 | 0.6454 | 0.7881 | 0.3831 | -60.9793 | 28.4944 | 153.3012 | 0.862273 |
| TSM05_EMA200_CONFIRM | ETH | perp | 4h | 210.9696 | 38.2913 | 0.8201 | 0.9291 | 0.603 | -63.4962 | 23.5233 | 253.1444 | 0.854 |
| TSM05_EMA50_CONFIRM | SOL | perp | 1d | 152.1026 | 30.2511 | 0.7765 | 0.8082 | 0.3754 | -80.5732 | 34.143 | 184.6374 | 0.854 |
| TSM06_LONG_ONLY | SOL | spot | 1d | 897.4572 | 92.979 | 1.3383 | 1.2279 | 1.8442 | -50.4172 | 11.3492 | 1930.8103 | 0.290289 |
| TSM07_LONG_SHORT | SOL | perp | 1d | 425.9456 | 60.7177 | 0.9891 | 1.0545 | 0.8235 | -73.7305 | 72.8505 | 434.3078 | 0.478165 |

## 3. Top 30 Execuções Rankeadas (1.000 USDT Executável, Dev+Val 70%)

| Variante | Asset | Mkt | TF | Params | Net% | CAGR% | Sharpe | IC 95% Sharpe | MaxDD% | Turn/yr | AvgExp | Long$ | Short$ | CorrGrid | q_FDR |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM01_CLASSIC | SOL | spot | 1d | {"lookback":30,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 897.4572 | 92.979 | 1.3383 | [0.3069, 2.2962] | -50.4172 | 18.8931 | 0.4648 | 9173.5352 | 0.0 | 0.2146 | 0.290289 |
| TSM06_LONG_ONLY | SOL | spot | 1d | {"lookback":30,"long_only":true,"lot_free_diagnostic":false} | 897.4572 | 92.979 | 1.3383 | [0.3069, 2.2962] | -50.4172 | 18.8931 | 0.4648 | 9173.5352 | 0.0 | 0.2146 | 0.290289 |
| TSM01_CLASSIC | BTC | spot | 1d | {"lookback":365,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 302.5727 | 48.8951 | 1.2772 | [0.3682, 2.2603] | -28.0028 | 0.1589 | 0.5565 | 3026.9094 | 0.0 | 0.1142 | 0.25592 |
| TSM03_VOL_SCALING | SOL | perp | 1d | {"lookback":30,"target_ann_vol":0.1,"vol_floor":0.1,"max_lev":1.5,"lot_free_diagnostic":false} | 49.5787 | 12.1973 | 1.1778 | [0.0915, 2.1178] | -13.3587 | 6.0741 | 0.1068 | 428.1243 | 67.8961 | 0.1658 | 0.401271 |
| TSM03_VOL_SCALING | SOL | perp | 1d | {"lookback":30,"target_ann_vol":0.2,"vol_floor":0.1,"max_lev":1.5,"lot_free_diagnostic":false} | 117.2497 | 24.8279 | 1.1731 | [0.0899, 2.1278] | -25.7944 | 11.8232 | 0.2169 | 1092.9732 | 80.0965 | 0.1675 | 0.401271 |
| TSM01_CLASSIC | BTC | spot | 1d | {"lookback":180,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 210.3974 | 38.2302 | 1.0428 | [0.0917, 1.9912] | -27.7182 | 2.985 | 0.5867 | 2114.3317 | 0.0 | 0.114 | 0.478165 |
| TSM01_CLASSIC | SOL | perp | 1d | {"lookback":30,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 425.9456 | 60.7177 | 0.9891 | [0.0115, 1.921] | -73.7305 | 48.7433 | 0.9807 | 7476.2957 | -3211.3075 | 0.1318 | 0.478165 |
| TSM07_LONG_SHORT | SOL | perp | 1d | {"lookback":30,"long_short":true,"lot_free_diagnostic":false} | 425.9456 | 60.7177 | 0.9891 | [0.0115, 1.921] | -73.7305 | 48.7433 | 0.9807 | 7476.2957 | -3211.3075 | 0.1318 | 0.478165 |
| TSM01_CLASSIC | SOL | spot | 1d | {"lookback":180,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 323.5963 | 51.0773 | 0.9606 | [-0.2735, 2.0683] | -56.391 | 7.3384 | 0.4485 | 3289.9967 | 0.0 | 0.1526 | 0.845227 |
| TSM01_CLASSIC | SOL | spot | 4h | {"lookback":180,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 304.1724 | 49.0484 | 0.926 | [-0.1802, 1.897] | -52.7446 | 43.694 | 0.4682 | 3285.963 | 0.0 | 0.2076 | 0.854 |
| TSM01_CLASSIC | SOL | spot | 1d | {"lookback":365,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 251.5162 | 43.2338 | 0.8933 | [-0.2024, 1.8914] | -56.2969 | 6.516 | 0.4138 | 2557.2629 | 0.0 | 0.1514 | 0.845227 |
| TSM02_NEUTRAL_ZONE | ETH | perp | 1d | {"lookback":30,"neutral_z":0.5,"lot_free_diagnostic":false} | 204.0971 | 37.4224 | 0.8311 | [-0.1408, 1.727] | -48.0327 | 49.4201 | 0.6221 | 1426.5573 | 717.6084 | 0.1048 | 0.862273 |
| TSM01_CLASSIC | BTC | spot | 1d | {"lookback":90,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 124.4745 | 26.0006 | 0.8272 | [-0.2931, 1.7089] | -33.7883 | 15.5479 | 0.5155 | 1284.9018 | 0.0 | 0.1535 | 0.862273 |
| TSM06_LONG_ONLY | BTC | spot | 1d | {"lookback":90,"long_only":true,"lot_free_diagnostic":false} | 124.4745 | 26.0006 | 0.8272 | [-0.2931, 1.7089] | -33.7883 | 15.5479 | 0.5155 | 1284.9018 | 0.0 | 0.1535 | 0.862273 |
| TSM01_CLASSIC | SOL | spot | 4h | {"lookback":42,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 223.1183 | 39.8141 | 0.8244 | [-0.5204, 1.8984] | -67.1977 | 137.0043 | 0.4826 | 2851.4937 | 0.0 | 0.1254 | 0.862273 |
| TSM05_EMA200_CONFIRM | ETH | perp | 4h | {"lookback":84,"ema":200,"lot_free_diagnostic":false} | 210.9696 | 38.2913 | 0.8201 | [-0.1139, 1.6799] | -63.4962 | 151.0525 | 0.8334 | 1841.2607 | 539.2925 | 0.0836 | 0.854 |
| TSM02_NEUTRAL_ZONE | SOL | perp | 1d | {"lookback":30,"neutral_z":0.5,"lot_free_diagnostic":false} | 196.4102 | 36.4204 | 0.8138 | [-0.2296, 1.747] | -80.883 | 53.2949 | 0.6965 | 4636.1954 | -2494.3138 | 0.1491 | 0.845227 |
| TSM01_CLASSIC | BTC | spot | 4h | {"lookback":180,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 123.9019 | 25.9011 | 0.8134 | [-0.404, 1.8732] | -37.924 | 66.3202 | 0.5218 | 1445.8253 | 0.0 | 0.1537 | 0.862273 |
| TSM01_CLASSIC | ETH | perp | 4h | {"lookback":180,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 213.6986 | 38.637 | 0.8115 | [0.0233, 1.5796] | -59.3995 | 145.9684 | 0.9742 | 1649.788 | 487.9749 | 0.1043 | 0.862273 |
| TSM01_CLASSIC | BTC | spot | 1d | {"lookback":14,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 117.4052 | 24.8535 | 0.8026 | [-0.3143, 1.9251] | -46.4026 | 42.2883 | 0.5207 | 1273.0938 | 0.0 | 0.1582 | 0.862273 |
| TSM01_CLASSIC | SOL | spot | 1d | {"lookback":7,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 203.6167 | 37.3603 | 0.8011 | [-0.3644, 1.8095] | -58.0778 | 61.4281 | 0.4753 | 2356.4963 | 0.0 | 0.1314 | 0.862273 |
| TSM02_NEUTRAL_ZONE | SOL | perp | 1d | {"lookback":30,"neutral_z":0.25,"lot_free_diagnostic":false} | 171.4839 | 33.0379 | 0.797 | [-0.2234, 1.6893] | -80.0967 | 55.1304 | 0.8382 | 4765.2053 | -2882.3881 | 0.1384 | 0.854 |
| TSM01_CLASSIC | BTC | spot | 1d | {"lookback":30,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 114.562 | 24.3846 | 0.7929 | [-0.4271, 1.8515] | -41.6454 | 31.638 | 0.52 | 1233.276 | 0.0 | 0.1582 | 0.862273 |
| TSM06_LONG_ONLY | BTC | spot | 1d | {"lookback":30,"long_only":true,"lot_free_diagnostic":false} | 114.562 | 24.3846 | 0.7929 | [-0.4271, 1.8515] | -41.6454 | 31.638 | 0.52 | 1233.276 | 0.0 | 0.1582 | 0.862273 |
| TSM01_CLASSIC | ETH | spot | 4h | {"lookback":180,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 142.2542 | 28.7675 | 0.7787 | [-0.2546, 1.7103] | -38.3231 | 66.5554 | 0.4386 | 1615.3566 | 0.0 | 0.1768 | 0.862273 |
| TSM05_EMA50_CONFIRM | SOL | perp | 1d | {"lookback":30,"ema":50,"lot_free_diagnostic":false} | 152.1026 | 30.2511 | 0.7765 | [-0.14, 1.6506] | -80.5732 | 51.4464 | 0.8238 | 3250.9853 | -1628.2769 | 0.1347 | 0.854 |
| TSM01_CLASSIC | SOL | spot | 4h | {"lookback":84,"cadence":"candle","exposure":1.0,"lot_free_diagnostic":false} | 187.8018 | 35.2654 | 0.7752 | [-0.4444, 1.7861] | -68.01 | 94.5019 | 0.4749 | 2190.7666 | 0.0 | 0.1872 | 0.862273 |
| TSM06_LONG_ONLY | SOL | spot | 4h | {"lookback":84,"long_only":true,"lot_free_diagnostic":false} | 187.8018 | 35.2654 | 0.7752 | [-0.4444, 1.7861] | -68.01 | 94.5019 | 0.4749 | 2190.7666 | 0.0 | 0.1872 | 0.862273 |
| TSM02_NEUTRAL_ZONE | ETH | perp | 4h | {"lookback":84,"neutral_z":0.5,"lot_free_diagnostic":false} | 166.3545 | 32.3049 | 0.7715 | [-0.2446, 1.6361] | -49.4571 | 164.6888 | 0.6354 | 2501.6114 | -445.051 | 0.0912 | 0.862273 |
| TSM02_NEUTRAL_ZONE | ETH | perp | 1d | {"lookback":30,"neutral_z":0.25,"lot_free_diagnostic":false} | 162.629 | 31.7829 | 0.7507 | [-0.1546, 1.5485] | -61.3098 | 60.0081 | 0.7805 | 1138.6037 | 585.2356 | 0.1136 | 0.862273 |

## 4. Controles Obrigatórios (Passivos, EMA50/200 & EMA sem Grid)

| Controle | Asset | TF | Net% | CAGR% | Sharpe | MaxDD% | AvgExp |
| --- | --- | --- | --- | --- | --- | --- | --- |
| CTRL_EMA50 | BTC | 4h | -50.1078 | -18.0192 | -0.1218 | -65.8224 | 0.9586 |
| CTRL_EMA200 | BTC | 4h | 43.1405 | 10.7923 | 0.4563 | -61.9669 | 0.9646 |
| CTRL_EMA50 | BTC | 1d | 30.9815 | 8.0194 | 0.4083 | -55.3167 | 0.9461 |
| CTRL_EMA200 | BTC | 1d | -18.5296 | -5.6892 | 0.096 | -51.4788 | 0.8221 |
| CTRL_EMA50 | ETH | 4h | -65.2028 | -26.0402 | -0.0968 | -81.2912 | 0.9758 |
| CTRL_EMA200 | ETH | 4h | 249.2421 | 42.955 | 0.8625 | -62.3383 | 0.9709 |
| CTRL_EMA50 | ETH | 1d | -66.9703 | -27.1398 | -0.1239 | -86.8906 | 0.944 |
| CTRL_EMA200 | ETH | 1d | -59.2352 | -22.6234 | -0.1118 | -67.7692 | 0.8295 |
| CTRL_EMA50 | SOL | 4h | -52.7013 | -19.2602 | 0.336 | -89.6146 | 0.9899 |
| CTRL_EMA200 | SOL | 4h | 54.572 | 13.2516 | 0.6461 | -91.005 | 0.9729 |
| CTRL_EMA50 | SOL | 1d | 0.705 | 0.201 | 0.5341 | -92.3526 | 0.9648 |
| CTRL_EMA200 | SOL | 1d | -74.7486 | -32.5227 | 0.0798 | -94.2391 | 0.8421 |
| CTRL_EMA50 | BNB | 4h | -78.1197 | -35.2233 | -0.4458 | -87.5641 | 0.9898 |
| CTRL_EMA200 | BNB | 4h | -71.6758 | -30.2646 | -0.336 | -81.8434 | 0.9701 |
| CTRL_EMA50 | BNB | 1d | -44.301 | -15.4027 | -0.011 | -73.7367 | 0.9568 |
| CTRL_EMA200 | BNB | 1d | -75.3709 | -33.0022 | -0.5617 | -79.7335 | 0.837 |
| CTRL_BUY_HOLD | BTC | 4h | 36.8289 | 9.3737 | 0.44 | -73.6924 | 0.9748 |
| CTRL_STATIC_SHORT | BTC | 4h | -72.0189 | -30.507 | -0.4428 | -89.3033 | 0.9575 |
| CTRL_VOL_MATCHED_BH | BTC | 4h | 18.617 | 4.9996 | 0.3794 | -27.3404 | 0.34 |
| CTRL_BUY_HOLD | BTC | 1d | 33.9948 | 8.7239 | 0.4225 | -72.9905 | 0.9743 |
| CTRL_STATIC_SHORT | BTC | 1d | -73.9687 | -31.9335 | -0.4769 | -89.85 | 0.956 |
| CTRL_VOL_MATCHED_BH | BTC | 1d | 36.4146 | 9.2815 | 0.6648 | -23.4808 | 0.2873 |
| CTRL_BUY_HOLD | ETH | 4h | -53.0028 | -19.4076 | 0.0176 | -79.7727 | 0.973 |
| CTRL_STATIC_SHORT | ETH | 4h | -61.1574 | -23.679 | -0.0423 | -89.8558 | 0.9836 |

**Controle EMA sem Grid (Grid Expert repo SOL 15m/4h KISS):** `{"control_name": "EMA_WITHOUT_GRID_KISS_4H", "asset": "SOL", "bars_15m": 72960, "net_return_pct": 44.4, "max_drawdown_pct": -44.04, "sharpe": 0.59, "trades": 0}`

## 5. Cadência de Rebalanceamento (Candle vs Diário/Semanal)

| Asset | TF | L | Cadência | Net% | Sharpe | Turn/yr | MaxDD% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| BTC | 4h | 84 | daily | 47.4937 | 0.4727 | 98.6997 | -54.4451 |
| BTC | 1d | 30 | weekly | 1.7458 | 0.2714 | 28.4324 | -65.9175 |
| BTC | 1h | 168 | daily | -77.5291 | -0.5719 | 148.5215 | -83.7167 |
| ETH | 4h | 84 | daily | -50.3558 | 0.0542 | 102.9793 | -89.0659 |
| ETH | 1d | 30 | weekly | 95.1713 | 0.6223 | 27.8561 | -67.6068 |
| ETH | 1h | 168 | daily | 41.9492 | 0.4896 | 146.0858 | -63.67 |
| SOL | 4h | 84 | daily | -65.5263 | 0.2454 | 107.6463 | -90.576 |
| SOL | 1d | 30 | weekly | -61.5252 | 0.2722 | 34.7067 | -90.1601 |
| SOL | 1h | 168 | daily | 3.041 | 0.5362 | 147.4437 | -80.4639 |
| BNB | 4h | 84 | daily | 3.9632 | 0.3044 | 96.857 | -53.8298 |
| BNB | 1d | 30 | weekly | -64.493 | -0.2278 | 32.4878 | -81.0237 |
| BNB | 1h | 168 | daily | -74.2828 | -0.3685 | 145.2051 | -78.0413 |

## 6. Validação Aprofundada (Random Pareado, Walk-Forward 5-Fold, Estresse de Custos, Lot-Free)

| Variante | Asset | Mkt | TF | Net% | Sharpe | Rand_p95 | BeatsRand | WF_PosRatio | CostBE_Mult | LotFree% | Classificação |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM01_CLASSIC | SOL | spot | 1d | 897.4572 | 1.3383 | 1.0839 | True | 0.8 | 3.0 | 897.7073 | INCONCLUSIVE |
| TSM06_LONG_ONLY | SOL | spot | 1d | 897.4572 | 1.3383 | 0.8863 | True | 0.8 | 3.0 | 897.7073 | INCONCLUSIVE |
| TSM01_CLASSIC | BTC | spot | 1d | 302.5727 | 1.2772 | 0.6513 | True | 0.6 | 3.0 | 307.0242 | INCONCLUSIVE |
| TSM03_VOL_SCALING | SOL | perp | 1d | 49.5787 | 1.1778 | 0.8879 | True | 0.8 | 3.0 | 51.7925 | INCONCLUSIVE |

## 7. Extensões Operacionais Isoladas da Baseline (Seção 8)

| Base | Asset | TF | Extensão | BaseNet% | ExtNet% | DeltaNet% | BaseSharpe | ExtSharpe | BaseDD% | ExtDD% | Stops |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM01_CLASSIC | SOL | 1d | EXT_ATR_TRAILING_3X | 897.4572 | 862.9992 | -34.458 | 1.3383 | 1.3222 | -50.4172 | -50.8161 | 12 |
| TSM01_CLASSIC | SOL | 1d | EXT_VOL_STOP_2_5X | 897.4572 | 895.1811 | -2.2761 | 1.3383 | 1.3371 | -50.4172 | -50.5406 | 4 |
| TSM01_CLASSIC | SOL | 1d | EXT_EXP_CAP_0_75X | 897.4572 | 535.8104 | -361.6468 | 1.3383 | 1.3329 | -50.4172 | -40.2646 | 0 |
| TSM01_CLASSIC | SOL | 1d | EXT_CIRCUIT_BREAKER_20 | 897.4572 | -7.7252 | -905.1824 | 1.3383 | -0.0888 | -50.4172 | -27.1605 | 0 |
| TSM06_LONG_ONLY | SOL | 1d | EXT_ATR_TRAILING_3X | 897.4572 | 862.9992 | -34.458 | 1.3383 | 1.3222 | -50.4172 | -50.8161 | 12 |
| TSM06_LONG_ONLY | SOL | 1d | EXT_VOL_STOP_2_5X | 897.4572 | 895.1811 | -2.2761 | 1.3383 | 1.3371 | -50.4172 | -50.5406 | 4 |
| TSM06_LONG_ONLY | SOL | 1d | EXT_EXP_CAP_0_75X | 897.4572 | 535.8104 | -361.6468 | 1.3383 | 1.3329 | -50.4172 | -40.2646 | 0 |
| TSM06_LONG_ONLY | SOL | 1d | EXT_CIRCUIT_BREAKER_20 | 897.4572 | -7.7252 | -905.1824 | 1.3383 | -0.0888 | -50.4172 | -27.1605 | 0 |
| TSM01_CLASSIC | BTC | 1d | EXT_ATR_TRAILING_3X | 302.5727 | 287.0156 | -15.5571 | 1.2772 | 1.2498 | -28.0028 | -28.5725 | 17 |
| TSM01_CLASSIC | BTC | 1d | EXT_VOL_STOP_2_5X | 302.5727 | 302.5727 | 0.0 | 1.2772 | 1.2772 | -28.0028 | -28.0028 | 0 |
| TSM01_CLASSIC | BTC | 1d | EXT_EXP_CAP_0_75X | 302.5727 | 194.8065 | -107.7662 | 1.2772 | 1.28 | -28.0028 | -21.1592 | 0 |
| TSM01_CLASSIC | BTC | 1d | EXT_CIRCUIT_BREAKER_20 | 302.5727 | 122.8524 | -179.7203 | 1.2772 | 1.0802 | -28.0028 | -20.1265 | 0 |
| TSM03_VOL_SCALING | SOL | 1d | EXT_ATR_TRAILING_3X | 49.5787 | 48.3336 | -1.2451 | 1.1778 | 1.1529 | -13.3587 | -13.4561 | 26 |
| TSM03_VOL_SCALING | SOL | 1d | EXT_VOL_STOP_2_5X | 49.5787 | 49.2829 | -0.2958 | 1.1778 | 1.1717 | -13.3587 | -13.4698 | 11 |
| TSM03_VOL_SCALING | SOL | 1d | EXT_EXP_CAP_0_75X | 49.5787 | 49.5787 | 0.0 | 1.1778 | 1.1778 | -13.3587 | -13.3587 | 0 |
| TSM03_VOL_SCALING | SOL | 1d | EXT_CIRCUIT_BREAKER_20 | 49.5787 | 49.5787 | 0.0 | 1.1778 | 1.1778 | -13.3587 | -13.3587 | 0 |

## 8. Matriz de Capital e Alavancagem (1.000 USDT @ 1x / 2x / 3x)

| Variante | Asset | Mkt | TF | Lev | Net% | CAGR% | Sharpe | MaxDD% | Liquidado | LotRej |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM01_CLASSIC | SOL | spot | 1d | 1.0x | 897.4572 | 92.979 | 1.3383 | -50.4172 | False | 0 |
| TSM01_CLASSIC | SOL | spot | 1d | 2.0x | 2480.8665 | 153.2325 | 1.3285 | -80.0546 | False | 0 |
| TSM01_CLASSIC | SOL | spot | 1d | 3.0x | 1632.1742 | 125.955 | 1.3119 | -93.6798 | False | 0 |
| TSM06_LONG_ONLY | SOL | spot | 1d | 1.0x | 897.4572 | 92.979 | 1.3383 | -50.4172 | False | 0 |
| TSM06_LONG_ONLY | SOL | spot | 1d | 2.0x | 2480.8665 | 153.2325 | 1.3285 | -80.0546 | False | 0 |
| TSM06_LONG_ONLY | SOL | spot | 1d | 3.0x | 1632.1742 | 125.955 | 1.3119 | -93.6798 | False | 0 |
| TSM01_CLASSIC | BTC | spot | 1d | 1.0x | 302.5727 | 48.8951 | 1.2772 | -28.0028 | False | 0 |
| TSM01_CLASSIC | BTC | spot | 1d | 2.0x | 936.6896 | 95.1187 | 1.2797 | -52.6631 | False | 0 |
| TSM01_CLASSIC | BTC | spot | 1d | 3.0x | 1471.2911 | 119.7462 | 1.2575 | -74.1968 | False | 0 |
| TSM03_VOL_SCALING | SOL | perp | 1d | 1.0x | 49.5787 | 12.1973 | 1.1778 | -13.3587 | False | 0 |
| TSM03_VOL_SCALING | SOL | perp | 1d | 2.0x | 117.2497 | 24.8279 | 1.1731 | -25.7944 | False | 0 |
| TSM03_VOL_SCALING | SOL | perp | 1d | 3.0x | 207.9585 | 37.9189 | 1.1836 | -36.1602 | False | 0 |

## 9. Validação Cruzada entre Motores (Simulador Executável vs VectorBT vs NautilusTrader)

| Variante | Asset | Mkt | TF | L | ExecSim% | VectorBT% | Nautilus% | NT_Fills | |VBT-NT|% | LotFree% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM01_CLASSIC | SOL | spot | 1d | 30 | 897.4572 | 928.8209 | 713.9988 | 73 | 214.8221 | 897.7073 |
| TSM06_LONG_ONLY | SOL | spot | 1d | 30 | 897.4572 | 928.8209 | 713.9988 | 73 | 214.8221 | 897.7073 |
| TSM01_CLASSIC | BTC | spot | 1d | 365 | 302.5727 | 315.0983 | -0.0949 | 1 | 315.1932 | 307.0242 |
| TSM03_VOL_SCALING | SOL | perp | 1d | 30 | 49.5787 | 57.6364 | 1545.3314 | 147 | 1487.695 | 51.7925 |

## 10. TSM08 — Portfólio Multi-Ativo (Equal Weight vs Vol-Norm vs Riskfolio HRP)

| Variante | TF | L | Dias | Net% | CAGR% | Sharpe | MaxDD% | AvgPairCorr | p_value |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM08_EQUAL_WEIGHT | 4h | 84 | 1277 | 25.9811 | 6.8243 | 0.3932 | -46.991 | 0.4608 | 0.43226 |
| TSM08_VOL_NORMALIZED | 4h | 84 | 1277 | 6.6659 | 1.8616 | 0.2853 | -44.8339 | 0.4608 | 0.579252 |
| TSM08_RISKFOLIO_HRP_OOS | 4h | 84 | 639 | 47.7107 | 24.9594 | 0.7435 | -43.2062 | 0.4608 | 0.298818 |
| TSM08_EQUAL_WEIGHT | 1d | 30 | 1277 | 122.1364 | 25.6241 | 0.6913 | -47.564 | 0.4609 | 0.178274 |
| TSM08_VOL_NORMALIZED | 1d | 30 | 1277 | 68.2242 | 16.0285 | 0.5463 | -45.4003 | 0.4609 | 0.296813 |
| TSM08_RISKFOLIO_HRP_OOS | 1d | 30 | 639 | 37.6353 | 20.0171 | 0.6329 | -47.0123 | 0.4609 | 0.394414 |

## 11. Relatórios QuantStats HTML

- [q01_TSM01_CLASSIC_SOL_spot_1d.html](file:///C:/Users/USER/Projects/cryptobot/research/quant_lab/reports/q01_TSM01_CLASSIC_SOL_spot_1d.html)
- [q01_TSM06_LONG_ONLY_SOL_spot_1d.html](file:///C:/Users/USER/Projects/cryptobot/research/quant_lab/reports/q01_TSM06_LONG_ONLY_SOL_spot_1d.html)
- [q01_TSM01_CLASSIC_BTC_spot_1d.html](file:///C:/Users/USER/Projects/cryptobot/research/quant_lab/reports/q01_TSM01_CLASSIC_BTC_spot_1d.html)
- [q01_TSM03_VOL_SCALING_SOL_perp_1d.html](file:///C:/Users/USER/Projects/cryptobot/research/quant_lab/reports/q01_TSM03_VOL_SCALING_SOL_perp_1d.html)
