# Q12 Specialized Grid — replicação multiativo

Estado: **HISTORICAL_EXPLORATORY_WALK_FORWARD**. Corte exclusivo: `2025-05-30 00:00:00+00:00`. Janela: 365 dias; treino/teste cronológico 50/50.

## Protocolo executado

- 9 perpétuos Binance USDM (BTC, ETH, SOL, BNB, XRP, ADA, AVAX, LINK, DOGE), dados públicos CCXT, candles 15m, sinal 4h, funding histórico.
- Orçamento fixo: 144 backtests (9 ativos × 2 mecanismos × 4 alavancagens × 2 blocos); CAP8 e ATR p80 congelados; capital 500 USDT.
- Seleção por ativo somente no treino: maior retorno composto mensal canônico entre as 8 células; empate prefere menor leverage e CAP8. A célula escolhida foi avaliada no bloco posterior sem novo ajuste.
- Taxas fixas: maker 2 bps, taker 6 bps, slippage 1 bp, funding histórico. Lotes e mínimos da metadata CCXT. Buy & Hold diário 1x com funding aproximado; caixa = 0%.
- Retorno mensal via `compute_monthly_return_metrics_from_equity` e risco via `compute_metrics` em `tools/metrics.py`.
- Causalidade: timestamps Binance são abertura; candles HTF deslocados até o fechamento (+4h) e ATR p80 atrasado uma barra 15m.

## Ranking walk-forward

| # | Ativo | Seleção treino | Treino % a.m. | Teste % a.m. | Mediana | Melhor | Pior | Meses + | Max DD | Sharpe | Sortino | Calmar | Exposição no mercado | Notional médio USDT | Leverage efetiva | Utilização de capital | Ciclos/mês | Fees USDT | Slippage USDT | Funding USDT | B&H % a.m. |
|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | ETH | ATR_P80 3.0x | 5.0458 | 10.7394 | 2.323 | 33.7213 | -4.8981 | 71.43% | -18.840972% | 2.142284 | 3.226179 | 7.042984 | 87.61% | 343.91 | 0.519x | N/A | 57.0 | 53.1616 | 1.6211 | -0.3781 | -5.8351 |
| 2 | SOL | CAP8 3.0x | 8.2707 | 8.2509 | 6.1029 | 22.6704 | 0.0 | 85.71% | -17.820808% | 1.985118 | 3.215571 | 5.206429 | 97.65% | 151.64 | 0.253x | N/A | 32.3 | 25.3814 | 0.6728 | -2.0363 | -6.1457 |
| 3 | BTC | CAP8 3.0x | 1.9583 | 5.6496 | 1.1464 | 23.078 | -6.4237 | 57.14% | -14.989495% | 1.67138 | 2.47228 | 3.843966 | 97.72% | 337.27 | 0.528x | N/A | 39.7 | 28.1659 | 0.7752 | -2.4078 | 1.0586 |
| 4 | BNB | CAP8 3.0x | 1.7016 | 3.0618 | 2.8398 | 8.7095 | -6.2468 | 71.43% | -14.334084% | 1.172773 | 1.49634 | 1.978734 | 91.41% | 226.03 | 0.405x | N/A | 40.0 | 29.3721 | 0.9195 | -1.5498 | 1.0169 |
| 5 | AVAX | CAP8 1.0x | -0.1116 | 2.2501 | 0.9173 | 9.2432 | -2.2115 | 57.14% | -5.937376% | 1.540553 | 2.486247 | 3.407106 | 98.25% | 46.73 | 0.086x | N/A | 37.3 | 7.5101 | 0.2519 | 0.6827 | -10.8654 |
| 6 | DOGE | ATR_P80 1.0x | 0.2131 | 0.3126 | 0.9393 | 6.1566 | -11.8075 | 71.43% | -12.891706% | 0.23806 | 0.318856 | 0.203071 | 88.45% | 86.98 | 0.172x | N/A | 44.3 | 11.4528 | 0.4199 | -0.9064 | -10.286 |
| 7 | XRP | ATR_P80 1.0x | -0.0495 | -0.4496 | -0.496 | 2.7865 | -5.9726 | 42.86% | -12.945853% | -0.155774 | -0.204852 | -0.282887 | 91.05% | 99.04 | 0.188x | N/A | 30.6 | 9.1198 | 0.4133 | -1.9091 | 6.8972 |
| 8 | LINK | ATR_P80 1.0x | -0.7901 | -0.7818 | 0.4023 | 8.5028 | -11.4809 | 57.14% | -23.154538% | -0.255293 | -0.335107 | -0.271713 | 84.3% | 76.98 | 0.162x | N/A | 54.0 | 14.6294 | 0.6663 | -0.9538 | -4.131 |
| 9 | ADA | ATR_P80 1.0x | -0.129 | -1.2827 | 0.4063 | 9.3059 | -13.6937 | 57.14% | -16.539987% | -0.531808 | -0.694909 | -0.612892 | 88.82% | 83.65 | 0.171x | N/A | 43.0 | 11.3463 | 0.4626 | -1.1761 | -5.8643 |

Utilização média de capital = **N/A**: o motor não exporta utilização temporal de margem com definição comparável; exposição em mercado, notional médio e leverage efetiva são reportados separadamente. Ciclos/mês usa os 7 meses do bloco, incluindo os parciais de novembro/2024 e maio/2025.

## Retorno mensal por ativo (% líquido)
- **ETH (ATR_P80 3.0x selecionados no treino):** 2024-11 +2.3230% (parcial); 2024-12 +1.6258%; 2025-01 -4.8981%; 2025-02 +21.0776%; 2025-03 +33.7213%; 2025-04 -1.3643%; 2025-05 +16.5303% (parcial)
- **SOL (CAP8 3.0x selecionados no treino):** 2024-11 +2.0666% (parcial); 2024-12 +6.2899%; 2025-01 +7.7112%; 2025-02 +22.6704%; 2025-03 +5.6280%; 2025-04 +6.1029%; 2025-05 +0.0000% (parcial)
- **BTC (CAP8 3.0x selecionados no treino):** 2024-11 +1.1464% (parcial); 2024-12 +6.1813%; 2025-01 +23.0780%; 2025-02 -4.2255%; 2025-03 +17.2525%; 2025-04 -6.4237%; 2025-05 +0.0000% (parcial)
- **BNB (CAP8 3.0x selecionados no treino):** 2024-11 +0.8760% (parcial); 2024-12 +8.3233%; 2025-01 -6.2468%; 2025-02 +2.8398%; 2025-03 +8.7095%; 2025-04 +5.6583%; 2025-05 -1.0329% (parcial)
- **AVAX (CAP8 1.0x selecionados no treino):** 2024-11 +0.9173% (parcial); 2024-12 +9.2432%; 2025-01 -1.3708%; 2025-02 +0.0000%; 2025-03 -2.2115%; 2025-04 +2.4198%; 2025-05 +4.8932% (parcial)
- **DOGE (ATR_P80 1.0x selecionados no treino):** 2024-11 +0.9393% (parcial); 2024-12 +6.1566%; 2025-01 -11.8075%; 2025-02 +5.5784%; 2025-03 +2.3843%; 2025-04 -1.0636%; 2025-05 +0.8096% (parcial)
- **XRP (ATR_P80 1.0x selecionados no treino):** 2024-11 +2.7865% (parcial); 2024-12 +1.3462%; 2025-01 +2.2732%; 2025-02 -0.7514%; 2025-03 -0.4960%; 2025-04 -5.9726%; 2025-05 -1.6051% (parcial)
- **LINK (ATR_P80 1.0x selecionados no treino):** 2024-11 +1.1740% (parcial); 2024-12 -1.6013%; 2025-01 -11.4809%; 2025-02 +8.5028%; 2025-03 +0.8385%; 2025-04 -1.4373%; 2025-05 +0.4023% (parcial)
- **ADA (ATR_P80 1.0x selecionados no treino):** 2024-11 +1.3275% (parcial); 2024-12 +7.1865%; 2025-01 -13.6937%; 2025-02 +9.3059%; 2025-03 -7.8683%; 2025-04 -2.3323%; 2025-05 +0.4063% (parcial)

## Sensibilidade temporal (BTC, ETH, SOL)

Piloto adicional pré-registrado: 72 células de configuração, cada uma executada em treino e teste (144 backtests). Os 15m são o resultado anterior; 5m, 30m e 1h foram buscados nativamente. O cooldown permanece em 4 barras (20m, 120m e 240m, respectivamente) e ATR usa 14 barras; portanto é sensibilidade temporal com parâmetros de barra congelados, sem equivalência de duração.

| Ativo | TF | Seleção treino | Treino % a.m. | Teste % a.m. | Mediana | Pior mês | Meses + | Max DD | Sharpe | Sortino | Calmar | Exposição | Ciclos/mês | Fees | Slippage | Funding | B&H % a.m. |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BTC | 5m | CAP8 1.5x | -0.456 | -0.5539 | 0.0 | -5.3267 | 42.86% | -10.524255% | -0.414436 | -0.50152 | -0.427034 | 85.02% | 62.7 | 24.5952 | 1.026 | 0.1857 | 1.0586 |
| BTC | 15m | CAP8 3.0x | 1.9583 | 5.6496 | 1.1464 | -6.4237 | 57.14% | -14.989495% | 1.67138 | 2.47228 | 3.843966 | 97.72% | 39.7 | 28.1659 | 0.7752 | -2.4078 | 1.0586 |
| BTC | 30m | CAP8 3.0x | 2.9833 | 4.9543 | 0.7321 | -5.2343 | 71.43% | -14.972074% | 1.311173 | 2.111627 | 3.288344 | 99.77% | 16.9 | 11.0804 | 0.3035 | -2.5764 | 1.0586 |
| BTC | 1h | ATR_P80 1.0x | -0.0743 | -1.7862 | -0.2752 | -4.1859 | 28.57% | -15.379385% | -1.297762 | -1.633347 | -0.901323 | 89.54% | 5.0 | 2.8641 | 0.189 | -1.4703 | 1.0586 |
| ETH | 5m | CAP8 1.0x | -0.4188 | -0.8762 | 0.0 | -4.3176 | 42.86% | -11.655337% | -0.641936 | -0.721576 | -0.602936 | 94.38% | 62.3 | 15.5646 | 0.6284 | 0.082 | -5.8351 |
| ETH | 15m | ATR_P80 3.0x | 5.0458 | 10.7394 | 2.323 | -4.8981 | 71.43% | -18.840972% | 2.142284 | 3.226179 | 7.042984 | 87.61% | 57.0 | 53.1616 | 1.6211 | -0.3781 | -5.8351 |
| ETH | 30m | ATR_P80 3.0x | 2.147 | -2.9624 | 0.0 | -22.1788 | 42.86% | -23.23678% | -0.277473 | -0.368792 | -0.948494 | 72.24% | 15.6 | 13.056 | 0.5954 | 0.7486 | -5.8351 |
| ETH | 1h | ATR_P80 1.0x | -0.7483 | 0.8955 | 0.6341 | -3.9643 | 71.43% | -7.028188% | 0.495846 | 0.736274 | 1.089961 | 90.43% | 10.1 | 2.476 | 0.0848 | 0.7663 | -5.8351 |
| SOL | 5m | CAP8 3.0x | 9.5319 | -1.289 | 0.7223 | -15.9563 | 57.14% | -21.939932% | -0.301318 | -0.402592 | -0.464187 | 96.13% | 57.1 | 41.0612 | 1.6391 | -0.9035 | -6.1457 |
| SOL | 15m | CAP8 3.0x | 8.2707 | 8.2509 | 6.1029 | 0.0 | 85.71% | -17.820808% | 1.985118 | 3.215571 | 5.206429 | 97.65% | 32.3 | 25.3814 | 0.6728 | -2.0363 | -6.1457 |
| SOL | 30m | ATR_P80 3.0x | 6.8541 | -2.7893 | 0.0 | -16.3047 | 28.57% | -27.46095% | -0.611145 | -0.749496 | -0.76038 | 39.53% | 7.6 | 6.2071 | 0.2902 | -2.1939 | -6.1457 |
| SOL | 1h | CAP8 2.0x | 6.3424 | 7.2563 | 6.4457 | -0.1866 | 85.71% | -14.393105% | 1.864921 | 2.893844 | 5.460852 | 98.49% | 14.0 | 7.0478 | 0.1626 | -1.7766 | -6.1457 |

Histórico mensal líquido das células selecionadas no treino:
- **BTC 5m (CAP8 1.5x):** 2024-11 +0.3806% (parcial); 2024-12 +1.7121%; 2025-01 -0.1137%; 2025-02 -2.7833%; 2025-03 -5.3267%; 2025-04 +3.0576%; 2025-05 +0.0000% (parcial)
- **BTC 15m (CAP8 3.0x):** 2024-11 +1.1464% (parcial); 2024-12 +6.1813%; 2025-01 +23.0780%; 2025-02 -4.2255%; 2025-03 +17.2525%; 2025-04 -6.4237%; 2025-05 +0.0000% (parcial)
- **BTC 30m (CAP8 3.0x):** 2024-11 +0.7321% (parcial); 2024-12 +6.5267%; 2025-01 +14.2408%; 2025-02 +0.1288%; 2025-03 +14.7920%; 2025-04 -5.2343%; 2025-05 +0.0000% (parcial)
- **BTC 1h (ATR_P80 1.0x):** 2024-11 +0.1304% (parcial); 2024-12 -0.1805%; 2025-01 -4.1859%; 2025-02 -3.3013%; 2025-03 -0.2752%; 2025-04 -3.5325%; 2025-05 +0.7816% (parcial)
- **ETH 5m (CAP8 1.0x):** 2024-11 +1.4022% (parcial); 2024-12 -3.1673%; 2025-01 -4.3176%; 2025-02 +0.7319%; 2025-03 +0.0000%; 2025-04 -0.9624%; 2025-05 +1.2224% (parcial)
- **ETH 15m (ATR_P80 3.0x):** 2024-11 +2.3230% (parcial); 2024-12 +1.6258%; 2025-01 -4.8981%; 2025-02 +21.0776%; 2025-03 +33.7213%; 2025-04 -1.3643%; 2025-05 +16.5303% (parcial)
- **ETH 30m (ATR_P80 3.0x):** 2024-11 +2.6977% (parcial); 2024-12 -4.6733%; 2025-01 -8.8763%; 2025-02 +11.2770%; 2025-03 +8.1428%; 2025-04 -22.1788%; 2025-05 +0.0000% (parcial)
- **ETH 1h (ATR_P80 1.0x):** 2024-11 +0.6341% (parcial); 2024-12 -3.9643%; 2025-01 +0.3174%; 2025-02 +3.7186%; 2025-03 +5.1112%; 2025-04 -2.0905%; 2025-05 +1.9219% (parcial)
- **SOL 5m (CAP8 3.0x):** 2024-11 +2.2634% (parcial); 2024-12 -15.9563%; 2025-01 +2.8169%; 2025-02 +8.9319%; 2025-03 +0.7223%; 2025-04 -4.5579%; 2025-05 +0.0000% (parcial)
- **SOL 15m (CAP8 3.0x):** 2024-11 +2.0666% (parcial); 2024-12 +6.2899%; 2025-01 +7.7112%; 2025-02 +22.6704%; 2025-03 +5.6280%; 2025-04 +6.1029%; 2025-05 +0.0000% (parcial)
- **SOL 30m (ATR_P80 3.0x):** 2024-11 +0.1836% (parcial); 2024-12 +2.2813%; 2025-01 -16.3047%; 2025-02 -1.5438%; 2025-03 +0.0000%; 2025-04 +0.0000%; 2025-05 +0.0000% (parcial)
- **SOL 1h (CAP8 2.0x):** 2024-11 +0.3423% (parcial); 2024-12 +18.5891%; 2025-01 +8.1915%; 2025-02 -0.1866%; 2025-03 +6.4457%; 2025-04 +8.9271%; 2025-05 +2.0322% (parcial)

Leitura do piloto: BTC 30m (+4,9543% a.m.) e SOL 1h (+7,2563%) foram positivos no teste após seleção train-only; ETH 1h foi fraco (+0,8955%). Todos os três 5m foram negativos; ETH 30m e SOL 30m também negativos. Uma divisão temporal não estabelece estabilidade.

## Características no bloco de desenvolvimento

Métricas descritivas calculadas só no treino; não alimentaram seleção. Dollar turnover é proxy OHLCV de liquidez, não profundidade executável. Eficiência direcional = deslocamento líquido / soma de retornos absolutos; reversão = mudança de sinal entre retornos não nulos.

| Ativo | Vol. realizada anualizada | Retorno abs. mediano (bps/15m) | Dollar turnover mediano USDT/15m | Eficiência direcional | Reversões | Funding médio (%/8h) | Configuração selecionada | Teste % a.m. |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| ETH | 62.523% | 14.634 | 51283613.88 | 0.00111 | 52.316% | 0.008084% | ATR_P80 3.0x | 10.7394 |
| SOL | 83.888% | 22.187 | 19505222.44 | 0.0063 | 51.784% | 0.007044% | CAP8 3.0x | 8.2509 |
| BTC | 50.086% | 12.169 | 105120045.07 | 0.01105 | 52.502% | 0.006695% | CAP8 3.0x | 5.6496 |
| BNB | 58.047% | 14.468 | 2935706.99 | 0.00283 | 51.958% | 0.00196% | CAP8 3.0x | 3.0618 |
| AVAX | 92.722% | 24.439 | 1743026.71 | 0.00255 | 52.037% | 0.001055% | CAP8 1.0x | 2.2501 |
| DOGE | 105.25% | 23.714 | 3860111.49 | 0.0143 | 52.195% | 0.007684% | ATR_P80 1.0x | 0.3126 |
| XRP | 90.528% | 16.157 | 3343949.2 | 0.02132 | 51.983% | 0.008204% | ATR_P80 1.0x | -0.4496 |
| LINK | 84.904% | 21.982 | 1268710.49 | 0.00048 | 51.489% | 0.007207% | ATR_P80 1.0x | -0.7818 |
| ADA | 92.568% | 20.609 | 1216288.71 | 0.01446 | 52.444% | 0.007648% | ATR_P80 1.0x | -1.2827 |

## Classificação

- **Promissoras para replicação posterior, sem promoção:** BTC CAP8 3x (+5,6496% a.m.), ETH ATR p80 3x (+10,7394% a.m.) e SOL CAP8 3x (+8,2509% a.m.). Foram escolhidas no treino e superaram B&H no bloco de teste. Drawdowns canônicos: 14,99%, 18,84%, 17,82%. O SOL selecionado aqui é CAP8 3x, portanto não valida o piloto anterior de meia exposição.
- **Sinal exploratório positivo, não confirmado:** BNB CAP8 3x (+3,0618% a.m.), AVAX CAP8 1x (+2,2501% a.m.). Uma janela só, sem confirmação independente.
- **Fraco/inconclusivo:** DOGE ATR p80 1x (+0,3126% a.m.).
- **EDGE_NOT_DEMONSTRATED neste bloco:** XRP ATR p80 1x (-0,4496% a.m.), ADA ATR p80 1x (-1,2827% a.m.), LINK ATR p80 1x (-0,7818% a.m.).
- As características descrevem diferenças, mas não sustentam ainda uma regra estável de especialização: uma única divisão temporal, um regime e multiplicidade de células. Multi-Regime permanece `EDGE_NOT_DEMONSTRATED`; otimização suspensa.
- Riskfolio-Lib não foi aplicado: não há candidatas consistentes em blocos independentes, então pesos estimados seriam instáveis e selecionados retrospectivamente.

## Limitações e auditoria

- Duas rodadas foram excluídas: erro na leitura do lote mínimo (1 contrato interpretado como 1 ativo) e alinhamento HTF pelo timestamp de abertura, que antecipava sinal. O resultado final foi refeito com `market.precision.amount`, HTF deslocado ao fechamento e estado ATR p80 atrasado 1 barra.
- Qualidade dos nove históricos 15m: 35.040 candles/ativo, zero lacunas, duplicatas ou OHLCV nulo; janela 2024-05-30 a 2025-05-29.
- Somente 15m foi validado: o motor usa timing de candle específico; não extrapolei para 5m/30m/1h sem validar semântica de fills/cooldowns.
- OHLCV não modela filas L2, fills parciais ou latência; run_grid_v2 não é paridade do Paper Runner v15. Funding de Buy & Hold é proxy diário; no grid são usados timestamps de liquidação.
- Nominal leverage é teto do sizing, não exposição realizada. Exposição e leverage efetivas constam acima. Não houve ordens reais nem acesso a dados no/apos corte.

Arquivos: `research/quant_lab/phase11/q12_specialized_grid_matrix.py`, `q12_specialized_grid_preregister.json`, `q12_specialized_asset_characteristics.py`; resultados em `research/quant_lab/artifacts/q12_specialized_grid_matrix.json` e `q12_specialized_asset_characteristics.json`.
