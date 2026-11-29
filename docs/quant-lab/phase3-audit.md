# Fase 3 — Auditoria Final da Fase 2 & Independência Real de Motores

- **Baseline:** `a09fb82`
- **Correção de Timestamp Prospectivo:** `2026-11-29T00:00:00+00:00` -> **`2026-11-29T13:27:27+00:00`**
  - *Motivo:* Exact git commit timestamp of Phase 2 freeze (a09fb82) is 2026-11-29T10:27:27-03:00 = 2026-11-29T13:27:27+00:00. First eligible closed 1D UTC candle is >= 2026-11-30T00:00:00+00:00.

## 1. Independência Real: NautilusTrader Nativo (Rust/Cython) vs ExecLF vs ExecQuant vs VectorBT

| Candidata | P2 Shadow NT% | Native Rust NT% | ExecLF% | ExecQuant% | QuantResid% | VectorBT% | Fills NT | Corr(Exec,NativeNT) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM-A | 897.7073 | 591.5583 | 897.7073 | 897.4572 | 0.2501 | 895.9048 | 300 | 0.907136 |
| TSM-B | 307.0242 | 301.3235 | 307.0242 | 302.5727 | 4.4515 | 306.6562 | 118 | 0.998357 |
| TSM-C | 51.7925 | 42.6923 | 51.7925 | 49.5787 | 2.2138 | 56.8288 | 650 | 0.822651 |

> **Diagnóstico de Independência:** A diferença de `0.0%` na Fase 2 decorreu do ledger Python interno dentro de `_ReconciledTSMOMStrategy`. Lendo exclusivamente o `Account` + `Portfolio` nativo do NautilusTrader, as diferenças observadas vêm de `bar_execution=True` preencher no fechamento vs `open[t+1]`, arredondamento nativo de lotes e ausência de funding 8h no `BarData` (`TSM-C`).

## 2. Causa Raiz da Liquidação (-100%) do Carry Permanente em SOL

- **Margem Isolada:** `-100.0%` (liquidado em `2024-11-06 03:00:00+00:00`)
- **Margem Cruzada (Cross):** `-24.4134%` (MaxDD intradiário `-30.2473%`, liquidado=`False`)
- **Explicação:** Under isolated margin, the Perp Short wallet (initially 500 USDT) was liquidated at 2024-11-06 03:00:00+00:00 when SOL rallied >10x from its 2022/2023 lows to ~185 USDT while Spot wallet gains stayed locked in Spot (no automated Spot-to-Perp margin transfer occurred because permanent carry never returned to flat). Under cross-margin (shared Spot+Perp collateral), SOL Permanent Carry avoided liquidation (net=-24.4134%, intraday MaxDD=-30.2473%), though still suffered negative net PnL from prolonged negative funding & FTX-era basis shocks.
