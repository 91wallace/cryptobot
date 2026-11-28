# Estado Atual — Apex Dinamics (Fase 1 Concluída)

- **Fase Atual:** Fase 1 (Auditoria Quantitativa, Reconstrução Causal & Baseline Reproduzível) **concluída** (`v1.0.0`).
- **Grid Expert Preservado:** `grid-paper-runner.service` intacto na Oracle VM (`f2b8df4`); zero regressões na suíte Grid Expert (`23 passed`).
- **Evidência Preliminar na Baseline Atual (`Lite-3.8` em SOL 5m, 24m):** **negativa / sem vantagem estatística líquida positiva consolidada** tanto em `A0_ORIGINAL` (`-79.52%`, `DD -88.48%` em `F1`) quanto em `A1_RISK_CORRECTED` (`-32.44%`, `DD -43.07%` em `F1`, `PF 0.89`).
- **Principais Defeitos Identificados na Implementação Original:**
  1. `RISCO_POR_TRADE_PCT=1.0` anulado por `APEX`/`FRACAO_BANCA=0.333 * 5x` (`3.4166%` de risco teórico por trade).
  2. `PERDA_DIARIA_MAX_PCT=30.0%` no `.env` da VM (vs `3.0%` seguro).
  3. Seleção adversa estrutural na entrada `LIMIT_RETESTE` (`channel_return_60m=93.84%` nos preenchidos vs `76.58%` de rompimentos sustentados perdidos nos não preenchidos).
  4. `stop_modo=fora_caixinha` ignorado após filtro e substituído por `P90_STOP_PCT=2.052%` + proteção oculta `+0.6%/+1.0%` que corta o payoff (`0.255–0.263`).
  5. Divergência de alvos (`alvos[0]` no `LIMIT_RETESTE` vs `alvos[-1]` no `MARKET`) e parâmetros inertes (`LAYA_VETO_ATIVO`, `amplitude_max_pct`).
- **Capital Real:** **Não autorizado** (bot na Oracle VM permanece **offline**).
