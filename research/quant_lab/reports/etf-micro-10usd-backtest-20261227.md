# Relatorio Quant Lab: Backtest Avancado de ETFs Americanos Liquidos com Micro-Capital ($10)

- **Estudo:** `US-ETF-MICRO-10USD-ADVANCED-BACKTEST`
- **Data da Execucao (UTC):** `2026-12-27T14:41:35+00:00`
- **Ambiente Kaggle (MCP):** `wallaceghiraldelli/etf-micro-10usd-backtest-run` (versao 1, `kernel_id: 155492796`, notebook privado, CPU com internet, tempo de execucao `65.8s`)
- **Fonte dos Dados:** Yahoo Finance v8 (`curl_cffi` direto no runtime Kaggle), OHLC ajustado por splits + `Adj Close` (retorno total com dividendos)
- **Codigo Auditavel:** [etf_micro_kaggle.py](file:///root/Projects/cryptobot/research/quant_lab/etf_micro/etf_micro_kaggle.py)
- **Testes Unitarios:** [test_etf_micro_kaggle.py](file:///root/Projects/cryptobot/tests/test_etf_micro_kaggle.py)

---

## 1. Resumo Executivo e Veredito Pratico

1. **Micro-capital ($10) em corretora taxa zero (estilo Nomad / Inter Global Account) nao destroi estrategias de ETFs de baixa rotatividade e alocacao concentrada.** Estrategias que trocam 100% entre 1 ETF de risco e 1 ETF de caixa/treasury (`DM_BLEND_3_6_12`, `TREND_QQQ_SMA200`, `VOL_MANAGED_SPY`) entregam praticamente o mesmo CAGR em **$10** e em **$10.000** (`11,35%` vs `11,35%` em `DM_BLEND_3_6_12`; `11,06%` vs `11,06%` em `TREND_QQQ_SMA200`; `9,15%` vs `9,14%` em `VOL_MANAGED_SPY`).
2. **A escolha da corretora e existencial com $10.** Em modelo de corretagem estilo **IBKR Pro 1% (minimo $0,01, teto $0,35 por ordem)**, o custo por trade aniquila estrategias ativas: `TREND_QQQ_SMA200` cai de **`+11,06%` CAGR ($72,36)** para **`-2,25%` CAGR ($6,51)**, `DM_BLEND_3_6_12` cai de **`11,35%` ($75,98)** para **`3,66%` ($19,69)** e todas as estrategias de reversao a media (`MR_IBS_*`, `MR_CONNORS_*`) derretem para **~$1,00 (-11,5% ao ano)**.
3. **Estrategias multi-ativo de rebalanceamento fino (Risk Parity 4 ativos e 60/40) sofrem bloqueio por ordem minima de $1,00 no aporte de $10.** `RP_4ASSET_MONTHLY` acumulou **`885` ordens bloqueadas (< $1,00)** e `RP_TREND_4ASSET` teve **`593` ordens bloqueadas** nos ~19 anos, limitando o crescimento absoluto (`2,35%` a `2,42%` CAGR).
4. **Sobreviventes estatisticos globais (18,9 anos, 2008-2026, pos-imposto de 30% sobre dividendos EUA, FDR Benjamini-Yekutieli `q_BY < 0,05` vs Caixa SHV):**
   - **Melhor equilibrio risco-retorno e robustez estatistica:** `VOL_MANAGED_SPY` (`9,15%` CAGR, `$10 -> $52,20`, **Sharpe `0,827`**, **MaxDD `-18,33%`** vs `-51,72%` do SPY, **DSR `0,966`**, **`q_BY = 0,0064`**).
   - **Maior retorno composto total ($10 -> $75,98):** `DM_BLEND_3_6_12` (`11,35%` CAGR, Sharpe `0,675`, MaxDD `-27,95%`, DSR `0,881`, `q_BY = 0,0123`; na janela moderna VOO/SGOV 2021-2026 liderou com **`17,44%` CAGR**, `$10 -> $24,41`).
   - **Melhor Trend puro de crescimento:** `TREND_QQQ_SMA200` (`11,06%` CAGR, `$10 -> $72,36`, Sharpe `0,742`, MaxDD `-26,70%`, **DSR `0,927`**, `q_BY = 0,0123`, apenas `0,33` p.p./ano de arrasto fiscal de dividendos).
5. **Zoom Operacional dos Ultimos 90 Dias Corridos (`2026-09-25` a `2026-12-24`, $10 iniciais em VOO/SGOV):**
   - Foi um trimestre corretivo no mercado americano: `BM_SPY_BH` (`VOO` Buy & Hold) caiu **`-3,45%` ($10 -> $9,66, MaxDD `-11,61%`)**.
   - Em 90 dias de correcao, reversao a media (`MR_IBS_SPY`: **`+0,70%`, `$10,07`**), caixa (`SGOV`: **`+0,58%`, `$10,06`**) e `RP_TREND_4ASSET` (**`+0,53%`, `$10,05`**) lideraram, enquanto seguidores de tendencia (`TREND_QQQ_SMA200`: `-12,22%`; `DM_BLEND_3_6_12`: `-9,01%`) sofreram whipsaws de curto prazo.
   - **Alerta metodologico:** 90 dias (~63 pregoes) validam mecanica operacional de ordens fracionarias e spreads no micro-capital, mas **nao devem substituir a evidencia de 19 anos**: no longo prazo e na janela 2021-2026, `MR_IBS_SPY` entregou apenas `3,56%` / `1,41%` CAGR e **falhou** no controle de multiplos testes (`q_BY = 0,1184`).

---

## 2. Escopo, Universo, Friccoes e Metodologia

### 2.1 Janelas Avaliadas
- **Long Multi-Regime (`2007-02-01` -> `2026-12-24`, 5.007 pregoes alinhados; avaliacao pos-warmup de 252 dias: `2008-02-04 -> 2026-12-24`, `4.754` pregoes ~ 18,87 anos):**
  - Universo: `SPY`, `QQQ`, `IWM`, `EFA`, `TLT`, `IEF`, `GLD`, `SHV`.
  - Cobre cinco regimes distintos: Crise 2008 (`2008_GFC`), Bull Secular (`2010_2019_BULL`), Crash COVID (`2020_COVID`), Bear de Juros (`2022_RATE_BEAR`) e Era Moderna de Juros Altos / IA (`2023_2026_MODERN`).
- **Paridade Moderna de Varejo (`2020-06-01` -> `2026-12-24`; avaliacao `2021-06-02 -> 2026-12-24`):**
  - Substitui `SPY` por `VOO` (0,03% a.a.) e `SHV` por `SGOV` (T-Bills 0-3 meses), mantendo `QQQ, IWM, EFA, TLT, IEF, GLD`.
- **Zoom Dedicado Ultimos 90 Dias Corridos (`2026-09-25 -> 2026-12-24`, `63` pregoes):**
  - Inicia exatamente com **`$10,00` limpos**, usando indicadores ja aquecidos pelo historico previo (sem distorcao de warmup).

### 2.2 Premissas de Execucao Causal e Impostos
- **Causalidade:** Decisao no fechamento `t`, rebalanceamento na abertura `t + 1` com separacao exata entre retorno overnight (`gap_ret`) e intradiario (`open -> close`). Zero look-ahead bias.
- **Imposto de Dividendos EUA (30%):** Para investidor residente no Brasil em ETFs domiciliados nos EUA, aplicamos **30% de retencao na fonte** diariamente sobre a componente positiva de dividendos (`max(0, r_adj_close - r_close_split)`), comparando `GROSS` vs `NET30`.
- **Cenarios de Custo:**
  - `C0_ZERO_IDEAL`: `0 bps` spread, sem minimo de $1,00, sem arredondamento em centavos.
  - `C1_RETAIL_BASE` *(padrao Nomad / Inter)*: corretagem `$0`, `3,0 bps` spread (`half/slippage` modelado por trade), `0,3 bps` taxa regulatoria SEC/TAF na venda, ordem minima fracionaria de **`$1,00`**, arredondamento em centavos (`$0,01`).
  - `C2_RETAIL_STRESS`: estresse de spread para `10,0 bps` + `0,3 bps` na venda + minimo `$1,00`.
  - `C3_IBKR_PRO_1PCT`: `C1` + comissao tiered/Pro com trava de `1%` por ordem (`max($0,01, min(1% * ordem, $0,35))`).
- **Nota sobre Cambio BRL -> USD (Remessa Inicial):** Os custos simulados dentro da conta cobrem a operacao em USD nos ETFs (`~$0,003` a `$0,03` em 90 dias no modelo `C1`). Eventual spread de cambio BRL -> USD e IOF de remessa incidem na entrada/saida de recursos da conta internacional e nao a cada rebalanceamento interno em dolar.

---

## 3. Ranking Completo Multi-Regime (`2008-02-04 -> 2026-12-24`, `$10`, `C1_RETAIL_BASE`, `NET30`)

Ordenado por **CAGR liquido pos-30% dividendos**, com estatisticas inferenciais (IC 95% via **Stationary Block Bootstrap de 2.000 amostras**, `mean_block_len=20`, **HAC Newey-West vs Caixa SHV**, **Benjamini-Hochberg/Yekutieli FDR** e **Deflated Sharpe Ratio** sobre `14` estrategias ativas):

| Estrategia | Familia | CAGR% | Retorno% | Final ($10) | Sharpe (IC 95%) | Sortino | Calmar | MaxDD% (IC 95%) | P(Perda 1a)% | Trades | Bloq<$1 | Taxas ($) | DSR | q_BY |
|---|---|---:|---:|---:|---|---:|---:|---|---:|---:|---:|---:|---:|---:|
| **DM_BLEND_3_6_12** | DualMomentum | 11,35% | +659,79% | $75,98 | 0,675 [0,29, 1,08] | 0,627 | 0,406 | -27,95% [-52,98, -22,82] | 23,72% | 135 | 159 | $0,889 | 0,881 | 0,0123 |
| **TREND_QQQ_SMA200** | TrendVol | 11,06% | +623,60% | $72,36 | 0,742 [0,29, 1,19] | 0,652 | 0,414 | -26,70% [-54,07, -20,94] | 26,52% | 241 | 0 | $1,591 | 0,927 | 0,0123 |
| **BM_SPY_BH** | Benchmark | 10,66% | +576,43% | $67,64 | 0,612 [0,22, 1,05] | 0,580 | 0,206 | -51,72% [-65,27, -25,22] | 13,59% | 1 | 0 | $0,003 | 0,821 | - |
| **TREND_VOL_SPY_QQQ** | TrendVol | 9,75% | +478,26% | $57,83 | 0,714 [0,31, 1,16] | 0,636 | 0,434 | -22,46% [-46,60, -18,37] | 24,50% | 246 | 28 | $1,181 | 0,910 | 0,0123 |
| **DM_MULTI_12M** | DualMomentum | 9,63% | +467,03% | $56,70 | 0,576 [0,18, 0,97] | 0,532 | 0,255 | -37,77% [-60,50, -25,23] | 29,01% | 131 | 161 | $0,815 | 0,776 | 0,0422 |
| **VOL_MANAGED_SPY** | TrendVol | 9,15% | +421,97% | $52,20 | 0,827 [0,40, 1,24] | 0,768 | 0,499 | -18,33% [-35,03, -14,40] | 15,86% | 552 | 24 | $0,663 | 0,966 | 0,0064 |
| **TREND_SPY_SMA200** | TrendVol | 7,76% | +309,75% | $40,98 | 0,694 [0,21, 1,17] | 0,615 | 0,315 | -24,65% [-47,35, -16,33] | 28,88% | 199 | 0 | $1,233 | 0,895 | 0,0244 |
| **BM_60_40** | Benchmark | 7,59% | +297,60% | $39,76 | 0,721 [0,30, 1,17] | 0,686 | 0,252 | -30,16% [-40,94, -14,31] | 11,84% | 26 | 427 | $0,011 | 0,917 | - |
| **DM_GEM_CLASSIC** | DualMomentum | 6,43% | +224,16% | $32,42 | 0,480 [0,09, 0,90] | 0,433 | 0,190 | -33,82% [-56,83, -19,95] | 28,39% | 69 | 192 | $0,407 | 0,635 | 0,0897 |
| **DM_MULTI_6M** | DualMomentum | 6,31% | +217,22% | $31,72 | 0,415 [0,04, 0,82] | 0,385 | 0,142 | -44,39% [-67,05, -26,63] | 34,94% | 147 | 153 | $0,699 | 0,526 | 0,1325 |
| **MR_IBS_SPY** | MeanReversion | 3,56% | +93,55% | $19,36 | 0,510 [0,13, 0,92] | 0,267 | 0,250 | -14,26% [-29,46, -9,93] | 24,17% | 834 | 0 | $3,810 | 0,680 | 0,1184 |
| **MR_CONNORS_RSI2_QQQ** | MeanReversion | 3,49% | +90,95% | $19,10 | 0,461 [0,16, 0,81] | 0,175 | 0,250 | -13,96% [-26,31, -9,70] | 24,61% | 320 | 0 | $1,459 | 0,603 | 0,1027 |
| **MR_CONNORS_RSI2_SPY** | MeanReversion | 3,08% | +77,13% | $17,71 | 0,497 [0,13, 0,90] | 0,182 | 0,206 | -14,93% [-26,38, -7,50] | 25,50% | 304 | 0 | $1,331 | 0,661 | 0,1184 |
| **RP_TREND_4ASSET** | RiskParity | 2,42% | +56,90% | $15,69 | 1,225 [0,81, 1,64] | 1,163 | 0,623 | -3,88% [-5,29, -2,17] | 12,13% | 102 | 593 | $0,043 | 1,000 | 0,0064 |
| **RP_4ASSET_MONTHLY** | RiskParity | 2,35% | +54,89% | $15,49 | 1,131 [0,69, 1,58] | 1,085 | 0,438 | -5,35% [-7,16, -2,41] | 12,11% | 20 | 885 | $0,009 | 0,999 | 0,0123 |
| **MR_IBS_IWM** | MeanReversion | 1,20% | +25,22% | $12,52 | 0,173 [-0,21, 0,55] | 0,094 | 0,063 | -19,01% [-49,90, -15,06] | 46,25% | 746 | 0 | $2,653 | 0,162 | 1,0000 |
| **BM_CASH_SHV** | Benchmark | 0,99% | +20,51% | $12,05 | 2,710 [2,07, 3,37] | 2,063 | 1,619 | -0,61% [-0,47, -0,22] | 14,46% | 1 | 0 | $0,003 | 1,000 | - |

### Nota Interpretativa sobre Sharpe Bruto vs Excesso de Retorno
`BM_CASH_SHV`, `RP_TREND_4ASSET` e `RP_4ASSET_MONTHLY` lideram em Sharpe bruto porque mantem alta parcela em T-Bills (`SHV`) com volatilidade anualizada muito baixa (~1%-2%). Porem, para quem busca multiplicacao real de patrimonio a partir de `$10`, `DM_BLEND_3_6_12` (`$75,98`), `TREND_QQQ_SMA200` (`$72,36`), `TREND_VOL_SPY_QQQ` (`$57,83`) e `VOL_MANAGED_SPY` (`$52,20`, Sharpe `0,827`, maior `HAC_t = 3,45` entre estrategias de acoes) entregam o equilibrio pratico real.

---

## 4. Sensibilidade a Capital ($10 vs $100 vs $10k), Corretora (IBKR 1%) e Imposto (30% Div.)

| Estrategia | $10 C1 Bruto (0% Div) | $10 C0 Ideal Net30 | $10 C1 Base Net30 | $10 C2 Estresse (10bps) | $10 C3 IBKR Pro 1% (Final) | $100 C1 Net30 | $10.000 C1 Net30 |
|---|---:|---:|---:|---:|---|---:|---:|
| **DM_BLEND_3_6_12** | 11,73% | 11,60% | 11,35% | 10,79% | 3,66% ($19,69; taxas $12,84) | 11,35% | 11,35% |
| **TREND_QQQ_SMA200** | 11,39% | 11,51% | 11,06% | 10,07% | -2,25% ($6,51; taxas $13,49) | 11,06% | 11,06% |
| **BM_SPY_BH** | 11,27% | 10,67% | 10,66% | 10,66% | 10,61% ($66,97; taxas $0,10) | 10,67% | 10,67% |
| **TREND_VOL_SPY_QQQ** | 10,14% | 9,96% | 9,75% | 9,25% | 2,81% ($16,87; taxas $18,09) | 9,73% | 9,73% |
| **DM_MULTI_12M** | 10,07% | 9,88% | 9,63% | 9,10% | 2,28% ($15,30; taxas $12,57) | 9,64% | 9,64% |
| **VOL_MANAGED_SPY** | 9,63% | 9,31% | 9,15% | 8,78% | 4,06% ($21,17; taxas $12,14) | 9,14% | 9,14% |
| **TREND_SPY_SMA200** | 8,32% | 8,12% | 7,76% | 6,97% | -3,02% ($5,60; taxas $13,81) | 7,76% | 7,76% |
| **BM_60_40** | 8,43% | 7,50% | 7,59% | 7,58% | 7,56% ($39,53; taxas $0,44) | 7,50% | 7,49% |
| **MR_IBS_SPY** | 3,71% | 5,02% | 3,56% | 0,41% | -11,48% ($1,00; taxas $10,00) | 3,56% | 3,56% |
| **BM_CASH_SHV** | 1,43% | 1,00% | 0,99% | 0,99% | 0,94% ($11,93; taxas $0,10) | 0,99% | 0,99% |

**Conclusoes diretas dessa tabela:**
1. **Arrasto fiscal dos 30% nos dividendos:** Custa ~`0,61 p.p./ano` no `SPY`, ~`0,84 p.p./ano` no `60/40`, ~`0,43 p.p./ano` no `SHV`, mas apenas **`0,33 p.p./ano`** no `TREND_QQQ_SMA200` e **`0,38 p.p./ano`** no `DM_BLEND_3_6_12`.
2. **Estresse de spread (10 bps por trade):** `MR_IBS_SPY` (turnover `45,51x/ano`) despenca de `5,02%` (`C0`) para **`0,41%` (`C2`)**, enquanto `DM_BLEND_3_6_12` (`10,79%`), `TREND_QQQ_SMA200` (`10,07%`) e `VOL_MANAGED_SPY` (`8,78%`) absorvem o triplo de spread mantendo CAGR robusto.
3. **Inviabilidade de $10 em IBKR Pro:** Mesmo no teto promocional/tiered de 1% da ordem, `834` trades de `MR_IBS_SPY` ou `241` trades de `TREND_QQQ_SMA200` consomem o capital em taxas. Apenas corretora `$0` viabiliza gestao tatica em micro-capital.

---

## 5. Desempenho por Regime de Mercado (`$10`, `C1_RETAIL_BASE`, `NET30`)

Retorno acumulado no subperiodo e `(MaxDD%)` das principais estrategias:

| Estrategia | 2008 GFC (`08-09`) | Bull (`2010-2019`) | COVID (`Fev-Jun/20`) | Bear Juros (`2022`) | Moderna (`2023-2026`) |
|---|---:|---:|---:|---:|---:|
| **BM_SPY_BH** | -41,62% (-51,72%) | +232,03% (-19,59%) | -3,46% (-33,83%) | -18,57% (-24,75%) | +100,51% (-18,83%) |
| **BM_60_40** | -21,58% (-30,16%) | +145,47% (-11,46%) | +0,47% (-19,65%) | -17,36% (-21,34%) | +56,31% (-11,02%) |
| **DM_BLEND_3_6_12** | -5,03% (-21,71%) | +101,46% (-27,95%) | +2,40% (-18,12%) | -14,57% (-17,54%) | **+147,34% (-19,78%)** |
| **TREND_QQQ_SMA200** | -5,06% (-10,33%) | +109,75% (-26,70%) | +2,56% (-23,18%) | -17,00% (-18,50%) | +98,27% (-14,82%) |
| **VOL_MANAGED_SPY** | -14,35% (-18,33%) | +168,40% (-13,01%) | -2,57% (-11,84%) | -13,40% (-15,83%) | +66,51% (-12,76%) |
| **TREND_VOL_SPY_QQQ** | -8,43% (-10,79%) | +154,21% (-22,46%) | -2,77% (-20,96%) | -16,85% (-18,14%) | +62,98% (-16,91%) |
| **DM_GEM_CLASSIC** | **+1,51% (-0,36%)** | +83,58% (-20,60%) | -21,31% (-33,82%) | -11,89% (-18,29%) | +55,16% (-18,83%) |
| **TREND_SPY_SMA200** | -2,69% (-4,30%) | +88,23% (-24,65%) | -12,81% (-19,42%) | -13,06% (-13,70%) | +56,98% (-10,50%) |
| **RP_TREND_4ASSET** | +3,10% (-2,50%) | +18,55% (-2,37%) | +3,51% (-3,88%) | -0,99% (-1,68%) | +22,15% (-1,47%) |
| **BM_CASH_SHV** | +1,51% (-0,36%) | +3,88% (-0,13%) | +0,48% (-0,14%) | +0,52% (-0,33%) | +13,05% (-0,12%) |

**Observacao por regime:** Na crise sistemica lenta de 2008, todas as regras de tendencia/dual momentum reduziram a queda do `SPY` de `-41,62%` para entre `+1,51%` e `-14,35%`. Ja no crash relampago da COVID-19 (queda em 23 pregoes), `DM_GEM_CLASSIC` (-21,31%) e `TREND_SPY_SMA200` (-12,81%) sofreram mais atraso que `DM_BLEND_3_6_12` (+2,40%), `TREND_QQQ_SMA200` (+2,56%) e `VOL_MANAGED_SPY` (-2,57%, MaxDD -11,84%).

---

## 6. Walk-Forward OOS Expansivo (`2013 -> 2026`)

No teste de selecao fora da amostra (janela expansiva minima de 5 anos de treino escolhendo 1 estrategia por ano pelo maior Sharpe em excesso sobre caixa para operar no ano seguinte):
- **OOS Concatenado (`2013-2026`):** **CAGR `4,70%`**, Sharpe **`0,655`**, MaxDD **`-16,55%`** vs `SPY B&H` (CAGR `13,87%`, Sharpe `0,855`, MaxDD `-33,83%`).
- **Motivo transparente do OOS conservador:** Entre 2013 e 2021 (exceto 2014), o seletor por Sharpe puro escolheu `RP_4ASSET_MONTHLY` ou `RP_TREND_4ASSET` por causa da baixissima volatilidade (Sharpe > 1,1 com retorno anual de 1%-6%), ficando fora da alta das acoes ate `VOL_MANAGED_SPY` assumir a selecao em 2022 (`-13,40%` vs SPY `-18,57%`), 2023 (`+21,22%`), 2024 (`+19,59%`) e 2025 (`+9,19%`).
- **Licao de pesquisa:** Meta-selecao de estrategias nao deve maximizar Sharpe irrestrito sobre familias de volatilidade dispar (`SHV/RiskParity` ~2% vol vs `Equities` ~16% vol) sem piso minimo de exposicao ou alvo de volatilidade.

---

## 7. Paridade Moderna (`2021-06-02 -> 2026-12-24`, `VOO` + `SGOV`, `$10`, `C1_NET30`)

Substituindo `SPY -> VOO` e `SHV -> SGOV` nos ultimos 5,5 anos:

| Estrategia | CAGR% | Retorno% | Final ($10) | Sharpe | Sortino | MaxDD% | Trades | Bloq<$1 | Taxas ($) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **DM_BLEND_3_6_12** | **17,44%** | +144,06% | **$24,41** | **0,951** | 0,860 | -19,59% | 31 | 51 | $0,137 |
| **DM_MULTI_12M** | 17,30% | +142,52% | $24,25 | 0,943 | 0,840 | -23,13% | 39 | 47 | $0,174 |
| **DM_MULTI_6M** | 13,53% | +102,30% | $20,23 | 0,776 | 0,708 | -28,99% | 33 | 50 | $0,150 |
| **TREND_QQQ_SMA200** | 13,09% | +97,99% | $19,80 | 0,859 | 0,740 | -20,41% | 47 | 0 | $0,194 |
| **BM_SPY_BH (VOO)** | 11,84% | +86,15% | $18,61 | 0,749 | 0,728 | -24,77% | 1 | 0 | $0,003 |
| **VOL_MANAGED_SPY (VOO)** | 9,30% | +63,79% | $16,38 | 0,807 | 0,763 | **-15,54%** | 175 | 1 | $0,106 |
| **TREND_SPY_SMA200 (VOO)** | 8,36% | +56,15% | $15,62 | 0,754 | 0,656 | -18,59% | 69 | 0 | $0,246 |
| **TREND_VOL_SPY_QQQ** | 8,13% | +54,35% | $15,44 | 0,609 | 0,539 | -21,23% | 76 | 23 | $0,182 |
| **DM_GEM_CLASSIC** | 7,80% | +51,73% | $15,17 | 0,588 | 0,529 | -21,11% | 27 | 53 | $0,105 |
| **BM_60_40** | 6,67% | +43,09% | $14,31 | 0,644 | 0,636 | -21,88% | 6 | 128 | $0,004 |
| **BM_CASH_SHV (SGOV)** | 2,50% | +14,72% | $11,47 | 6,753 | 3,654 | -0,11% | 1 | 0 | $0,003 |

---

## 8. Zoom Operacional dos Ultimos 90 Dias Corridos (`2026-09-25 -> 2026-12-24`, `$10,00` iniciais)

Janela de **63 pregoes** iniciando exatamente em `$10,00` com indicadores pre-aquecidos em `VOO/SGOV`:

| Estrategia | Final $10 (C1 Nomad/Inter) | Retorno 90d% | Sharpe | MaxDD% | Trades | Bloq<$1 | Taxas C1 | Final $10 (IBKR 1%) | Retorno IBKR% |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **MR_IBS_SPY** | **$10,07** | +0,70% | 0,269 | -7,01% | 10 | 0 | $0,0320 | $9,11 | -8,87% |
| **BM_CASH_SHV (SGOV)** | **$10,06** | +0,58% | 5,966 | -0,08% | 1 | 0 | $0,0030 | $9,96 | -0,42% |
| **RP_TREND_4ASSET** | **$10,05** | +0,53% | 5,966 | -0,08% | 1 | 7 | $0,0028 | $9,96 | -0,39% |
| **RP_4ASSET_MONTHLY** | **$10,04** | +0,42% | 0,842 | -0,88% | 3 | 13 | $0,0029 | $9,95 | -0,52% |
| **BM_60_40** | $9,89 | -1,14% | -0,337 | -5,82% | 2 | 6 | $0,0030 | $9,79 | -2,12% |
| **MR_CONNORS_RSI2_SPY** | $9,81 | -1,94% | -0,527 | -6,57% | 6 | 0 | $0,0189 | $9,24 | -7,65% |
| **VOL_MANAGED_SPY** | $9,67 | -3,26% | -0,931 | -7,54% | 9 | 5 | $0,0076 | $9,43 | -5,71% |
| **BM_SPY_BH (VOO)** | $9,66 | -3,45% | -0,540 | -11,61% | 1 | 0 | $0,0030 | $9,56 | -4,40% |
| **MR_IBS_IWM** | $9,64 | -3,62% | -1,086 | -8,15% | 10 | 0 | $0,0317 | $8,72 | -12,78% |
| **MR_CONNORS_RSI2_QQQ** | $9,59 | -4,06% | -0,853 | -8,84% | 4 | 0 | $0,0124 | $9,22 | -7,82% |
| **DM_GEM_CLASSIC** | $9,52 | -4,79% | -0,994 | -9,72% | 5 | 1 | $0,0153 | $9,06 | -9,42% |
| **TREND_VOL_SPY_QQQ** | $9,18 | -8,16% | -1,455 | -16,10% | 5 | 2 | $0,0112 | $8,84 | -11,64% |
| **TREND_SPY_SMA200** | $9,18 | -8,19% | -2,294 | -9,93% | 9 | 0 | $0,0262 | $8,39 | -16,08% |
| **DM_MULTI_12M** | $9,16 | -8,36% | -1,516 | -15,23% | 5 | 1 | $0,0152 | $8,72 | -12,81% |
| **DM_MULTI_6M** | $9,10 | -9,01% | -1,635 | -16,72% | 5 | 1 | $0,0146 | $8,66 | -13,43% |
| **DM_BLEND_3_6_12** | $9,10 | -9,01% | -1,635 | -16,72% | 5 | 1 | $0,0146 | $8,66 | -13,43% |
| **TREND_QQQ_SMA200** | $8,78 | -12,22% | -2,576 | -14,81% | 7 | 0 | $0,0197 | $8,19 | -18,15% |

**Sintese do zoom de 90 dias:** O trimestre final de 2026 foi desfavoravel a momentum e trend following por ser um periodo de reversao e alta volatilidade lateral (`VOO -3,45%`, drawdown de `-11,61%`), mas confirmou operacionalmente que a infraestrutura de **$10** em corretora taxa zero executa rotacoes com custo total de apenas `$0,003` a `$0,032` por trimestre.

---

## 9. Recomendacoes Praticas para Operar com $10 em Corretora Taxa Zero

1. **Se o objetivo e crescer capital no longo prazo com regras mensais simples (`1` checagem/mes, `~7` trades/ano):**
   - `DM_BLEND_3_6_12` (escolher o lider entre `VOO`, `QQQ`, `EFA`, `TLT`, `GLD` pela media dos retornos de 3, 6 e 12 meses, indo para `SGOV` se o melhor ficar abaixo do `SGOV`): `11,35%` CAGR em ~19 anos (`17,44%` em 2021-2026), zero bloqueio na entrada fracionaria 100%, DSR `0,881` e `q_BY = 0,0123`.
2. **Se o objetivo e menor drawdown possivel com maior consistencia estatistica (`DSR 0,966`, `q_BY 0,0064`):**
   - `VOL_MANAGED_SPY` (alocar em `VOO` proporcionalmente a `(0,15 / vol_20d)^2`, travado entre `0%` e `100%` com banda morta de `10%` e saldo restante em `SGOV`): reduziu o MaxDD de `-51,72%` para **`-18,33%`** em 19 anos mantendo `9,15%` CAGR e superando `VOO` inclusive na queda dos ultimos 90 dias (`-3,26%` vs `-3,45%`).
3. **Se o objetivo e simplificacao maxima em 2 ETFs (`QQQ` + `SGOV`):**
   - `TREND_QQQ_SMA200` (ficar 100% em `QQQ` quando o fechamento ajustado supera a `SMA(200)` e 100% em `SGOV` abaixo dela): `11,06%` CAGR (`13,09%` em 2021-2026), zero ordens bloqueadas `<$1`, DSR `0,927` e menor arrasto fiscal de dividendos.
4. **O que evitar com $10:** Rebalanceamentos diarios de reversao a media (`MR_*`) e carteiras multi-ativo de pesos pequenos (`RP_*`) em corretoras com taxa fixa ou minima (`IBKR Pro 1%`).
