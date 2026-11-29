# Phase 5 — `Q08-B` Order Book L2 Availability, Reconstruction & Collector Audit

- **Generated UTC:** `2026-11-29T14:35:05.380084+00:00`
- **Classification:** **`DATA_INSUFFICIENT`**
- **Multi-week Free Tick-level L2 Deltas / BBO Available:** `False`
- **Multi-week Binance Vision `bookDepth` (% aggregates only):** `True`

## 1. Public L2 Data Availability Audit

- `bookTicker` daily ZIP (2025-04-01): HTTP `404` (Not Available)
- `bookDepth` daily ZIP (2025-04-01): HTTP `200` (`timestamp,percentage,depth,notional` percentage snapshots only, NOT L2 order book deltas or BBO)
- Synthetic L2 reconstruction from OHLCV/aggTrades is strictly forbidden.

## 2. Local Capture Validation (`data/hft_capture/solusdtm_2min_*`)

- **Duration:** `121.12s` (`1708` BBO snapshots, `48` trades)
- **Raw Timestamp Monotonicity:** BBO=`True`, Trades=`True`
- **Crossed Book Events (`bid >= ask`):** `0`
- **Spread (Mean / Median):** `0.5700 bps` / `0.2808 bps`
- **Trade-Book Alignment:** `48/48` aligned; `48` inside/at touch; `40` matching aggressor touch
- **Short OBI Lag-10 Diagnostic Corr:** `0.224` (**`statistically_inferential = False`**, ~2 min sample validates mechanics only)
- **HftBacktest `.npz` Check (`120,668` events):** `exch_ts_monotonic=False`, `local_ts_monotonic=False` (requires sorting/WAIT normalization before full simulation); `hft_bridge` `OPERACIONAL` (`hftbacktest 2.4.4`).

## 3. Independent Diagnostic L2 Collector (`research/quant_lab/phase5/l2_collector.py`)

- Reuses `tools/kucoin_ws_engine.py` without modifying it or touching Grid Expert.
- **Persistent Daemon Running:** `False`
- **Offline Gap & Crossed-Book Resync Smoke:** `{'ws_engine_available': True, 'snapshot_delta_ok': True, 'gap_triggers_resync': True, 'crossed_book_triggers_resync': True, 'sequence_gaps': 1, 'crossed_events': 1, 'resync_count': 2}`
- **Estimated Aggregate Bandwidth (BTC/ETH/SOL):** `275.0 kbps`
- **Estimated Storage (zstd Parquet):** `350.0 MB/day` (`10.25 GB / 30 days`)
- **CPU / RAM:** `0.15 - 0.35 cores (1 Python asyncio process)`, `256 MB`
