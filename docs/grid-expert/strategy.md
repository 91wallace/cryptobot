# Grid Expert — Especificações Congeladas (Fase 15, `v2.5.0` / `v15.0.0`)

## 4 Perfis Consolidados Sobre Motor Único (`tools/grid_paper_runner.py`)

| Perfil (`--profile`) | Shadow Principal | Candidata | Hash (`config_hash`) | Papel na Fase 15 |
|---|---|---|---|---|
| `ADAPTIVE` | `F` (`shadow_f_dyn_cap8`) | `GE_DYNAMIC_CAP8` | `2809c7397597fb52` | **Líder quantitativo e único candidato robusto sob limites de risco + post-only** |
| `STANDARD` | `B2` (`shadow_b2_l10`) | `GE_CONSOLIDATED_L10` | `acea7854031fdd49` | Baseline congelado preservado (dispara CB 25% sob paridade de risco em SOL) |
| `STANDARD_FIXED` | `H` (`shadow_h_l10_fixed8`) | `GE_L10_FIXED8` | `6d0cf312b488870c` | Variante fixa defensiva de cooldown (`8` velas) |
| `DIRECTIONAL` | `E2` (`shadow_e2_d2_l10`) | `GE_DIRECTIONAL_D2_L10` | `3ccac3145345227b` | Variante direcional (`D2`: 2 velas / `0.10%` inclinação) |

## Regras Compartilhadas Obrigatórias (`v2.5.0` / `v15.0.0`)

- **Limites de Risco e Exposição (`enforce_risk_limits=True`):** alavancagem `3.0x`, utilização de margem `<= 85%`, distância mínima à liquidação `>= 15%`, circuit breaker de drawdown `25%` (`cb_tripped`). No paper runner, ordens limite pendentes compõem o teto de notional potencial antes da emissão.
- **Execução Passiva (`post_only_init="strict_post_only"`):** rejeita na inicialização apenas os níveis que cruzam o BBO, sem *repricing* agressivo (`passive_reprice` degradou resultados por concentrar exposição na borda).
- **Proteção contra Seleção Adversa:** `ADVERSE_GUARD=none` (`AS0`) mantido como padrão; `AS1` (`inventory_guard`) apresentou melhora marginal (`+109.97%`, `DD -23.44%`, `Sharpe 1.39`), `AS4` reduziu drawdown em estresse extremo com custo de retorno normal (`+95.46%`), e `AS2`/`AS3` foram **rejeitadas**.

## Evolução Principal da Candidata (`v14.0.0` -> `v15.0.0`)

- **`GE_DYNAMIC_CAP8`** (`G1_DynCap8`, Shadow `F` hash `2809c7397597fb52`): `6xATR`, `1.0x step`, `min_step=0.35%`, `dynamic_levels=True`, `dynamic_cap_levels=8`, `margin_reserve_pct=10%`, `min_econ_notional_usdt=15.0`, `Stop ATR 2.0`, cooldown progressivo `4`, `D0` (`EMA 200 4h`). **Novo líder quantitativo multiativo e sob estresse extremo.**
- **`GE_CONSOLIDATED_L10`** (`G0_L10`, Shadow `B2` hash `acea7854031fdd49`): `6xATR`, `1.0x step`, `min_step=0.35%`, `max_levels=10`, `Stop ATR 2.0`, cooldown progressivo `4`, `D0` (**baseline congelado preservado**).
- **`GE_DYNAMIC_CAP8_FIXED8`** (`G3`, Shadow `G` hash `f28a4e989461296c`): `DynCap8` com `cooldown_bars=8`, `progressive_cooldown=False` (variante defensiva de cauda no drain).
- **`GE_L10_FIXED8`** (`G2`, Shadow `H` hash `6d0cf312b488870c`): `L10` com `cooldown_bars=8`, `progressive_cooldown=False`.

## 11 Shadows Prospectivos Congelados (`backtests/grid_expert/configs/shadows_v14.json`)

| Shadow | Descrição | Seletor | `shadow_hash_sha256_16` | Coorte |
|---|---|---|---|---|
| `A` (`shadow_a_base`) | `GE_EMA_BASE` (`4ATR`, `L20`) | `D0` | `e172d2b1b3a630b8` | `v13.4.0+v14.0.0` |
| `B` (`shadow_b_l20`) | `GE_CONSOLIDATED_L20` (`6ATR`, `L20`, `ATR2`) | `D0` | `3d06022cf0d0094f` | `v13.4.0+v14.0.0` |
| `B2` (`shadow_b2_l10`) | `GE_CONSOLIDATED_L10` (`6ATR`, `L10`, `ATR2`) | `D0` | `acea7854031fdd49` | `v13.4.0+v14.0.0` |
| `C` (`shadow_c_ema_nogrid`) | `EMA_NoGrid_3X` (benchmark `3x`) | `D0` | `d4ac4cc4bf8cae33` | `v13.4.0+v14.0.0` |
| `D` (`shadow_d_dynamic`) | `GE_DYNAMIC` (`L20 dynamic`, reserva `10%`) | `D0` | `b098f87c712a37d1` | `v13.4.0+v14.0.0` |
| `E1` (`shadow_e1_d1_l10`) | `L10 + D1` (`4b / 0.05%`) | `D1` | `ebf7dd578db99a21` | `v13.4.0+v14.0.0` |
| `E2` (`shadow_e2_d2_l10`) | `L10 + D2` (`2b / 0.10%`) | `D2` | `3ccac3145345227b` | `v13.4.0+v14.0.0` |
| `E3` (`shadow_e3_d3_l10`) | `L10 + D3` (`4b / 0.10%`) | `D3` | `8f4e3ffa2217aa7d` | `v13.4.0+v14.0.0` |
| `F` (`shadow_f_dyn_cap8`) | `Dynamic Cap 8` (`10% res`, `Prog_4`) | `D0` | `2809c7397597fb52` | `v14.0.0` |
| `G` (`shadow_g_dyn_cap8_fixed8`) | `Dynamic Cap 8 + Fixed_8` | `D0` | `f28a4e989461296c` | `v14.0.0` |
| `H` (`shadow_h_l10_fixed8`) | `L10 + Fixed_8` | `D0` | `6d0cf312b488870c` | `v14.0.0` |
