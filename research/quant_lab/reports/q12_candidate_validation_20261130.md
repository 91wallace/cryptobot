# Specialized Grid Candidate Validation

Status: **HISTORICAL_EXPLORATORY_REPLICATION**. Candidate params remain frozen; no production promotion. All market data used is before `2025-05-30T00:00:00Z`.

## Frozen candidates

| Prioridade | Ativo | Estratégia | Leverage nominal | Engine config hash | Contrato / lote | Min notional |
|---|---|---|---:|---|---:|---:|
| Principal | ETH | ATR_P80 | 3.0x | `d2eefa5d2131325c` | 0.001 | 20.0 USDT |
| Principal | SOL | CAP8 | 3.0x | `7a7550edf1aadbe3` | 0.01 | 5.0 USDT |
| Principal | BTC | CAP8 | 3.0x | `ba8db7bfd4424e52` | 0.001 | 50.0 USDT |
| Secundária | BNB | CAP8 | 3.0x | `7a7550edf1aadbe3` | 0.01 | 5.0 USDT |
| Secundária | AVAX | CAP8 | 1.0x | `41d89d23325b323d` | 1.0 | 5.0 USDT |

O arquivo de congelamento contém o dicionário integral de `GridBacktestConfig` por candidata (capital 500 USDT, range ATR 6, step ATR 1, piso 0,35%, CAP8 dinâmico, stop ATR 2, cooldown progressivo 4 barras, reserva 10%, filtro econômico mínimo 15 USDT, fees/slippage, limites de risco e post-only estrito). A estratégia/sinal está identificada separadamente do hash de configuração. Nenhuma config base foi retunada.

## Resultado contínuo de 3 anos (prioridade para retorno efetivamente composto)

Execução sem reiniciar posição entre meses: 2022-05-30 a 2025-05-29, métricas mensais canônicas sobre equity diária. B&H é long-only perpétuo diário 1x, com funding aproximado e custos; controle risk-matched usa a exposição efetiva observada no próprio bloco, ex post, apenas como diagnóstico.

| Rank | Ativo | Retorno composto % a.m. | Mediana | Melhor | Pior | Meses positivos | Max DD | Sharpe | Sortino | Calmar | Ciclos/mês | Fees USDT | Slippage USDT | Funding USDT | Tempo exposto | Leverage efetiva média | Liq. | B&H 1x % a.m. | B&H risk-matched % a.m. |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | BTC | 2.0516 | 0.4361 | 16.5553 | -13.6737 | 56.76% | -22.922307% | 0.908687 | 1.226015 | 0.798788 | 47.9 | 233.6408 | 8.0011 | -0.5683 | 82.37% | 0.281x | 0 | 2.7044 | 0.9802 |
| 2 | SOL | 0.0543 | 0.0 | 11.99 | -11.251 | 5.41% | -26.481433% | 0.09747 | 0.127542 | 0.016998 | 2.8 | 12.5503 | 0.5193 | 0.1103 | 4.91% | 0.011x | 0 | 4.1982 | 0.0946 |
| 3 | ETH | -0.0902 | 0.0 | 11.1873 | -14.9222 | 5.41% | -27.751698% | -0.00572 | -0.006889 | -0.026824 | 2.9 | 14.1998 | 0.7239 | 0.1114 | 3.16% | 0.018x | 0 | 0.1365 | 0.0372 |
| 4 | BNB | -0.3922 | 0.0 | 5.3557 | -19.1379 | 5.41% | -25.084201% | -0.284619 | -0.323893 | -0.127625 | 3.5 | 16.2051 | 0.8537 | -0.2419 | 7.57% | 0.016x | 0 | 2.6643 | 0.062 |
| 5 | AVAX | -0.5711 | 0.0 | 6.0622 | -8.6534 | 32.43% | -25.733452% | -0.47421 | -0.565714 | -0.179952 | 26.4 | 29.3248 | 1.3865 | -1.2694 | 71.41% | 0.048x | 0 | -0.9634 | 0.118 |

### Histórico mensal líquido das cinco candidatas congeladas

- **ETH:** 2022-05 +2.3359% (parcial); 2022-06 +11.1873%; 2022-07 -14.9222%; 2022-08 +0.0000%; 2022-09 +0.0000%; 2022-10 +0.0000%; 2022-11 +0.0000%; 2022-12 +0.0000%; 2023-01 +0.0000%; 2023-02 +0.0000%; 2023-03 +0.0000%; 2023-04 +0.0000%; 2023-05 +0.0000%; 2023-06 +0.0000%; 2023-07 +0.0000%; 2023-08 +0.0000%; 2023-09 +0.0000%; 2023-10 +0.0000%; 2023-11 +0.0000%; 2023-12 +0.0000%; 2024-01 +0.0000%; 2024-02 +0.0000%; 2024-03 +0.0000%; 2024-04 +0.0000%; 2024-05 +0.0000%; 2024-06 +0.0000%; 2024-07 +0.0000%; 2024-08 +0.0000%; 2024-09 +0.0000%; 2024-10 +0.0000%; 2024-11 +0.0000%; 2024-12 +0.0000%; 2025-01 +0.0000%; 2025-02 +0.0000%; 2025-03 +0.0000%; 2025-04 +0.0000%; 2025-05 +0.0000% (parcial)
- **SOL:** 2022-05 +2.5965% (parcial); 2022-06 +11.9900%; 2022-07 -11.2510%; 2022-08 +0.0000%; 2022-09 +0.0000%; 2022-10 +0.0000%; 2022-11 +0.0000%; 2022-12 +0.0000%; 2023-01 +0.0000%; 2023-02 +0.0000%; 2023-03 +0.0000%; 2023-04 +0.0000%; 2023-05 +0.0000%; 2023-06 +0.0000%; 2023-07 +0.0000%; 2023-08 +0.0000%; 2023-09 +0.0000%; 2023-10 +0.0000%; 2023-11 +0.0000%; 2023-12 +0.0000%; 2024-01 +0.0000%; 2024-02 +0.0000%; 2024-03 +0.0000%; 2024-04 +0.0000%; 2024-05 +0.0000%; 2024-06 +0.0000%; 2024-07 +0.0000%; 2024-08 +0.0000%; 2024-09 +0.0000%; 2024-10 +0.0000%; 2024-11 +0.0000%; 2024-12 +0.0000%; 2025-01 +0.0000%; 2025-02 +0.0000%; 2025-03 +0.0000%; 2025-04 +0.0000%; 2025-05 +0.0000% (parcial)
- **BTC:** 2022-05 +0.7958% (parcial); 2022-06 +9.2069%; 2022-07 -13.6737%; 2022-08 +16.5553%; 2022-09 -5.2519%; 2022-10 -0.1119%; 2022-11 +10.6519%; 2022-12 +1.4189%; 2023-01 +0.2858%; 2023-02 -1.7976%; 2023-03 +13.8660%; 2023-04 -0.6016%; 2023-05 +3.2216%; 2023-06 -1.9623%; 2023-07 +0.1155%; 2023-08 +0.5435%; 2023-09 +2.6696%; 2023-10 -1.4754%; 2023-11 +0.0000%; 2023-12 +0.5015%; 2024-01 -9.7038%; 2024-02 +2.5972%; 2024-03 +0.4361%; 2024-04 +15.0278%; 2024-05 +10.3693%; 2024-06 +10.3473%; 2024-07 +7.7949%; 2024-08 +8.4317%; 2024-09 +9.9061%; 2024-10 -3.6594%; 2024-11 +0.0000%; 2024-12 -5.6599%; 2025-01 -1.4466%; 2025-02 -6.6533%; 2025-03 +9.2182%; 2025-04 +0.0000%; 2025-05 +0.0000% (parcial)

- **BNB:** 2022-05 +2.9520% (parcial); 2022-06 +5.3557%; 2022-07 -1.0171%; 2022-08 -19.1379%; 2022-09 +0.0000%; 2022-10 +0.0000%; 2022-11 +0.0000%; 2022-12 +0.0000%; 2023-01 +0.0000%; 2023-02 +0.0000%; 2023-03 +0.0000%; 2023-04 +0.0000%; 2023-05 +0.0000%; 2023-06 +0.0000%; 2023-07 +0.0000%; 2023-08 +0.0000%; 2023-09 +0.0000%; 2023-10 +0.0000%; 2023-11 +0.0000%; 2023-12 +0.0000%; 2024-01 +0.0000%; 2024-02 +0.0000%; 2024-03 +0.0000%; 2024-04 +0.0000%; 2024-05 +0.0000%; 2024-06 +0.0000%; 2024-07 +0.0000%; 2024-08 +0.0000%; 2024-09 +0.0000%; 2024-10 +0.0000%; 2024-11 +0.0000%; 2024-12 +0.0000%; 2025-01 +0.0000%; 2025-02 +0.0000%; 2025-03 +0.0000%; 2025-04 +0.0000%; 2025-05 +0.0000% (parcial)
- **AVAX:** 2022-05 +2.9704% (parcial); 2022-06 +2.6054%; 2022-07 -8.6534%; 2022-08 +2.0457%; 2022-09 +3.9596%; 2022-10 +1.8806%; 2022-11 +2.6126%; 2022-12 +0.8344%; 2023-01 +1.5303%; 2023-02 -6.2910%; 2023-03 -2.3500%; 2023-04 +2.3572%; 2023-05 +2.7344%; 2023-06 -1.5972%; 2023-07 -5.9921%; 2023-08 +0.0000%; 2023-09 +0.0000%; 2023-10 -5.2844%; 2023-11 +0.0000%; 2023-12 +0.0000%; 2024-01 -4.0166%; 2024-02 -2.6719%; 2024-03 +6.0622%; 2024-04 +0.3145%; 2024-05 -5.5459%; 2024-06 -1.1315%; 2024-07 -2.3222%; 2024-08 -2.8418%; 2024-09 +0.0000%; 2024-10 +0.0000%; 2024-11 +0.0000%; 2024-12 +0.0000%; 2025-01 +0.0000%; 2025-02 +0.0000%; 2025-03 +0.0000%; 2025-04 +0.0000%; 2025-05 +0.0000% (parcial)

## Blocos semestrais e regimes

Os seis blocos abaixo reinicializam capital e inventário em 500 USDT para isolar regimes. Eles são resultados por bloco, não uma conta composta contínua. O BTC mensal marca regime descritivo: retorno 6m >+20% bull, <-20% bear; vol anualizada >65% high, <35% low; stress quando drawdown 6m < -20%.

| Ativo | Início | Regime BTC | Retorno candidata % a.m. | Mediana | Meses + | Max DD | Ciclos | B&H 1x % a.m. | B&H risk-matched % a.m. |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| ETH | 2022-05-30 | BEAR/HIGH_VOL/stress | -0.5386 | 0.0 | 28.57% | -27.751698% | 105 | -7.7365 | -0.4787 |
| ETH | 2022-11-30 | BULL/MID_VOL | 1.0175 | -0.056 | 50.0% | -20.262941% | 396 | 5.928 | 3.0457 |
| ETH | 2023-05-30 | BULL/MID_VOL/stress | -3.7979 | -4.4063 | 14.29% | -23.713004% | 262 | 0.5195 | 0.3669 |
| ETH | 2023-11-30 | BULL/MID_VOL/stress | -0.6743 | -1.5742 | 33.33% | -24.322098% | 270 | 9.0098 | 3.4846 |
| ETH | 2024-05-30 | BULL/MID_VOL/stress | 3.8508 | -0.3538 | 42.86% | -13.742501% | 350 | -1.4552 | -0.4497 |
| ETH | 2024-11-30 | SIDEWAYS/MID_VOL/stress | 10.4612 | 9.1375 | 66.67% | -18.758742% | 399 | -6.1217 | -2.5476 |
| SOL | 2022-05-30 | BEAR/HIGH_VOL/stress | 0.3251 | 0.0 | 28.57% | -26.481433% | 102 | -14.2304 | -0.4314 |
| SOL | 2022-11-30 | BULL/MID_VOL | 0.8627 | 0.0 | 33.33% | -26.071319% | 98 | 7.3306 | 1.5762 |
| SOL | 2023-05-30 | BULL/MID_VOL/stress | 0.9487 | 0.0 | 42.86% | -13.02482% | 162 | 18.2829 | 2.8266 |
| SOL | 2023-11-30 | BULL/MID_VOL/stress | 0.455 | 0.0 | 16.67% | -28.469077% | 118 | 16.9106 | 2.0221 |
| SOL | 2024-05-30 | BULL/MID_VOL/stress | 2.6717 | 0.4952 | 57.14% | -24.718433% | 231 | 5.7249 | 2.396 |
| SOL | 2024-11-30 | SIDEWAYS/MID_VOL/stress | 7.7565 | 5.8689 | 83.33% | -17.463326% | 223 | -5.9395 | -0.8076 |
| BTC | 2022-05-30 | BEAR/HIGH_VOL/stress | 2.4676 | 0.7958 | 57.14% | -16.790415% | 423 | -10.6033 | -3.813 |
| BTC | 2022-11-30 | BULL/MID_VOL | 2.3624 | -0.0422 | 50.0% | -9.437756% | 301 | 7.7668 | 2.6722 |
| BTC | 2023-05-30 | BULL/MID_VOL/stress | 0.1863 | 0.1144 | 57.14% | -7.727795% | 170 | 4.7265 | 1.3692 |
| BTC | 2023-11-30 | BULL/MID_VOL/stress | 2.3691 | 2.1027 | 83.33% | -16.223688% | 270 | 8.6613 | 2.6499 |
| BTC | 2024-05-30 | BULL/MID_VOL/stress | 4.0452 | 4.6626 | 57.14% | -13.389557% | 364 | 5.3644 | 1.1766 |
| BTC | 2024-11-30 | SIDEWAYS/MID_VOL/stress | 4.9634 | 2.3575 | 50.0% | -15.658894% | 274 | 0.9612 | 0.6761 |
| BNB | 2022-05-30 | BEAR/HIGH_VOL/stress | -2.3241 | 0.0 | 28.57% | -25.084201% | 125 | -0.5971 | 0.1236 |
| BNB | 2022-11-30 | BULL/MID_VOL | -2.3535 | -1.7645 | 33.33% | -25.840013% | 126 | 1.9605 | 0.8205 |
| BNB | 2023-05-30 | BULL/MID_VOL/stress | 2.4502 | 2.3146 | 57.14% | -12.686349% | 190 | -4.9906 | -1.0946 |
| BNB | 2023-11-30 | BULL/MID_VOL/stress | -1.9934 | -2.0379 | 33.33% | -16.443182% | 229 | 18.7357 | 4.9213 |
| BNB | 2024-05-30 | BULL/MID_VOL/stress | 3.6029 | 0.0 | 42.86% | -22.93302% | 468 | 1.3796 | 0.8782 |
| BNB | 2024-11-30 | SIDEWAYS/MID_VOL/stress | 3.8206 | 4.2878 | 66.67% | -14.276995% | 309 | 0.7875 | 0.5798 |
| AVAX | 2022-05-30 | BEAR/HIGH_VOL/stress | 1.1372 | 2.6054 | 85.71% | -10.654646% | 156 | -11.6813 | -0.3426 |
| AVAX | 2022-11-30 | BULL/MID_VOL | -0.7401 | -0.4407 | 50.0% | -12.135242% | 340 | 1.0544 | 0.3691 |
| AVAX | 2023-05-30 | BULL/MID_VOL/stress | -2.0805 | 0.0 | 14.29% | -16.198123% | 242 | 6.1683 | 0.7069 |
| AVAX | 2023-11-30 | BULL/MID_VOL/stress | -0.7207 | -1.0265 | 50.0% | -8.410805% | 233 | 7.2076 | 0.5758 |
| AVAX | 2024-05-30 | BULL/MID_VOL/stress | 0.6148 | -0.4066 | 42.86% | -7.565853% | 340 | 3.5889 | 0.6074 |
| AVAX | 2024-11-30 | SIDEWAYS/MID_VOL/stress | -1.0052 | -0.885 | 33.33% | -15.623903% | 249 | -11.3341 | -0.5547 |

Retorno líquido composto contínuo por candidata nos seis blocos, contados separadamente:
- ETH: **3/6** blocos positivos (-0.5386%, 1.0175%, -3.7979%, -0.6743%, 3.8508%, 10.4612%).
- SOL: **6/6** blocos positivos (0.3251%, 0.8627%, 0.9487%, 0.455%, 2.6717%, 7.7565%).
- BTC: **6/6** blocos positivos (2.4676%, 2.3624%, 0.1863%, 2.3691%, 4.0452%, 4.9634%).
- BNB: **3/6** blocos positivos (-2.3241%, -2.3535%, 2.4502%, -1.9934%, 3.6029%, 3.8206%).
- AVAX: **2/6** blocos positivos (1.1372%, -0.7401%, -2.0805%, -0.7207%, 0.6148%, -1.0052%).

O resultado resetado é especialmente enganoso para SOL: 6/6 blocos semestrais positivos, mas a execução contínua produziu -2,18% total em três anos (+0,0543% a.m. composto), exposição em apenas 4,91% do tempo e leverage efetiva média 0,011x. Os resets eliminam inventário/estado entre blocos; a métrica contínua é a leitura principal.

### Regimes na série contínua

A atribuição abaixo usa retornos de meses completos da série contínua e rótulos BTC; é descritiva, sem teste inferencial. O detalhe por mês está no artifact `q12_candidate_continuous_regimes.json`.

| Ativo | Bear: média / meses + | Bull: média / meses + | Lateral: média / meses + | Alta vol.: média / meses + | Baixa vol.: média / meses + | Stress: média / meses + |
|---|---|---|---|---|---|---|
| ETH | 1.8646% / 16.67% (n=6) | -1.2435% / 0.0% (n=12) | 0.0% / 0.0% (n=17) | 1.5982% / 14.29% (n=7) | 0.0% / 0.0% (n=6) | -0.1966% / 5.26% (n=19) |
| SOL | 1.9983% / 16.67% (n=6) | -0.9376% / 0.0% (n=12) | 0.0% / 0.0% (n=17) | 1.7129% / 14.29% (n=7) | 0.0% / 0.0% (n=6) | 0.0389% / 5.26% (n=19) |
| BTC | 7.5553% / 83.33% (n=6) | 1.3908% / 50.0% (n=12) | 1.1262% / 52.94% (n=17) | 6.6513% / 85.71% (n=7) | 2.9435% / 83.33% (n=6) | 3.3556% / 63.16% (n=19) |
| BNB | -2.297% / 16.67% (n=6) | -0.0848% / 0.0% (n=12) | 0.0% / 0.0% (n=17) | 0.7651% / 14.29% (n=7) | 0.0% / 0.0% (n=6) | -0.7789% / 5.26% (n=19) |
| AVAX | 1.263% / 66.67% (n=6) | -1.5425% / 16.67% (n=12) | -0.637% / 29.41% (n=17) | 1.4354% / 57.14% (n=7) | -0.279% / 50.0% (n=6) | 0.0724% / 42.11% (n=19) |

## Robustez econômica e execução

Os custos 1x/1,5x/2x multiplicam fees e slippage, mantendo funding observado constante e permitindo que custos mudem as decisões/ciclos. Portanto, resultados não precisam ser monotônicos.

| Ativo | 1x % a.m. | 1,5x | 2x | Ciclos 1x/1,5x/2x | Taker total % a.m. | Fill 70% % a.m. | Fill 70% seed |
|---|---:|---:|---:|---|---:|---:|---:|
| ETH | -0.0902 | 0.0979 | 0.0737 | 105/67/67 | 0.0573 | -0.3763 | 42 |
| SOL | 0.0543 | 0.025 | -0.0041 | 102/102/102 | -0.0325 | -0.0921 | 42 |
| BTC | 2.0516 | 1.1321 | 0.7441 | 1726/1614/1614 | 0.1493 | -0.4108 | 42 |
| BNB | -0.3922 | -0.4388 | -0.484 | 125/125/125 | -0.4981 | -0.3666 | 42 |
| AVAX | -0.5711 | -0.5416 | -0.5574 | 952/748/744 | -0.5282 | -0.6266 | 42 |

BTC fills aleatórios adicionais (seed 42–52), mesma probabilidade 70% e mesma config: média **0.3261% a.m.**, mediana **0.1651%**, faixa -0.4108% a 0.9483%, seeds positivos 72.7%. O cenário não é calibrado com dados de fila; não é intervalo de confiança.

### Sensibilidade de parâmetros e risco de liquidação

- `step_atr_mult` 0,9/1,1 e `min_step_pct` 0,315/0,385 deram resultados idênticos ao controle em todos os cinco ativos no backtest contínuo. Isso confirma que essas variações não alteraram os níveis/execuções nestas configs CAP8; não contam como robustez independente.
- Nenhuma liquidação forçada apareceu nas cinco candidatas nos resultados-base por bloco/contínuos. Distância à liquidação e leverage máxima estão nos artifacts por execução; ausência simulada não valida risco real.
- A escala de custos alterou execução em ETH e AVAX: ciclos caíram com 1,5x/2x. A melhora de ETH em 1,5x é efeito path-dependent de menos fills e não evidência de que custos maiores são benéficos.
- Todos os fills são OHLCV conservadores/strict-touch, sem fila, latência ou partial fills. `fill_prob=0.70` é uma sensibilidade artificial, não taxa observada.

## Portfólio teórico Riskfolio

BTC e SOL foram incluídos após 6/6 blocos semestrais positivos e 1x contínuo positivo; o resultado contínuo de SOL depois mostrou pouca atividade. O portfólio usa retornos mensais da execução contínua, 12 meses anteriores para cada peso, 23 meses OOS, long-only e concentração máxima 70%. Correlação mensal de retornos BTC/SOL: **0,3908**.

| Método | Composto % a.m. OOS | Mediana | Melhor | Pior | Meses + | Max DD | Sharpe mensal anualizado | Sortino | Rebalanceamento USDT | Leverage efetiva est. | Peso máx. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| equal_weight | 1.0237 | 0.218 | 7.5139 | -4.8519 | 56.52% | -8.4483% | 1.1348 | 2.46 | 0.35 | 0.146x | 0.5 |
| inverse_volatility | 0.6179 | 0.1308 | 4.5083 | -2.9111 | 56.52% | -5.1312% | 1.1181 | 2.4146 | 0.3973 | 0.0928x | 0.7 |
| risk_parity | 0.7371 | 0.148 | 7.0619 | -4.8519 | 56.52% | -5.1426% | 1.0292 | 2.1258 | 0.8123 | 0.109x | 0.7 |
| HRP | 0.6581 | 0.14 | 4.8247 | -3.1154 | 56.52% | -5.4843% | 1.1144 | 2.4045 | 0.4154 | 0.0988x | 0.6789 |

BTC isolado no mesmo OOS: 1.9603% a.m., max DD -16.3865%; SOL ficou flat. Equal-weight reduziu drawdown (−8,45%) mas retornou menos que BTC isolado. HRP falhou em 21/23 janelas por matriz singular; pesos anteriores foram carregados e o resultado HRP fica **não confiável**. RP usou Ledoit–Wolf e não falhou. O wrapper existente fixa covariância histórica, por isso o experimento usou diretamente Riskfolio-Lib com shrinkage para esses métodos.

## Classificação e encaminhamento

- **BTC CAP8 15m 3x: HISTORICAL_PROMISING_BUT_EXECUTION_SENSITIVE.** Retorno contínuo +2,0516% a.m.; positivo em 6/6 blocos e ainda +0,7441% a.m. no stress de custos 2x. Porém ficou abaixo de B&H 1x (+2,7044% a.m.), embora acima do benchmark ex post de exposição equivalente (+0,9802%); fill 70% variou de -0,4108% a +0,9483% entre seeds. No máximo merece confirmação de execução independente; não está pronto para validação prospectiva.
- **SOL CAP8: EDGE_NOT_DEMONSTRATED em continuidade.** Blocos resetados positivos não persistiram em uma simulação contínua; full-run quase flat, pior que B&H 1x.
- **ETH ATR p80: EDGE_NOT_DEMONSTRATED.** O piloto de 1 ano não replicou em três anos; retorno composto contínuo negativo e baixa ocupação.
- **BNB CAP8 e AVAX CAP8: EDGE_NOT_DEMONSTRATED.** Retornos contínuos negativos, embora alguns blocos fossem positivos.
- A alocação teórica não supera BTC isolado em retorno; só reduz drawdown. Não justifica composição adicional neste momento.

### Proposta de validação prospectiva

Proponho manter apenas **BTC CAP8 15m 3x nominal** como candidata para uma futura observação prospectiva em Paper isolado, depois de confirmação independente de execução. A alavancagem histórica efetiva foi ~0,281x; sizing/limites devem continuar sendo monitorados como exposição realizada. Não foi criada coorte ou serviço persistente nesta pesquisa, e nada foi promovido.

## Dados, validação e tentativas descartadas

- Candles e funding CCXT/Binance USDM: 2022-04-15 warm-up a 2025-05-29; 105.216 candles avaliados por ativo, zero gaps, duplicates ou OHLCV nulo. O warm-up de 45 dias ficou fora do PnL; cutoff exclusivo preservado.
- 75 execuções finais: 30 candidato×bloco, 15 cenários de custo, 5 taker, 5 fill 70%, 20 perturbações moderadas. Mais 180 execuções auxiliares de reinício mensal estão preservadas em artifact separado e não usadas para a leitura contínua.
- Rodada inicial de 75 sem warm-up preservada como descartada: primeiro bloco não tinha 200 barras prévias. Rodada corrigida buscou 45 dias só para indicadores.
- Tentativa inicial de Riskfolio preservada como inválida: covariância singular fez o vetor de retornos perder alinhamento; rerun usou shrinkage, carry-forward causal e logou 21 falhas HRP.
- Os 288 experimentos do checkpoint anterior permanecem intactos. O ledger científico registra resultados válidos, negativos e inválidos.
- NautilusTrader não foi usado: não existe adaptador experimental fiel ao motor Grid nesta pesquisa. HftBacktest também não foi apropriado, pois falta histórico L2 multi-anual; nenhum resultado é declarado paridade com Paper Runner v15.
- Holdouts, VM operacional, serviços, dashboard, Shadows, banco e coortes TSMOM não foram acessados/alterados.

## Verificações e checkpoint

- Scripts compilados com `py_compile`; `tests/test_grid_backtester_v2.py`: **16 passed**.
- Checkpoint local criado em `.codex/checkpoints/q12-candidate-validation-20261130`; checkpoint de 288 backtests anterior preservado. Nenhum commit foi criado e o staging compartilhado não foi alterado.

## Arquivos

- Candidatas congeladas: `research/quant_lab/phase11/q12_candidate_freeze.json`.
- Pré-registro: `research/quant_lab/phase11/q12_candidate_validation_preregister.json` e amendments 01–03.
- Resultados 3 anos/custos: `research/quant_lab/artifacts/q12_candidate_validation.json`.
- Regimes contínuos: `research/quant_lab/artifacts/q12_candidate_continuous_regimes.json`.
- Riskfolio: `research/quant_lab/artifacts/q12_candidate_portfolio.json`.
- Seeds de fill: `research/quant_lab/artifacts/q12_candidate_fill_seed_sensitivity.json`.
- Tentativas auxiliares/rejeitadas: `q12_candidate_monthly_regimes.json`, `q12_candidate_validation_initial_no_warmup_discarded.json`, `q12_candidate_portfolio_initial_singular_covariance_discarded.json`.
