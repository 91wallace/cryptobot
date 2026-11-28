# Metodologia de Validação — Fase 14 (`v2.4.0` / `v14.0.0`)

- **Motor `v2.4.0` (`backtests/grid_expert/engine.py`):**
  - Indicadores puros em NumPy (`_ema_numpy`, `_atr_numpy`, `_adx_numpy`) com paridade validada contra TA-Lib (`< 1e-6`), eliminando dependência obrigatória de TA-Lib em ambientes de execução.
  - Suporte a seleção adversa correlacionada (`adverse_fill_corr`) em estresse e telemetria completa de cauda durante drain (`drain_duration_stats` com `mean/median/p90/p95/p99/max`, `drain_mtm_pnl_usdt`, `drain_max_adverse_exposure_usdt`, `drain_min_dist_to_liq_pct`).
- **Aquisição Contínua via WebSocket (`tools/kucoin_ws_engine.py`):**
  - Subscrição aos canais públicos da KuCoin Futures (`/contractMarket/execution`, `/contractMarket/tickerV2`, `/contractMarket/level2`, `/contract/instrument`) com conversão explícita de timestamps (`to_ns`/`to_ms`), ressincronização L2 por gap de sequência, auto-reconexão, backpressure e fallback REST com cliente único.
- **Execução Passiva e 4 Modelos Contrafactuais (`tools/grid_queue_models.py`, `tools/grid_paper_runner.py` v14.0.0):**
  - Correção do mecanismo de entrada *post-only* para não cruzar o BBO na inicialização da grade (`crossed_on_submit`), preservando ordens passivas *maker*.
  - Avaliação simultânea isolada dos 4 modelos conservadores sem assumir prioridade FIFO: `penetration`, `sufficient_volume`, `volume_ahead` (usando profundidade L2 visível na criação) e `adverse_queue` (`1.5x queue_ahead` + penetração estrita), garantindo consumo único da quantidade de cada print de trade e causalidade estrita (`tr_ts_ms > order.created_ts_ms`).
  - Proteções operacionais: persistência atômica (`.tmp` + `os.replace`), rotação de logs (`10 MB x 5`), idempotência por `client_order_id`, kill-switch (`data/grid_paper.kill`), bloqueio de dados *stale* (`> 90s`), e circuit breaker (`DD >= 25%` ou `>= 10` erros consecutivos).
