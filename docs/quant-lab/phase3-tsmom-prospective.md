# Fase 3 — Frente A: TSMOM Prospective Tracker & Complementaridade com Grid Expert

- **Freeze Verificável UTC (`a09fb82`):** `2026-11-29T13:27:27+00:00`
- **Primeiro Candle 1D UTC Elegível:** `2026-12-01T00:00:00+00:00`
- **Coortes & Controles Registrados:** `15` (capital independente de `1.000 USDT` cada)
- **Observações Prospectivas em Tempo Real:** `0` (Reconstruções: `0`)
- **Integridade da Cadeia SHA-256 & Manifesto:** Lock=`True`, ChainValid=`True`

## 1. Coortes Pré-Registradas (1.000 USDT independentes)

| Cohort ID | Papel | Hash | Obs | Equity$ | Net% | Sinal Atual |
| --- | --- | --- | --- | --- | --- | --- |
| TSM-A_E1_00 | PRIMARY_HYPOTHESIS | f7423ac6d48f7125 | 0 | 1000.0 | 0.0 | 0.0 |
| TSM-A_E0_50 | SECONDARY_RISK_CHARACTERIZATION | 08529518c7bbe495 | 0 | 1000.0 | 0.0 | 0.0 |
| TSM-A_E0_25 | SECONDARY_RISK_CHARACTERIZATION | 89d4e9abfd350bae | 0 | 1000.0 | 0.0 | 0.0 |
| TSM-B_E1_00 | PRIMARY_HYPOTHESIS | f6a8e755025101c5 | 0 | 1000.0 | 0.0 | 0.0 |
| TSM-B_E0_50 | SECONDARY_RISK_CHARACTERIZATION | d1f636977a660d36 | 0 | 1000.0 | 0.0 | 0.0 |
| TSM-B_E0_25 | SECONDARY_RISK_CHARACTERIZATION | 082078c86f52eabe | 0 | 1000.0 | 0.0 | 0.0 |
| TSM-C_E1_00 | PRIMARY_HYPOTHESIS | 30f7ee7489c6447a | 0 | 1000.0 | 0.0 | 0.0 |
| TSM-C_E0_50 | SECONDARY_RISK_CHARACTERIZATION | 8a5fa0e661e06138 | 0 | 1000.0 | 0.0 | 0.0 |
| TSM-C_E0_25 | SECONDARY_RISK_CHARACTERIZATION | 39ec4b759c8e49f3 | 0 | 1000.0 | 0.0 | 0.0 |
| CTRL_BH_SOL | PROSPECTIVE_CONTROL | 148bc0ab231e223c | 0 | 1000.0 | 0.0 | 0.0 |
| CTRL_BH_BTC | PROSPECTIVE_CONTROL | 336d927d7fb7aae8 | 0 | 1000.0 | 0.0 | 0.0 |
| CTRL_CASH | PROSPECTIVE_CONTROL | c920bfb175cb68c1 | 0 | 1000.0 | 0.0 | 0.0 |
| CTRL_EXP_MATCHED_BH_SOL | PROSPECTIVE_CONTROL | 9380f467d80ecbbc | 0 | 1000.0 | 0.0 | 0.0 |
| CTRL_EMA50_SOL | PROSPECTIVE_CONTROL | 65662dbee7232cfc | 0 | 1000.0 | 0.0 | 0.0 |
| CTRL_EMA200_BTC | PROSPECTIVE_CONTROL | d884498f63ecb49b | 0 | 1000.0 | 0.0 | 0.0 |

## 2. Complementaridade Histórica & Risco de Concentração com Grid Expert (`GE_DYNAMIC_CAP8`)

- **Janela Alinhada (somente leitura):** `2024-11-01..2025-05-29` (`210` dias)
- **Correlação `TSM-A` vs `TSM-C` (ambas em SOL):** `0.6832`
- **Alerta de Concentração:** TSM-A (SOL Spot) and TSM-C (SOL Perp) both trade SOL and correlate with each other (r=0.6832); combining GE_DYNAMIC_CAP8 (SOL) + TSM-A + TSM-C yields 100% single-asset SOL exposure.

| Combinação 50/50 | Dias | Concentração SOL% | Sharpe Consol. | MaxDD Consol.% | CVaR95% |
| --- | --- | --- | --- | --- | --- |
| 50% GE_DYNAMIC_CAP8 + 50% TSM-A | 210 | 100.0 | 0.9445 | -15.8791 | -3.7712 |
| 50% GE_DYNAMIC_CAP8 + 50% TSM-B | 210 | 50.0 | 1.3197 | -14.5281 | -3.4516 |
| 50% GE_DYNAMIC_CAP8 + 50% TSM-C | 210 | 100.0 | 0.3583 | -9.1721 | -1.9722 |
