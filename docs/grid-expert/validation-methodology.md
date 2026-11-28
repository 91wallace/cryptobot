# Metodologia de Validação — Fase 11 (`v2.1.0`)

- **Integridade Temporal:** Alinhamento HTF exclusivamente por fechamento da vela (`timestamp + tf_delta <= ts_15m`), zero look-ahead.
- **Classificação Honesta de Dados:** Os `60 dias` iniciais (`2026-10-01` -> `2026-11-28`) estão contidos em `Q8`, portanto `Q7-Q8` é classificado como `RETROSPECTIVE_OOS` (não totalmente intocado). `DEV = Q1-Q4`, `VAL = Q5-Q6`, `FORWARD = Shadow A/B/C` em tempo real.
- **Solvência & Contratos:** Nenhuma estratégia liquidada continua operando (`equity >= 0.0`). Ativos cujo slot não atinge o mínimo contratual da exchange são classificados como `INFEASIBLE_MIN_NOTIONAL`.
- **Execução Conservadora:** Bloqueio de entrada+saída na mesma vela `15m`, penetração estrita (`<`/`>`), taxas KuCoin (`0.02%` maker / `0.06%` taker), slippage `0.01%`, funding real 8h (`binanceusdm`).
- **Métricas:** Sharpe, Sortino e Calmar anualizados em `365 dias/ano` (`rf = 0.0`), drawdown mark-to-market.
