# Fibonacci retracement study - KuCoin Futures (Block 1)

Frozen, cost-aware and statistically gated backtest of Fibonacci retracement
entries on perpetual futures.

## Layout

```
fibo_spec.py          frozen parameters (never tuned after the first run)
fibo_data.py          CSV loading, validation, UTC grid alignment, funding
fibo_swings.py        Wilder ATR, N=5 fractals, causal swing validation
fibo_sim.py           event-driven simulator (S0/S1/S2), costs, funding, liquidation
fibo_stats.py         weekly-block bootstrap, Holm-Bonferroni, metrics, gates
fibo_tables.py        CSV/Markdown writer
fetch_kucoin_data.py  KuCoin Futures downloader (candles, funding, contract metadata)
run_backtest.py       orchestrator + T1..T12 tables
tests/                mandatory unit, null and no-look-ahead tests
```

## Usage

From this directory (Windows: `py`, Unix: `python3`):

```bash
# 1) download raw data (not versioned; data/ is gitignored)
py fetch_kucoin_data.py --out-dir ../../data/market_cache/kucoin_futures

# 2) mandatory tests (must be 100% green before real data)
py -m pytest tests -q

# 3) full Block 1 run
py run_backtest.py --data-dir ../../data/market_cache/kucoin_futures --out-dir output
```

A quick smoke run on a subset:

```bash
py run_backtest.py --data-dir ../../data/market_cache/kucoin_futures --out-dir output_smoke \
    --timeframes H1 --scenarios S0 --variants F050_A,BASE_A --bootstrap 500
```

## Conventions (also written to `output/README.md`)

* Bars are aligned to the complete UTC grid; missing bars stay explicit
  (`NaN`, `present=False`) so gaps never shift bar indices.
* A fractal pivot at `t` only exists at the close of `t+5`; the truncation test
  proves there is no look-ahead.
* Conservative execution: stop before target, no target on the entry bar, no
  price improvement on limit fills, worst-case gap handling.
* `E_bruta` uses ideal exit prices; `E_liquida = E_bruta - (taxas_R + slippage_R
  + funding_R)` holds trade by trade.
* `E_oportunidade` divides by all swings that passed Section 3.2 validity (the
  same denominator for every variant of a pair/timeframe).
* Bootstrap: calendar-week blocks, empty/partial weeks included, identical week
  draws for every variant; `B` and the seed are recorded in
  `output/reproducibility.json`.
* Holm-Bonferroni: primary family `m = 12` (3 Fibonacci levels x 2 targets x 2
  timeframes). Placebos and baselines are diagnostic only.
* The full specification hash is printed and stored with every run.
