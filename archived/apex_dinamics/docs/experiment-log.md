# Log de Experimentos — Apex Dinamics (Fase 3: Multi-Timeframe & Multi-Ativo)

Total executado na Fase 3: **`56`** estudos estruturais (`S0..S3` em `SOL` 5m–4h; `S0, S1, S3` em `BTC, ETH, BNB` 15m–4h) nos primeiros **70%** (`730d`, `0` lacunas, `100%` funding 8h; últimos `30%` congelados sem consulta), além de reconciliação financeira (`Dev +73.31%` / `Val isolado -15.94%` / `70% +26.51%`) e sensibilidade temporal (`b=6..48`).

## Matriz de Oportunidades (17 Células Ativo × Timeframe — Melhor Variante Nominal vs FDR)

Fonte: [`phase_3_opportunity_matrix.json`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/results/phase_3_opportunity_matrix.json) e [`phase_3_multi_tf_event_study.json`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/results/phase_3_multi_tf_event_study.json).

| Ativo | TF | Var | `n` (`N_eff`) | Horiz | Bruto | IC 95% Stat. | `C1` Maker | `C3` Taker | Donchian `B1` | `q_FDR (C2)` | Classificação |
|---|---|---|---:|---|---:|---|---:|---:|---:|---:|---|
| `SOL` | `5m` | `S2` | `1936` (`1539.1`) | `12b` (`1h`) | `-0.0215%` | `[-0.0585, +0.0191]` | `-0.0615%` | `-0.1615%` | `-0.0116%` | `0.0175` | `EDGE_NOT_DEMONSTRATED` |
| `SOL` | `15m` | `S0` | `1089` (`784.2`) | `12b` (`3h`) | `-0.0271%` | `[-0.1254, +0.0633]` | `-0.0675%` | `-0.1675%` | `+0.0023%` | `0.0509` | `EDGE_NOT_DEMONSTRATED` |
| `SOL` | `30m` | `S2` | `180` (`111.3`) | `12b` (`6h`) | `+0.1248%` | `[-0.1684, +0.4350]` | `+0.0821%` | `-0.0179%` | `+0.0413%` | `0.9178` | `EDGE_NOT_DEMONSTRATED` |
| `SOL` | `1h` | `S2` | `41` (`18.6`) | `6b` (`6h`) | `+0.3033%` | `[-0.2941, +0.8730]` | `+0.2586%` | `+0.1586%` | `-0.0080%` | `0.6347` | `INCONCLUSIVE` *(S0 `n=264` = `-0.3403%`)* |
| `SOL` | `4h` | `S3` | `34` (`24.3`) | `6b` (`24h`) | `-0.8576%` | `[-2.6673, +1.0318]` | `-0.9201%` | `-1.0201%` | `-0.2698%` | `0.6160` | `INCONCLUSIVE` *(S2 `n=0`)* |
| `BTC` | `15m` | `S3` | `813` (`592.4`) | `12b` (`3h`) | `+0.0199%` | `[-0.0529, +0.0950]` | `-0.0201%` | `-0.1201%` | `-0.0139%` | `0.2141` | `EDGE_NOT_DEMONSTRATED` |
| `BTC` | `30m` | `S3` | `403` (`219.1`) | `12b` (`6h`) | `-0.0565%` | `[-0.2234, +0.1182]` | `-0.0970%` | `-0.1970%` | `-0.0377%` | `0.2520` | `EDGE_NOT_DEMONSTRATED` |
| `BTC` | `1h` | `S0` | `257` (`172.6`) | `12b` (`12h`) | `+0.0213%` | `[-0.1831, +0.2382]` | `-0.0198%` | `-0.1198%` | `-0.0572%` | `0.6347` | `EDGE_NOT_DEMONSTRATED` |
| `BTC` | `4h` | `S1` | `52` (`25.0`) | `6b` (`24h`) | `+0.2482%` | `[-0.6813, +1.1424]` | `+0.2075%` | `+0.1075%` | `-0.2080%` | `0.8162` | `INCONCLUSIVE` |
| `ETH` | `15m` | `S3` | `821` (`472.4`) | `12b` (`3h`) | `+0.0472%` | `[-0.0737, +0.1624]` | `+0.0066%` | `-0.0934%` | `+0.0174%` | `0.6347` | `EDGE_NOT_DEMONSTRATED` |
| `ETH` | `30m` | `S0` | `539` (`443.4`) | `12b` (`6h`) | `+0.1412%` | `[-0.0413, +0.3197]` | `+0.0994%` | `-0.0006%` | `+0.0862%` | `0.6347` | `EDGE_NOT_DEMONSTRATED` |
| `ETH` | `1h` | `S1` | `214` (`114.2`) | `12b` (`12h`) | `+0.3055%` | `[-0.1397, +0.7481]` | `+0.2613%` | `+0.1613%` | `+0.1031%` | `0.6160` | `EDGE_NOT_DEMONSTRATED` |
| `ETH` | `4h` | `S3` | `40` (`26.6`) | `6b` (`24h`) | `+0.1076%` | `[-1.1124, +1.3072]` | `+0.0567%` | `-0.0433%` | `-0.1698%` | `0.9178` | `INCONCLUSIVE` |
| `BNB` | `15m` | `S3` | `833` (`471.3`) | `12b` (`3h`) | `+0.0103%` | `[-0.0962, +0.1221]` | `-0.0298%` | `-0.1298%` | `-0.0018%` | `0.3733` | `EDGE_NOT_DEMONSTRATED` |
| `BNB` | `30m` | `S0` | `548` (`326.0`) | `12b` (`6h`) | `+0.0291%` | `[-0.1346, +0.1838]` | `-0.0123%` | `-0.1123%` | `-0.0091%` | `0.6347` | `EDGE_NOT_DEMONSTRATED` |
| `BNB` | `1h` | `S3` | `184` (`93.2`) | `12b` (`12h`) | `+0.2663%` | `[-0.0786, +0.6990]` | `+0.2242%` | `+0.1242%` | `+0.0802%` | `0.6347` | `EDGE_NOT_DEMONSTRATED` |
| `BNB` | `4h` | `S1` | `42` (`30.3`) | `6b` (`24h`) | `-0.2273%` | `[-0.7037, +0.3175]` | `-0.2734%` | `-0.3734%` | `-0.3128%` | `0.4978` | `INCONCLUSIVE` |

- **Promising / Robust Candidates:** `0` de `17` células (`conditional_backtest = NOT_JUSTIFIED`). Todos os ICs 95% de `SOL/BTC/ETH/BNB` cruzaram zero nos horizontes principais e falharam ao controle Benjamini-Hochberg FDR (`qFDR >= 0.2141` para resultados positivos).
- **Seleção Adversa em Todos os Timeframes:** em igual origem temporal, rompimentos que prosseguem sem reteste (`no_retest`) tiveram forte retorno positivo em todos os ativos/TFs (`SOL 15m +0.71%`, `SOL 1h +1.65%`, `ETH 1h +1.44%`, `BNB 1h +1.24%`), enquanto os que retornam ao nível (`retest`) tiveram retorno negativo em todos os cenários (`SOL 15m -0.28%`, `SOL 1h -1.10%`, `SOL 4h -3.62%`, `ETH 1h -0.16%`, `BNB 1h -0.10%`).

## 2026-12-14 - Calibracao 1h da configuracao live (grade limitada)

- **Dados:** SOL/USDT:USDT 1h, KuCoin Futures, 730 dias (17.520 velas; 0 gaps/duplicatas/NaN).
- **Split cronologico:** treino ate 2026-05-09 (12.264 velas); teste 2026-05-09..2026-12-14 (5.256 velas), nao usado na selecao.
- **Grade fixa (24 combinacoes):** prazo_reteste_candles {4,8,16} x max_stop_pct {1.5,2.5,4.0,6.0} x ker_minimo {0.25,0.10}.
- **Baseline live:** treino -4,08% (28 trades); teste +2,05% (18 trades, DD -8,48%).
- **Melhor no treino:** reteste 16 / stop 6% / KER 0,25 -> +5,16% (125 trades); **teste -27,36%** (53 trades, DD -34,61%), apenas 2/6 blocos positivos.
- **Gate de robustez** (teste > 0 e >= 4/6 blocos positivos): **REPROVADO**. Nenhum perfil H1 foi promovido; o arquivo de perfil nao foi mantido.
- **Classificacao:** INCONCLUSIVE_NO_ROBUST_CALIBRATION. A aplicacao mecanica em 180d havia dado +3,65%, mas a selecao calibrada se mostrou overfit; 1h exigiria mudanca de logica/entrada e confirmacao prospectiva.
- **Artefato:** archived/apex_dinamics/backtests/results/apex_1h_calibration_20261214T203907Z.json
