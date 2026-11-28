# Log de Experimentos — Fase 12

- **12.1 Reconciliação 12m:** `Q5-Q8` (`2025-11-28 11:30` -> `2026-11-28 11:30`, `35.041` velas) = `+46.83%` vs rolling 365d (`12:00` -> `12:00`) = `+46.82%`.
- **12.2 Eficiência de Capital (`24m`):** `L10` (`+107.00%`, `Sharpe 1.23`, `PF 1.356`, `0` ordens rejeitadas por lote, `QuantLoss 14.88%`, `AvgCycPnL +$0.2648`) superou `L20` (`+22.50%`, `Sharpe 0.50`, `3.017` rejeições por lote, `QuantLoss 18.64%`, `AvgCycPnL +$0.0908`) e `EMA_EqNotional_L10` (`+20.11%`, `Sharpe 0.54`).
- **12.3–12.4 Dynamic & Reservas:** Reserva `5%` (`+42.70%`) e `20%` (`+38.94%`, `DD -26.82%`) superaram `0%` (`+23.54%`) em DEV+VAL; `Dynamic_24m` retornou `+63.30%` (`Sharpe 0.91`), viabilizando `BTC` a partir de `$250 @ 3x` (`+27.53%`).
- **12.5 Direcional (`D0–D4`):** `D1 (4 velas, 0.05%) + L10` ficou positivo em **Q3 (`+2.80%`) e Q6 (`+2.48%`)** e em `24m (+93.05%, DD -21.39%, Sharpe 1.24)`; `D2 (2 velas, 0.10%) + L10` atingiu `+156.51%` (`Sharpe 1.62`).
- **12.6 Stress 30 Seeds (`L10`):** `Fees 1.5x = +86.49%`, `Fees 2.0x = +67.18%`, `M2T 30% = +86.28%`, `Fill 75% = +46.01%`, `Fees 1.5x + M2T 30% = +54.27%`, `Fees 2x + Fill 75% + Slip 3x = +17.31%` (**100% das 30 sementes lucrativas**).
- **12.7 Filtro Econômico:** `0` ordens rejeitadas (redundante com `min_step_pct=0.35%`).
- **12.8 Cooldown:** `Fixed 8` (`+140.94%`, `DD -27.77%`, `Sharpe 1.49`) e `Fixed 0` (`+155.48%`, `Sharpe 1.52`) superaram `ProgCooldown` (`+107.00%`).
