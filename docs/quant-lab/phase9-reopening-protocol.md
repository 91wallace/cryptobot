# Protocolo de Reabertura, Coletor L2 & Plano de Monitoramento TSMOM

## Política de Reabertura de Pesquisas (Seção 8)

- **Descoberta Intensiva Suspensa:** `True`
- **Qlib / RD-Agent / FinRL:** Buscas cegas desabilitadas (`True`)

- 1. New genuinely independent prospective/out-of-sample data (e.g., >= 180d TSMOM prospective or >= 7d-90d continuous L2 capture).
- 2. Distinct new information source not derived from existing OHLCV/aggTrades/Binance-metrics (e.g., historical options IV/Greeks or liquidation tape).
- 3. Verified structural reduction in execution costs (e.g., VIP/maker rebates turning net expectancy positive).
- 4. Measurable market structural regime shift documented out-of-sample.
- 5. Distinct, pre-registered economic hypothesis grounded in market microstructure or risk premia.

## TSMOM Prospective Validation & Plano Diário Idempotente (Seção 4)

- **Intervalo do 1º Candle Elegível:** `2026-11-30T00:00:00Z .. 2026-12-01T00:00:00Z`
- **Disponibilidade do Sinal:** `2026-12-01T00:00:00Z (immediately upon 1d candle close)`
- **Primeira Execução Hipotética:** `2026-12-01T00:00:00Z open of next daily bar (causal 1-bar lag)`
- **Agendamento Diário Preparado (NÃO ATIVADO):** Cron `5 0 * * *` (`scheduler_activated=False`): `.\.venv_tools\Scripts\python.exe tools_cli.py quant-lab update`
- **Observabilidade Unificada:** `.\.venv_tools\Scripts\python.exe tools_cli.py quant-lab overview`

| Candidata | Trades/Ano (Dev+Val) | Marco Mínimo (dias) | Dias p/ 30 Sinais Independentes | Nota de Compatibilidade N_eff |
|---|---:|---:|---:|---|
| `TSM-A` | 10.29 | 180 | 1065 | 180d milestone yields ~5.1 independent trades; must evaluate daily conditional returns/N_eff alongside multi-quarter observation and NEVER declare statistical confirmation before both N_eff and cumulative FDR gates are satisfied. |
| `TSM-B` | 0.3 | 365 | 36500 | 365d milestone yields ~0.3 independent trades; must evaluate daily conditional returns/N_eff alongside multi-quarter observation and NEVER declare statistical confirmation before both N_eff and cumulative FDR gates are satisfied. |
| `TSM-C` | 20.86 | 180 | 525 | 180d milestone yields ~10.3 independent trades; must evaluate daily conditional returns/N_eff alongside multi-quarter observation and NEVER declare statistical confirmation before both N_eff and cumulative FDR gates are satisfied. |

## Coletor L2 (`Q08-B = DATA_INSUFFICIENT`, Daemon NÃO Iniciado)

| Perfil | Dias | Estimado (GB) | Reserva +25% (GB) | Comando Start (requer `--authorize-daemon`) | Monitorar | Interromper |
|---|---:|---:|---:|---|---|---|
| `pilot_24h` | 1 | 2.2 | 2.75 | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector start --authorize-daemon --days 1 --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_pilot_24h` | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector status --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_pilot_24h` | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector stop --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_pilot_24h` |
| `pilot_7d` | 7 | 15.4 | 19.25 | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector start --authorize-daemon --days 7 --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_pilot_7d` | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector status --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_pilot_7d` | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector stop --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_pilot_7d` |
| `collection_90d` | 90 | 198.0 | 247.5 | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector start --authorize-daemon --days 90 --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_collection_90d` | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector status --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_collection_90d` | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector stop --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_collection_90d` |
