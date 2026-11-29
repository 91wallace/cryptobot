# Fase 4 — Frente A: Auditoria Nativa TSMOM & Arquivamento Funding Carry

- **Baseline:** `c56bdda`
- **Defeito Material no Sinal Congelado:** `False`

## 1. Reconciliação Barra-a-Barra (ExecLF vs ExecQuant vs VectorBT vs NautilusTrader Nativo)

| Candidata | ExecLF% | ExecQuant% | VectorBT% | NativeNT% | NT Fills | 1ª Div >50bps | Div% | Corr(Exec,NT) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| TSM-A | 897.7073 | 897.4572 | 895.9048 | 591.5583 | 300 | 2022-02-26 | 2.9188 | 0.907136 |
| TSM-B | 307.0242 | 302.5727 | 306.6562 | 301.3235 | 118 | 2023-06-14 | 3.334 | 0.998357 |
| TSM-C | 51.7925 | 49.5787 | 56.8288 | 42.6923 | 650 | 2022-02-26 | 0.6776 | 0.822651 |

## 2. Arquivamento Q05_FUNDING_CARRY & Contabilidade da Liquidação em SOL

- **Status:** `ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS`
- **SOL Carry Permanente (Isolada vs Cross):** `-100.0%` vs `-24.4134%` (evento em `2024-11-06 03:00:00+00:00`, preço Spot entrada `207.18` -> liquidação `184.94`)
- **Esclarecimento Contábil:** The -100.0% value in simulate_two_leg_carry_ledger (phase2/funding_carry_ledger.py:335) was a conservative global halt triggered when the ISOLATED Perpetual Short wallet (500 USDT initial margin) breached maintenance margin at 2024-11-06 03:00:00+00:00 (SOL price 207.18 -> 184.94 USDT). It represents total loss of the isolated Perp margin wallet, NOT physical loss of the Spot SOL wallet (which appreciated proportionally and remained intact under cross-margin, where consolidated Spot+Perp equity finished at -24.41% rather than -100%).
