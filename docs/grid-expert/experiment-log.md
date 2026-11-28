# Log de Experimentos — Grid Expert (Fases 1 a 9)

## Fase 1 — Sensibilidade Intrabar (60d KuCoin, EMA 200 4h)

- `optimistic_no_funding`: Ret `+113.01%` | DD `-9.11%` | Ciclos `2882` | Funding `+0.00`
- `conservative_strict_no_funding`: Ret `+18.38%` | DD `-15.89%` | Ciclos `2221` | Funding `+0.00`
- `conservative_strict_with_funding`: Ret `+18.28%` | DD `-15.95%` | Ciclos `2221` | Funding `+0.35`

## Fase 2 — Benchmarks 60d (`B01`–`B08`)

- `B01_BH_1X`: Ret `-40.57%` | DD `-47.60%` | Sharpe `-5.81` | AvgNotional `79.22`
- `B02_LONG_3X`: Ret `-294.27%` | DD `-277.17%` | Sharpe `-1.85` | AvgNotional `198.34`
- `B03_SHORT_3X`: Ret `+121.23%` | DD `-15.68%` | Sharpe `6.33` | AvgNotional `237.65`
- `B04_EMA_NoGrid_3X`: Ret `+15.13%` | DD `-47.53%` | Sharpe `1.54` | AvgNotional `168.71`
- `B04_EMA_EqNotional`: Ret `+12.06%` | DD `-15.05%` | Sharpe `2.38` | AvgNotional `64.4`
- `B05_EMA200_4h_Grid_Static`: Ret `+1.42%` | DD `-1.40%` | Sharpe `2.51` | AvgNotional `1.33`
- `B07_Grid_Expert_Original`: Ret `-39.87%` | DD `-41.08%` | Sharpe `-5.22` | AvgNotional `47.04`
- `B08_Grid_Expert_EMA200_4h`: Ret `+18.28%` | DD `-15.95%` | Sharpe `2.1` | AvgNotional `77.23`

## Fase 3 — Contínuo 24 Meses (`SOL/USDT:USDT`)

- `1. Grid Expert Original`: Ret `-34.55%` | DD `-74.68%` | Sharpe `-0.03` | Stops `403`
- `2. EMA 50 (1h)`: Ret `+109.59%` | DD `-47.00%` | Sharpe `0.93` | Stops `406`
- `3. EMA 100 (1h)`: Ret `-2.06%` | DD `-49.18%` | Sharpe `0.2` | Stops `382`
- `4. EMA 200 (1h)`: Ret `-16.37%` | DD `-63.81%` | Sharpe `0.09` | Stops `386`
- `5. EMA 50 (4h)`: Ret `+40.36%` | DD `-55.75%` | Sharpe `0.59` | Stops `441`
- `6. EMA 100 (4h)`: Ret `+142.93%` | DD `-59.88%` | Sharpe `1.0` | Stops `410`
- `7. EMA 200 (4h)`: Ret `+241.45%` | DD `-53.26%` | Sharpe `1.25` | Stops `412`

## Fase 9 — Teste Final Intocado (`Q7-Q8`)

- `OOS_Grid_Original`: Ret `-44.33%` | DD `-45.87%` | Sharpe `-2.02`
- `OOS_EMA200_4h_Base`: Ret `+105.13%` | DD `-34.32%` | Sharpe `2.58`
- `OOS_EMA200_4h_Static`: Ret `+3.81%` | DD `-1.21%` | Sharpe `2.01`
- `OOS_B04_EMA200_4h_NoGrid`: Ret `+202.57%` | DD `-54.08%` | Sharpe `2.33`
- `OOS_Candidate_Consolidated`: Ret `+42.71%` | DD `-11.23%` | Sharpe `3.08`
