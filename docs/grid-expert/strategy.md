# Grid Expert — Especificações Congeladas (Fase 13, `v2.3.0`)

## Configurações Base e Direcionais (`v2.2.0` -> `v2.3.0`)

- **`GE_EMA_BASE`** (`4e17cda29bb5cfbb` em `v2.2.0` / Shadow `A` hash `e172d2b1b3a630b8`): `4xATR`, `0.6x step`, `max_levels=20`, stop original, cooldown fixo `4`, `D0` (`EMA 200 4h`, `0.30% dist`, `0.05% slope`, `2` velas).
- **`GE_CONSOLIDATED_L20`** (`309379bfaf313acd` em `v2.2.0` / Shadow `B` hash `3d06022cf0d0094f`): `6xATR`, `1.0x step`, `min_step=0.35%`, `max_levels=20`, `Stop ATR 2.0`, cooldown progressivo `4`, `D0`.
- **`GE_CONSOLIDATED_L10`** (`b0d69c0cab5693a4` em `v2.2.0` / Shadow `B2` hash `acea7854031fdd49`): idêntica à `L20`, alterando exclusivamente `max_levels=10` (**candidata principal** — aprovada em 100% dos cenários de estresse em SOL e lucrativa nos 4 ativos em 12m).
- **`GE_DYNAMIC`** (`20d7f8f7ae82d08f` em `v2.2.0` / Shadow `D` hash `b098f87c712a37d1`): `Dynamic Grid Levels` (`max_levels=20`, `margin_reserve_pct=10%`, `min_econ_notional_usdt=15.0`), `D0`.
- **Dynamic V2 (descoberta Fase 13.7):** `Dyn_cap_8` (`dynamic_cap_levels=8`) atingiu `+113.03%`, `Max DD -24.92%`, `Sharpe 1.38` e `+66.25%` sob estresse adverso (`Fees 1.5x + M2T 30%`).

## 8 Shadows Prospectivos Congelados (`backtests/grid_expert/configs/shadows_v13.json`)

| Shadow | Descrição | Seletor Direcional | `shadow_hash_sha256_16` |
|---|---|---|---|
| `A` (`shadow_a_base`) | `GE_EMA_BASE` (`4ATR`, `L20`) | `D0` (`2b / 0.05%`) | `e172d2b1b3a630b8` |
| `B` (`shadow_b_l20`) | `GE_CONSOLIDATED_L20` (`6ATR`, `L20`, `ATR2`) | `D0` (`2b / 0.05%`) | `3d06022cf0d0094f` |
| `B2` (`shadow_b2_l10`) | `GE_CONSOLIDATED_L10` (`6ATR`, `L10`, `ATR2`) | `D0` (`2b / 0.05%`) | `acea7854031fdd49` |
| `C` (`shadow_c_ema_nogrid`) | `EMA_NoGrid_3X` (benchmark direcional `3x`) | `D0` (`2b / 0.05%`) | `d4ac4cc4bf8cae33` |
| `D` (`shadow_d_dynamic`) | `GE_DYNAMIC` (`L20 dynamic`, reserva `10%`) | `D0` (`2b / 0.05%`) | `b098f87c712a37d1` |
| `E1` (`shadow_e1_d1_l10`) | `L10 + D1` (`confirm_bars=4`) | `D1` (`4b / 0.05%`) | `ebf7dd578db99a21` |
| `E2` (`shadow_e2_d2_l10`) | `L10 + D2` (`min_slope_pct=0.10%`) | `D2` (`2b / 0.10%`) | `3ccac3145345227b` |
| `E3` (`shadow_e3_d3_l10`) | `L10 + D3` (`4b / 0.10%`) | `D3` (`4b / 0.10%`) | `8f4e3ffa2217aa7d` |
