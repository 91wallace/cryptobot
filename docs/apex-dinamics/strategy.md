# Apex Dinamics (`STRAT_APEX_DINAMICS_V1`) — Especificação Auditada & Evolução Fase 2

- **Baseline Histórica Preservada:** `APEX_BASELINE_LITE38` ([apex_baseline_lite38.json](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/configs/apex_baseline_lite38.json), hash `c2f8f53f59907d18`).
- **Candidata Pesquisada na Fase 2 (`CAND_PRIMARY`, NÃO promovida):** [`phase_2_candidates.json`](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/configs/phase_2_candidates.json) (hash `9ec85ffdbca61c93`):
  - **Estrutura:** Fimathe (`janela_pivo=4`, `qtd_niveis=4`, `romper_no_canal=true`, `amplitude_min_pct=0.40`, `KER(12) >= 0.25`)
  - **Entrada:** `E0_limit_retest` (`LIMIT_RETESTE`, `post_only=True`, `F1_min_penetration`, prazo `4` candles)
  - **Saída:** `X6_channel_projection` no último nível (`alvos[-1]`, payoff ~`4.35–4.89x`) + stop estrutural explícito (eliminando P90 e a proteção oculta `+0.6%/+1.0%`)
  - **Filtro Macro & Qualidade:** `M3_ema200_4h_slope` (preço e inclinação causal `EMA 200 4h`) + `Q4_economic_channel` (`amp_pct >= 0.45%` e `amplitude / ATR(14) <= 3.0`)
  - **Risco Obrigatório:** `A1_RISK_CORRECTED` (`1.0%` por operação incluindo custos esperados, `3.0%` perda diária máxima, teto `5x`, quantização `0.1 SOL`)
- **Status Operacional:** Instância legada na Oracle VM permanece **PARADA / offline** (`.env` antigo com `MODO=live` intocado e não reiniciado).
