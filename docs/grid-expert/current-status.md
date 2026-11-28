# Estado Atual — Grid Expert (Fase 12 Concluída)

- **Motor:** `v2.2.0` (`backtests/grid_expert/engine.py`)
- **Principal Candidata:** `GE_CONSOLIDATED_L10` (`b0d69c0cab5693a4`) — `+107.00%` em 24m (`DD -29.86%`, `Sharpe 1.23`, `PF 1.356`) e **100% de aprovação nos cenários adversos combinados de 30 sementes**.
- **Paper Trading (6 Shadows A, B, B2, C, D, E):** preparado e validado em `tools/grid_paper_runner.py` (lockfile, heartbeat, replay determinístico).
- **Próximo Experimento Recomendado:** Iniciar observação prospectiva contínua de 30–90 dias dos 6 Shadows na KuCoin Futures e validar `D1 (4 velas)` / `D2 (0.10% slope)` prospectivamente.
