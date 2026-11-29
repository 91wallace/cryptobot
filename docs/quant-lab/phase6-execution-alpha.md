# Phase 6 Execution Alpha Report (E0–E4 & HftBacktest L2 Validation)

- **Trade-Based Classification:** `TRADE_BASED_BOUNDS_NOT_L2_QUEUE_VALIDATION`
- **Non-Pilot Window:** 150 days
- **B4 Stopping Criterion Verdict:** **`CLOSE_Q08_A_NO_ECONOMIC_EDGE`**
- **Rationale:** 0 of 17 frozen Trade Flow hypotheses achieved positive expectancy_per_signal_bps on the 150-day non-pilot pre-holdout window even under optimistic passive maker assumptions.

## Aggregate Across 17 Frozen Hypotheses (Non-Pilot 150d, Unfilled Signals = 0 bps)

| Execution Model | Positive Count (/17) | Median Exp/Signal (bps) | Max Exp/Signal (bps) | Median Fill Rate | Median Adverse Selection (bps) |
|---|---:|---:|---:|---:|---:|
| `E0_TAKER_TAKER` | 0 | -13.112 | -12.578 | 1.0000 | -3.000 |
| `E1_MAKER_TAKER_OPT` | 0 | -9.110 | -8.447 | 0.9641 | -2.280 |
| `E1_MAKER_TAKER_CONS` | 0 | -9.370 | -8.497 | 0.9446 | -2.751 |
| `E2_TAKER_MAKER_OPT` | 0 | -9.561 | -9.102 | 1.0000 | -2.281 |
| `E2_TAKER_MAKER_CONS` | 0 | -10.382 | -9.848 | 1.0000 | -2.742 |
| `E3_MAKER_MAKER_OPT` | 0 | -5.582 | -5.180 | 0.9641 | -1.504 |
| `E3_MAKER_MAKER_CONS` | 0 | -6.450 | -6.185 | 0.9446 | -2.422 |
| `E4_MAKER_TIMEOUT_OPT` | 0 | -8.368 | -7.848 | 0.9037 | -2.237 |
| `E4_MAKER_TIMEOUT_CONS` | 0 | -8.303 | -7.487 | 0.8531 | -2.740 |

## B2 Realistic HftBacktest L2 Queue & Markout Validations

- **`phase5_solusdtm_2min`** (PowerProbQueueModel(2.0) + PartialFillExchange + GTX PostOnly + 30ms RTT): submitted=4, filled=1 (fill_rate=25.00%), partials=0, post_only_rejects=0, timeout_cancels=3, markouts(1s/5s/30s/60s)=-5.691/-5.129/-10.75/-10.61 bps. *Diagnostic L2 duration (<5 min) validates queue mechanics, partial fills, GTX rejects & adverse selection; insufficient for alpha claims.*
- **`phase6_solusdtm_diag`** (PowerProbQueueModel(2.0) + PartialFillExchange + GTX PostOnly + 30ms RTT): submitted=8, filled=0 (fill_rate=0.00%), partials=0, post_only_rejects=0, timeout_cancels=1, markouts(1s/5s/30s/60s)=0.0/0.0/0.0/0.0 bps. *Diagnostic L2 duration (<5 min) validates queue mechanics, partial fills, GTX rejects & adverse selection; insufficient for alpha claims.*
