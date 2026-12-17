# Registro de Experimentos — Fimathe CA+C1 (Fase 1)

- **Strategy ID:** `STRAT_FIMATHE_CA_C1_V1` | **Backtester:** `v1.0.0` | **Baseline Hash:** `a525ccc4dd5afe8e`
- **Ativo/TF:** `SOL/USDT:USDT` `5m` (`210.240` barras = `730d`, proxy `binanceusdm` + funding real `8h`)
- **Artefatos:** [`phase_1_2_event_study.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_1_2_event_study.json), [`phase_1_3_baselines_f0_f5.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_1_3_baselines_f0_f5.json), [`phase_1_4_validation_splits.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_1_4_validation_splits.json)

---

## 1. Event Study Causal (`Dev+Val` 70%, `147.168` barras)

### 1.1 Comparação Estrutural: CA+C1 vs. CA Isolado vs. Controles

| Universo / Controle | `n` | `N_eff` | TP1 antes SL | TP2 antes SL | Retorno à Caixa | Gross R | Net R | IC 95% Net R |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `ABERTURA_DIA` — **CA+C1 All** | 504 | 390.9 | 51.39% | 30.95% | 83.33% | -0.0784 | **-0.1826** | `[-0.2468, -0.1123]` |
| `ABERTURA_DIA` — Continuidade | 256 | 226.0 | **56.25%** | 35.94% | 79.30% | -0.0023 | -0.1059 | `[-0.1846, -0.0311]` |
| `ABERTURA_DIA` — Contrário | 248 | 199.8 | 46.37% | 25.81% | 87.50% | -0.1569 | -0.2618 | `[-0.3569, -0.1678]` |
| `ABERTURA_DIA` — **CA Isolado** (diag.) | 509 | 439.0 | 37.92% | — | 82.12% | -0.1005 | -0.2704 | `[-0.3366, -0.1966]` |
| `ABERTURA_DIA` — **Controle Aleatório** | 504 | 441.2 | **56.15%** | — | — | -0.0060 | **-0.1102** | `[-0.1805, -0.0425]` |
| `TRES_SESSOES` — **CA+C1 All** | 1481 | 1336.9 | 55.98% | 35.72% | 79.61% | -0.0140 | **-0.1238** | `[-0.1653, -0.0898]` |
| `TRES_SESSOES` — Continuidade | 831 | 653.4 | 55.96% | 37.18% | 78.46% | -0.0130 | -0.1249 | `[-0.1739, -0.0738]` |
| `TRES_SESSOES` — Contrário | 650 | 521.1 | 56.00% | 33.85% | 81.08% | -0.0152 | -0.1223 | `[-0.1840, -0.0557]` |
| `TRES_SESSOES` — **CA Isolado** (diag.) | 1529 | 1447.4 | 41.99% | — | 78.02% | -0.0378 | -0.2144 | `[-0.2572, -0.1705]` |
| `TRES_SESSOES` — **Controle Aleatório** | 1481 | 1325.5 | **59.35%** | — | — | **+0.0431** | **-0.0667** | `[-0.1041, -0.0308]` |
| **Controle Estrutural Donchian-8** | 1941 | 1625.6 | 42.97% | — | 83.46% | +0.0261 | **-0.1007** | `[-0.1412, -0.0530]` |
| **PCM Sequencial (`F2_PCM`)** | 634 | 518.1 | **60.09%** | — | — | — | **-0.0186** | `[-0.0827, +0.0453]` |

**Achados do Event Study:**
1. A projeção C1 melhora o rompimento do CA isolado (`-0.1826 R` vs `-0.2704 R` em `ABERTURA_DIA`; `-0.1238 R` vs `-0.2144 R` em `TRES_SESSOES`), principalmente porque a caixa `2H` exige um deslocamento adicional e reduz a proporção de rompimentos prematuros.
2. Entretanto, **nenhuma variante supera o controle aleatório condicionado por horário/volatilidade/direção** nem o **controle Donchian-8** em `Net R` (`ABERTURA_DIA` `-0.1826 R` vs aleatório `-0.1102 R`; `TRES_SESSOES` `-0.1238 R` vs aleatório `-0.0667 R` e Donchian `-0.1007 R`).
3. Por quê a taxa de acerto `TP1` (~`51%`–`60%`) gera expectativa negativa? Porque a distância geométrica `entry -> TP1` é menor que `entry -> SL`: como a entrada ocorre após rompimento de `Box_top` (com extensão média positiva), o risco até `Box_bottom - 0.05H` é tipicamente `~2.15H–2.4H` enquanto o ganho até `Box_top + 1.9H` é `~1.5H–1.8H`, resultando em **payoff estrutural `0.58–0.63`** (abaixo do ponto de equilíbrio para win rate `55–60%` após custos).
4. **Custo relativo ao tamanho da caixa (`TRES_SESSOES`):** `mean cost_to_box_ratio = 0.1424` (`14.24%` da altura da caixa; mediana `0.1262`, `p90 = 0.2378`). No quartil menor (`Q1: H_pct 0.125%–0.423%`), os custos consomem `24.36%` da caixa (`Gross R +0.0122` -> `Net R -0.1629`), enquanto em `Q4 (H_pct > 0.821%)` consomem `6.78%` (`Gross R +0.0016` -> `Net R -0.0562`).

### 1.2 Desagregação por Sessão (Event Study `TRES_SESSOES`, `Dev+Val` 70%)

- **Ásia (`00:00 UTC`):** `n=504`, TP1 `51.39%`, `Gross R -0.0784`, `Net R -0.1826`, IC 95% `[-0.2453, -0.1153]`.
- **Londres (`08:00 UTC`):** `n=497`, TP1 `59.15%`, `Gross R +0.0421`, `Net R -0.0753`, IC 95% `[-0.1384, -0.0138]`.
- **Nova York (`13:00 UTC`):** `n=480`, TP1 `57.50%`, `Gross R -0.0045`, `Net R -0.1122`, IC 95% `[-0.1707, -0.0575]`.

---

## 2. Baselines Iniciais (`F0`–`F5`)

### 2.1 Resultados em `Dev+Val` (70%, `147.168` barras) e `Frozen Test` (30%, `63.072` barras)

| Baseline | Janela | Trades | Net Ret % | Gross Ret % | PF | WR % | Payoff | Exp R | Sharpe | Max DD % |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `F0_ABERTURA` (`a525ccc4dd5afe8e`) | `Dev+Val` 70% | 480 | -60.88% | -27.47% | 0.6240 | 50.62% | 0.6086 | -0.1954 | -4.5286 | 61.81% |
| `F0_ABERTURA` (`a525ccc4dd5afe8e`) | `Frozen Test` 30% | 200 | -27.98% | -2.26% | 0.6196 | 56.50% | 0.4771 | -0.1625 | -3.9594 | 30.13% |
| `F1_SESSOES` (`757d40f5bcc79d69`) | `Dev+Val` 70% | 1439 | -84.03% | -10.23% | 0.7370 | 55.73% | 0.5854 | -0.1281 | -5.2971 | 85.05% |
| `F1_SESSOES` (`757d40f5bcc79d69`) | `Frozen Test` 30% | 597 | -63.27% | -6.45% | 0.6087 | 56.62% | 0.4664 | -0.1664 | -7.7015 | 63.45% |
| `F2_PCM` (`99f5cf47458692f5`) | `Dev+Val` 70% | 634 | -13.16% | **+32.24%** | 0.9409 | 60.09% | 0.6248 | -0.0186 | -0.5060 | 22.20% |
| `F2_PCM` (`99f5cf47458692f5`) | `Frozen Test` 30% | 186 | -8.42% | **+10.34%** | 0.8831 | 60.22% | 0.5835 | -0.0441 | -1.0087 | 14.21% |
| `F3_ABERTURA_NO_KID` (`36eca5da7d891e76`) | `Dev+Val` 70% | 481 | -59.69% | -26.51% | 0.6264 | 51.56% | 0.5885 | -0.1904 | -4.4847 | 60.53% |
| `F3_ABERTURA_NO_KID` (`36eca5da7d891e76`) | `Frozen Test` 30% | 191 | -17.57% | +8.35% | 0.7382 | 60.21% | 0.4879 | -0.1001 | -2.4382 | 22.43% |
| `F4_SESSOES_NO_KID` (`84e504a70c43a879`) | `Dev+Val` 70% | 1463 | -85.64% | -17.38% | 0.7179 | 56.05% | 0.5630 | -0.1343 | -5.6146 | 86.52% |
| `F4_SESSOES_NO_KID` (`84e504a70c43a879`) | `Frozen Test` 30% | 597 | -57.76% | -0.55% | 0.6364 | 58.12% | 0.4585 | -0.1427 | -6.5903 | 58.46% |
| `F5_PCM_NO_KID` (`be51ca6f37a04193`) | `Dev+Val` 70% | 476 | -27.53% | -3.65% | 0.8232 | 56.72% | 0.6281 | -0.0660 | -1.4077 | 34.26% |
| `F5_PCM_NO_KID` (`be51ca6f37a04193`) | `Frozen Test` 30% | 164 | -18.99% | -6.51% | 0.7203 | 54.27% | 0.6070 | -0.1271 | -2.5126 | 21.93% |

### 2.2 Métricas Operacionais, Estruturais & Risco (`Dev+Val` 70%)

- **Respeito ao Risco (`1.0%` nominal, `3.0%` agregado):** `max_effective_risk_pct = 1.0%` em **todas** as baselines (`mean_effective_risk_pct` entre `0.9669%` e `0.9804%`); `peak_effective_leverage` `1.66x` (`F0`), `2.31x` (`F1`), `1.87x` (`F2`). Rejeições por margem/risco: `1` (`F0`), `2` (`F1`), `0` (`F2`).
- **Sobreposição em `F1_SESSOES` (`Dev+Val`):** `peak_concurrent_positions = 3`, `overlap_bars = 8.460` (`15.6%` das `54.105` barras posicionadas), sendo `opposite_direction_overlap_bars = 4.580` (`54.1%` das barras sobrepostas com LONG e SHORT simultâneos em sessões distintas — inviável como posições independentes em conta one-way KuCoin sem neteamento).
- **`F2_PCM` (Métricas PCM em `Dev+Val`):** `635` ciclos consecutivos, `avg_bars_held = 87.06` (`mediana = 42.5`), `max_stop_streak = 7`, frequência de reconstrução `4.315 / 1.000` barras, `turnover = 605.535,30 USDT`, tempo em mercado `37.51%`. **Observação crítica:** após fechar o trade `#634` em `2025-11-03 03:50 UTC`, o ciclo `#635` entrou em `AGUARDANDO_RETORNO_CAIXA` e permaneceu travado até o fim do histórico porque a cotação não retornou à caixa sem expiração configurada em `PCM`.
- **Custos totais (`Dev+Val`):**
  - `F0_ABERTURA`: taxas `267.40`, spread `22.28`, slippage `44.57`, funding `+0.17 USDT`.
  - `F1_SESSOES`: taxas `589.81`, spread `49.15`, slippage `98.30`, funding `-0.67 USDT`.
  - `F2_PCM`: taxas `363.30`, spread `30.27`, slippage `60.55`, funding `+0.18 USDT` (custos de `454.12 USDT` transformaram `+322.36 USDT` brutos em `-131.58 USDT` líquidos!).

---

## 3. Walk-Forward (`4` Janelas em `Dev+Val`) & Sensibilidade

| Janela WF (`~127.8d` cada) | `F0_ABERTURA` Net / ExpR | `F1_SESSOES` Net / ExpR | `F2_PCM` Net / ExpR |
|---|---|---|---|
| **W1** (`2024-11-28` – `2025-04-05`) | -12.31% / -0.1062 | -21.08% / -0.0661 | -15.15% / -0.0753 |
| **W2** (`2025-04-05` – `2025-08-11`) | -19.13% / -0.1788 | -41.17% / -0.1486 | **+11.46% / +0.0462** (`PF 1.114`) |
| **W3** (`2025-08-11` – `2025-12-17`) | -22.05% / -0.2075 | -42.18% / -0.1511 | -6.46% / -0.0362 |
| **W4** (`2025-12-17` – `2026-04-23`) | -29.96% / -0.2964 | -41.58% / -0.1455 | -8.66% / -0.1279 |

- **Sensibilidade (`Dev+Val` 70%):**
  - `ambiguidades_intrabar = 0` em todas as baselines (`CONSERVATIVE_SL_FIRST` = `OPTIMISTIC_TP_FIRST`).
  - **Custo Zero (contrafactual sem taxas/slippage/funding):** `F0 = -39.22% (-0.1013 R)`, `F1 = -28.56% (-0.0199 R)`, `F2 = +50.98% (+0.0704 R)`.
  - **Execução Maker no TP (`0.02%` sem slippage no TP):** `F0 = -57.06% (-0.1759 R)`, `F1 = -78.29% (-0.1056 R)`, `F2 = -1.89% (-0.0002 R)`.

---

## 4. Respostas às 20 Perguntas Obrigatórias (Seção 17)

1. **A implementação reproduz fielmente a especificação CA+C1?** Sim. Todos os estados, formação em 4 velas com pavios, projeção C1 (`2H`), Kid Bengala na abertura e no rompimento, saídas geométricas (`SL/TP1/TP2`), 3 modos (`ABERTURA_DIA`, `TRES_SESSOES`, `PCM`) e regras de virada/proibições estão implementados e testados em [`tests/test_fimathe_ca_c1.py`](file:///C:/Users/USER/Projects/cryptobot/tests/test_fimathe_ca_c1.py).
2. **A máquina de estados é determinística?** Sim. Config congelada (`a525ccc4dd5afe8e`) e transições determinísticas validadas por testes unitários e invariância por prefixo.
3. **Existe look-ahead em alguma transição?** Não. `ATR(14)` usa estritamente `atr[t-1]`; decisões ocorrem no fechamento da barra `t` e preenchem na abertura da barra `t+1`; testes de invariância por prefixo com choque extremo pós-corte passaram nos 3 modos.
4. **A vela de encerramento PCM é utilizada causalmente?** Sim. Somente após o fechamento completo da barra de saída `k` seus valores `(O, H, L, C)` entram como candle 1 de 4 do novo CA, validado por teste dedicado.
5. **A projeção C1 agrega informação direcional ao rompimento original do CA?** Comparado ao CA isolado (`-0.2704 R` em `ABERTURA_DIA`; `-0.2144 R` em `TRES_SESSOES`), aguardar C1 melhora o resultado (`-0.1826 R` e `-0.1238 R`), porém a expectativa líquida permanece negativa e inferior ao controle aleatório.
6. **Qual a probabilidade de TP1 antes do SL?** `51.39%` em `ABERTURA_DIA` (Event Study `Dev+Val`), `55.98%` em `TRES_SESSOES` (`Dev+Val`), e `60.09%` (`Dev+Val`) / `60.22%` (`Frozen Test`) em `F2_PCM`.
7. **Qual a expectativa líquida em R?** Em `Dev+Val` (`Frozen Test`): `F0_ABERTURA = -0.1954 R` (`-0.1625 R`), `F1_SESSOES = -0.1281 R` (`-0.1664 R`), `F2_PCM = -0.0186 R` (`-0.0441 R`).
8. **A estrutura supera os controles estatísticos?** Não. No Event Study `Dev+Val`, `ABERTURA_DIA` (`-0.1826 R`) e `TRES_SESSOES` (`-0.1238 R`) ficaram abaixo do controle aleatório pareado (`-0.1102 R` e `-0.0667 R`) e do Donchian-8 (`-0.1007 R`). Em `F2_PCM`, o IC 95% cruza zero (`[-0.0827, +0.0453]` em `Dev+Val`), sem evidência estatística de edge positivo líquido (`p_mean_gt_0 = 0.258`).
9. **Qual dos três modos apresentou melhor comportamento?** `F2_PCM` apresentou o melhor comportamento relativo (`-13.16%` líquido e `+32.24%` bruto em `Dev+Val`; `-8.42%` líquido e `+10.34%` bruto no `Frozen Test`), mas com a limitação de travamento em `AGUARDANDO_RETORNO_CAIXA`.
10. **O Kid Bengala agrega valor econômico?** Em `PCM`, sim (`F2_PCM` `-13.16%` vs `F5_PCM_NO_KID` `-27.53%` em `Dev+Val`, e `-8.42%` vs `-18.99%` no `Frozen Test`), pois filtrou rompimentos estendidos e reiniciou aberturas anômalas (`260` reinícios na formação e `113` bloqueios no rompimento em `Dev+Val`). Em `ABERTURA_DIA` e `TRES_SESSOES`, não agregou valor consistente (`F0 -60.88%` vs `F3 -59.69%`; `F1 -84.03%` vs `F4 -85.64%`).
11. **Qual a influência dos custos em canais pequenos?** Severa. Em `TRES_SESSOES`, o custo round-trip consome `24.36%` da altura da caixa no quartil `Q1` (`H_pct <= 0.423%`, degradando `+0.0122 R` bruto para `-0.1629 R` líquido), contra `6.78%` em `Q4` (`H_pct > 0.821%`).
12. **Qual a relação entre H e expectativa?** Canais maiores reduzem drasticamente o arrasto proporcional de custos (`Q1: -0.1629 R` -> `Q4: -0.0562 R` em `TRES_SESSOES`; `Q1: -0.2532 R` -> `Q3/Q4: -0.1240/-0.1298 R` em `ABERTURA_DIA`), mas ainda sem positividade líquida consistente.
13. **Rompimentos de continuidade e contrários apresentam diferenças relevantes?** Em `ABERTURA_DIA`, sim: continuidade teve TP1 `56.25%` (`-0.1059 R`) vs contrário `46.37%` (`-0.2618 R`). Em `TRES_SESSOES`, a diferença desapareceu (`55.96%` / `-0.1249 R` vs `56.00%` / `-0.1223 R`).
14. **Qual sessão possui melhor expectativa?** Em `Dev+Val`, **Londres (`08:00 UTC`)** no backtest (`-0.0762 R`, WR `59.15%`) e **Londres/Nova York** no Event Study (`-0.0753 R` e `-0.1122 R`), muito superiores à **Ásia (`00:00 UTC`, `-0.1954 R`)**. Porém todas ficaram negativas após custos e no `Frozen Test` todas variaram de `-0.1484 R` a `-0.1880 R`.
15. **O risco percentual foi efetivamente respeitado?** Sim: `max_effective_risk_pct = 1.0%` em todos os trades; risco agregado máximo `<= 3.0%` respeitado com rejeições explícitas quando excedido.
16. **Existem limitações operacionais no modo TRES_SESSOES?** Sim: `4.580` barras em `Dev+Val` (`1.932` no `Frozen Test`) tiveram posições simultâneas `LONG` e `SHORT` em sessões diferentes, o que é incompatível com posição única consolidada na KuCoin Futures Classic one-way.
17. **Qual foi o drawdown de cada baseline (`Dev+Val` / `Frozen Test`)?** `F0`: `61.81% / 30.13%`; `F1`: `85.05% / 63.45%`; `F2`: `22.20% / 14.21%`; `F3`: `60.53% / 22.43%`; `F4`: `86.52% / 58.46%`; `F5`: `34.26% / 21.93%`.
18. **Os resultados se sustentam fora da amostra?** A ausência de vantagem líquida se reproduz consistentemente em `Dev`, `Val`, Walk-Forward (`11/12` sub-janelas negativas) e `Frozen Test` (`6/6` baselines negativas).
19. **Existe evidência preliminar de vantagem econômica?** Na configuração canônica baseline em `SOL/USDT:USDT 5m` com execução taker, **não** (`Net R < 0` em todas as baselines e IC 95% negativo ou cruzando zero). O único sinal bruto positivo digno de nota está em `F2_PCM` (`+32.24%` bruto / `+50.98%` em custo zero em `Dev+Val`, `-1.89%` com saída *maker* no TP), totalmente corroído por custos `taker+slippage` e pelo payoff geométrico `~0.62`.
20. **Qual deve ser o escopo da Fase 2?** Antes de qualquer otimização de parâmetros: (a) definir formalmente política de expiração de `AGUARDANDO_RETORNO_CAIXA` no modo `PCM` (para eliminar o travamento perpétuo); (b) testar `F2_PCM` e `ABERTURA_DIA` nos timeframes `15m` e `1m` e nos ativos `BTC/ETH/BNB` (onde `H` relativo aos custos difere, preservando os `30%` finais de `BTC/ETH/BNB` como holdout puro); (c) avaliar saída *maker* em TP e alvos `TP_2` (ou `CRIAR_NOVO_CANAL`/`ABORTAR_CICLO` no Kid Bengala) sob controle FDR.

---

# Registro de Experimentos — Fase 2 (`v2.0.0`): Continuidade PCM, Custos e Validação Multiativo

- **Backtester:** `v2.0.0` | **Checkpoint Base:** `d6425f4` | **Baseline Hash Preservado:** `a525ccc4dd5afe8e`
- **Artefatos:** [`phase_2_1_datasets_and_deadlock.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_2_1_datasets_and_deadlock.json), [`phase_2_2_continuity_and_reconciliation.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_2_2_continuity_and_reconciliation.json), [`phase_2_3_cost_models.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_2_3_cost_models.json), [`phase_2_4_multiasset_pcm.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_2_4_multiasset_pcm.json), [`phase_2_5_viability_abertura_wf.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_2_5_viability_abertura_wf.json), [`phase_2_summary.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_2_summary.json)

---

## 5. Reprodução Determinística do Travamento PCM (`2025-11-03`, `K0`)

- **Última Operação Encerrada (`cycle_id=634`):** `SHORT` (`entry=2025-10-30 12:40 UTC @ 188.75`, `exit=2025-11-03 03:50 UTC @ 176.625`, `bar_idx=97731`, `TP1`, `+7.061 USDT`, `+0.8624 R`).
- **Ciclo Travado (`cycle_id=635`):** `CA_high=178.61`, `CA_low=175.58`, `H=3.03`, `C1 DOWN` (`2025-11-03 06:40 UTC`), `Box_top=178.61`, `Box_bottom=172.55`.
- **Candle Kid Bengala Gatilho (`bar_idx=97870`, `2025-11-03 15:25 UTC`):** `O=174.03, H=174.15, L=165.75, C=167.78`, `range=8.40` (`11.63x ATR[t-1]=0.7221`) e extensão `78.71% > 35%` abaixo de `Box_bottom` -> transição para `AGUARDANDO_RETORNO_CAIXA`.
- **Duração do Bloqueio:** O preço seguiu em queda sem fechar dentro de `[172.55, 178.61]`, bloqueando **`49.298` barras (`33.50%`) em `Dev+Val`** e **`112.369` barras (`53.45%`) nos `730d`**, terminando preso em `AGUARDANDO_RETORNO_CAIXA`.

---

## 6. Etapa A — Políticas de Continuidade `K0`–`K4` (`SOL M5 Dev+Val`, `C1_TAKER_TAKER`) & Reconciliação

| Política | Hash | Trades | Net % | Gross % | Exp R | PF | Max DD % | Iniciados / Aband. / Rec. / Exp. | Elegível | `Val` Rst / Cnt |
|---|---|---:|---:|---:|---:|---:|---:|---|---:|---|
| `K0_WAIT_RETURN_LEGACY` | `99f5cf47458692f5` | 634 | -13.16% | +32.24% | -0.0186 | 0.9409 | 22.20% | `635 / 0 / 0 / 0` | 66.50% | -6.01% / 0.00% |
| `K1_CRIAR_NOVO_CANAL` | `c60feb808d598093` | 788 | -36.67% | +6.77% | -0.0576 | 0.8554 | 43.62% | `974 / 185 / 185 / 0` | 100.0% | +5.09% / +4.94% |
| `K2_ABORTAR_CICLO` | `34d01d9f0e983b26` | 971 | -38.49% | +20.15% | -0.0480 | 0.8734 | 44.38% | `1215 / 243 / 243 / 0` | 100.0% | +4.64% / +4.39% |
| `K3_WAIT_EXP_4` | `e2abeb72fcb886d0` | 987 | -47.43% | +13.16% | -0.0636 | 0.8513 | 48.15% | `1122 / 134 / 134 / 132` | 100.0% | -21.17% / -21.31% |
| **`K3_WAIT_EXP_12` (Sel.)** | `ad8d269f90609574` | 980 | **-11.55%** | **+56.93%** | **-0.0103** | **0.9657** | 30.82% | `1067 / 86 / 86 / 84` | **100.0%** | **+14.87% / +16.26%** |
| `K3_WAIT_EXP_24` | `8db1b3a1ad858607` | 1072 | -36.34% | +35.65% | -0.0406 | 0.8996 | 40.84% | `1159 / 86 / 86 / 85` | 100.0% | -14.97% / -13.86% |
| `K4_DAILY_REANCHOR` | `4bceabfa300724fa` | 996 | -17.15% | +56.39% | -0.0167 | 0.9530 | 25.09% | `1039 / 42 / 42 / 41` | 100.0% | -12.99% / -12.97% |

### Reconciliação Financeira (`K0`, `634` trades)

- **Avaliação A (Replay Fixo dos mesmos `634` trades):**
  - `C0_ZERO_COST`: `+32.236%` (`1.322,36 USDT`, `PF 1.1573`, `+0.0631 R`, `DD 10.24%`) — igual ao retorno bruto porque não há alteração de tamanho de lote nem de trajetória.
  - `C1_TAKER_TAKER`: `-13.158%` (`868,42 USDT`, `fees=363.30`, `spread=30.27`, `slip=60.55`, `funding=+0.18`).
  - `C2_TAKER_MAKER_TP`: `-2.977%` (`970,23 USDT`, `PF 0.9866`, `-0.0002 R`, `fees=289.25`, `spread=21.02`, `slip=42.04`).
- **Avaliação B (Simulação Sequencial):**
  - `C0_ZERO_COST`: `+50.984%` (supera `+32.24%` da Avaliação A porque a ausência de custos mantém a equity maior ao longo das sequências positivas, ampliando o dimensionamento percentual `1%` em trades posteriores — efeito de **capitalização composta dependente da equity**).
  - `C2_TAKER_MAKER_TP`: `-1.886%` (economia composta de custos nas saídas TP1 em relação a `-2.977%` do replay estático).

---

## 7. Etapa B — Modelos de Custo `C0`–`C4` (`SOL M5 Dev+Val`, `K3_WAIT_EXP_12` e `K1`)

| Política | Modelo de Custo | Trades | Net % | Gross % | PF | Exp R | BE WR % / WR % | Max DD % | Partial / Missed TP |
|---|---|---:|---:|---:|---:|---:|---|---:|---|
| `K3_WAIT_EXP_12` | `C0_ZERO_COST` | 980 | +109.42% | +109.42% | 1.2172 | +0.0798 | 55.62% / 60.41% | 11.78% | `0 / 0` |
| `K3_WAIT_EXP_12` | `C1_TAKER_TAKER` | 980 | -11.55% | +56.93% | 0.9657 | -0.0103 | 61.24% / 60.41% | 30.82% | `0 / 0` |
| `K3_WAIT_EXP_12` | `C2_TAKER_MAKER_TP` | 980 | +4.77% | +62.01% | 1.0132 | +0.0082 | 60.10% / 60.41% | 22.24% | `0 / 0` |
| `K3_WAIT_EXP_12` | `C3_MAKER_TP_CONSERVATIVE` | 974 | **+8.82%** | +66.39% | 1.0243 | **+0.0121** | 60.00% / 60.57% | 22.02% | `2 / 5` |
| `K3_WAIT_EXP_12` | `C4a_STRESS_1.5X_FEES_2X_SLIP` | 980 | -42.19% | +43.17% | 0.8497 | -0.0560 | 64.13% / 60.31% | 49.58% | `0 / 0` |
| `K3_WAIT_EXP_12` | `C4b_STRESS_2X_FEES_3X_SLIP` | 980 | -61.39% | +31.88% | 0.7428 | -0.0969 | 67.16% / 60.31% | 65.08% | `0 / 0` |
| `K3_WAIT_EXP_12` | `C4c_STRESS_1BAR_DELAY` | 978 | -5.42% | +67.25% | 0.9845 | -0.0032 | 60.50% / 60.12% | 26.38% | `0 / 0` |
| `K1_CRIAR_NOVO_CANAL` | `C0_ZERO_COST` | 788 | +13.71% | +13.71% | 1.0416 | +0.0197 | 55.98% / 56.98% | 20.38% | `0 / 0` |
| `K1_CRIAR_NOVO_CANAL` | `C3_MAKER_TP_CONSERVATIVE` | 782 | -26.88% | +9.02% | 0.8985 | -0.0383 | 59.76% / 57.16% | 38.64% | `2 / 3` |

---

## 8. Etapas C & D — Matriz Multiativo × Multitimeframe PCM (`16` Células em `Dev+Val` 70%, `K3_WAIT_EXP_12`)

| Ativo | TF | Modelo | Trades | `N_eff` | Gross R | Net R | IC 95% Net R | Net % | PF | Payoff | Cost/Box | Rand Net R | `q_FDR` | Status |
|---|---|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|---:|---|
| `SOL` | `5m` | `C1` | 980 | 723.3 | +0.0709 | -0.0103 | `[-0.0621, +0.0389]` | -11.55% | 0.9657 | 0.6329 | 0.1000 | -0.0574 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `SOL` | `5m` | `C3` | 974 | 715.2 | +0.0747 | **+0.0121** | `[-0.0413, +0.0644]` | **+8.82%** | 1.0243 | 0.6667 | 0.0770 | -0.0626 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `SOL` | `15m` | `C1` | 326 | 317.0 | +0.0021 | -0.0453 | `[-0.1208, +0.0333]` | -13.70% | 0.8903 | 0.6957 | 0.0567 | -0.0654 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `SOL` | `15m` | `C3` | 328 | 296.8 | +0.0064 | -0.0305 | `[-0.1006, +0.0523]` | -9.79% | 0.9238 | 0.7141 | 0.0442 | -0.0512 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `BTC` | `5m` | `C1` | 883 | 651.7 | -0.0330 | -0.1673 | `[-0.2208, -0.1136]` | -73.53% | 0.6121 | 0.5378 | 0.1811 | -0.1916 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `BTC` | `5m` | `C3` | 851 | 651.1 | -0.0242 | -0.1328 | `[-0.1930, -0.0792]` | -65.19% | 0.6725 | 0.5743 | 0.1469 | -0.1772 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `BTC` | `15m` | `C1` | 326 | 274.8 | +0.0105 | -0.0720 | `[-0.1674, +0.0200]` | -20.34% | 0.8179 | 0.6312 | 0.1014 | -0.1416 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `BTC` | `15m` | `C3` | 326 | 279.2 | +0.0126 | -0.0536 | `[-0.1487, +0.0389]` | -15.75% | 0.8630 | 0.6660 | 0.0814 | -0.0798 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `ETH` | `5m` | `C1` | 808 | 615.1 | -0.0121 | -0.1003 | `[-0.1581, -0.0390]` | -55.21% | 0.7813 | 0.6406 | 0.1089 | -0.1228 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `ETH` | `5m` | `C3` | 808 | 654.3 | -0.0197 | -0.0909 | `[-0.1511, -0.0337]` | -51.92% | 0.8074 | 0.6753 | 0.0878 | -0.1058 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `ETH` | `15m` | `C1` | 303 | 237.3 | +0.0261 | -0.0273 | `[-0.1150, +0.0600]` | -8.00% | 0.9356 | 0.6936 | 0.0633 | -0.0360 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `ETH` | `15m` | `C3` | 300 | 232.0 | +0.0374 | -0.0039 | `[-0.0998, +0.0856]` | -2.33% | 0.9821 | 0.7210 | 0.0487 | -0.0152 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `BNB` | `5m` | `C1` | 1023 | 905.2 | +0.0071 | -0.1312 | `[-0.1777, -0.0843]` | -74.37% | 0.6675 | 0.5139 | 0.1894 | -0.1579 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `BNB` | `5m` | `C3` | 1038 | 917.3 | +0.0034 | -0.1072 | `[-0.1603, -0.0575]` | -67.98% | 0.7240 | 0.5606 | 0.1517 | -0.1336 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `BNB` | `15m` | `C1` | 344 | 305.4 | +0.0264 | -0.0492 | `[-0.1251, +0.0210]` | -16.40% | 0.8710 | 0.6346 | 0.0915 | -0.0926 | 1.000 | `EDGE_NOT_DEMONSTRATED` |
| `BNB` | `15m` | `C3` | 343 | 322.6 | +0.0293 | -0.0301 | `[-0.1060, +0.0347]` | -10.72% | 0.9174 | 0.6638 | 0.0717 | -0.0787 | 1.000 | `EDGE_NOT_DEMONSTRATED` |

- **Etapas E, F e G (Síntese):**
  - **Filtro `cost_to_box` (`SOL C3`):** `M5` degradou (`+8.82%` sem filtro -> `-10.49%` em `<=10%`, `+1.55%` em `<=15%`, `+8.61%` em `<=20%`); `M15` ficou praticamente inalterado (`-9.79%` -> `-9.63%`).
  - **Extensão de rompimento (`0.15 / 0.25 / 0.35`):** em `SOL M5 C3`, reduzir para `0.15` (`-15.59%`) ou `0.25` (`-10.41%`) piorou em relação a `0.35` (`+8.82%`); em `SOL M15 C3`, `0.15` atenuou para `-5.23%` (ainda negativo).
  - **`ABERTURA_DIA` (`TP1` vs `TP2` com BE após TP1):** `TP2` foi pior em todas as comparações (`M5 C1: -63.64% vs -60.88%`; `M5 C3: -62.23% vs -56.83%`; `M15 C1: -25.33% vs -24.88%`; `M15 C3: -24.04% vs -21.93%`).
  - **Walk-Forward (`4` janelas contínuas em `Dev+Val`):** `SOL_M5_C3` teve `2/4` positivas (`W1 -7.81%, W2 +7.86%, W3 -12.10%, W4 +24.51%`); `SOL_M15_C3` `1/4` (`-0.94%, -8.41%, -2.49%, +1.97%`); `BTC_M15_C3` `0/4`; `ETH_M15_C3` `2/4` (`+7.98%, +4.83%, -3.80%, -10.30%`); `BNB_M15_C3` `1/4`.

---

## 9. Respostas às 20 Perguntas Obrigatórias da Fase 2 (Seção 18)

1. **Qual foi a causa exata do travamento PCM?** No ciclo `#635` (logo após o fechamento do trade `#634` em `2025-11-03 03:50 UTC`), a vela `2025-11-03 15:25 UTC` (`bar_idx=97870`) rompeu `Box_bottom=172.55` com `range=8.40` (`11.6x ATR`) e extensão `78.71%`, entrando em `AGUARDANDO_RETORNO_CAIXA`. Como o PCM não possuía expiração e o preço não voltou a fechar dentro de `[172.55, 178.61]`, o ciclo travou permanentemente.
2. **Qual percentual do histórico foi perdido pelo travamento?** `33.50%` (`49.298` barras) em `Dev+Val` (`70%`) e `53.45%` (`112.369` barras) no período total de `730d`.
3. **Qual manobra elimina o bloqueio com menor complexidade?** `K1_CRIAR_NOVO_CANAL` e `K2_ABORTAR_CICLO` eliminam o estado de espera com simplicidade estrutural, mas `K3_WAIT_EXP_12` (expiração após `12` candles = `1h` em M5) foi a mais equilibrada operacionalmente (`100%` elegível, `84` expirações, menor perda líquida em `C1` `-11.55%` e `+56.93%` bruto).
4. **CRIAR_NOVO_CANAL preserva a vantagem bruta?** Não — caiu para `+6.77%` bruto e `-36.67%` líquido (`PF 0.8554`) em `SOL M5`, pois incorporar velas extremas de rompimento distorce o novo CA.
5. **ABORTAR_CICLO apresenta melhor comportamento?** Não — produziu `+20.15%` bruto e `-38.49%` líquido (`PF 0.8734`), pior que `K3_WAIT_EXP_12` e `K4_DAILY_REANCHOR`.
6. **Qual o impacto das políticas de expiração?** Eliminar o deadlock elevou o giro (`980` vs `634` trades) e preservou `+56.93%` bruto em `K3_WAIT_EXP_12` (`+56.39%` em `K4`), mas `K3_WAIT_EXP_4` (`-47.43%`) e `K3_WAIT_EXP_24` (`-36.34%`) pioraram significativamente — mostrando sensibilidade elevada ao prazo.
7. **A vantagem bruta PCM permanece após execução contínua?** Parcialmente no bruto (`+56.93%` em `SOL M5 K3_12`, `+109.42%` sem custos), porém sob execução contínua com custos realistas `C1_TAKER_TAKER` torna-se negativa (`-11.55%` em `SOL M5`, negativa nos 4 ativos e 2 timeframes).
8. **A vantagem supera os controles sequenciais?** Em termos relativos de `Net R`, o PCM superou o controle aleatório sequencial nas `16` células (`+0.0087 R` a `+0.0747 R`), mas **não** o suficiente para tornar a expectativa líquida positiva de forma robusta (`15/16` células negativas líquidas).
9. **Qual a origem da diferença entre retorno bruto e custo zero?** Reconciliado via Avaliação A vs B: no replay fixo dos `634` trades de `K0`, retorno a custo zero (`+32.236%`) é idêntico ao retorno bruto; na simulação sequencial contínua (`+50.984%`), a ausência de dreno de custos aumenta a equity sobrevivente, elevando o dimensionamento proporcional (`1%`) dos trades seguintes (capitalização composta).
10. **A saída maker torna a expectativa positiva sob preenchimento conservador?** Apenas marginalmente em `SOL M5` (`+8.82%`, `+0.0121 R`, `PF 1.0243`, IC 95% `[-0.0413, +0.0644]`, `2/4` janelas WF positivas), falhando em todos os outros `7` pares ativo×timeframe (`SOL 15m -9.79%`, `BTC 5m -65.19%`, `BTC 15m -15.75%`, `ETH 5m -51.92%`, `ETH 15m -2.33%`, `BNB 5m -67.98%`, `BNB 15m -10.72%`).
11. **M15 supera M5 após custos?** Sim em `BTC`, `ETH` e `BNB` (reduzindo `cost_to_box` em ~`45%–55%` e cortando perdas em `60%–95%`, ex.: `ETH C3` de `-51.92%` para `-2.33%`), mas não em `SOL C3` (`-9.79%` vs `+8.82%`), e **nenhuma** célula `M15` ficou líquida positiva.
12. **Qual ativo apresenta melhor evidência econômica?** `SOL/USDT:USDT` `5m` sob `C3` (`+0.0121 R`, não significativo) e `ETH/USDT:USDT` `15m` sob `C3` (`-0.0039 R`, `-2.33%`, `PF 0.9821`), ambos sem evidência estatística após bootstrap e FDR.
13. **Existe generalização entre ativos?** Não — `15/16` células tiveram expectativa líquida negativa e `0/16` atingiram `PROMISING_RESEARCH` ou significância `FDR`.
14. **A relação custo/caixinha permite distinguir operações economicamente inviáveis?** Embora canais maiores reduzam o arrasto proporcional (`M15` vs `M5`), aplicar filtros `max_cost_to_box_ratio` (`10%/15%/20%`) dentro de `SOL M5` ou `M15` não criou vantagem líquida positiva.
15. **O limite de extensão de entrada agrega valor?** Reduzir para `0.15` ou `0.25` degradou `SOL M5 C3` (`-15.59%` e `-10.41%` vs `+8.82%` em `0.35`) e apenas atenuou perdas em `SOL M15 C3` (`-5.23%` vs `-9.79%`), sem gerar edge líquido.
16. **TP2 melhora o modo ABERTURA_DIA?** Não — `TP2` com breakeven pós-TP1 piorou todas as configurações (`M5 C1: -63.64% vs -60.88%`, `M15 C3: -24.04% vs -21.93%`), pois `BE` após taxas ainda realiza perda e `TP2` é atingido em apenas `22%–25%` das operações.
17. **Os resultados se sustentam em walk-forward e validação?** Não — mesmo na melhor célula (`SOL M5 C3`), apenas `2/4` janelas walk-forward foram positivas (`W1 -7.81%`, `W3 -12.10%` negativas) e não houve estabilidade entre ativos.
18. **O controle FDR preserva alguma evidência positiva?** Não — `q_fdr = 1.000` em todas as `16` células pré-registradas.
19. **Existe uma candidata justificável para continuar?** Não para implantação em paper ou capital real (`0` `PROMISING_RESEARCH`, `0` `ROBUST_CANDIDATE`, `16/16` `EDGE_NOT_DEMONSTRATED`).
20. **Qual deve ser o escopo da Fase 3?** Arquivamento formal de pesquisa (`NO_ECONOMIC_EDGE_DEMONSTRATED`) preservando os `30%` finais intocados de `BTC/ETH/BNB`, ou encerramento do ciclo Fimathe CA+C1 sem promover filtros ad-hoc; eventual investigação futura só se justifica com nova hipótese estrutural (ex.: ordem limitada na borda da caixa/reteste microestrutural para corrigir o payoff `0.58–0.72`), não re-otimização dos parâmetros atuais.

---

## 10. Fase 3 (`v3.0.0`, 2026-11-29) — Ouro e Forex (`XAUUSD`, `EURUSD`, `GBPUSD`, `2021–2025`)

Todos os resultados desta seção referem-se exclusivamente ao intervalo `Dev+Val` (`70%` iniciais dos `5` anos HistData, `2021`–`2024`), preservando estritamente intocados os `30%` finais (`frozen_30pct_consulted = false`), com artefatos completos em [`phase_3_summary.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_3_summary.json) e arquivos `phase_3_1`–`phase_3_5`.

### 10.1 Estudo de Eventos, DST vs. UTC Fixo e Controle Aleatório (`phase_3_2_event_study.json`)

| Ativo | Configuração | `n` | TP1 % | Gross R | Net R | IC 95% Net R | Rand Gross R | Rand Net R | CA-only Net R |
|---|---|---:|---:|---:|---:|---|---:|---:|---:|
| `XAUUSD` | `M5 ABERTURA_DIA (DST)` | 844 | 49.17% | -0.0308 | -0.2221 | `[-0.2775, -0.1746]` | +0.0007 | -0.1904 | -0.3995 |
| `XAUUSD` | `M5 ABERTURA_DIA (Fixed UTC)` | 881 | 50.17% | -0.0254 | -0.2272 | `[-0.2798, -0.1737]` | — | — | — |
| `XAUUSD` | `M5 TRES_SESSOES (DST)` | 2588 | 51.74% | -0.0261 | -0.1620 | `[-0.1921, -0.1304]` | -0.0148 | -0.1509 | -0.2482 |
| `XAUUSD` | `M15 TRES_SESSOES (DST)` | 2303 | 54.28% | -0.0081 | -0.0898 | `[-0.1302, -0.0509]` | -0.0273 | -0.1090 | -0.1305 |
| `EURUSD` | `M5 ABERTURA_DIA (DST)` | 870 | 51.95% | -0.0398 | -0.1899 | `[-0.2376, -0.1372]` | +0.0229 | -0.1262 | -0.3856 |
| `EURUSD` | `M5 ABERTURA_DIA (Fixed UTC)` | 901 | 56.71% | +0.0112 | -0.1114 | `[-0.1675, -0.0576]` | — | — | — |
| `EURUSD` | `M5 TRES_SESSOES (DST)` | 2627 | 56.49% | +0.0047 | -0.0755 | `[-0.1095, -0.0460]` | -0.0000 | -0.0804 | -0.1433 |
| `EURUSD` | `M15 ABERTURA_DIA (DST)` | 832 | 56.73% | -0.0018 | -0.0746 | `[-0.1299, -0.0231]` | -0.0397 | -0.1134 | -0.1590 |
| `EURUSD` | `M15 TRES_SESSOES (DST)` | 2412 | 55.22% | -0.0233 | -0.0668 | `[-0.1055, -0.0325]` | -0.0039 | -0.0477 | -0.0836 |
| `GBPUSD` | `M5 ABERTURA_DIA (DST)` | 878 | 49.20% | -0.0639 | -0.2537 | `[-0.3074, -0.1992]` | -0.0271 | -0.2163 | -0.5470 |
| `GBPUSD` | `M15 ABERTURA_DIA (DST)` | 850 | 58.24% | +0.0266 | -0.0552 | `[-0.1140, +0.0010]` | +0.0200 | -0.0632 | — |
| `GBPUSD` | `M15 TRES_SESSOES (DST)` | 2441 | 55.26% | -0.0160 | -0.0647 | `[-0.1000, -0.0290]` | +0.0117 | -0.0376 | — |

### 10.2 Baselines Completos FX & Ouro (`phase_3_3_baselines_fx_metals.json`, `30` Células em `Dev+Val`)

| Ativo | Estratégia / TF | Trades | `N_eff` | Win % | Gross R | Net R | PF | Net % | Max DD % | Cost (R) | Swap ($) | Rej. (Lote/Mrg) | `q_FDR` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---:|
| `XAUUSD` | `ABERTURA_DIA M5` | 630 | 495.4 | 48.2% | -0.0278 | -0.2481 | 0.564 | -69.71% | 70.06% | 0.220 | -0.4 | `212 / 1` | 1.0 |
| `XAUUSD` | `TRES_SESSOES M5` | 745 | 727.8 | 47.6% | -0.0379 | -0.2473 | 0.538 | -76.74% | 76.99% | 0.210 | +0.5 | `1839 / 2` | 1.0 |
| `XAUUSD` | `ABERTURA_DIA M15` | 463 | 358.0 | 49.9% | -0.0604 | -0.2093 | 0.574 | -53.40% | 54.14% | 0.149 | -0.3 | `334 / 0` | 1.0 |
| `XAUUSD` | `TRES_SESSOES M15` | 675 | 574.4 | 52.0% | -0.0193 | -0.1510 | 0.698 | -55.38% | 57.01% | 0.131 | -3.2 | `1615 / 0` | 1.0 |
| `XAUUSD` | `PCM_K0 M1` | 694 | 522.9 | 47.0% | -0.0445 | -0.2682 | 0.538 | -76.85% | 76.95% | 0.222 | -5.1 | `214 / 6` | 1.0 |
| `XAUUSD` | `PCM_K3_12 M1` | 964 | 668.0 | 43.0% | -0.0289 | -0.3192 | 0.518 | -91.20% | 91.23% | 0.289 | -4.1 | `3027 / 12` | 1.0 |
| `XAUUSD` | `PCM_K0 M5` | 324 | 292.6 | 53.7% | -0.0021 | -0.1264 | 0.698 | -29.04% | 30.72% | 0.122 | -3.5 | `281 / 0` | 1.0 |
| `XAUUSD` | `PCM_K3_12 M5` | 880 | 625.3 | 47.8% | -0.0485 | -0.2189 | 0.620 | -79.77% | 79.97% | 0.169 | -5.4 | `4656 / 1` | 1.0 |
| `XAUUSD` | `PCM_K0 M15` | 32 | 17.8 | 59.4% | +0.0945 | +0.0149 | 0.965 | -0.38% | 3.65% | 0.079 | -0.2 | `117 / 0` | 1.0 |
| `XAUUSD` | `PCM_K3_12 M15` | 399 | 326.4 | 51.4% | -0.0373 | -0.1435 | 0.701 | -37.63% | 41.20% | 0.105 | -4.1 | `1213 / 0` | 1.0 |
| `EURUSD` | `ABERTURA_DIA M5` | 845 | 677.0 | 52.0% | -0.0426 | -0.1873 | 0.573 | -77.26% | 77.89% | 0.145 | +0.9 | `5 / 15` | 1.0 |
| `EURUSD` | `TRES_SESSOES M5` | 2409 | 2071.2 | 56.4% | +0.0031 | -0.0802 | 0.808 | -81.19% | 82.33% | 0.083 | -5.2 | `163 / 12` | 1.0 |
| `EURUSD` | `ABERTURA_DIA M15` | 800 | 687.5 | 56.6% | -0.0033 | -0.0764 | 0.821 | -42.94% | 45.31% | 0.073 | -2.0 | `1 / 0` | 1.0 |
| `EURUSD` | `TRES_SESSOES M15` | 1761 | 1577.5 | 55.5% | -0.0176 | -0.0698 | 0.825 | -66.72% | 69.25% | 0.049 | -27.6 | `324 / 0` | 1.0 |
| `EURUSD` | `PCM_K0 M1` | 1046 | 850.0 | 51.2% | -0.0515 | -0.1932 | 0.605 | -83.20% | 83.20% | 0.139 | -8.2 | `19 / 86` | 1.0 |
| `EURUSD` | `PCM_K3_12 M1` | 1749 | 1561.6 | 51.5% | -0.0499 | -0.2187 | 0.616 | -96.08% | 96.08% | 0.166 | -9.4 | `1381 / 308` | 1.0 |
| `EURUSD` | `PCM_K0 M5` | 407 | 338.0 | 49.6% | -0.0953 | -0.1619 | 0.656 | -44.88% | 45.23% | 0.062 | -11.3 | `1 / 0` | 1.0 |
| `EURUSD` | `PCM_K3_12 M5` | 2044 | 1844.2 | 52.6% | -0.0486 | -0.1342 | 0.672 | -90.04% | 90.10% | 0.083 | -20.1 | `2127 / 1` | 1.0 |
| `EURUSD` | `PCM_K0 M15` | 74 | 43.3 | 56.8% | +0.0253 | -0.0156 | 0.983 | -0.43% | 6.79% | 0.031 | -6.0 | `1 / 0` | 1.0 |
| `EURUSD` | `PCM_K3_12 M15` | 687 | 550.5 | 56.3% | +0.0044 | -0.0341 | 0.919 | -18.37% | 24.74% | 0.033 | -26.9 | `46 / 1` | 1.0 |
| `GBPUSD` | `ABERTURA_DIA M5` | 847 | 702.6 | 48.6% | -0.0598 | -0.2427 | 0.516 | -83.26% | 83.44% | 0.183 | +0.7 | `21 / 7` | 1.0 |
| `GBPUSD` | `TRES_SESSOES M5` | 1712 | 1502.1 | 52.8% | -0.0396 | -0.1486 | 0.735 | -87.85% | 88.85% | 0.109 | -4.7 | `890 / 4` | 1.0 |
| `GBPUSD` | `ABERTURA_DIA M15` | 822 | 670.9 | 58.5% | +0.0314 | -0.0508 | 0.870 | -31.66% | 37.21% | 0.082 | -0.5 | `5 / 0` | 1.0 |
| `GBPUSD` | `TRES_SESSOES M15` | 1499 | 1313.7 | 54.2% | -0.0297 | -0.0910 | 0.797 | -69.73% | 73.98% | 0.060 | -11.1 | `728 / 0` | 1.0 |
| `GBPUSD` | `PCM_K0 M1` | 405 | 277.3 | 51.1% | -0.0525 | -0.1884 | 0.614 | -49.62% | 49.76% | 0.134 | -6.1 | `0 / 10` | 1.0 |
| `GBPUSD` | `PCM_K3_12 M1` | 1525 | 1183.3 | 50.8% | -0.0358 | -0.2079 | 0.611 | -93.02% | 93.07% | 0.171 | -7.4 | `590 / 41` | 1.0 |
| `GBPUSD` | `PCM_K0 M5` | 433 | 361.5 | 54.5% | -0.0103 | -0.0768 | 0.827 | -23.36% | 26.72% | 0.064 | -5.8 | `5 / 0` | 1.0 |
| `GBPUSD` | `PCM_K3_12 M5` | 2334 | 2280.6 | 55.1% | +0.0015 | -0.0736 | 0.832 | -74.71% | 75.41% | 0.073 | -20.8 | `635 / 0` | 1.0 |
| `GBPUSD` | `PCM_K0 M15` | 97 | 83.8 | 44.3% | -0.1998 | -0.2393 | 0.566 | -16.15% | 17.63% | 0.037 | -1.4 | `9 / 0` | 1.0 |
| `GBPUSD` | `PCM_K3_12 M15` | 759 | 611.9 | 55.1% | -0.0170 | -0.0600 | 0.872 | -27.85% | 29.23% | 0.040 | -13.6 | `192 / 0` | 1.0 |

### 10.3 Viradas de Mão (`V0`–`V3`), Simulação Causal de Ticks e Walk-Forward (`phase_3_4` e `phase_3_5`)

- **Viradas de Mão (`36` novas configurações, `V1`–`V3`):**
  - `0/36` alcançaram retorno líquido ou expectativa líquida positiva (`q_fdr = 1.0` em todas).
  - Em `XAUUSD ABERTURA_DIA M5`: `V0` `-69.71%` (`DD 70.06%`, `-0.2481 R`) -> `V1_STOP_TAKE1` `-77.50%` (`DD 78.70%`, `257` viradas, `149` duplos stops consecutivos, consolidado `-0.3845 R`) -> `V2_STOP_TAKE2` `-77.81%` (`DD 79.21%`, `233` viradas, `132` duplos stops, consolidado `-0.4279 R`) -> `V3_POST_TAKE1` `-73.08%` (`146` viradas pós-TP1, consolidado `-0.2844 R`).
  - Melhor célula com virada em todo o universo: `GBPUSD ABERTURA_DIA M15 V3_POST_TAKE1` com `-35.46%` (`PF 0.864`, `-0.0507 R`, `q_fdr = 1.0`).
- **Simulação Causal por Ticks (`TOQUE_PRECO` vs `FECHAMENTO_CANDLE` em `XAUUSD Q1 2025`, `17.049.249` ticks reais):**
  - `FECHAMENTO_CANDLE M5`: `53` trades, `43.4%` acerto, `56.6%` falsos rompimentos (SL), payoff `0.6298`, `-0.1628 R` bruto / `-0.2899 R` líquido, retorno `-11.32%`, `PF 0.4829`.
  - `TOQUE_PRECO` (tick causal): `57` trades (`5` entradas no mesmo candle `M5` de `C1` em tick posterior), `38.6%` acerto, `61.4%` falsos rompimentos (SL), payoff `0.8385`, `-0.2779 R` líquido, retorno `-12.04%`, `PF 0.5270`.
- **Walk-Forward (`4` janelas em `Dev+Val`) e Estresse das Top 4 Células (`phase_3_5`):**
  - `XAUUSD PCM_K0_M15` (`32` trades, `N_eff=17.8`, `INCONCLUSIVE`): janelas WF `1/25/5/1` trades (`-0.93%`, `+1.40%`, `-1.18%`, `+0.35%`); sob `spread 1.5x/2.0x` cai para `-3.82%` / `-10.48%` e sob `risk 0.5%` cai para `-2.44%`.
  - `EURUSD PCM_K0_M15` (`74` trades, `N_eff=43.3`): todas as `74` operações ocorrem na janela 1 (`-0.43%`, depois `0` trades nas janelas 2–4); piora para `-1.26% .. -5.23%` em todos os cenários de estresse de spread/comissão/slippage (ruído de quantização `0.01` lote gera `+4.44%` apenas com `risk=0.5%`).
  - `EURUSD PCM_K3_12_M15` (`687` trades): `2/4` janelas positivas (`W1 -10.05%`, `W2 +1.34%`, `W3 +3.39%`, `W4 -13.39%`), negativo em todos os 6 estresses (`-11.32%` a `-29.10%`).
  - `GBPUSD ABERTURA_DIA M15 V3` (`944` trades): `0/4` janelas positivas (`-12.96%`, `-6.22%`, `-19.74%`, `-1.49%`), negativo em todos os 6 estresses (`-19.02%` a `-57.59%`).

---

## 11. Respostas às 20 Perguntas Obrigatórias da Fase 3 (Seção 17)

1. **A estratégia Fimathe CA+C1 possui vantagem econômica em Ouro (`XAUUSD`)?** Não — todas as `22` configurações de `XAUUSD` tiveram retorno líquido negativo (`-0.38%` a `-91.20%`); `0` `PROMISING_RESEARCH` (`q_fdr = 1.0`).
2. **Possui vantagem econômica em Forex (`EURUSD`/`GBPUSD`)?** Não — todas as `44` configurações Forex tiveram retorno líquido e expectativa líquida negativos (`-0.43%` a `-96.08%`, `PF <= 0.983`).
3. **O PCM no M1 funciona melhor ou pior que em M5/M15?** Muito pior — em `M1`, `H` estreito amplia o arrasto `cost_in_r` para `0.134–0.289 R` por trade, levando a perdas líquidas entre `-49.62%` e `-96.08%` (`PF 0.518–0.616`).
4. **Qual o impacto real das aberturas de sessão com horário de verão (IANA DST) versus UTC fixo?** O ajuste IANA não cria edge nem reverte expectativas: em `EURUSD M5 ABERTURA_DIA`, DST foi até inferior ao controle UTC fixo (`-0.1899 R` vs `-0.1114 R`), e ambos permaneceram negativos em `XAUUSD`, `EURUSD` e `GBPUSD`.
5. **Qual sessão (`ASIA`, `LONDRES`, `NOVA_YORK`) apresenta melhor desempenho relativo e é suficiente para viabilidade?** `LONDRES` apresentou menor prejuízo relativo em `EURUSD`/`GBPUSD` (`-0.0228 R` e `-0.0410 R` em `M15`), e `NOVA_YORK` em `XAUUSD M5` (`-0.1114 R`), mas todas as sessões em todos os ativos/TFs foram líquidas negativas — insuficiente para viabilidade.
6. **Qual o custo real observado do spread Bid/Ask histórico (HistData) em relação ao tamanho das caixinhas?** Em `XAUUSD`, o spread mediano real é `0.53` USD (`~0.21–0.22 R` em `M5` e `0.10–0.15 R` em `M15`, totalizando `0.220 R` com comissão); em `EURUSD` (`0.4 pip`) e `GBPUSD` (`0.9 pip`), soma `0.031–0.183 R` com comissão `$7/lote`.
7. **O swap diário (`17:00 NY`, quádruplo/triplo às quartas) compromete operações em `M15` ou `PCM`?** Tem impacto secundário negativo (até `-27.6` USD acumulados em `EURUSD TRES_SESSOES M15`), mas mesmo sem swap o retorno bruto (`gross_expectancy_r <= +0.032 R` na amostra válida) já não cobre spread e comissão.
8. **`TOQUE_PRECO` causal (por ticks reais) é superior ou inferior a `FECHAMENTO_CANDLE`?** Inferior no retorno líquido e taxa de acerto em `XAUUSD Q1 2025` (`17,05M` ticks): aumentou falsos rompimentos de `56.6%` para `61.4%` (`win rate 38.6% vs 43.4%`), com retorno líquido de `-12.04%` (`-0.2779 R`) vs `-11.32%` (`-0.2899 R`).
9. **Qual o efeito da entrada no mesmo candle `M5` em `TOQUE_PRECO` após `C1`?** Ocorreu em `5` de `57` trades (`8.8%`), mantendo causalidade tick-a-tick (`C1` antes da entrada), sem melhorar a expectativa econômica líquida.
10. **As viradas após stop (`V1 ATIVO_TAKE_1_EMPATE` e `V2 ATIVO_TAKE_2`) recuperam prejuízos ou amplificam o risco?** Amplificam fortemente o risco: produziram `132` a `258` duplos stops consecutivos por série, agravando o drawdown (ex.: `XAUUSD M5 ABERTURA_DIA`: DD de `70.06%` em `V0` para `78.70%` em `V1` e `79.21%` em `V2`).
11. **A virada após take (`V3 ATIVO_ROMPIMENTO_OPOSTO`) melhora o retorno líquido?** Não — adicionou custos sem edge direcional adicional (`XAUUSD M5`: `-73.08%` vs `-69.71%`; `EURUSD M15 ABERTURA_DIA`: `-48.99%` vs `-42.94%`; `GBPUSD M15 ABERTURA_DIA`: `-35.46%` vs `-31.66%`).
12. **O risco consolidado do ciclo respeita `1%` por operação e evita alavancagem excessiva?** Cada operação isolada respeita `<= 1.0%` (`max_effective_risk_pct <= 0.9997%`) e `max_leverage <= 20x/30x`, mas ciclos com virada após stop dobram a perda acumulada do ciclo para `~1.8–2.0 R` consolidados.
13. **O limite mínimo de `0.01` lote e o arredondamento inviabilizam caixinhas largas em `XAUUSD` com capital de `$1.000`?** Sim, frequentemente em `M5`: com `100 oz/lote` (`$1` por USD de movimento em `0.01` lote), caixas largas em `XAUUSD` geraram `212` a `4.656` rejeições por lote mínimo (`risk > 1%` sobre `$1.000`).
14. **A metodologia supera o controle aleatório sequencial com a mesma frequência/geométrica/custo?** Não — em `9` de `12` estudos de eventos (`CA+C1` vs `random_control`), a direção aleatória igualou ou superou o sinal `CA+C1`.
15. **Qual o comportamento nas janelas Walk-Forward (`Dev+Val`)?** Instável e predominantemente negativo mesmo nos 4 melhores colocados (`EURUSD PCM_K3_12 M15`: `2/4` positivas, acumulado `-18.37%`; `GBPUSD ABERTURA M15 V3`: `0/4` positivas; `XAUUSD/EURUSD PCM_K0 M15`: amostras minúsculas `32/74` trades antes de estagnação).
16. **Algum candidato sobrevive aos testes de estresse (`spread 1.5x/2x`, `comm 1.5x/2x`, `slippage 3 ticks`)?** Não — `4/4` top candidatos foram negativos em todos os cenários de estresse de custos.
17. **A correção múltipla `BH-FDR` (`alpha=0.10`) preserva alguma descoberta positiva?** Não — `q_fdr = 1.0` em todas as `66` configurações únicas (`0` descobertas).
18. **Os períodos reservados finais de `30%` permanecem integralmente preservados?** Sim — `frozen_30pct_consulted = False` em `XAUUSD`, `EURUSD` e `GBPUSD` (além da preservação intacta dos `30%` de `BTC/ETH/BNB`).
19. **Existe evidência suficiente para operar Fimathe CA+C1 em paper ou capital real em Cripto, Ouro ou Forex?** Não (`paper_trading_authorized = False`, `real_capital_authorized = False`).
20. **Qual a recomendação final definitiva?** **Arquivamento definitivo de pesquisa (`ARCHIVED_NO_ECONOMIC_EDGE_DEMONSTRATED`)** para `STRAT_FIMATHE_CA_C1_V1`, encerrando a investigação empírica após falha consistente nas Fases 1 (SOL), 2 (Crypto multiativo) e 3 (Ouro & Forex `2021–2025` com ticks reais Bid/Ask).
