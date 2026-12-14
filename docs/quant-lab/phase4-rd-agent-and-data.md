# Fase 4 — Frente C (RD-Agent) & Frente D (Dados Especializados)

## 1. Auditoria Microsoft RD-Agent

- **Operacional:** `False` | **Licença:** `MIT`
- **Docker:** `False` | **LLM API Keys:** `False`
- **Bloqueios:** `["Docker CLI/Daemon not installed in local environment.", "No external LLM API key (OPENAI_API_KEY / GEMINI_API_KEY) configured for RD-Agent loop.", "ferramentas/RD-Agent targets Python 3.10-3.11 and requires installed Qlib backend."]`
- **Governança Implementada:** AST guard estático + prefix invariance + AuthorizedDataGuard (sem acesso a holdout ou TSMOM prospectivo).

## 2. Planos Técnicos de Dados Especializados

### Q08 — Order Flow Imbalance (`DATA_INSUFFICIENT`)
- Cobertura atual: `121.12s` (`48` trades em `SOLUSDTM`).
- Reuso: `["tools/kucoin_ws_engine.py (existing WS L2 delta & sequence tracking engine)", "backtests/hft/capture_kucoin_l2.py (existing 2-min capture reference)", "tools/hft_bridge.py / HftBacktest (verified operational in .venv_tools)"]`
- Armazenamento/Amostra: `Hourly rotated Zstd-compressed Parquet (~150-400 MB/day/symbol) -> ~15-30 GB for a 30-day BTC/ETH/SOL/BNB pilot.` | `>= 30 consecutive days across BTC/ETH/SOL/BNB before OFI Event Study.`

### Q06 — Volatility Risk Premium (`DATA_INSUFFICIENT`)
- Fontes avaliadas: Deribit Public API vs Tardis.dev (`Partitioned Parquet by month (~5-20 GB/year for BTC+ETH chains).`).
