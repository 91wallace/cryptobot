# Grid Expert — Especificações Congeladas (Fase 12, `v2.2.0`)

- **`GE_EMA_BASE`** (`4e17cda29bb5cfbb`): `4xATR`, `0.6x step`, `max_levels=20`, stop original, cooldown fixo 4.
- **`GE_CONSOLIDATED_L20`** (`309379bfaf313acd`): `6xATR`, `1.0x step`, `min_step=0.35%`, `max_levels=20`, `Stop ATR 2.0`, cooldown progressivo.
- **`GE_CONSOLIDATED_L10`** (`b0d69c0cab5693a4`): idêntica à `L20`, alterando exclusivamente `max_levels=10` (**candidata principal**).
- **`GE_DYNAMIC`** (`20d7f8f7ae82d08f`): `Dynamic Grid Levels` com `margin_reserve_pct=10%`, `min_econ_notional_usdt=15.0`, sem aumento automático de alavancagem.
