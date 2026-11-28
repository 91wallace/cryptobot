# Log de Experimentos — Fase 11 (`GE_V2_CONSOLIDATED`)

- **11.1 Solvência:** Corrigido `B02_LONG_3X` em 60d de `-294.27%` para `-100.00%` (`liquidations=1`, `bankrupt=True`).
- **11.2–11.3 Integral & Risco Equivalente (24m SOL):** `GE_V2_CONSOLIDATED` `+22.83%` (`DD -25.34%`, `Sharpe 0.51`, `PF 1.171`) vs `EMA_EqNotional` `+9.51%` (`DD -8.97%`, `Sharpe 0.50`) vs `EMA_VolTarget_35%` `+37.38%` (`DD -29.47%`, `Sharpe 0.65`). Em `12m`: `+48.26%` (`DD -22.49%`, `Sharpe 1.52`, `PF 1.432`).
- **11.4 Stress Test (24m):** Break-even de taxas em `~1.70x` (`1.5x = +12.05%`, `1.75x = -1.25%`); Maker->Taker `30%` positivo (`+9.83%`, `50% = -5.03%`); FillProb `90%` positivo (`+7.81%`, `75% = -18.46%`); Slippage `10x` positivo (`+20.01%`); combinados com `Fees 1.5x + M2T 30%` negativos (`-17.60%`).
- **11.5 Cross-Asset (12m, `$250 @ 3x`):** `SOL +57.01%`, `ETH +72.80%`, `BNB +38.56%`; `BTC` inviável abaixo de `$300 @ 3x` (`$500 @ 3x = +33.43%`, Sharpe `1.46`).
- **11.6 Lateralização (DEV Q1–Q4):** Baseline `GE_V2_CONSOLIDATED` `-13.55%` em DEV; `D_Confirm_4bars` (`+92.79%`, Sharpe `1.89`) e `B_Slope_0.100pct` (`+60.93%`, Sharpe `1.51`) reduziram perdas em Q1/Q3.
- **11.7 Ablação (24m):** `Abl_5b_CONSOLIDATED_MaxLevels10` atingiu `+106.82%` (`DD -29.86%`, `Sharpe 1.23`, `PF 1.355`) vs `+22.83%` com `max_levels=20`.
- **11.8 Paper Trading:** Shadows A/B/C operacionais em `tools/grid_paper_runner.py` (`data/grid_paper_shadows_state.json`).
- **11.9 Classificação:** `PAPER_TRADING_CANDIDATE` (com `max_levels=10` como próxima evolução candidata a validação independente).
