# Apex Dinamics (`STRAT_APEX_DINAMICS_V1`) — Arquitetura & Encerramento da Pesquisa Direcional

- **Status Oficial:** `ARCHIVED_NO_ECONOMIC_EDGE_DEMONSTRATED` (ver síntese completa em [`current-status.md`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/docs/current-status.md) e inventário dos 14 componentes reutilizáveis em [`validation-methodology.md`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/docs/validation-methodology.md)).
- **Baseline Original Preservada:** `APEX_BASELINE_LITE38` ([apex_baseline_lite38.json](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/configs/apex_baseline_lite38.json), hash `c2f8f53f59907d18`) e candidata de pesquisa Fase 2 (`CAND_PRIMARY`, [`phase_2_candidates.json`](file:///C:/Users/USER/Projects/cryptobot/archived/apex_dinamics/backtests/configs/phase_2_candidates.json), hash `9ec85ffdbca61c93`, reprovada OOS).
- **Variantes Estruturais Auditadas na Fase 3 (Event Study Multi-Timeframe, `v3.0.0`, checkpoint `b85bb3a`):**
  - `S0`: Estrutura Fimathe mínima (`janela_pivo=4`, tendência de 2 topos e 2 fundos, rompimento por fechamento, sem filtros de amplitude `%` ou `KER` herdados do `5m`).
  - `S1`: `S0 + KER(12) >= 0.25`.
  - `S2`: Estrutura com filtros legados de `5m` (`amplitude_min_pct=0.40`, `MAX_STOP_PCT=1.5%`, `KER >= 0.25`) — demonstrado inviável em `4h` (`n=0` sinais em SOL `4h`).
  - `S3`: `S0` com normalização por ATR (`0.8 <= amplitude / ATR(14) <= 3.5`).
- **Execução Multi-Timeframe (H1–H4) & Backtest Condicional:** **Não implementados / `NOT_JUSTIFIED`**, pois nenhuma das `17` células `(ativo, timeframe)` dos `56` estudos alcançou `PROMISING_RESEARCH` ou `ROBUST_CANDIDATE` após controle Benjamini-Hochberg FDR.
- **Segurança Operacional & Isolamento:** Instância legada na Oracle VM permanece **PARADA / offline** com trava reversível em `data/apex_dinamics.archived` + `start_bot.sh` (sem alteração de `.env` ou exclusão de credenciais). O **Grid Expert** (`GE_DYNAMIC_CAP8`, `2809c7397597fb52`) permanece intacto em `grid-paper-runner.service` (`PID 1805537`).
