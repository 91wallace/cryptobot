# Estado Atual — Apex Dinamics (`STRAT_APEX_DINAMICS_V1`)

- **Status Oficial:** `ARCHIVED_NO_ECONOMIC_EDGE_DEMONSTRATED`
- **Versão Original:** `Lite-3.8` (`SOL/USDT:USDT`, `5m`, KuCoin Futures)
- **Backtester Final:** `v3.0.0`
- **Research Checkpoint:** `b85bb3a`
- **Baseline Hash (`APEX_BASELINE_LITE38`):** `c2f8f53f59907d18`
- **Fases Concluídas:** `1`, `2`, `3` (`phase_4_authorized = false`)
- **Paper Trading Autorizado:** `false`
- **Capital Real Autorizado:** `false`
- **Próxima Ação:** `NEW_STRATEGY_RESEARCH`

---

## 1. Razões do Arquivamento

O ciclo de pesquisa quantitativa em três fases demonstrou ausência de evidência estatística convincente de vantagem econômica (*edge*) após custos, validação temporal e controle de múltiplas hipóteses na arquitetura direcional Fimathe investigada:

1. **Fase 1 (`c68e54f`, `v1.0.0`):**
   - A auditoria causal revelou divergências graves na `Lite-3.8` original: risco efetivo por trade de `3.4166%` (ignorando `risco_por_trade_pct = 1.0%`), limite diário de perda de `30%`, proteção oculta em `_calcular_stop_protecao_pct` (`+0.6%`/`+1.0%`), veto Laya BM25 inoperante em `main.py` e seleção adversa estrutural na entrada `LIMIT_RETESTE`.
   - O baseline corrigido e original apresentaram expectativa matemática negativa no período de 24 meses (`A0 F1`: `-79.52%`, Max DD `-88.48%`, PF `0.913`; `A1 F1`: `-32.44%`, Max DD `-43.07%`, Sharpe `-1.232`, PF `0.890`, Expectancy `-0.2816 USDT`).
2. **Fase 2 (`a2b81c2`, `v2.0.0`):**
   - O *Event Study* causal nos primeiros `70%` de `SOL 5m` (`1.935` eventos) exibiu retorno bruto próximo de zero/negativo e retorno líquido estritamente negativo (`-0.12%` a `-0.16%`).
   - A candidata estruturada em `Dev` (`50%`), `CAND_PRIMARY` (`9ec85ffdbca61c93`), atingiu `+73.31%` em desenvolvimento mas colapsou fora da amostra em `Val` isolado (`20%`): `-15.94%`, PF `0.596`, ExpectancyR `-0.4275`, reprovando todos os critérios OOS.
3. **Fase 3 (`b85bb3a`, `v3.0.0`):**
   - A reconciliação metodológica explicou a diferença entre `Val` isolado (`-15.94%`, `46` trades) e a cauda contínua de `70%` (`-27.01%`, `+14` trades extras) pela perda do *warmup* de `33.3 dias` (`200` velas `4h`) da `EMA200_4h`.
   - Nos `56` estudos estruturais (`S0..S3` × `SOL/BTC/ETH/BNB` × `5m/15m/30m/1h/4h`, `17` células ativo × timeframe), houve **`0` `PROMISING_RESEARCH`**, **`0` `ROBUST_CANDIDATE`** e **`conditional_backtest = NOT_JUSTIFIED`**.
   - Nenhum resultado positivo sobreviveu à correção **Benjamini-Hochberg FDR** (`qFDR = 0.2141..0.9178` nos cenários nominais positivos) nem aos intervalos de confiança estacionários ajustados por `N_eff`.
   - Confirmou-se **seleção adversa universal em igual origem temporal**: rompimentos que não retestam (`no_retest`) geram retorno positivo, enquanto rompimentos que retestam (`retest`, capturados por `LIMIT_RETESTE`) exibem retorno médio negativo em todos os ativos e timeframes avaliados.

---

## 2. Hipóteses Rejeitadas, Resultados Inconclusivos e Limitações

- **Hipóteses rejeitadas com evidência empírica na amostra (`EDGE_NOT_DEMONSTRATED`):**
  - Rentabilidade da `APEX_BASELINE_LITE38` e do dimensionamento `A0`/`A1` em `SOL 5m`.
  - Proteção oculta de stop `+0.6%/+1.0%` dentro da saída `P90` (degradou o baseline em relação à `P90` pura).
  - Entrada `LIMIT_RETESTE` em rompimentos Fimathe (`5m..1h`) como mecanismo de melhoria de preço sem seleção adversa.
  - Filtros multi-timeframe e políticas alternativas da Fase 2 (`CAND_PRIMARY`, `9ec85ffdbca61c93`, reprovada OOS).
  - Rompimentos estruturais `S0..S3` em `SOL` (`5m`, `15m`, `30m`) e `BTC/ETH/BNB` (`15m`, `30m`, `1h`) após custos e correção FDR.
- **Linha H1 (adaptação do M5 para 1h) - `ARCHIVED_NO_EDGE_DEMONSTRATED` (2026-12):** funil, ablação, walk-forward e 13 variantes pré-declaradas em SOL/ETH/BTC/XRP não atenderam ao critério pré-registrado (IC95% excluindo 0, `p_holm < 0,05` e expectância positiva em >= 3/4 ativos). Consolidado em [`h1-research-archive-202612.md`](h1-research-archive-202612.md). Detalhes completos em [`strategy-parameters-and-triggers.md`](strategy-parameters-and-triggers.md).
- **Resultados classificados como `INCONCLUSIVE` (baixa potência amostral, não confundir com edge comprovado):**
  - Timeframe `4h` nos 4 ativos (`SOL S3 n=34 / N_eff=24.3`, `BTC S1 n=52 / N_eff=25.0`, `ETH S3 n=40 / N_eff=26.6`, `BNB S1 n=42 / N_eff=30.3`; e `SOL S2 n=0`).
  - `SOL 1h S2` (`n=41`, `N_eff=18.6`, bruto `+0.3033%`, IC 95% `[-0.2941%, +0.8730%]`, `qFDR=0.6347`, enquanto `S0` no mesmo ativo/TF apresentou `n=264` com retorno bruto `-0.3403%`).
- **Distinção metodológica obrigatória (*Ausência de evidência* vs. *Evidência de ausência*):**
  - Este encerramento estabelece **ausência de evidência convincente de vantagem econômica** para a família de sinais e regras investigada nas Fases 1–3, **não** uma prova de impossibilidade universal de rentabilidade em qualquer estratégia direcional ou variante futura.
- **Distinção explícita do Holdout Final (30%):**
  - **`SOL/USDT:USDT` (30% finais):** métricas agregadas do período completo de `24m` foram expostas na Fase 1 (`historical_holdout_exposed_in_phase1 = true`); logo, o último bloco de `SOL` **não é um holdout intocado puro** para esta família, embora tenha sido estritamente excluído de toda seleção nas Fases 2 e 3.
  - **`BTC/USDT:USDT`, `ETH/USDT:USDT` e `BNB/USDT:USDT` (30% finais — `21.024` barras `15m` cada):** **nunca foram consultados** em nenhuma das fases (`0` execuções).
- **Condições mínimas que poderiam justificar investigação futura (fora deste ciclo):**
  1. Hipótese de alfa estruturalmente distinta baseada em microestrutura L2, fluxo de ordens, *funding* extremo ou cascatas de liquidação — **não** nova re-otimização de parâmetros OHLCV Fimathe.
  2. Para qualquer estudo em `4h`, janela histórica estendida (`4–6+ anos`) garantindo `N_eff >= 100` antes de inferência estatística.
  3. Evidência bruta preliminar superior a `+0.30%`–`+0.50%` por evento (ou execução puramente *maker* com vantagem de fila comprovada via dados L2 reais) que supere custos e sobreviva a FDR com `N_eff` adequado.

---

## 3. Segurança Operacional (Oracle VM) & Isolamento do Grid Expert

Verificado diretamente em `oracle-vm` (`/home/opc/cryptobot`) sem iniciar a Apex Dinamics nem enviar/cancelar ordens reais:

- **Processo Apex (`main.py`):** nenhum processo `/home/opc/cryptobot/main.py` em execução.
- **Systemd & Cron:** `cryptobot-bot.service` inativo (`failed`/transient sem unit habilitada para auto-start); `cryptobot-dashboard.service` `disabled`; nenhum cron job ligado ao `cryptobot`.
- **Estado em `data/bot.db`:** tabela `estado` com `posicao = None`, `pendente = None`, `dia = {"dia": "2026-11-26", "pnl": 0.0}` — nenhuma posição ou ordem pendente.
- **Configuração `.env`:** preservada intacta (`MODO=live`, `ESTRATEGIA=apex_dinamics`, `SYMBOL=SOL/USDT:USDT`, `TIMEFRAME=5m`), credenciais preservadas sem exclusão.
- **Trava isolada e reversível contra início acidental em modo live:**
  - Sentinela criada em `/home/opc/cryptobot/data/apex_dinamics.archived`.
  - Backup preservado em `/home/opc/cryptobot/data/start_bot.sh.pre_archive.bak`.
  - Guarda inserida em `/home/opc/cryptobot/start_bot.sh` bloqueando o início live com saída `exit 2` (`[BLOQUEADO]`), totalmente reversível removendo `data/apex_dinamics.archived` ou definindo `ALLOW_ARCHIVED_APEX_LIVE=1`.
- **Grid Expert preservado intacto:** `grid-paper-runner.service` permanece `active` (`PID 1805537`, `Engine 15.0.0`, `GE_DYNAMIC_CAP8`, hash `2809c7397597fb52`, `11` Shadows, `WebSocket/L2 connected=True`, `consistent=True`, `stale=False`, `real_gaps=0`), sem reinicializações ou alterações de parâmetros.

---

## 4. Inventário de Preservação & Conhecimento Reutilizável

Todos os arquivos de pesquisa, código, manifests, baselines congeladas, datasets em cache, resultados JSON, testes (`tests/test_apex_backtester.py`) e documentação (`archived/apex_dinamics/docs/`) permanecem integralmente preservados no repositório. O catálogo completo dos **14 componentes reutilizáveis** está documentado em [`validation-methodology.md`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/docs/validation-methodology.md).
