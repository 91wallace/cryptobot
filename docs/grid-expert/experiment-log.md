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
