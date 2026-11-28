# Estado Atual — Grid Expert (Fase 11 Concluída)

- **Versão do Motor:** `v2.1.0` (`backtests/grid_expert/engine.py`)
- **Configuração Congelada:** `GE_V2_CONSOLIDATED` (Hash `8dff2e1b91761ccb`)
- **Classificação:** `PAPER_TRADING_CANDIDATE` (não promovida para capital real)
- **Paper Trading:** Shadows A/B/C preparados e validados em `tools/grid_paper_runner.py` (dados públicos KuCoin Futures, sem ordens reais).
- **Próximo Experimento Recomendado:** Avaliar `GE_V2_CONSOLIDATED` com `max_levels=10` (que atingiu `+106.82%` e `Sharpe 1.23` na ablação de 24m) nos testes de estresse combinados e em observação prospectiva de 30–90 dias.
