# Log de Experimentos — Apex Dinamics (Fase 2, Primeiros 70% SOL 5m)

Total de experimentos estruturados na Fase 2: **`48`** (Etapas B–F em `Dev 50%`) + Event Study (`70%`) + Validação OOS (`Val 20%`, 4 janelas Walk-Forward e 27 execuções de estresse em `70%`).

## Etapa A — Event Study Causal (`1.935` sinais Fimathe `KER on`, `Dev+Val 70%`)
Fonte: [`phase_2_event_study.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/results/phase_2_event_study.json).

- **Fimathe (`n=1.935`, `1.052 LONG / 883 SHORT`):** retorno bruto médio `5m: -0.0046%`, `15m: +0.0016%`, `60m: -0.0212%`, `120m: +0.0062%`, `240m: +0.0184%` (IC 95% bootstrap cruzando zero em **todos** os horizontes: `60m [-0.0608%, +0.0185%]`, `240m [-0.0671%, +0.1037%]`).
- **Líquido após custos taker (`-0.14%` RT):** negativo em **100%** dos horizontes (`-0.1216%` a `-0.1612%`, `p_mean_gt_0 = 0.000`). Retorno ao nível rompido em 60m = `83.77%` (`91.01%` em 240m).
- **Controles:** `random_control` obteve `+0.0676%` bruto em 240m (continuidade `50.28%` vs `49.10%` Fimathe); `donchian20_control` (`n=10.798`) obteve `-0.0117%` em 240m. **Conclusão: sem informação direcional incremental estatisticamente significativa.**

## Etapas B–F — Seleção em `Dev (50%)` com `A1_RISK_CORRECTED`
Fonte: [`phase_2_staged_research.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/results/phase_2_staged_research.json).

- **Entradas (`E0..E5` sob saída `X2 2R`):** `E0_limit_retest` (`-41.96%`, `expR -0.085`, `fill 72.3%`), `E1_market` (`-76.32%`, `expR -0.214`), `E2_confirmed` (`-49.14%`, `expR -0.131`), `E3_shallow_25` (`-49.33%`, `expR -0.095`), `E4_reclaim` (`-44.23%`, `expR -0.144`), `E5_hybrid` (`-55.84%`, `expR -0.128`). Em igual origem `t`, `E0` manteve seleção adversa (`sustained 60m`: preenchidos `45.47%` vs não preenchidos `77.86%`, markout `60m: -0.0151%`), revertida em `E2` (`+0.0330%`) e `E4` (`+0.0073%`), porém sem compensar taxas taker e R mais largo.
- **Saídas (`X0..X7` com `E0` em `Dev`):** única saída positiva em `Dev` foi **`X6_chan_proj_last`** (`+41.46%`, `PF 1.071`, `payoff 4.353`, `expR +0.087`, `537` trades). Todas as demais (`X0..X5`, `X7`) ficaram negativas (`-6.78%` em `X3_atr3.0_1.5R` a `-69.15%` em `X3_atr1.5_2R`).
- **Macro & Qualidade (`M0..M4` + `Q0..Q5` em `Dev`):** `M3_ema200_4h_slope` (`+27.23%`, `PF 1.09`, `expR +0.099`, `DD -20.45%`) + **`Q4_economic_channel`** alcançou **`+73.31%` (`DD -17.31%`, `PF 1.421`, `payoff 4.572`, `expR +0.3505`, `194` trades)** em `Dev`.

## Etapa G — Colapso Out-of-Sample em `Val (20%)`, Walk-Forward & Estresse
Fonte: [`phase_2_validation_and_stress.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/results/phase_2_validation_and_stress.json).

- **`Val (20%, 2025-11-28 .. 2026-04-23)`:**
  - `CAND_PRIMARY`: **`-15.94%`** (`DD -21.80%`, `Sharpe -2.325`, `PF 0.596`, `expR -0.4275`, `WR 10.87%`, `46` trades — `LONG PF 0.505`, `SHORT PF 0.617`).
  - `CAND_STAGE_D_NO_MACRO`: **`-33.65%`** (`PF 0.760`, `expR -0.2329`, `184` trades).
  - `CAND_ALT_E`: **`-18.26%`** (`PF 0.736`, `expR -0.2582`, `83` trades).
  - `BASE_A1_LITE38`: **`-11.74%`** (`PF 0.798`, `expR -0.0595`, `204` trades).
- **Walk-Forward (4 janelas em `70%`):** `CAND_PRIMARY` perdeu em **2 de 4 janelas** (W1 `-12.45%`, W2 `+6.59%`, W3 `+12.63%`, W4 `-16.60%` / `PF 0.541`).
- **Estresse em `70%` (`CAND_PRIMARY`):** baseline `+26.51% (PF 1.103)` -> `fees 2.0x` **`-7.73% (PF 0.964)`**, `adverse_sel 0.5` **`-13.12% (PF 0.933)`**.
