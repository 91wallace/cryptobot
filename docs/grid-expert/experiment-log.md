# Log de Experimentos — Fases 12 e 13

## Fase 12 (Resumo Histórico)
- **12.1–12.2:** Reconciliação 12m (`+46.83%` vs `+46.82%`); `L10` (`+107.00%`, `Sharpe 1.23`, `PF 1.356`) superou `L20` (`+22.50%`) em eficiência de capital.
- **12.6:** `L10` obteve 100% das 30 sementes lucrativas sob estresse adverso combinado (`Fees 1.5x + M2T 30% = +54.27%`, `Fees 2x + Fill 75% + Slip 3x = +17.31%`).

## Fase 13 (Validação Prospectiva, Reconciliação, Smart Drain & Robustez)
- **13.1 Reconciliação & Causais (`SOLUSDT` 24m):**
  - Causa raiz de `+58.32%` vs `+107.00%` identificada: `compute_ema_direction_v2` aplicava `slope_pct >= 0.0` após entrada mesmo com `hysteresis_exit_dist_pct=None`. Após correção *stateless*, paridade = `72.960 / 72.960` barras (`+107.00%` exato).
  - Causal Benchmarks `24m`: `EMA_NoGrid_3X` (`-18.72%`, `DD -85.66%`), `EMA_Causal_3x_15pct` (`+24.26%`, `DD -23.96%`, `Sharpe 0.52`), `EMA_VolTarget_35pct` (`+37.38%`, `DD -29.47%`, `Sharpe 0.65`) vs `D0_L10` (`+107.00%`, `DD -29.86%`, `Sharpe 1.23`).
- **13.5 Smart Drain (`DR0`–`DR5` em 24m):**
  - Em `L10_D0`: `DR0_natural` (`+107.00%`, drain TP líquido `+$41.44`) superou todos os modos de corte forçado; `DR1_timeout_4h..24h` (`+47.23%` a `+91.64%`), `DR2_progressive` (`+49.30%`), `DR4_risk_3pct` (`+75.99%`, `DD -22.83%`, mas liquidação forçada de `-$130.10`), `DR5_hybrid` (`+56.73%`), `DR3_adaptive_tp` (`+71.45%`, reduz `avg_drain_bars` `94.1 -> 80.6`).
  - Em `D1_L10`: `DR1_timeout_8h_32b` (`+74.13%`, `Sharpe 1.05`) e `DR2_progressive` (`+70.96%`) superaram `DR0_natural` (`+57.99%`).
  - Em `D2_L10`: `DR0_natural` (`+161.06%`) superou `DR3_adaptive_tp` (`+105.05%`, `max_drain_bars 1861 -> 748`) e todos os cortes taker.
- **13.6 Robustez Direcional (`30` sementes & Cross-Asset `12m $500@3x`):**
  - `D0_L10`: **100% lucrativa** em todos os 4 estresses (`Fees 2x + Fill 75% + Slip 3x = +17.31%` mediana) e lucrativa nos 4 ativos (`SOL +52.84%`, `ETH +82.32%`, `BNB +43.93%`, `BTC +19.35%`).
  - `D1_L10` (*stateless*): reprovou no estresse extremo (`Fees 2x + Fill 75% + Slip 3x = -2.38%` mediana, `33.3%` lucrativa) e perdeu em `ETH (-2.60%)` e `BNB (-20.53%)`.
  - `D2_L10` (*stateless*): 100% lucrativa em SOL (`+46.21%` mediana no extremo), `SOL +77.78%`, `ETH +36.81%`, porém fraca em `BNB (+3.49%, Sharpe 0.20)` e `BTC (-0.42%)`.
- **13.7 Dynamic Grid Levels V2:** `Dyn_cap_8` (`+113.03%`, `DD -24.92%`, `Sharpe 1.38`; adverso 30s `+66.25%` mediana) superou `Dyn_original` (`+63.30%`; adverso `+26.18%`), `Dyn_cap_10` (`+97.86%`; adverso `+46.17%`) e `Dyn_cap_12` (`+83.96%`; adverso `+29.56%`).
- **13.8 Cooldown sob Custos Adversos (`Fees 1.5x + M2T 30%`, 30s):** `Fixed_8` manteve 100% de lucro nas 3 direções (`L10_D0 +75.19%` DD `-29.81%`; `D1_L10 +24.81%` DD `-27.22%`; `D2_L10 +83.20%`), enquanto `Fixed_0` colapsou em `D1_L10` (`-13.95%` mediana, `0.0%` lucrativas).
- **13.9 Reservas de Margem (`0%..20%`):** Em `L10_D0`, reservas `5%..15%` mantiveram Sharpe `1.26–1.28`, porém `20%` sofreu degrau severo de quantização (`+15.86%`). Em `D2_L10`, `20%` reduziu MaxDD de `-36.08%` para `-22.45%` mantendo `+123.01%` (`Sharpe 1.59`).
