# Relatorio Quant Lab: Fork Shadow H V1.10 (`shadow_h_v1_10`) & Validacao Multi-Par (<= 90 Dias)

- **Estudo:** `SHADOW-H-V1-10-MULTIPAIR-90D`
- **Data da Execucao Kaggle (UTC):** `2026-12-27T16:43:16+00:00`
- **Kernel Kaggle (MCP/CLI):** `wallaceghiraldelli/shadow-h-v1-10-multipair-90d` (privado, CPU com internet, `222.42s`)
- **Fonte dos Dados:** KuCoin Futures REST (`api-futures.kucoin.com`: `contracts/active`, `kline/query` 15m/4h, `funding-rates`)
- **Janela Avaliada:** `2026-09-28 -> 2026-12-27` (**`89.78` dias**, estritamente `<= 90 dias`, com `145` dias de historico `4h` previo apenas para aquecimento causal da `EMA(200)`)
- **Codigo Auditavel:**
  - Fork de producao: [grid_live_runner_v1_10.py](file:///root/Projects/cryptobot/tools/grid_live_runner_v1_10.py) (preservando [grid_live_runner.py](file:///root/Projects/cryptobot/tools/grid_live_runner.py) v1.0.0 intacto)
  - Testes do fork: [test_grid_live_runner_v1_10.py](file:///root/Projects/cryptobot/tests/test_grid_live_runner_v1_10.py)
  - Script Kaggle & Testes: [shadow_h_v1_10_kaggle_90d.py](file:///root/Projects/cryptobot/research/quant_lab/grid_v1_10/shadow_h_v1_10_kaggle_90d.py), [test_shadow_h_v1_10_kaggle.py](file:///root/Projects/cryptobot/tests/test_shadow_h_v1_10_kaggle.py)

---

## 1. Correcoes Implementadas no Fork Shadow H V1.10 (`1.10.0-live`)

1. **Eliminacao do flood de `post_only_skipped` (`10.755` ocorrencias na VM):**
   - `v1.0.0` reavaliava niveis de entrada cruzando o BBO a cada `30s` e gravava um evento repetido no JSONL e em `post_only_rejections` a cada ciclo.
   - `V1.10` rastreia `crossed_entry_slots` e `crossed_exit_slots`, registrando a transicao uma unica vez por mudanca de nivel/estado e contabilizando ciclos repetidos em `post_only_skips_deduped`. Nos testes Kaggle de 90 dias, o ruido caiu **97,4%-97,7%** (`10.232 -> 275` eventos em `$33 Fixed`, `16.009 -> 413` em `$100 Fixed`, `7.394 -> 186` em `$33 DynCap8`).
2. **Recuperacao Passiva de Take Profit Cruzado (`tp_reprice_count`):**
   - Quando uma ordem `out_*` de saida cruza o BBO (mercado ja andou alem do alvo de lucro), `v1.0.0` pulava o envio e deixava o slot sem TP na exchange. `V1.10` reposiciona a saida passivamente dentro do BBO (`best_bid` no `BUY` de fechamento `SHORT` / `best_ask` no `SELL` de fechamento `LONG`) com `postOnly=True` e `reduceOnly=True`. No Kaggle em 90 dias, recuperou **`36` saidas em `$33 Fixed`** e **`59` saidas em `$100 Fixed`**.
3. **Paridade Exata de ATR(14) Wilder e Warmup 4h:**
   - Substituiu `tr.rolling(14).mean()` (SMA da `v1.0.0`) por `_calc_atr` Wilder (`engine.py`), alem de ampliar a janela `4h` de `45` para `60` dias.
4. **Limites Dinamicos de Contrato + Guarda Completa de Risco Fase 15:**
   - Extrai `limits.amount.min` e `limits.cost.min` dinamicamente de `ex.market(symbol)` para suportar pares diferentes com seguranca e aplica `_passes_risk_limits` (`max_exposure <= 3.0x`, `margin_util <= 85%`, **`min_liq_dist_pct >= 15%`**) e circuit breaker de `-25%`.
5. **Auditoria Contabil e Reconciliacao:**
   - Registra `realized_pnl_usdt`, `fees_paid_usdt`, `unrealized_pnl_usdt`, limpa ordens ausentes com `ccxt.OrderNotFound` e detecta divergencia (`position_drift_detected`) contra `fetch_positions`.

---

## 2. Resumo Agregado (12 Pares KuCoin Futures, `2026-09-28 -> 2026-12-27`, `89.78d`)

Contexto de mercado nos 90 dias: **forte queda direcional em todos os 12 pares (`B&H 1x` variou de `-38,35%` a `-53,30%`)**, ambiente no qual o seletor `EMA(200) 4h` operou predominantemente vendido (`SHORT`).

| Cenario / Banca | Viaveis | Lucrativos | Retorno Medio | Mediana | Max DD Medio | Sharpe Medio | CB Trips | Skips Brutos | Skips Dedup V1.10 | Reprices TP |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `$33.07 V1.00 Base` | 8/12 | 5/8 (62,5%) | +9,48% | +3,88% | -19,11% | 0,65 | 0 | 11.017 | 309 | 0 |
| `$33.07 V1.10 Fixed` | 8/12 | 6/8 (75,0%) | **+10,47%** | +3,29% | -17,79% | 0,62 | 1 | 10.232 | **275** | 36 |
| `$33.07 V1.10 DynCap8` | **11/12** | **8/11 (72,7%)** | +6,45% | **+5,60%** | **-16,56%** | **0,70** | 3 | 7.394 | **186** | 6 |
| `$100.00 V1.00 Base` | 11/12 | 8/11 (72,7%) | **+10,13%** | **+5,85%** | -18,04% | **1,14** | 0 | 17.483 | 440 | 0 |
| `$100.00 V1.10 Fixed` | 11/12 | **9/11 (81,8%)** | +9,62% | +4,98% | -16,89% | 0,96 | 2 | 16.009 | **413** | 59 |
| `$100.00 V1.10 DynCap8` | **12/12** | 9/12 (75,0%) | +6,17% | +4,77% | **-16,34%** | 0,58 | 2 | 12.257 | **282** | 23 |

---

## 3. Resultados por Par — Banca `$33.07` (Banca Real Atual da VM, `3x`, `<= 90d`)

| Par | MinLot (Inicio / Hoje) | B&H 1x% | V1.00 Base | V1.10 Fixed | V1.10 DynCap8 | Skips (V1.10F) | Ciclos (F / Dyn) |
|---|---|---:|---|---|---|---|---|
| `SOLUSDTM` | $11,76 -> $6,06 | -48,50% | INFEAS ($11,76) | INFEAS ($11,76) | **+9,31% (-8,54%, Sh 2,35)** | 0->0 | 0 / 48 |
| `ETHUSDTM` | $26,73 -> $15,95 | -40,33% | INFEAS ($26,73) | INFEAS ($26,73) | **+8,20% (-11,12%, Sh 1,81)** | 0->0 | 0 / 11 |
| `XBTUSDTM` | $83,18 -> $49,89 | -40,05% | INFEAS ($83,18) | INFEAS ($83,18) | INFEAS ($83,18) | 0->0 | 0 / 0 |
| `XRPUSDTM` | $14,85 -> $8,02 | -46,03% | INFEAS ($14,85) | INFEAS ($14,85) | **+0,59% (-14,21%, Sh 0,23)** | 0->0 | 0 / 52 |
| `BNBUSDTM` | $4,70 | -38,35% | +2,67% (-7,28%) | +5,48% (-5,33%, Sh 1,55) | **+8,53% (-5,53%, Sh 1,91)** | 1580->36 | 130 / 59 |
| `LTCUSDTM` | $4,25 | -38,40% | -5,90% (-12,67%) | **-4,36% (-9,24%, Sh -0,77)** | -9,14% (-13,26%, Sh -1,42) | 2849->82 | 210 / 57 |
| `SUIUSDTM` | $0,57 | -50,07% | +12,47% (-28,25%) | **+21,91% (-24,73%, Sh 1,86)** | +11,53% (-27,49%, CB!) | 1553->22 | 113 / 33 |
| `LINKUSDTM` | $0,79 | -48,17% | -22,75% (-37,61%) | -24,60% (-26,01%, CB!) | -26,51% (-27,76%, CB!) | 911->8 | 19 / 7 |
| `ADAUSDTM` | $1,26 | -48,31% | **+5,09% (-18,67%)** | +4,02% (-22,49%, Sh 0,59) | -10,35% (-26,73%, CB!) | 948->37 | 121 / 22 |
| `NEARUSDTM` | $0,22 | -53,30% | **+79,30% (-21,06%)** | +77,60% (-21,07%, Sh 4,40) | +71,05% (-20,21%, Sh 4,47) | 1450->20 | 126 / 48 |
| `AVAXUSDTM` | $0,58 | -44,41% | -0,66% (-19,00%) | +1,14% (-23,53%, Sh 0,28) | **+2,18% (-21,51%, Sh 0,31)** | 632->48 | 113 / 36 |
| `DOGEUSDTM` | $4,86 | -47,87% | +5,60% (-8,34%) | +2,57% (-9,91%, Sh 0,59) | **+5,60% (-5,84%, Sh 1,86)** | 309->22 | 66 / 23 |

**Leitura operacional em `$33.07`:** No inicio da janela de 90 dias (`2026-09-28`), `SOL` custava `~$118` (`minLot = $11,76 > $11,02` por slot no `L10 Fixed`), tornando `V1.00/V1.10 Fixed` inviaveis em `SOL`, `ETH` e `XRP` naquela data. Somente **`V1.10 DynCap8`** comprimiu a grade dinamicamente (5-6 slots) e conseguiu operar **11 dos 12 pares**, entregando `+9,31%` em `SOLUSDTM`, `+8,20%` em `ETHUSDTM` e `+8,53%` em `BNBUSDTM`.

---

## 4. Resultados por Par — Banca `$100.00` (`3x`, `<= 90d`)

| Par | B&H 1x% | V1.00 Base | V1.10 Fixed | V1.10 DynCap8 | Skips (V1.10F) | Reprices TP (F) |
|---|---:|---|---|---|---|---|
| `SOLUSDTM` | -48,50% | **+19,05% (-8,80%)** | +16,81% (-9,30%, Sh 3,51) | +12,94% (-9,82%, Sh 2,81) | 1067->36 | 5 |
| `ETHUSDTM` | -40,33% | +7,94% (-9,69%) | **+8,86% (-10,31%, Sh 1,92)** | +8,50% (-7,60%, Sh 2,40) | 2997->44 | 10 |
| `XBTUSDTM` | -40,05% | INFEAS ($83,18) | INFEAS ($83,18) | **-8,45% (-12,70%, Sh -2,41)** | 0->0 | 0 |
| `XRPUSDTM` | -46,03% | **+7,99% (-14,38%)** | +2,53% (-15,71%, Sh 0,45) | +4,51% (-12,89%, Sh 0,77) | 2065->50 | 9 |
| `BNBUSDTM` | -38,35% | +3,23% (-9,79%) | **+7,56% (-6,67%, Sh 1,61)** | +5,07% (-8,95%, Sh 1,10) | 1580->36 | 6 |
| `LTCUSDTM` | -38,40% | -6,86% (-18,25%) | **-5,15% (-13,53%, Sh -0,58)** | -7,34% (-15,00%, Sh -1,00) | 2901->90 | 14 |
| `SUIUSDTM` | -50,07% | +12,73% (-29,14%) | **+12,86% (-25,26%, CB!)** | +5,44% (-26,85%, CB!) | 1134->19 | 4 |
| `LINKUSDTM` | -48,17% | -23,52% (-39,20%) | -24,86% (-26,30%, CB!) | -24,24% (-25,97%, CB!) | 923->10 | 0 |
| `ADAUSDTM` | -48,31% | **+5,79% (-20,07%)** | +4,98% (-23,55%, Sh 0,67) | +1,29% (-23,46%, Sh 0,28) | 951->38 | 3 |
| `NEARUSDTM` | -53,30% | **+80,53% (-21,28%)** | +78,61% (-21,28%, Sh 4,40) | +69,63% (-21,54%, Sh 4,33) | 1450->20 | 4 |
| `AVAXUSDTM` | -44,41% | -1,26% (-19,60%) | +1,10% (-24,08%, Sh 0,28) | **+1,62% (-22,13%, Sh 0,31)** | 632->48 | 4 |
| `DOGEUSDTM` | -47,87% | **+5,85% (-8,28%)** | +2,55% (-9,84%, Sh 0,59) | +5,03% (-9,22%, Sh 1,06) | 309->22 | 0 |

---

## 5. Conclusoes Praticas & Recomendacao por Perfil de Banca

1. **Com banca pequena (`$33` na VM):** Usar `tools/grid_live_runner_v1_10.py --mode dyncap8` quando o lote minimo do contrato (`SOL`, `ETH`, `XRP`) ficar proximo ou acima de `$10`, ou `--mode fixed` para ativos de lote fracionario fino (`NEARUSDTM` `minLot $0,22`, `SUIUSDTM` `minLot $0,57`, `BNBUSDTM` `minLot $4,70`).
2. **Com banca `>= $100`:** `V1.10 Fixed` foi lucrativa em **`9/11` pares (`81,8%`)** com destaque para **`NEARUSDTM (+78,61%, Sharpe 4,40)`**, **`SOLUSDTM (+16,81%, Sharpe 3,51, DD -9,30%)`**, **`SUIUSDTM (+12,86%)`**, **`ETHUSDTM (+8,86%, Sharpe 1,92)`** e **`BNBUSDTM (+7,56%, Sharpe 1,61)`** — todos enfrentando um mercado que caiu `-38%` a `-53%`.
3. **Protecao de Risco Validada:** O circuit breaker de `-25%` em `V1.10` travou o prejuizo de `LINKUSDTM` em `-26,01%` / `-26,30%` contra `-37,61%` / `-39,20%` na `V1.00`, reduziu o Max Drawdown medio em todos os cenarios e eliminou >97% do ruido de logs de `postOnly`.
4. **Cautela Obrigatoria:** 90 dias equivalem a um unico regime macro (queda acentuada no 4T/2026 favorecendo `SHORT`); pares de alta volatilidade/pavio (`LINKUSDTM`, `LTCUSDTM`) exigem observacao prospectiva antes de alocacao real.
