# On-Chain Data Engine — handoff, 2026-11-30

## D02 candidate frozen

[`D02_BUYERS5_FROZEN_CANDIDATE.json`](../defi/D02_BUYERS5_FROZEN_CANDIDATE.json) records the candidate exactly: at least five buyers in the first ten seconds; no decision before creation +10s and receipt/processing of the observations. It preserves the historical dataset boundaries, eligibility, missing fields, and migration-only interpretation.

| Cohort | Eligible launches | Signal launches | Migrations by 24h | Migration rate |
|---|---:|---:|---:|---:|
| All eligible | 66,675 | — | 1,232 | 1.848% |
| `buyers_first_10s >= 5` | 66,675 base; 22,612 signal | 22,612 | 775 | 3.427% |
| Nov 28 UTC discovery cohort | all observed; fixed rule |  — | — | signal 3.438% |
| Nov 29 UTC mature subset | cutoff 2026-11-29 19:54:20Z | — | — | base 1.805%; signal 3.410% |

The signal cohort had a higher migration proxy in these two days. It does not establish price appreciation, liquidity, sellability, or profit. The third-party feature timestamps have not been independently reconstructed. The candidate remains frozen and experimental.

## Focused free-history investigation

D01 remains `EDGE_NOT_DEMONSTRATED_IN_PILOT`; no quote resampling was performed.

- SolArchive advertises public daily Parquet, raw transaction fields, and CC-BY-4.0. Its site reports an approximately two-week lag and a 700TB+ aggregate archive. The advertised indexes returned HTTP 404 for both `txs/2025-12-05/index.json` and `txs/2026-11-30/index.json` from this environment (28,264-byte HTML responses each). No Parquet file was downloaded. It is not currently a usable backfill source here, and its stated lag would not verify live availability for the frozen ten-second signal.
- BNB historical logs remain unavailable through the already-tested public HTTP RPC route. Four.meme's TokenManager2 and PancakeSwap factory emit public logs, and the keyless public WebSocket accepted address-filter subscriptions. This is prospective raw event capture, not a complete history archive.
- The free sources found so far do not provide a complete launch-to-exit history with buyer identities and executable sell paths. A 30–90 day economic replay is still blocked.

## Collector and observed sample

Implemented [`onchain_data_engine.py`](../defi/onchain_data_engine.py), a local CLI with SQLite deduplication, last-event checkpoints, bounded WebSocket sessions, time enrichment by public block/slot RPC, and explicit gaps between capture windows. The sample is in [`onchain_events.sqlite`](../artifacts/defi/onchain_events.sqlite); run details and projections are in [`onchain_engine_pilot_20261130.json`](../artifacts/defi/onchain_engine_pilot_20261130.json).

- Four bounded captures left no process or service active: Solana Pump.fun logs totaled 23,778 unique transaction signatures; BSC totaled seven contract logs (three from Four.meme TokenManager2, four from PancakeSwap V2 factory). Several Solana runs hit their event caps. No event means “not received in this short window,” not no chain activity.
- Solana's first 20-second window contained 22,767 signatures and 18,279,071 bytes of retained raw log JSON. In the resulting database, 23,785 unique raw events occupy 39,051,264 bytes (about 1.64 KB/row including SQLite indexing/overhead). SQLite `integrity_check` returned `ok`; all captured events have resolved slot/block timestamps; zero event timestamps exceed receipt time. Mean block-time-to-receipt lag was 4.809s on Solana (range 1.648–8.346s) and 1.787s on the seven BSC logs (descriptive only).
- If the first Solana window were sustained unchanged, measured SQLite size implies about 161 GB/day, 1.13 TB/week, 4.84 TB per 30 days. Retained raw JSON alone implies at least 79 GB/day, 553 GB/week, and 2.37 TB per 30 days. These are mechanical scenarios from one short busy interval, not forecasts. Actual WebSocket/TLS traffic is N/A because wire bytes were not measured. Continuous broad Pump.fun subscription is not a viable storage plan; future collection needs event-level decoding/filtering and a storage budget.
- Default run controls: at most 60 seconds and 5,000 events per network; hard ceilings are 900 seconds and 100,000 events. The CLI writes to SQLite WAL and closes sessions. It records missed intervals, but it does not replay/backfill them. It stores raw logs only; no buyer counts, prices, bonding curves, swaps, creator attribution, or trade PnL are reconstructed yet.

## Metrics and validation

The canonical empty-return path in `tools/metrics.py` was executed and saved to [`onchain_monthly_metrics.json`](../artifacts/defi/onchain_monthly_metrics.json). Compound monthly net return and all return/risk metrics are N/A; result is `DATA_INSUFFICIENT_FOR_TRADING_PNL`. Raw chain events are not trading opportunities or fills.

Five focal tests passed: Solana receive-vs-event time separation, BSC block/log identity, deduplication and checkpoint persistence after reopening SQLite, idempotent recording of gaps between collection runs, and chronological ordering with unresolved timestamps last. `py_compile` passed for the engine and tests. Functional capture validated both endpoints; no trading transaction was created or transmitted.

Run from the repository root in PowerShell:

```powershell
.\.venv_tools\Scripts\python.exe -m research.quant_lab.defi.onchain_data_engine capture --network both --seconds 60
.\.venv_tools\Scripts\python.exe -m research.quant_lab.defi.onchain_data_engine status
.\.venv_tools\Scripts\python.exe -m unittest research.quant_lab.defi.test_onchain_data_engine
```

Next work: decode selected Pump.fun instructions and Four.meme/PancakeSwap ABIs, then collect a much smaller event cohort with transaction-level token balance changes and point-in-time buyer identities. Keep unsellable launches and failures. Do not evaluate financial performance until executable entry/exit and failed-sale outcomes are represented.
