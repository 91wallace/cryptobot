# Metodologia de Validação (v2.0)

- **Zero Look-Ahead:** Alinhamento por horário de fechamento da vela HTF (`merge_asof(..., direction='backward')`).
- **Execução Conservadora:** Bloqueio de entrada+saída na mesma vela de 15m, penetração estrita (`<` / `>`), quantização por `contractSize` (`0.1` SOL), liquidação por margem de manutenção (`0.5%`).
- **Funding & Custos:** Funding histórico real de 8h (`binanceusdm`), Maker `0.02%`, Taker `0.06%`, Slippage `0.01%`.
- **Walk-Forward:** 24 meses divididos em 8 trimestres (`Dev: Q1-Q4`, `Val: Q5-Q6`, `Teste Final Intocado: Q7-Q8`).
- **Métricas:** Sharpe/Sortino/Calmar anualizados em 365 dias/ano (`rf=0.0`), drawdown mark-to-market.
