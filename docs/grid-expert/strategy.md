# Grid Expert — Especificação da Estratégia

- **Implementação:** `tools/grid_expert.py` + motor v2.0 `backtests/grid_expert/engine.py`.
- **Seletor Direcional:** `compute_ema_direction_series` (EMA 1h/4h, distância >= 0.30%, inclinação >= 0.05% em 3 velas, confirmação 2 velas fechadas).
- **Grade:** Faixa `4x ATR(14)`, passo `0.6x ATR(14)` (mínimo econômico ajustado por taxas), até 20 níveis, `3x` alavancagem.
- **Transição:** Drenagem controlada sem novas entradas até zerar slots ou atingir stop.
