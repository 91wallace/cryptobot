# Fase 3 — Frente C: Auditoria de Viabilidade para Descoberta Futura

- **Qlib:** `DEFERRED_UNTIL_TSMOM_PROSPECTIVE_AND_CLEAN_CALENDAR_ADAPTER` (MIT) — Binary .bin calendar/feature store (Alpha158/Alpha360); requires explicit conversion of Parquet OHLCV to Qlib 24/7 crypto calendar.
- **RD-Agent:** `DEFERRED_NOT_ENABLED` (MIT) — High risk of multiple-testing inflation if autonomous factor search runs without strict cumulative BH-FDR budget.
- **HftBacktest:** `READY_AS_ENGINE_BLOCKED_BY_MULTI_WEEK_L2_DATA` — cobertura atual apenas `121.12s` em `SOLUSDTM`.
- **Q06 Options IV:** `DATA_INSUFFICIENT` — Deribit historical options trade/tick/IV surface (DVOL + strike/expiry chain + Greeks + underlying perp). (~5-20 GB/year compressed Parquet for BTC+ETH options chain.).
- **Q08 L2 Order Flow:** `DATA_INSUFFICIENT` — Continuous KuCoin Futures / Binance USDM WebSocket L2 depth (top 20 levels) + public trades across BTC, ETH, SOL, BNB. (~1.5-4 GB/day uncompressed (~150-400 MB/day Zstd Parquet) per active perp symbol -> ~10-25 GB for a 30-day multi-asset pilot.).
