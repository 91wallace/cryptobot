# Log de Experimentos — Apex Dinamics (Fase 1, 24 Meses SOL 5m)

Resultados extraídos de [`phase_1_benchmarks_and_diagnostics.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/results/phase_1_benchmarks_and_diagnostics.json) (`210.240` candles, capital inicial `$1.000`, sem otimização de parâmetros):

| Benchmark | Retorno Líq. | Max DD | Sharpe | PF | Trades | Payoff | Taxas ($) | Funding ($) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0_buy_hold_spot_1x` | `-70.04%` | `-79.50%` | `-0.37` | — | — | — | — | — |
| `B1_breakout_market_p90_a0` | `-99.07%` | `-99.20%` | `-2.29` | `0.838` | `1683` | `1.369` | `811.55` | `+2.53` |
| `B2_structure_market_p90_a0` | `-94.39%` | `-95.89%` | `-1.55` | `0.883` | `1146` | `1.311` | `1088.15` | `-3.83` |
| `B3_ker_market_p90_a0` | `-92.03%` | `-94.24%` | `-1.38` | `0.882` | `1052` | `1.302` | `1083.54` | `-6.41` |
| `B4_retest_F0_pure_a0` | `-77.56%` | `-87.86%` | `-1.10` | `0.918` | `1189` | `0.389` | `1279.35` | `-6.60` |
| `B5_original_lite38_F0_main_hidden` | `-81.86%` | `-90.16%` | `-1.52` | `0.896` | `1252` | `0.263` | `1427.83` | `-6.09` |
| `B5_original_F1_penetration_postonly_a0` | `-79.52%` | `-88.48%` | `-1.21` | `0.913` | `1153` | `0.395` | `1236.88` | `-6.01` |
| `B5_original_F2_conservative_a0` | `-87.05%` | `-92.25%` | `-1.72` | `0.884` | `1076` | `0.396` | `1033.98` | `-5.38` |
| `B6_risk_corrected_A1_F1_pure` | **`-32.44%`** | **`-43.07%`** | `-1.23` | `0.890` | `1152` | `0.385` | `395.00` | `-1.67` |
| `B6_risk_corrected_A1_F1_main_hidden` | `-35.76%` | `-45.87%` | `-1.60` | `0.852` | `1212` | `0.255` | `416.45` | `-1.42` |
| `B6_risk_corrected_A1_F2_pure` | `-40.26%` | `-48.71%` | `-1.72` | `0.849` | `1076` | `0.380` | `362.38` | `-1.61` |
| `B6_risk_corrected_A1_F1_with_amp_max` | `-34.34%` | `-40.38%` | `-1.66` | `0.816` | `872` | `0.277` | `277.15` | `-0.84` |

## Principais Achados Diagnósticos
1. **Seleção Adversa Severa no `LIMIT_RETESTE` (`B6_F1`):** ordens preenchidas (`70.12%`, `n=1.152`) retornaram para dentro do canal em `93.84%` dos casos em 60m (`sustained=47.31%`, markout negativo em `5m: -0.0096%`, `15m: -0.0058%`, `60m: -0.0046%`), enquanto ordens não preenchidas (`n=491`) sustentaram rompimento em `76.58%` (`avg_fav_60m = +1.4106%` vs `+0.6174%`).
2. **Assimetria Direcional LONG vs SHORT:** em `B6_F1`, `LONG` acumulou `-$379.10` (`614` trades, `PF 0.778`), enquanto `SHORT` registrou `+$54.71` (`538` trades, `win rate 72.30%`, `PF 1.044`).
3. **Impacto da Regra Oculta `P90_main_hidden_prot`:** reduziu o payoff (`0.385 -> 0.255`) e piorou retorno (`-32.44% -> -35.76%` em `A1`; `-77.56% -> -81.86%` em `A0`) por encerramentos prematuros no BE `+0.1%` / trail `0.5%`.
