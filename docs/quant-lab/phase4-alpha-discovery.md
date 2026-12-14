# Fase 4 — Frente B: Qlib Crypto Data Provider, Catálogo de Fatores & Modelos

- **Equivalência Qlib Data Provider (1D / 4H):** max diff = `0.0` (equivalente=`True`)
- **Causalidade (Prefix Invariance):** `22` fatores verificados, vazamentos = `[]`
- **Orçamento Consumido:** `{"classical_factors": "22/30", "rd_agent_hypotheses": "0/20", "factor_combinations": "1/5", "model_classes": "3/3"}`
- **Fatores Avaliados:** `132` | **Promissores:** `0` | **Rejeitados:** `132`

## 1. Top 15 Fatores por |Rank IC| (Dev+Val 70%, BH-FDR Cumulativo com 356 Testes Prévios)

| Fator | TF | h | N_eff | RankIC | ICIR | Mono | TB_Gross(bps) | TB_Net(bps) | Estab% | Ativos | MaxRedund | qFDR_Cum | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| atr_norm_14 | 1d | 30 | 236.65 | -0.1315 | -0.1538 | -0.9 | 834.76 | 802.76 | 50.0 | 4/4 | 0.8657 | 1.0 | REJECTED |
| rvol_30 | 1d | 30 | 236.49 | -0.1276 | -0.14 | -1.0 | 825.52 | 793.52 | 50.0 | 4/4 | 0.8657 | 1.0 | REJECTED |
| rvol_14 | 1d | 30 | 237.78 | -0.099 | -0.0968 | -1.0 | 632.87 | 600.87 | 50.0 | 4/4 | 0.8628 | 1.0 | REJECTED |
| vol_adj_mom_7d | 1d | 30 | 621.23 | 0.0787 | 0.5692 | 0.7 | 573.86 | 541.86 | 75.0 | 4/4 | 0.8797 | 1.0 | REJECTED |
| mfi_14 | 1d | 30 | 236.65 | 0.0781 | 0.976 | 1.0 | 592.49 | 560.49 | 75.0 | 3/4 | 0.6682 | 1.0 | REJECTED |
| ret_7d | 1d | 30 | 621.23 | 0.0767 | 0.5112 | 1.0 | 582.39 | 550.39 | 75.0 | 3/4 | 0.8797 | 1.0 | REJECTED |
| obv_z_20 | 1d | 30 | 569.13 | 0.0746 | 0.2219 | 0.7 | 446.22 | 414.22 | 75.0 | 3/4 | 0.7397 | 1.0 | REJECTED |
| rvol_30 | 1d | 7 | 938.81 | -0.0706 | -0.3927 | -0.7 | 175.24 | 143.24 | 50.0 | 4/4 | 0.8657 | 1.0 | REJECTED |
| ret_1b | 1d | 1 | 2803.14 | -0.0599 | -2.0118 | -0.3 | 23.45 | -8.55 | 100.0 | 4/4 | 1.0 | 1.0 | REJECTED |
| rev_1b | 1d | 1 | 2803.14 | 0.0599 | 2.0118 | 0.3 | 23.45 | -8.55 | 100.0 | 4/4 | 1.0 | 1.0 | REJECTED |
| vol_adj_mom_30d | 1d | 30 | 409.36 | 0.0594 | -0.1567 | 0.9 | 668.69 | 636.69 | 25.0 | 4/4 | 0.8986 | 1.0 | REJECTED |
| vol_adj_mom_30d | 1d | 7 | 1419.37 | 0.0589 | 0.3463 | 0.9 | 221.72 | 189.72 | 75.0 | 4/4 | 0.8986 | 0.120943 | REJECTED |
| ret_30d | 1d | 7 | 1419.37 | 0.0563 | 0.1608 | 0.9 | 247.54 | 215.54 | 50.0 | 4/4 | 0.8986 | 0.120943 | REJECTED |
| ret_3b | 1d | 30 | 1128.68 | 0.054 | 0.6204 | 0.7 | 438.18 | 406.18 | 75.0 | 4/4 | 1.0 | 1.0 | REJECTED |
| rev_3b | 1d | 30 | 1128.68 | -0.054 | -0.6204 | -0.7 | 438.18 | 406.18 | 75.0 | 4/4 | 1.0 | 1.0 | REJECTED |

## 2. Comparação de Modelos Purged OOS (`Dev 50%` -> Embargo `30d` -> `Val 20%`, Holdout 30% Selado)

| Modelo | Val OOS IC | HAC t | p_value | SOL Val Exec% | SOL Sharpe | SOL MaxDD% | SOL VBT% | SOL NativeNT% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1_SingleFactor(mfi_14) | -0.112 | -1.637 | 0.102191 | -67.1552 | -0.8374 | -77.5993 | -65.6706 | -77.4968 |
| 2_EqualWeight_Top5 | -0.041 | -0.502 | 0.61599 | -31.427 | 0.0077 | -60.5932 | -29.9283 | -25.5952 |
| 3_Ridge_Linear | -0.095 | -2.822 | 0.004936 | -49.7676 | -0.3607 | -64.8402 | -49.4318 | -60.9308 |
| 4_LightGBM | -0.0687 | -1.315 | 0.188983 | -63.0341 | -0.713 | -77.6718 | -63.1622 | -50.3632 |
