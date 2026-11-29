# Fase 2 — Auditoria do Checkpoint `437d402` & Sincronização de Dados

- **Baseline Auditada:** `437d402`
- **Experimentos Preservados da Fase 1:** `346` (Event Studies TSMOM: `456`)

## 1. Reconciliação FDR (Funding Rate Carry `CARRY_MA21_THR1.0bps`)

| Ativo | Exp ID | Fase 1 Net% | Sharpe | qFDR Família | qFDR Global | Passa Global (<=0.10) | Papel na Fase 2 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | 3ee068f60e61601f | 3.6365 | 3.0675 | 0.013005 | 0.05491 | True | PRIMARY_CONFIRMATION_CANDIDATE |
| SOL | 0d4edf13e027104c | 4.2108 | 2.8106 | 0.014824 | 0.078668 | True | PRIMARY_CONFIRMATION_CANDIDATE |
| BTC | 3c0653a7eb0c7065 | 2.9864 | 2.5815 | 0.024831 | 0.133438 | False | EXPLORATORY_SECONDARY |

## 2. Auditoria de 12 Dimensões

| Dimensão | Status | Detalhe |
| --- | --- | --- |
| signal_causality | PASS | TSMOM uses closed close[t]/close[t-L] -> open[t+1]; Q05 Phase 1 used shift(1) on 8h funding, audited in Phase 2 at 1h granularity. |
| temporal_data_availability | PASS_WITH_PROXY_NOTE | 36 immutable datasets; Spot=binance, Perp=binanceusdm proxy calibrated with KuCoin contract specs. |
| instrument_calendars | PASS | 24/7 UTC crypto calendar (365d/yr), 0 gaps on binanceusdm Perp and 1d/4h Spot. |
| cost_modeling | PASS_IN_Q01_NEEDS_BASIS_IN_Q05 | Q01 models fees+slippage+funding+liquidation; Q05 Phase 1 omitted simultaneous Spot/Perp basis MtM and borrow/margin costs (addressed in Phase 2 A3/A4). |
| sizing_and_quantization | PASS | KuCoin lot_size/contract_size enforced in ExecSim; Q05 multi-capital min-lot feasibility tested in Phase 2 A5. |
| funding_modeling | AUDIT_UPGRADE_REQUIRED | Q01 Perp applies 8h funding; Q05 Phase 1 modeled funding at 8h steps without 1h intraday basis/margin MtM (addressed in Phase 2). |
| compounding_and_exposure | PASS | ExecSim compounds on equity; Q05 Phase 1 used 0.5x per leg (non-duplicated 50/50 capital), explicitly audited in ledger A3. |
| annualization | PASS | Full-calendar 365-day daily returns (idle days = 0.0%) used for Sharpe/Sortino/CAGR. |
| temporal_dependence | PASS | Newey-West HAC, N_eff, and Politis-Romano stationary block bootstrap applied. |
| fdr_family_vs_global | RECONCILED | ETH & SOL Funding Carry pass global FDR <= 0.10; BTC passes family FDR (0.0248) but fails global FDR (0.1334) -> EXPLORATORY_SECONDARY; TSM-A/B/C remain INCONCLUSIVE (q_fam=0.256..0.401). |
| engine_equivalence | DISCREPANCY_EXPLAINED_AND_FIX_SCHEDULED | Three root causes identified in Phase 1 Nautilus adapter (0.95x vs 1.0x, close vs open[t+1] + unrealized PnL omission, missing vol-scaling/funding). |

## 3. Sincronização 1h Spot + Perp + Mark + Index + Funding 8h (Dev+Val 70%)

| Ativo | Barras 1h | Mark Cov% | Index Cov% | Liquidações 8h | Não-8h | Funding<0% | Basis Med (bps) | Basis Min (bps) | Basis Max (bps) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ETH | 30659 | 100.0 | 100.0 | 3832 | 0 | 16.1 | -4.0 | -252.25 | 114.57 |
| SOL | 30659 | 100.0 | 100.0 | 3884 | 101 | 30.1 | -4.14 | -2391.24 | 60.55 |
| BTC | 30659 | 100.0 | 100.0 | 3832 | 0 | 13.44 | -3.94 | -185.75 | 31.65 |
