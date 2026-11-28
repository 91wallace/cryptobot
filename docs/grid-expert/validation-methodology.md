# Metodologia de Validação — Fase 15 (`v2.5.0` / `v15.0.0`)

- **Motor Backtest `v2.5.0` (`backtests/grid_expert/engine.py`):**
  - Preserva integralmente os hashes congelados da Fase 13/14 quando os novos parâmetros estão nos defaults (`enforce_risk_limits=False`, `post_only_init="original"`, `adverse_guard_mode="none"`).
  - Modo de paridade real: `enforce_risk_limits=True` (`max_exposure_mult=3.0`, `max_margin_util_pct=0.85`, `min_liq_dist_pct=0.15`, `dd_circuit_breaker_pct=0.25`), modos de inicialização (`original`, `strict_post_only`, `passive_reprice`, `no_init_inv`), e guardas adaptativos (`none`/`AS0`, `AS1_inventory_guard`, `AS2_fill_imbalance`, `AS3_adverse_markout`, `AS4_adaptive_spacing`).
  - Telemetria causal de **markout pós-fill de 60m** (`avg_elapsed_markout_60m_pct`), além de contadores `entries_blocked_risk`, `entries_blocked_guard`, `entries_blocked_postonly` e `cb_tripped`.
- **Auditoria do Modelo `AdverseCorr` (`adverse_fill_corr=0.5`):**
  - `AdverseCorr` é um **estresse sintético extremo composto** no backtester (`fill_prob=0.75`, `fees=1.5x`, redução de `prob_tp` de `75%` para `37.5%` em toda barra lucrativa e aumento de fills desfavoráveis para `87.5%`), útil para ranquear fragilidade relativa entre arquiteturas — não representa condição contínua normal de mercado.
- **WebSocket & Reconciliação L2 (`tools/kucoin_ws_engine.py`):**
  - **Causa raiz das 200 ressincronizações L2 da Fase 14:** (1) o canal `/contractMarket/execution` (`match`) usa `sequence` global do *matching engine*, não contíguo `+1` por contrato (`diffs: [2176, 1, 1391]`); (2) o canal `/contractMarket/level2` é contíguo `+1` por contrato, mas a ressincronização REST `/depth100` bloqueava o loop síncrono sem bufferizar deltas recebidos durante o handshake.
  - **Correção (`v15.0.0`):** `asyncio.create_task` não bloqueante + buffer `_l2_pending_buf` com replay ordenado/deduplicado após o snapshot; propriedade `is_book_consistent` e métricas separadas para `initial_snapshots_total`, `l2_real_gaps_total`, `l2_preventive_resyncs_total`, `l2_book_resets_total`, `duplicate_events_total`, `out_of_order_events_total` e `delayed_events_total`.
  - **Fail-safe de inconsistência:** enquanto `is_book_consistent=False`, modelos de fila dependentes de profundidade (`volume_ahead`, `adverse_queue`) são suspensos (`suspend_depth_models=True`), mantendo stops de risco sempre ativos.
- **Execução Passiva, Filas e Markout Causal no Paper Runner (`tools/grid_queue_models.py`, `tools/grid_paper_runner.py` v15.0.0):**
  - 4 modelos contrafactuais consolidados sobre o mesmo livro de trades: `penetration`, `sufficient_volume`, `volume_ahead` (L2 na criação) e `adverse_queue` (`1.5x queue_ahead` + penetração estrita). Referências conservadoras principais: `volume_ahead` e `adverse_queue`.
  - Rastreamento causal real após fills em `1m`, `5m`, `15m` e `60m`, além de MAE/MFE por slot e guarda `AS5` de qualidade de execução sem look-ahead.
  - Paridade de risco estendida a ordens pendentes (notional aberto + pendente limitado a `min(eq*lev, eq*lev*0.85)` e distância mínima à liquidação `>= 15%`).
