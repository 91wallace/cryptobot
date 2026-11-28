# Apex Dinamics (`STRAT_APEX_DINAMICS_V1`) — Estado Arquitetural & Encerramento da Pesquisa Direcional (Fase 3)

- **Baseline Original Preservada:** `APEX_BASELINE_LITE38` ([apex_baseline_lite38.json](file:///C:/Users/USER/Projects/cryptobot/backtests/apex_dinamics/configs/apex_baseline_lite38.json), hash `c2f8f53f59907d18`) e candidata de pesquisa Fase 2 (`9ec85ffdbca61c93`, reprovada OOS).
- **Variantes Estruturais Auditadas na Fase 3 (Event Study Multi-Timeframe, `v3.0.0`):**
  - `S0`: Estrutura Fimathe mínima (`janela_pivo=4`, tendência de 2 topos e 2 fundos, rompimento por fechamento, sem filtros de amplitude `%` ou `KER` herdados do `5m`).
  - `S1`: `S0 + KER(12) >= 0.25`.
  - `S2`: Estrutura com filtros legados de `5m` (`amplitude_min_pct=0.40`, `MAX_STOP_PCT=1.5%`, `KER >= 0.25`) — demonstrado inviável em `4h` (`n=0` sinais em SOL `4h`).
  - `S3`: `S0` com normalização por ATR (`0.8 <= amplitude / ATR(14) <= 3.5`).
- **Execução Multi-Timeframe (H1–H4) & Backtest Condicional:** **Não implementados / `NOT_JUSTIFIED`**, pois nenhuma das 17 combinações `(ativo, timeframe)` alcançou `PROMISING_RESEARCH` ou `ROBUST_CANDIDATE` após controle de múltiplas hipóteses (Benjamini-Hochberg FDR).
- **Instância Legada na Oracle VM:** permanece **PARADA / offline** (`MODO=live` não reiniciado). **Grid Expert** permanece intacto (`grid-paper-runner.service`, `PID 1805537`).
