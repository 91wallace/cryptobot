# Session Volume Profile - backtest

Gerado: 2026-12-16T21:56:14.707703+00:00 | 365d | 15m | sessão 09:30-16:00 NY
Capital inicial: 10000 USDT | risco 1%/trade | custos 0.070% por lado
Corte treino/teste (70/30): 2026-08-28

## Auditoria de dados

| Ativo | Exchange | Símbolo | Linhas | Início | Fim | Sessões completas | Incompletas puladas |
|---|---|---|---:|---|---|---:|---:|
| BTC | kucoin | BTC/USDT | 35040 | 2025-12-16 22:00 | 2026-12-16 21:45 | 365 | 0 |
| SOL | kucoinfutures | SOL/USDT:USDT | 35040 | 2025-12-16 22:00 | 2026-12-16 21:45 | 365 | 0 |

## Configuração base (24 bins, 2R, sessão anterior, long+short, com custos)

| Ativo | Período | Trades | Acerto | Payoff | Exp. R | PF | Retorno | Max DD | Sharpe | Maior seq. perdas |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| BTC | completo | 360 | 38.06 | 1.1257 | -0.1577 | 0.6916 | -56.7808% | -59.5658% | -2.8231 | 10 |
| BTC | treino | 250 | 37.2 | 1.1509 | -0.1628 | 0.6817 | -40.7011% | -46.7007% | -2.9551 | 10 |
| BTC | teste | 110 | 40.0 | 1.0709 | -0.1462 | 0.7139 | -16.0797% | -22.4755% | -2.5382 | 5 |
| SOL | completo | 361 | 43.49 | 0.9858 | -0.1172 | 0.7587 | -42.3025% | -43.9208% | -2.1778 | 9 |
| SOL | treino | 251 | 43.82 | 0.9308 | -0.1356 | 0.7261 | -34.031% | -37.0749% | -2.5329 | 9 |
| SOL | teste | 110 | 42.73 | 1.1233 | -0.0752 | 0.838 | -8.2715% | -13.6426% | -1.3828 | 9 |

## Melhor configuração no treino (selecionada sem ver o teste)

| Ativo | Params | Treino n | Treino ExpR | Teste n | Teste ExpR | Teste retorno | Teste DD | Vizinhança + | Sinal
|---|---|---:|---:|---:|---:|---:|---:|---|---|
| BTC | bins=12, 2.0R, prev_session, both | 244 | -0.1545 | 107 | 0.0029 | 0.3111% | -11.6129% | 0/7 | RUIDO ISOLADO |
| SOL | bins=48, 2.0R, prev_session, long_only | 117 | -0.0683 | 47 | -0.1935 | -9.0961% | -12.7278% | 0/7 | RUIDO ISOLADO |

## Top 10 no treino por ativo (com o teste correspondente)

### BTC

| bins | alvo | fonte | direção | treino n | treino ExpR | teste n | teste ExpR | teste PF |
|---:|---:|---|---|---:|---:|---:|---:|---:|
| 12 | 2.0R | prev_session | both | 244 | -0.1545 | 107 | 0.0029 | 1.0074 |
| 24 | 2.0R | prev_session | both | 250 | -0.1628 | 110 | -0.1462 | 0.7139 |
| 12 | 1.5R | prev_session | both | 244 | -0.1895 | 107 | -0.0206 | 0.9462 |
| 12 | 3.0R | prev_session | both | 244 | -0.1896 | 107 | -0.0444 | 0.8899 |
| 12 | 1.0R | prev_session | both | 244 | -0.1962 | 107 | -0.0595 | 0.8352 |
| 12 | 2.0R | prev_session | long_only | 125 | -0.1982 | 50 | -0.1128 | 0.7417 |
| 12 | 3.0R | prev_session | long_only | 125 | -0.2154 | 50 | -0.102 | 0.767 |
| 24 | 1.5R | prev_session | both | 250 | -0.2232 | 110 | -0.1463 | 0.6971 |
| 24 | 2.0R | prev_session | long_only | 126 | -0.2332 | 47 | -0.3102 | 0.4707 |
| 12 | 1.5R | prev_session | long_only | 125 | -0.2356 | 50 | -0.1561 | 0.6464 |

### SOL

| bins | alvo | fonte | direção | treino n | treino ExpR | teste n | teste ExpR | teste PF |
|---:|---:|---|---|---:|---:|---:|---:|---:|
| 48 | 2.0R | prev_session | long_only | 117 | -0.0683 | 47 | -0.1935 | 0.6328 |
| 24 | 2.0R | prev_session | long_only | 120 | -0.0737 | 46 | -0.1161 | 0.7527 |
| 48 | 1.5R | prev_session | long_only | 117 | -0.0849 | 47 | -0.1439 | 0.6948 |
| 12 | 1.5R | prev_session | both | 248 | -0.0956 | 108 | -0.0948 | 0.7786 |
| 48 | 2.0R | prev_session | both | 251 | -0.1019 | 110 | -0.1019 | 0.7945 |
| 24 | 1.5R | prev_session | long_only | 120 | -0.1026 | 46 | -0.0836 | 0.7984 |
| 12 | 1.5R | prev_session | long_only | 120 | -0.1045 | 46 | -0.2667 | 0.4672 |
| 12 | 2.0R | prev_session | long_only | 120 | -0.1073 | 46 | -0.2232 | 0.554 |
| 48 | 1.5R | prev_session | both | 251 | -0.1116 | 110 | -0.1124 | 0.762 |
| 24 | 1.5R | prev_session | both | 251 | -0.1131 | 110 | -0.0899 | 0.7962 |

## Custos: com vs sem

| Ativo | bins | alvo | fonte | direção | ExpR com custos | ExpR sem custos |
|---|---:|---:|---|---|---:|---:|
| BTC | 12 | 1.0R | prev | both | -0.1545 | 0.0405 |
| BTC | 12 | 1.5R | prev | both | -0.138 | 0.057 |
| BTC | 12 | 2.0R | prev | both | -0.1065 | 0.0885 |
| BTC | 12 | 3.0R | prev | both | -0.1453 | 0.0497 |
| BTC | 24 | 1.0R | prev | both | -0.2317 | 0.0064 |
| BTC | 24 | 1.5R | prev | both | -0.1997 | 0.0384 |
| BTC | 24 | 2.0R | prev | both | -0.1577 | 0.0804 |
| BTC | 24 | 3.0R | prev | both | -0.2479 | -0.0097 |
| BTC | 48 | 1.0R | prev | both | -0.2596 | 0.0102 |
| BTC | 48 | 1.5R | prev | both | -0.2098 | 0.0601 |
| BTC | 48 | 2.0R | prev | both | -0.2128 | 0.0571 |
| BTC | 48 | 3.0R | prev | both | -0.2395 | 0.0304 |
| SOL | 12 | 1.0R | prev | both | -0.1314 | 0.0006 |
| SOL | 12 | 1.5R | prev | both | -0.0954 | 0.0366 |
| SOL | 12 | 2.0R | prev | both | -0.0982 | 0.0338 |
| SOL | 12 | 3.0R | prev | both | -0.1262 | 0.0058 |
| SOL | 24 | 1.0R | prev | both | -0.144 | 0.0197 |
| SOL | 24 | 1.5R | prev | both | -0.106 | 0.0577 |
| SOL | 24 | 2.0R | prev | both | -0.1172 | 0.0465 |
| SOL | 24 | 3.0R | prev | both | -0.1424 | 0.0213 |
| SOL | 48 | 1.0R | prev | both | -0.1551 | 0.0319 |
| SOL | 48 | 1.5R | prev | both | -0.1119 | 0.0751 |
| SOL | 48 | 2.0R | prev | both | -0.1019 | 0.0851 |
| SOL | 48 | 3.0R | prev | both | -0.158 | 0.029 |

## Suposições registradas

- Long-only: mesmas entradas da versão long+short, filtrando os shorts (mesmo timing de sinal).
- Seleção feita SÓ no treino, apenas entre custos ligados, com >= 20 trades de treino, por expectância R (desempate por profit factor).
- Split 70/30 por data de sessão (cronológico), comum aos dois ativos.
- Sem reinvestimento: risco fixo de 1% do capital INICIAL (100 USDT) por trade; o capital acumula PnL.
- Profile da 1ª hora fica disponível às 10:30 (4 candles de 15m), e o gatilho só é avaliado depois disso.
- Sessão anterior = sessão imediatamente anterior com dados; lacuna > 3 dias é tratada como feriado/dado ausente e a sessão é pulada.
- Sessões com menos de 20 candles são descartadas por incompletude.
- Mesmo candle com stop e alvo: vale o stop. Gap além do stop executa na abertura (conservador).
- Custos = 0,05% de taxa + 0,02% de slippage por lado (0,14% ida e volta), aplicados sobre o nocional de entrada e saída.
- Sharpe por trade anualizado pela frequência observada de trades (sqrt(trades/ano)).
- BTC via KuCoin spot (BTC/USDT) e SOL via KuCoin Futures (SOL/USDT:USDT), com fallback explícito para Binance/Binance USD-M.

## Leitura

- 12 meses de 15m e ~365 sessões: o teste (30%) tem ~100 sessões por ativo, ainda ruído alto.
- Qualquer configuração que só funcione isoladamente (vizinhança negativa) ou que não sobreviva ao teste deve ser tratada como ruído.
- O grid é exploratório: 192 configurações com seleção no treino inflam o melhor resultado; o teste é o número que importa.
- Não há promoção: validação prospectiva seria o passo seguinte.
