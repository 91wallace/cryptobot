# Estado Atual — Grid Expert (Fase 15 Concluída)

- **Motor Backtest:** `v2.5.0` (`backtests/grid_expert/engine.py`)
- **Motor Paper Trading:** `v15.0.0` (`tools/grid_paper_runner.py` + `tools/kucoin_ws_engine.py` + `tools/grid_queue_models.py`)
- **CLI Operacional:** `python tools_cli.py grid-paper-status [--report]` e `python tools/grid_paper_runner.py --dashboard [--profile ADAPTIVE]`
- **Candidata Líder Consolidada:** **`GE_DYNAMIC_CAP8`** (Perfil `ADAPTIVE`, Shadow `F`, hash `2809c7397597fb52`) — sob **paridade real de risco e `strict_post_only`**, foi o **único** candidato dos 4 perfis a não disparar o *circuit breaker* de `25%` em SOL 24m (`+109.12%`, `Max DD -24.92%`, `Sharpe 1.34`, `PF 1.425`) e o único positivo em todos os 4 ativos no benchmark multiativo 12m (`SOL +75.01%`, `ETH +69.95%`, `BNB +31.45%`, `BTC +33.37%`). **`GE_CONSOLIDATED_L10`** (Perfil `STANDARD`, Shadow `B2`) permanece preservado no paper trading prospectivo.
- **Integridade WebSocket / L2 (`phase_15_1_ws_integrity.json`):** captura contínua de `62.3s` em SOL concluiu com `l2_real_gaps_total = 0`, `initial_snapshots_total = 1`, `l2_resyncs_total = 1`, `book_consistent = True`, `bids_levels = 121`, `asks_levels = 111`, `duplicate_events_total = 0`, `out_of_order_events_total = 0`, `events_dropped_total = 0`, `reconnect_count = 0`, `network_rtt_ms = 281.98`.
- **Estado de Prontidão em 3 Eixos:**
  - `FUNCTIONALLY_COMPLETE = true`
  - `OPERATIONALLY_STABLE = true`
  - `PROSPECTIVELY_VALIDATED = false` (coorte prospectiva `v15` recém-iniciada na Oracle VM; exige acúmulo mínimo contínuo de **30 dias** de fills reais de paper trading antes de qualquer avaliação de capital real).
- **Capital Real:** **Não autorizado / Manutenção & Observação Contínua.** Não alterar parâmetros nem reiniciar coorte durante o período de observação prospectiva.
