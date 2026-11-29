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
