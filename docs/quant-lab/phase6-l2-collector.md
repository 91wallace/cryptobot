# Phase 6 L2 Collector, Timestamp Forensics & 90-Day Deployment Plan

- **Persistent Daemon Started:** `False`
- **Oracle Grid Expert VM Used:** `False`
- **Reuses:** `tools/kucoin_ws_engine.py` and `tools/hft_bridge.py`

## C1 Timestamp Inversion Forensics (`data/hft_capture/solusdtm_2min.npz`)

- **Total Events:** 120668
- **Naive Unfiltered Inversions:** exch_ts=23, local_ts=43
- **Stream-Filtered Inversions:** EXCH_EVENT exch_ts=0, LOCAL_EVENT local_ts=0
- **Split Rows:** exch_only=99, local_only=99
- **Root Cause:** HftBacktest correct_event_order() splits events whose exchange-clock order differs from local-arrival order (cross-channel skew between KuCoin level2 and execution streams) into separate EXCH_EVENT-only (99) and LOCAL_EVENT-only (99) rows. Checking np.diff() without masking by EXCH_EVENT/LOCAL_EVENT flags creates the apparent 23 exch_ts and 43 local_ts inversions; per-clock filtered streams have 0 inversions.

## C4 Multi-Asset Diagnostic Capture (BTC, ETH, SOL KuCoin Futures)

- **Live Capture OK:** `True`
- **Duration (s):** 45.6
- **Total Messages:** 39925 (875.55 msg/s)
- **Bandwidth (kbps):** 1307.37
- **CPU Utilization (%):** 70.66 | **Peak Python RAM (MB):** 13.15
- **Empirical Zstd Storage:** 2233.96 MB/day (196.34 GB / 90d)

## Frente D Order Book Alpha Classification

- **Classification:** `DATA_INSUFFICIENT` (`Local diagnostic capture spans < 1 minute per symbol. Features (OBI, Microprice, OFI, Depth Imbalance, Resilience, Cancel Dynamics, Extreme Imbalance Reversal) verify real L2 mechanics ONLY and cannot support statistical alpha inference or Trade Flow incremental comparisons until multi-week L2 data exist.`)
