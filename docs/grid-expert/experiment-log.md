# Log de Experimentos — Fases 13 e 14

## Fase 13 (Referência Anterior)
- Reconciliação exata `D0_L10` (`+107.00%` / `72.960` velas idênticas), Smart Drain `DR0..DR5`, 30 sementes em `D0/D1/D2`, e descoberta preliminar de `Dyn_cap_8` (`+113.03%`).

## Fase 14 (WebSocket, Post-Only, Queue Models, DynCap8 Cross-Asset & Estresse Finalistas)
- **14.1–14.2 Auditoria de Execução Taker (`phase_14_1_2_reconcile_and_fills.json`):**
  - Causa raiz confirmada: `100%` dos `33` fills taker nos Shadows de grid ocorreram no único tick logo após `grid_opened` (`2026-11-28T14:19:29Z`, preço `70.427`), quando ordens limite `SHORT` abaixo do `best_bid` cruzaram o book (`crossed_on_submit=True`). Pós-inicialização, `100%` dos fills (`17` entradas + `7` TPs) foram **MAKER** (`post_init_grid_maker_pct = 100.0%`).
  - Corrigido em `v14.0.0` com rejeição simulada `post_only` no cruzamento do BBO.
- **14.3–14.4 WebSocket + Captura Real de Fila (`phase_14_4_queue_divergence.json`):**
  - Captura contínua de `121.12s` (`48` trades reais entre `71.159` e `71.259`): `penetration`, `sufficient_volume` e `volume_ahead` executaram `1` fill parcial (`$100.0121` MTM), enquanto `adverse_queue` (`1.5x` fila + penetração estrita) não preencheu (`0` fills, `$100.0000`).
  - Latência total de ciclo caiu de `~10.13s` (REST multi-chamada) para `~318–412 ms` no serviço WebSocket contínuo.
- **14.5 Validação `Dynamic Cap 8` vs `L10` (`phase_14_5_dynamic_cap8.json`):**
  - **SOL 24m (`$100 @ 3x`):** `G1_DynCap8` (`+113.03%`, `DD -24.92%`, `Sharpe 1.38`, `PF 1.435`, capital mínimo `$26.27`) superou `G0_L10` (`+107.00%`, `DD -29.86%`, `Sharpe 1.23`, cap. mín. `$70.92`) e `G3_DynCap8_Fixed8` (`+94.68%`, `DD -26.80%`, `Sharpe 1.25`). Em `$100 @ 1x`, apenas `DynCap8` foi viável (`+22.89%`).
  - **Cross-Asset 12m (`$500 @ 3x`):** `G1_DynCap8` foi lucrativo nos **4 ativos** com menor drawdown em 3 deles: `SOL +76.71%` (`Sharpe 2.07`, `DD -20.15%`), `ETH +74.57%` (`Sharpe 2.04`), `BNB +32.04%` (`Sharpe 1.38`, `DD -18.22%`), `BTC +33.29%` (`Sharpe 1.46`, `DD -15.66%` vs `+19.35% / 0.89` de `L10`).
- **14.6 Estresse Finalistas 30–50 Sementes (`phase_14_6_stress_finalists.json`):**
  - `Fees 1.5x + M2T 30%` (50s): `G1_DynCap8 +66.20%` (`100%`) > `G0_L10 +54.31%` (`100%`) > `G3 +48.92%` (`100%`).
  - `Fees 2x + Fill 75% + Slip 3x` (50s): `G1_DynCap8 +31.65%` (`100%`, pior `+9.35%`) > `G3 +16.92%` (`98.0%`) ≈ `G0_L10 +16.82%` (`100%`, pior `+2.74%`).
  - `FillProb 50%` (30s): `G1_DynCap8 +15.18%` (`93.3%`) > `G3 +6.74%` (`86.7%`) > `G0_L10 +3.17%` (`60.0%`).
  - `AdverseCorr 0.5 + Fill 75% + Fees 1.5x` (30s — seleção adversa correlacionada): `G1_DynCap8 -12.66%` (`3.3%`) vs `G3 -23.52%` (`0%`) vs `G0_L10 -35.36%` (`0%`).
- **14.7 Auditoria de Cauda no Drain (`phase_14_7_drain_risk.json`):**
  - `DynCap8_D0` (`DR0`) obteve a maior distância média à liquidação (`43.05%` vs `40.13%` de `L10`) e menor perda MTM acumulada em drain (`-$63.02` vs `-$96.21`), com cauda `p95 = 270.4` velas (`max = 1.559`); `DynCap8_Fixed8` limitou `max = 735` velas (`p95 = 251.2`).

## Fase 15 (Calibração WS L2, Paridade de Risco/Post-Only, Seleção Adversa & Consolidação `v2.5.0` / `v15.0.0`)
- **15.1 Calibração L2 & Captura 60s (`phase_15_1_ws_integrity.json`):**
  - Confirmado ao vivo que `match` usa sequência global do *matching engine* (`diffs: [2176, 1, 1391]`) e `level2` usa sequência `+1` contígua. A correção com `asyncio.create_task` + buffer `_l2_pending_buf` eliminou ressincronizações espúrias: em `62.3s`, `l2_real_gaps_total = 0`, `initial_snapshots_total = 1`, `l2_resyncs_total = 1`, `book_consistent = True` (`121` bids / `111` asks, `9` trades, `0` duplicados/OOO/drops).
- **15.2 Paridade de Risco e Modos `post_only_init` em SOL 24m `$100 @ 3x` (`phase_15_2_parity_report.json`):**
  - `GE_ADAPTIVE_DynCap8`: `unconstrained_original` `+113.03%` (`DD -24.92%`, `Sharpe 1.38`) -> `risk_enforced_original` `+112.41%` (`eff_lev_max 2.601`, `cb_tripped=False`) -> **`risk_enforced_strict_post_only` `+109.12%` (`DD -24.92%`, `Sharpe 1.34`, `PF 1.425`, `cb_tripped=False`)** -> `risk_enforced_no_init_inv` `+106.86%` (`cb_tripped=False`). Apenas `passive_reprice` falhou (`-18.72%`, `cb_tripped=True`).
  - Demais perfis sob `risk_enforced_strict_post_only` dispararam permanentemente o CB de `25%`: `GE_STANDARD_L10` (`-18.58%`, `DD -25.21%`), `GE_STANDARD_FIXED8` (`-16.79%`, `DD -25.12%`) e `GE_DIRECTIONAL_D2_L10` (`+25.97%`, `cb_tripped=True`).
- **15.3–15.4 Guardas de Seleção Adversa `AS0..AS4` em SOL 24m + 30 Sementes (`phase_15_3_4_5_adverse_and_validation.json`):**
  - Em `GE_ADAPTIVE_DynCap8` (`risk_enforced_strict_post_only`):
    - `AS0_baseline`: normal `+109.12%` (`DD -24.92%`, `Sharpe 1.34`), estresse extremo `-21.01%` (`16.7%`), `AdverseCorr_0.5` `-20.54%` (`0%`).
    - `AS1_inventory_guard`: normal **`+109.97%`** (**`DD -23.44%`**, **`Sharpe 1.39`**, `PF 1.442`), estresse `-20.84%` (`26.7%`), `AdverseCorr_0.5` `-19.05%` (`0%`).
    - `AS2_fill_imbalance_guard`: **`-17.19%`** normal (`57.130` bloqueios) -> **REJEITADA**.
    - `AS3_adverse_markout_guard`: **`-3.46%`** normal (`60.071` bloqueios, apenas `13` ciclos) -> **REJEITADA**.
    - `AS4_adaptive_spacing`: normal `+95.46%` (**`DD -18.77%`**, `Sharpe 1.37`), estresse extremo **`+29.00%` (`93.3%` prof!)**, `AdverseCorr_0.5` `-21.84%` (`0%`).
  - Conclusão KISS/YAGNI: nenhuma guarda simples supera `AS0` de forma universal em `AdverseCorr_0.5`; `AS0` permanece padrão com telemetria causal `1m/5m/15m/60m` + MAE/MFE ativa.
- **15.5 Revalidação Cross-Asset 12m `$500 @ 3x` com Paridade Real (`enforce_risk_limits=True, strict_post_only`):**
  - `SOL`: **`DynCap8 +75.01% (DD -20.14%, Sh 2.04, cb=False)`** vs `L10 -0.39% (cb=True)`, `Fixed8 -3.99% (cb=True)`, `D2_L10 +5.33% (cb=True)`.
  - `ETH`: `L10 +76.12% (Sh 1.96)`, `Fixed8 +74.95% (Sh 1.92)`, `DynCap8 +69.95% (DD -23.48%, Sh 1.95)`, `D2_L10 +28.84% (Sh 0.91)` (todos `cb=False`).
  - `BNB`: `L10 +41.00% (Sh 1.50)`, `DynCap8 +31.45% (DD -18.16%, Sh 1.37)`, `Fixed8 +27.92% (Sh 1.08)`, `D2_L10 -12.31% (cb=True)`.
  - `BTC`: **`DynCap8 +33.37% (DD -15.65%, Sh 1.47)`** vs `L10 +21.23% (Sh 0.98)`, `Fixed8 +15.14% (Sh 0.76)`, `D2_L10 -0.67% (DD -17.55%, Sh 0.0, cb=False)`.

## Fork Shadow H V1.10 (`shadow_h_v1_10` / `v1.10.0-live`) — Correcoes Operacionais e Risco
- **Baseline Preservada (Inalterada):** `shadow_h_l10_fixed8` (`tools/grid_live_runner.py`, `v1.0.0-live`) mantida intacta para comparacao e rollback (em execucao ao vivo na KuCoin Futures em `oracle-vm`, `SOL/USDT:USDT`).
- **Novo Fork (`tools/grid_live_runner_v1_10.py`, `V1.10` / `1.10.0-live`):**
  - Deduplicacao de `postOnly` entry skips (evita repeticao de eventos `post_only_skipped` a cada 30s — 10.755 ocorrencias na v1.0.0 em 7,5 dias).
  - Recuperacao passiva de Take Profit (`out_*`) que cruzou o BBO (`tp_reprice_count`, `postOnly + reduceOnly` no `best_bid`/`best_ask`) em vez de deixar slot lucrativo sem ordem de saida.
  - Paridade exata de `ATR(14)` Wilder (`engine._calc_atr`) no lugar de SMA, janela `4h` de 60 dias, limites dinamicos `limits.amount.min`/`cost.min` por par e guarda completa de risco (`max_exposure <= 3.0x`, `max_margin_util <= 85%`, `min_liq_dist >= 15%`).
  - Contabilidade de `realized_pnl_usdt`, `fees_paid_usdt`, `unrealized_pnl_usdt`, limpeza de `ccxt.OrderNotFound` e deteccao de drift contra `fetch_positions`, com modos `fixed` e `dyncap8`.
  - Validacao multi-par <= 90 dias concluida no Kaggle (`wallaceghiraldelli/shadow-h-v1-10-multipair-90d`, 12 pares KuCoin Futures `2026-09-28 -> 2026-12-27`, `89.78d`): em `$33.07`, `V1.10 Fixed` obteve `6/8` lucrativos (`+10.47%` media, `DD -17.79%`) e `V1.10 DynCap8` habilitou `11/12` pares (`8/11` lucrativos, `SOL +9.31%`, `ETH +8.20%`, `BNB +8.53%`); em `$100.00`, `V1.10 Fixed` fechou `9/11` lucrativos (`+9.62%` media, `NEAR +78.61%`, `SOL +16.81%`, `SUI +12.86%`, `ETH +8.86%`, `BNB +7.56%`), com reducao >97% nos skips repetidos (`16.009 -> 413`). Ver `research/quant_lab/reports/shadow-h-v1-10-multipair-90d-20261227.md`.
