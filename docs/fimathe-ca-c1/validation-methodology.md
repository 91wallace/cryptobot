# Metodologia de Validação & Integridade de Dados — Fimathe CA+C1

- **Strategy ID:** `STRAT_FIMATHE_CA_C1_V1`
- **Backtester:** `v1.0.0`
- **Manifesto:** [`fimathe_ca_c1_baseline.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/configs/fimathe_ca_c1_baseline.json) (`a525ccc4dd5afe8e`)
- **Artefatos de Auditoria:** [`phase_1_1_audit_and_dataset.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_1_1_audit_and_dataset.json), [`phase_1_4_validation_splits.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/fimathe_ca_c1/results/phase_1_4_validation_splits.json)

---

## 1. Datasets, Integridade & Exposição Prévia

- **Série Principal (`SOL/USDT:USDT`, `5m`):** reutilizado o dataset auditado `binanceusdm` (proxy histórico validado com correlação `1.0` vs KuCoin Futures nativo) em [`binanceusdm_SOL_USDT_USDT_5m_730d.csv`](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/datasets/binanceusdm_SOL_USDT_USDT_5m_730d.csv).
  - **Linhas:** `210.240` barras (`2024-11-28 19:35:00 UTC` a `2026-11-28 19:30:00 UTC`, `730.0` dias).
  - **Integridade:** `0` lacunas (`gap_events=0`, `missing_bars=0`), `0` duplicidades, `0` NaNs, monotonicidade estrita (`is_monotonic=True`), `0` preenchimentos artificiais.
  - **Funding 8h:** `2.189` eventos esperados e `2.189` presentes (`100.0%` de cobertura).
  - **Agregação Causal `5m -> 15m`:** `70.079` barras válidas (`2` bins incompletos de fronteira descartados), `0` gaps.
- **Declaração Obrigatória de Exposição Prévia:**
  - `SOL/USDT:USDT` `5m` (`730d`) foi consultado anteriormente nas pesquisas do **Grid Expert** e da **Apex Dinamics** (Fase 1 agregada em 24m). Portanto, os `30%` finais de `SOL` **não** são declarados como *holdout* verdadeiramente inédito.
  - Os `30%` finais de `BTC/USDT:USDT`, `ETH/USDT:USDT` e `BNB/USDT:USDT` (`15m`) permanecem **intocados** (`0` consultas) para validação multiativo futura caso alguma hipótese avance.

---

## 2. Particionamento Cronológico Congelado (`50% / 20% / 30%`)

| Segmento | Índices `5m` | Barras | Período UTC | Uso Permitido na Fase 1 |
|---|---|---:|---|---|
| **Desenvolvimento (`Dev`, 50%)** | `0 .. 105.120` | `105.120` | `2024-11-28 19:35` – `2025-11-28 19:30` | Diagnóstico, Event Study e baselines |
| **Validação (`Val`, 20%)** | `105.120 .. 147.168` | `42.048` | `2025-11-28 19:35` – `2026-04-23 19:30` | Avaliação OOS interna (contínua e reiniciada) |
| **Teste Histórico Congelado (`30%`)** | `147.168 .. 210.240` | `63.072` | `2026-04-23 19:35` – `2026-11-28 19:30` | Leitura única pós-implementação (zero seleção) |

---

## 3. Aquecimento Causal vs. Estado Operacional & Dependência de Trajetória

1. **Aquecimento de Indicadores (`ATR(14)`):** Em `Val` (`eval_start_idx=105120`) e `Frozen Test` (`eval_start_idx=147168`), a série inteira até `eval_end_idx` é fornecida para aquecer `ATR(14)` causalmente antes de `eval_start_idx`, evitando o erro histórico da Apex (`EMA200_4h` perdendo `33` dias em `Val` isolado).
2. **Avaliação Reiniciada vs. Contínua:**
   - `val_20pct_reset` (`continuous_state=False`): `ATR(14)` pré-aquecido; máquina de estados reinicia em `AGUARDANDO_GATILHO_INICIAL` no índice `105120`.
   - `val_20pct_continuous` (`continuous_state=True`): simula desde o índice `0` mantendo estados e posições abertas cruzando a fronteira `105120`, contabilizando métricas apenas dentro de `Val`.
3. **Dependência de Trajetória em `PCM`:**
   - Em `PCM`, cada ciclo depende do instante exato de encerramento do trade anterior. Em `val_20pct_continuous`, `F2_PCM` apresentou `0` trades porque o ciclo `#635` (iniciado após o fechamento do trade `#634` em `2025-11-03 03:50 UTC`) entrou em `AGUARDANDO_RETORNO_CAIXA` e permaneceu bloqueado antes e durante toda a janela de `Val` (e até o fim dos `730d`), enquanto `val_20pct_reset` registrou `95` trades (`-6.01%`). Isso evidencia empiricamente a sensibilidade de trajetória do modo `PCM` sob `ESPERAR_RETORNO_CAIXA`.

---

## 4. Walk-Forward, Bootstrap Estacionário & Sensibilidade

- **Walk-Forward (`Dev+Val`, 70%):** `4` janelas cronológicas sequenciais (`36.792` barras `5m` cada ≈ `127.75` dias cada) avaliadas com aquecimento causal completo de `ATR(14)` para `F0`, `F1` e `F2`.
- **Incerteza Estatística:** *Stationary Bootstrap* de Politis-Romano vetorizado (`avg_block_len=12`, `500` reamostragens) e cálculo de tamanho efetivo ajustado por autocorrelação (`N_eff`) reutilizados de [`apex_dinamics/event_study.py`](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/event_study.py).
- **Análise de Sensibilidade (`Dev+Val`):** Comparação controlada entre:
  - Baseline conservadora (`SL_FIRST`, taker+taker `0.06%`, spread `0.005%`/lado, slippage `0.01%`/lado + funding 8h);
  - `OPTIMISTIC_TP_FIRST` para barras com ambiguidade intrabar;
  - `zero_cost_no_funding` (para isolar edge bruto da estrutura vs. arrasto de custos);
  - `MAKER_PENETRATION` na saída TP (`0.02%` fee sem slippage/spread no TP).

---

## 5. Garantias de Causalidade e Invariância

Verificadas via [`tests/test_fimathe_ca_c1.py`](file:///C:/Users/USER/Projects/cryptobot/tests/test_fimathe_ca_c1.py):
- **Invariância por prefixo estrita:** `run_fimathe_backtest(df[:cutoff])` produz exatamente os mesmos trades e métricas que `run_fimathe_backtest(df_futuro_corrompido, eval_end_idx=cutoff)` nos 3 modos (`ABERTURA_DIA`, `TRES_SESSOES`, `PCM`).
- **Causalidade da vela de encerramento PCM:** a vela `k` que encerra um trade intrabar somente é processada como candle 1 de 4 do novo CA após o fechamento da barra `k`, usando `ATR[k-1]`.
- **Verificação de Continuidade:** Diferenciação entre espera legítima de mercado (`FORMANDO_CA`, `AGUARDANDO_C1`, `AGUARDANDO_ENTRADA`) e bloqueio operacional (`AGUARDANDO_RETORNO_CAIXA` sem expiração), reportando ciclos iniciados/encerrados/abandonados/reconstruídos, percentual do histórico elegível e distribuição de duração.

---

## 6. Protocolo Adicional da Fase 2 (`v2.0.0`, Multiativo & Controle de Múltiplas Hipóteses)

- **Universo Multiativo & Multitimeframe (`730d`, proxy `binanceusdm` alinhado):**
  - `SOL/USDT:USDT`, `BTC/USDT:USDT`, `ETH/USDT:USDT` e `BNB/USDT:USDT` em `M5` (`210.240` barras cada, `0` lacunas, `100.0%` cobertura de funding `8h`) e agregação causal `M5 -> M15` (`70.079` barras cada, `0` lacunas, `3` velas UTC completas por barra).
  - **Preservação do Holdout:** Os `30%` finais de `BTC`, `ETH` e `BNB` (`63.072` barras `M5` / `21.024` barras `M15` cada) permaneceram **estritamente intocados** (`0` execuções na Fase 2); apenas `Dev+Val` (`70%`, `147.168` barras `M5` / `49.055` barras `M15`) foi avaliado. Registra-se eventual exposição prévia dos mesmos mercados nas pesquisas do Grid Expert (não constituindo independência absoluta).
- **Reconciliação Financeira em Duas Avaliações:**
  - **Avaliação A (Replay Fixo):** reaplica os modelos de custo `C0`/`C1`/`C2` sobre o conjunto exato das `634` operações de `K0`, isolando 100% o arrasto de custos sem alteração de trajetória ou capitalização.
  - **Avaliação B (Simulação Sequencial Completa):** mede o impacto real combinado de custos, capitalização de equity (`risk_pct = 1%`) e trajetória PCM.
- **Controle Sequencial PCM (`run_pcm_sequential_random_control`):**
  - Preserva exatamente o processo sequencial PCM (CA de 4 velas, projeção C1, caixinha `2H`, Kid Bengala, política `K3_WAIT_EXP_12`, dimensionamento e custos), randomizando apenas a direção (`LONG`/`SHORT`) no rompimento da caixa ao longo de `5` sementes (`42..46`).
- **Controle de Múltiplas Hipóteses (`BH-FDR`):**
  - Correção **Benjamini-Hochberg FDR** (`alpha = 0.10`) aplicada conjuntamente sobre toda a família pré-registrada de `16` células (`4` ativos × `2` timeframes × `2` modelos de custo `C1/C3`).
- **Atribuição de Fronteira no Walk-Forward (`4` janelas em `Dev+Val`):**
  - Janelas reiniciadas (`reset`) e contínuas (`continuous`, preservando máquina de estados, posição aberta e ordens pendentes sem excluir perdas anteriores da fronteira) foram reportadas lado a lado.
