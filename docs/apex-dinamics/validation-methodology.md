# Metodologia de Validação — Fase 3 (`v3.0.0`, Multi-Asset & Multi-Timeframe)

- **Reconciliação Metodológica (Seção 3.1):**
  - **Financeira:** Reconciliado `Dev (+73.31%)` / `Val isolado (-15.94%)` / `Dev+Val (+26.51%)` em `CAND_PRIMARY`. A diferença entre `Val` isolado (`-15.94%`, `46` trades) e `Val` contínuo dentro de `70%` (`-27.01%`, `+14` trades extras) decorre da perda do *warmup* de `33.3 dias` (`200` velas de `4h`) da `EMA200_4h` no início a frio de `Val` (capitalização composta isolada mudou apenas `0.02 p.p.`).
  - **Bootstrap & Dependência Temporal:** Politis-Romano *Stationary Bootstrap* vetorizado + *Moving Block Bootstrap* (`b = 6, 12, 24, 48`), com ajuste por autocorrelação para tamanho efetivo de amostra (`N_eff`).
  - **Métricas Complementares de MFE:** Inclusão de `weighted_mfe_capture_pct` (ponderada pela excursão favorável total, tratando denominadores `>= 0.05%`), `winners_mfe_capture_pct` e `mfe_capture_dist` (`p25 / mediana / p75`).
  - **Controle de Múltiplas Hipóteses:** Correção **Benjamini-Hochberg FDR** (`q_fdr <= 0.10`) aplicada conjuntamente sobre todos os `56` testes estruturais (`S0..S3` x `4` ativos x `4–5` timeframes).
- **Dados Auditados (730 dias, 0 lacunas, 100% funding 8h nos primeiros 70% para descoberta; 30% finais intocados):**
  - `SOL/USDT:USDT` (`binanceusdm` 5m `210.240` barras -> agregado causalmente para `15m`, `30m`, `1h`, `4h`).
  - `BTC/USDT:USDT`, `ETH/USDT:USDT`, `BNB/USDT:USDT` (`binanceusdm` 15m `70.080` barras cada -> agregados causalmente para `30m`, `1h`, `4h`).
  - **Auditoria Nativa KuCoin Futures (`kucoinfutures`):** `SOL 4h 730d` (`4.380` barras, 0 gaps) e `SOL 1h 180d` (`4.320` barras, 0 gaps) apresentaram **correlação `1.0` (`4.378` barras sobrepostas)** e diferença mediana absoluta de fechamento de **`0.03894%`** contra o proxy Binance.
- **Matriz de Custos (`C0..C5`) & Funding Real:** `C0` (`0%`), `C1` Maker+Maker (`0.04%`, sem slippage de market), `C2` Maker+Taker (`0.09%`), `C3` Taker+Taker (`0.14%`), `C4` Adverso `1.5x` (`0.21%`), `C5` Adverso `2.0x` (`0.28%`), somando *funding* real de 8h atravessado na janela de exposição.
