# Phase 7 Statistical Integrity, Q08-A Closure, L2 Profiles & TSMOM

## Section 7: Statistical Integrity & Q08-A Closure

- **Registry Preservation:** `367` records preserved (`True`)
- **5 Exact-Zero P-Values Audited:** All 5 represent two-sided underflow on catastrophic losing runs (`Sharpe < -2.6`, `net_return_pct < -8.4%`); one-sided alpha `p_value = 1.0`.
- **8 Missing (`None`) P-Values Audited:** All 8 represent Phase 3 capital-efficiency (`4`) & Phase 4 ML-sleeve (`4`) aggregate records (conservatively imputed `1.0`).
- **Q08-A Formal Closure:** **`CLOSE_Q08_A_NO_ECONOMIC_EDGE`** (`reopening_permitted=False`)
- **Phase 7 Ledger:** 1140 total entries (808 prior + 264 Q09 active + 24 Q09-09 DATA_INSUFFICIENT + 44 1h diagnostic). Cumulative active denominator = 921; FDR reset = `False`.

## Section 6: L2 Collector Operational Profiles (2.2 GB/day + 25% Reserve, Daemon NOT Started)

- **Q08-B Classification:** `DATA_INSUFFICIENT` | **Daemon Started:** `False` | **Oracle VM Used:** `False`

| Profile | Days | Est Zstd GB | Reserved GB (+25%) | CLI Start Command (Requires `--authorize-daemon`) |
|---|---:|---:|---:|---|
| `pilot_24h` | 1 | 2.2 | 2.75 | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector start --authorize-daemon --days 1 --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_pilot_24h` |
| `pilot_7d` | 7 | 15.4 | 19.25 | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector start --authorize-daemon --days 7 --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_pilot_7d` |
| `collection_90d` | 90 | 198.0 | 247.5 | `.\.venv_tools\Scripts\python.exe -m research.quant_lab.phase5.l2_collector start --authorize-daemon --days 90 --output-dir C:\Users\USER\Projects\cryptobot\research\quant_lab\datasets\microstructure\l2_collection_90d` |

## Section 5: TSMOM Prospective Verification

- **Frozen Candidates Intact:** `True` (`TSM-A=246074d1fdd93670`, `TSM-B=a17e135e4f334065`, `TSM-C=654e280fa939d4e3`)
- **Cohorts:** 15 | **Observations:** 0 | **Status:** INCONCLUSIVE (0 prospective observations; awaiting first eligible 1d candle close 2026-12-01T00:00:00Z)
