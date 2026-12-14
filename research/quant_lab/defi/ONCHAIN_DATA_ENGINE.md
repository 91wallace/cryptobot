# On-Chain Data Engine (local, bounded capture)

## Usage

From the repository root:

```powershell
.\.venv_tools\Scripts\python.exe -m research.quant_lab.defi.onchain_data_engine capture --network both --seconds 60
.\.venv_tools\Scripts\python.exe -m research.quant_lab.defi.onchain_data_engine status
```

`capture` has a hard limit of 900 seconds and 5,000 events per network by default (override with `--max-events-per-network`, hard maximum 100,000); it always closes the WebSocket. It does not create a service. `--db` may point to a different local SQLite file. Optional endpoint overrides are `CRYPTOBOT_SOLANA_WS` and `CRYPTOBOT_BSC_WS`; do not put API keys in them. Stop with Ctrl+C; SQLite transactions are committed at intervals and at normal exit. SQLite WAL is used for crash recovery.

The first adapters capture raw `logsSubscribe` Pump.fun transactions on Solana and raw contract logs for Four.meme TokenManager2 plus PancakeSwap V2/V3 factories on BSC. Identity is signature on Solana and transaction-hash plus log-index on BSC. Duplicate events are ignored. SQLite stores the last event id/slot or block as a checkpoint, and errors as collection gaps. A new run resumes from the live head; it does not backfill events missed while disconnected. Such intervals must be treated as gaps, not as zero activity.

Each event distinguishes `event_time_utc`, `received_at_utc`, and `processed_at_utc`. Slot/block is preserved. At the end of a run the collector makes one read-only JSON-RPC batch for up to 100 distinct slots/blocks to resolve event timestamps; older unresolved positions can be enriched on later runs. Raw payloads are not yet normalized into economic swaps, token amounts, wallet roles, executable prices, or bonding-curve states. BSC topics/data and Solana program logs are retained for later decoders. Do not use these raw rows as trades or PnL.

## Source and coverage boundaries

- Solana: public mainnet WebSocket, Pump.fun program id `6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P`; logs are transaction-level but not guaranteed complete, parsed, or replayable.
- BSC: public WebSocket endpoint `wss://bsc-rpc.publicnode.com`; address-filtered event logs for Four.meme TokenManager2 (`0x5c952063c7fc8610FFDB798152D69F0B9550762b`), PancakeSwap V2 factory (`0xca143ce32fe78f1f7019d7d551a6402fc5350c73`) and V3 factory (`0x0bfbcf9fa4f9c56b0f40a671ad40e0805a091865`). The event payload is raw; an ABI decoder is required to distinguish creates, buys, sells, pair creation, and migrations.
- The public SolArchive site states CC-BY-4.0, 700TB+ aggregate size, an approximately two-week lag, and daily Parquet partitions. Its advertised daily index returned HTTP 404 for both a historical (2025-12-05) and current (2026-11-30) partition in the bounded probe (28,264-byte HTML error each); no Parquet was downloaded. This leaves free historical backfill unverified/unavailable from this environment. The archive's delayed snapshots cannot establish the frozen D02 feature's live availability.
- BNB public HTTP `eth_getLogs` was previously found unavailable on the selected official endpoint; this collector uses only WebSocket subscriptions and makes no claim of historical BNB coverage.

Source references: [SolArchive dataset and license](https://solarchive.org/), [Solana public RPC](https://solana.com/docs/rpc/providers), [Solana logsSubscribe](https://solana.com/docs/rpc/websocket/logssubscribe), [Pump.fun program id](https://docs.bitquery.io/docs/blockchain/Solana/Pumpfun/Pump-Fun-API/), [BNB RPC endpoints](https://docs.bnbchain.org/bnb-smart-chain/developers/json_rpc/json-rpc-endpoint/), [Four.meme TokenManager2 events and address](https://github.com/four-meme-community/four-meme-ai/blob/main/skills/four-meme-integration/scripts/verify-events.ts).

## Storage and limits

SQLite is the current appropriate format for this narrow raw-event capture: it provides local indexes, uniqueness, checkpoints, gaps, and WAL recovery without installing an analytics database. No estimate is extrapolated before an actual capture. `status` reports exact database bytes and rows; compute observed bytes/event and multiply only as a sizing scenario. Retain raw payloads with provenance. If sustained capture shows the file-size or write-rate threshold warrants it, add partitioned compressed Parquet as a derived export, not a second source of truth.

No wallet/private key, signing, transaction broadcast, paid API, VPS, or operational bot dependency is used. Empty capture is a valid result and reports no evidence, not zero market activity.

## D02 candidate

The exact frozen experimental definition and cohort boundaries are in `D02_BUYERS5_FROZEN_CANDIDATE.json`. It is a migration-proxy candidate only; trading return is still `DATA_INSUFFICIENT_FOR_TRADING_PNL`. Prospective use requires independently reconstructed distinct buyers and an entry after the tenth-second data are received and processed.
