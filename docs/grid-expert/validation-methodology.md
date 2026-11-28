# Metodologia de Validação — Fase 13 (`v2.3.0`)

- **Motor `v2.3.0` (`backtests/grid_expert/engine.py`):**
  - Corrige `compute_ema_direction_v2` para modo estritamente *stateless* quando `hysteresis_exit_dist_pct is None`, garantindo **paridade barra a barra (`72.960 / 72.960`)** com `compute_ema_direction_series`.
  - Implementa **Smart Drain (`DR0`–`DR5`)** estritamente *reduce-only* com contabilização separada de sessões de drain, eventos forçados, PnL líquido de liquidação no drain (`drain_forced_net_pnl_usdt`) e PnL líquido de TP limite durante drain (`drain_tp_exits_net_pnl_usdt`).
  - Implementa **Dynamic Grid Levels V2** (`dynamic_cap_levels`, `fixed_l10_fallback`) mantendo o orçamento causal de notional sem *look-ahead bias* (`equity * (1 - margin_reserve_pct) * leverage`).
- **Benchmarks Causais:** Substitui o benchmark não-causal `EMA_EqNotional_L10` por `EMA_Causal_3x_15pct` (regra *ex-ante* fixa sem conhecimento futuro de notional médio) e `EMA_VolTarget_35pct` (janela rolante estritamente passada).
- **Motor de Fidelidade de Execução Prospectiva (`tools/grid_paper_runner.py` v13.4.0):**
  - Coleta ticker, book L2 (`fetch_order_book(limit=20)`), prints públicos (`fetch_trades(limit=100)`) e candles **estritamente fechados** (`15m` e `4h`) da KuCoin Futures.
  - Condiciona execuções limit a `trade_ts > order.created_ts_ms` com deduplicação por `last_trade_ts_ms` e `seen_trade_ids`, registrando separadamente `orders_filled_trade` vs `orders_filled_candle`, `maker_fills`, `taker_fills` e `partial_fills`.
  - Persistência atômica (`.tmp` + `os.replace`) e relatório por janelas (`7d`, `30d`, `60d`, `90d`) via `--report`.
  - **Limitação explícita:** dados públicos da KuCoin Futures não expõem posição FIFO na fila do livro (*queue position*).
