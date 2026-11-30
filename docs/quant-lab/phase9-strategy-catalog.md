# Catálogo Consolidado de Estratégias & Portfólio Experimental (Somente Leitura)

## Camadas Operacionais Separadas
- `PAPER_TRADING_LIVE`: Grid Expert (`GE_DYNAMIC_CAP8`, SOL/USDT:USDT, Oracle VM `grid-paper-runner.service`).
- `PROSPECTIVE_OBSERVATION`: 15 coortes TSMOM (`TSM-A`, `TSM-B`, `TSM-C` + exposições `1.0x/0.5x/0.25x` + 6 controles).
- `BACKTEST_HISTORICAL`: Validação Dev+Val (<= `2025-05-29`) em NautilusTrader nativo e VectorBT.

## Candidatas Preservadas e Estratégias Arquivadas

| ID / Família | Ativo / Mercado | Config / Hash | Status |
|---|---|---|---|
| `GRID_EXPERT` | `SOL/USDT:USDT` | `GE_DYNAMIC_CAP8` (v15.0.0, 11 Shadows) | `LIVE_PAPER_ORACLE_VM` |
| `TSM-A` | `SOL` Spot `1d` | `TSM01_CLASSIC L=30` (`246074d1fdd93670`) | `FROZEN_PROSPECTIVE_PENDING` |
| `TSM-B` | `BTC` Spot `1d` | `TSM01_CLASSIC L=365` (`a17e135e4f334065`) | `FROZEN_PROSPECTIVE_PENDING` |
| `TSM-C` | `SOL` Perp `1d` | `TSM03_VOL_SCALING L=30 Vol10%` (`654e280fa939d4e3`) | `FROZEN_PROSPECTIVE_PENDING` |
| `Q05_FUNDING_CARRY` | ETH/SOL/BTC | `CARRY_MA21_THR1.0bps` | `ARCHIVED_ECONOMICALLY_UNATTRACTIVE` |
| `Apex Dinamics / Fimathe` | SOL/BTC | Arquivadas pré-Fase 5 | `ARCHIVED` |
| `Q08_A_TRADE_FLOW` | BTC/ETH/SOL | 210 + 17 confirmatórias E0–E4 | `CLOSE_Q08_A_NO_ECONOMIC_EDGE` |
| `Q08_B_ORDER_BOOK_L2` | BTC/ETH/SOL | Coletor L2 validado (~2.2 GB/d) | `DATA_INSUFFICIENT` |
| `Q09_DERIVATIVES_POSITIONING` | BTC/ETH/SOL/BNB | 264 ativas + 24 Q09-09 | `EDGE_NOT_DEMONSTRATED` |
| `Q10_BROAD_UNIVERSE_MOMENTUM` | 76 Spot 1d | 66 ativas (`N=15,30,50`, `W/M`) | `EDGE_NOT_DEMONSTRATED` |

## Portfólio Experimental Teórico (Modo Somente Leitura — NÃO APROVADO)

- **Classificação:** `THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE` (`real_capital_authorized=False`)
- **Correlação diária histórica Dev+Val SOL vs BTC:** `0.7335`
- **Alerta de Concentração:** Grid Expert, TSM-A, and TSM-C all trade SOL (SOL-BTC Dev+Val daily corr=0.7335); BTC (TSM-B) provides primary cross-asset diversification, but combinations remain inconclusive pending prospective validation.

| Combinação Pré-Registrada | Pesos | Concentração SOL | Diversificação BTC | Status |
|---|---|---:|---:|---|
| `PORT_THEOR_A_GRID_TSMB` | `{'GRID_EXPERT_SOL': 0.7, 'TSM-B_BTC': 0.3}` | 70% | 30% | `THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE` |
| `PORT_THEOR_B_GRID_TSM_BAL` | `{'GRID_EXPERT_SOL': 0.6, 'TSM-B_BTC': 0.2, 'TSM-A_SOL': 0.1, 'TSM-C_SOL': 0.1}` | 80% | 20% | `THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE` |
| `PORT_THEOR_C_TSM_TRIO` | `{'TSM-B_BTC': 0.4, 'TSM-A_SOL': 0.3, 'TSM-C_SOL': 0.3}` | 60% | 40% | `THEORETICAL_READ_ONLY_UNAPPROVED_INCONCLUSIVE` |
