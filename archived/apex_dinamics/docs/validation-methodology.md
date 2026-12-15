# Metodologia de Validação & Componentes Reutilizáveis — Fase 3 (`v3.0.0`)

- **Reconciliação Metodológica (Seção 3.1):**
  - **Financeira:** Reconciliado `Dev (+73.31%)` / `Val isolado (-15.94%)` / `Dev+Val (+26.51%)` em `CAND_PRIMARY` (`9ec85ffdbca61c93`). A diferença entre `Val` isolado (`-15.94%`, `46` trades) e `Val` contínuo dentro de `70%` (`-27.01%`, `+14` trades extras) decorre da perda do *warmup* de `33.3 dias` (`200` velas de `4h`) da `EMA200_4h` no início a frio de `Val` (capitalização composta isolada mudou apenas `0.02 p.p.`).
  - **Bootstrap & Dependência Temporal:** Politis-Romano *Stationary Bootstrap* vetorizado + *Moving Block Bootstrap* (`b = 6, 12, 24, 48`), com ajuste por autocorrelação para tamanho efetivo de amostra (`N_eff`).
  - **Métricas Complementares de MFE:** Inclusão de `weighted_mfe_capture_pct` (ponderada pela excursão favorável total, tratando denominadores `>= 0.05%`), `winners_mfe_capture_pct` e `mfe_capture_dist` (`p25 / mediana / p75`).
  - **Controle de Múltiplas Hipóteses:** Correção **Benjamini-Hochberg FDR** (`q_fdr <= 0.10`) aplicada conjuntamente sobre todos os `56` testes estruturais (`S0..S3` x `4` ativos x `4–5` timeframes).
- **Dados Auditados (730 dias, 0 lacunas, 100% funding 8h nos primeiros 70% para descoberta):**
  - `SOL/USDT:USDT` (`binanceusdm` 5m `210.240` barras -> agregado causalmente para `15m`, `30m`, `1h`, `4h`).
  - `BTC/USDT:USDT`, `ETH/USDT:USDT`, `BNB/USDT:USDT` (`binanceusdm` 15m `70.080` barras cada -> agregados causalmente para `30m`, `1h`, `4h`).
  - **Auditoria Nativa KuCoin Futures (`kucoinfutures`):** `SOL 4h 730d` (`4.380` barras, 0 gaps) e `SOL 1h 180d` (`4.320` barras, 0 gaps) apresentaram **correlação `1.0` (`4.378` barras sobrepostas)** e diferença mediana absoluta de fechamento de **`0.03894%`** contra o proxy Binance.
  - **Distinção sobre os 30% finais:** O bloco final de `30%` de `SOL/USDT:USDT` (`63.072` barras `5m`) teve métricas agregadas de `24m` expostas na Fase 1 (`historical_holdout_exposed_in_phase1 = true`), sendo excluído da seleção nas Fases 2–3 mas não considerado intocado puro. Já os `30%` finais de `BTC`, `ETH` e `BNB` (`21.024` barras `15m` cada) permanecem **estritamente intocados** (`0` consultas).
- **Matriz de Custos (`C0..C5`) & Funding Real:** `C0` (`0%`), `C1` Maker+Maker (`0.04%`, sem slippage de market), `C2` Maker+Taker (`0.09%`), `C3` Taker+Taker (`0.14%`), `C4` Adverso `1.5x` (`0.21%`), `C5` Adverso `2.0x` (`0.28%`), somando *funding* real de 8h atravessado na janela de exposição.
- **Limitações Metodológicas Registradas:**
  - Simulação sobre OHLCV sem livro L2 histórico real / posição FIFO exata de fila em ordens limite (mitigado por comparação `F0/F1/F2` e análise de seleção adversa em igual origem).
  - Janela de `730` dias limita o tamanho efetivo (`N_eff`) em timeframes `4h` (`n = 34..52`, `N_eff = 24.3..30.3`), produzindo baixa potência estatística nessas células (`INCONCLUSIVE`).

---

## Conhecimento & Componentes Reutilizáveis (Inventário para Futuras Estratégias)

Sem extração ou refatoração prematura nesta etapa de arquivamento, os **14 blocos metodológicos e de infraestrutura** abaixo permanecem prontos para reaproveitamento futuro nos arquivos existentes em [`archived/apex_dinamics/backtests/`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/):

1. **Event Study Causal:** avaliação por horizontes múltiplos em barras futuras fechadas sem *lookahead* ([`event_study.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/event_study.py)).
2. **Bootstrap Temporal & Estacionário (`N_eff`):** Politis-Romano *Stationary Bootstrap* vetorizado, *Moving Block Bootstrap* (`b = 6, 12, 24, 48`) e ajuste por autocorrelação para tamanho efetivo de amostra ([`event_study.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/event_study.py)).
3. **Benjamini-Hochberg FDR:** controle conjunto de taxa de falsas descobertas sobre matrizes multi-variante / multi-ativo / multi-timeframe ([`event_study.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/event_study.py)).
4. **Controles Estatísticos (`B0`, `B1`, `B2`):** benchmarks nulos/estruturais em igual janela (entrada aleatória matched `B0`, Donchian `B1`, cruzamento EMA `B2`) ([`event_study.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/event_study.py)).
5. **Walk-Forward:** validação temporal deslizante/expansiva com preservação de estado e warmup ([`engine.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/engine.py), [`run_phase_2.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/run_phase_2.py)).
6. **Alinhamento Multi-Timeframe Causal:** agregação determinística de barras e projeção estrita de timestamps fechados sem vazamento intrabarra ([`datasets.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/datasets.py)).
7. **Motor de Execução Causal (`F0`, `F1`, `F2`):** simulação barra-a-barra com cenários de preenchimento otimista, conservador com reteste/penetração e estrito ([`engine.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/engine.py)).
8. **Políticas de Saída Parametrizáveis:** suporte modular a `P90`, R:R fixo, trailing por ATR, *time stop* e break-even/proteção isolada ([`engine.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/engine.py)).
9. **Modelagem de Custos (`C0..C5`):** matriz completa de taxas maker/taker e slippage adverso (`1.0x`, `1.5x`, `2.0x`) e cálculo de *break-even cost* ([`event_study.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/event_study.py), [`engine.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/engine.py)).
10. **Funding Histórico 8h:** coleta, cache, alinhamento causal por timestamps de liquidação e aplicação líquida sobre exposição ([`datasets.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/datasets.py), [`engine.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/engine.py)).
11. **Dimensionamento por Risco (`A1`):** cálculo de posição por fração de risco do capital sobre distância de stop e limites de alavancagem/lote ([`engine.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/engine.py)).
12. **MAE / MFE Ponderado:** cálculo de `weighted_mfe_capture_pct`, `winners_mfe_capture_pct` e distribuição `mfe_capture_dist` (`p25 / mediana / p75`) ([`event_study.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/event_study.py)).
13. **Análise de Seleção Adversa em Igual Origem Temporal:** decomposição `filled` vs `unfilled` (e `retest` vs `no_retest`) a partir do mesmo instante de sinal ([`event_study.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/event_study.py), [`engine.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/engine.py)).
14. **Aquisição & Validação de Integridade de Dados:** download cacheado, checagem de monotonicidade, 0 duplicatas, detecção de lacunas (`0` preenchimentos artificiais) e reconciliação nativa KuCoin vs proxy ([`datasets.py`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/datasets.py)).
