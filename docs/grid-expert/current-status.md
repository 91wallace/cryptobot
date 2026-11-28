# Estado Atual — Grid Expert (Fase 14 Concluída)

- **Motor Backtest:** `v2.4.0` (`backtests/grid_expert/engine.py`)
- **Motor Paper Trading:** `v14.0.0` (`tools/grid_paper_runner.py` + `tools/kucoin_ws_engine.py` + `tools/grid_queue_models.py`)
- **Novo Líder Quantitativo de Pesquisa:** **`GE_DYNAMIC_CAP8`** (`Shadow F`, hash `2809c7397597fb52`) — superou `GE_CONSOLIDATED_L10` em retorno SOL (`+113.03%` vs `+107.00%`), drawdown (`-24.92%` vs `-29.86%`), Sharpe (`1.38` vs `1.23`), estresse extremo 50 sementes (`+31.65%` vs `+16.82%`), Sharpe em BTC (`1.46` vs `0.89`) e capital mínimo necessário (`$26.27` vs `$70.92` em SOL). **`GE_CONSOLIDATED_L10`** permanece como baseline consolidado preservado (`Shadow B2`).
- **Serviço Persistente Remoto (`oracle-vm`):** `grid-paper-runner.service` ativo 24/7 via `systemctl --user` (`Linger=yes`, `--ws --interval 60`), preservando os 84 ciclos da coorte v13 e operando em WebSocket com 11 Shadows congelados (`A..H`).
- **Limites Consolidados (`duration_independent_risk_limits`):** alavancagem máxima `3.0x`, utilização de margem `<= 85%`, distância mínima à liquidação `>= 15%`, circuit breaker de drawdown `25%`, bloqueio de dados stale `> 90s` e `10` erros consecutivos.
- **Capital Real:** **Não autorizado.** O histórico prospectivo contínuo da coorte v14 (especialmente Shadows `F`, `G`, `H` com *post-only* e os 4 modelos de fila) exige observação mínima contínua de **30 dias** antes de qualquer promoção.
