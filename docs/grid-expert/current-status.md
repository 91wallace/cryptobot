# Estado Atual — Grid Expert (Fase 13 Concluída)

- **Motor:** `v2.3.0` (`backtests/grid_expert/engine.py`)
- **Candidata Principal:** `GE_CONSOLIDATED_L10` (`D0 + L10`, Shadow `B2`, hash `acea7854031fdd49`) — única configuração que uniu 100% de aprovação em estresse extremo de 30 sementes em SOL (`+17.31%` mediana) e lucratividade consistente em todos os 4 ativos (`SOL +52.84%`, `ETH +82.32%`, `BNB +43.93%`, `BTC +19.35%`).
- **Promissora para Pronta Promoção à Observação:** `Dyn_cap_8` (`+113.03%`, `DD -24.92%`, `Sharpe 1.38`, `+66.25%` sob estresse) superou `L10` em SOL e deve compor o próximo ciclo de avaliação multiativo.
- **Paper Trading Live (`tools/grid_paper_runner.py` v13.4.0):** 8 Shadows congelados (`A, B, B2, C, D, E1, E2, E3`) em execução contínua na KuCoin Futures (`SOL/USDT:USDT`) com preenchimentos condicionados a `fetch_trades` + book L2 + velas fechadas e relatório `--report`.
- **Bloqueio de Promoção a Capital Real:** tempo prospectivo observado ainda é embrionário (< 1h no momento da entrega); exigida observação prospectiva contínua mínima de **30 dias** (com meta ideal de 60–90 dias) antes de qualquer decisão de capital real.
