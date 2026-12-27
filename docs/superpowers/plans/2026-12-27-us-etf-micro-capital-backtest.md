# US Liquid ETFs Micro-Capital ($10) Advanced Backtest Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build and execute on Kaggle an advanced, leak-free backtest of historically profitable US liquid ETF strategies operable with $10 fractional capital in zero-commission retail brokers (Nomad/Inter style), covering ~19 years of multi-regime history plus a dedicated Last 90 Calendar Days $10 operational zoom.

**Architecture:** A single self-contained Kaggle Python script (`research/quant_lab/etf_micro/etf_micro_kaggle.py`) downloads daily OHLC, Adj Close, and dividends directly from Yahoo Finance v8 inside Kaggle (`enable_internet=True`), computes causal signals (`t` close -> `t+1` open execution), simulates fractional micro-capital portfolios ($10 vs $100 vs $10,000) across four cost regimes (`C0_ZERO_IDEAL`, `C1_RETAIL_BASE`, `C2_RETAIL_STRESS`, `C3_IBKR_PRO_1PCT`) and both Gross and Net-of-30%-US-Dividend-Tax returns, and runs Walk-Forward OOS, Stationary Block Bootstrap, Deflated Sharpe Ratio, and BH/BY-FDR. Unit tests verify all math deterministically with synthetic offline fixtures.

**Tech Stack:** Python 3.12 (stdlib `urllib`, `json`, `math`), `numpy`, `pandas`, `scipy`, `pytest`, Kaggle MCP (`save_notebook`, `get_notebook_session_status`, `list_notebook_session_output`, `download_notebook_output`).

**Spec:** Agreed directly in conversation (`Abordagem 1`: 14 classic strategies + 3 benchmarks across Dual Momentum, Trend/Vol-Managed, Short-Term Mean Reversion, and Multi-Asset Risk Parity; $10 fractional simulator; 2007-2026 full history + 2020-2026 `VOO`/`SGOV` parity + dedicated 90-day zoom; Kaggle execution).

## Global Constraints

- Zero raw datasets stored locally (`coletar -> processar -> pesquisar -> consolidar -> descartar`).
- Heavy computation and Yahoo Finance multi-decade download execute inside private Kaggle CPU notebook (`enable_gpu=False`, `enable_tpu=False`, `enable_internet=True`, `is_private=True`).
- Compact Kaggle outputs (`metrics.json` and `report.md` <= 100 KB total).
- Zero look-ahead bias: signals computed strictly through bar `t` close; execution at bar `t+1` open with overnight gap attributed to prior position.
- Zero emojis anywhere in code, tests, docs, or reports.
- Realistic micro-capital rules for $10 accounts: minimum order `$1.00`, fractional precision `1e-6` shares, explicit `$0` brokerage vs `IBKR Pro` 1% stress, and explicit 30% US non-resident dividend withholding tax comparison.

## Review Focus

- Ex-dividend return split: Yahoo `Adj Close` includes gross dividends while `Close` drops on ex-div day; net-of-30%-tax daily return must satisfy `r_net = r_gross - 0.30 * max(0.0, r_gross - r_price)` without distorting non-dividend or split days.
- $1.00 minimum trade filter on $10 multi-asset Risk Parity: rebalance deltas smaller than `$1.00` must be skipped so target drift and under-allocation at $10 are measured honestly rather than magically filled.
- Zero look-ahead causal execution: entry/exit signals triggered at `t` close execute at `t+1` open, so `t close -> t+1 open` gap belongs to `prev_pos` and `t+1 open -> t+1 close` belongs to `new_pos`.
- Short-horizon Mean Reversion (`RSI(2)`, `IBS`) idle cash handling: idle days sit in `$0`-spread USD cash (0% yield) rather than churning into/out of `SHV` for 3-day holds, and indicators use split+dividend-adjusted prices to avoid false ex-div signals.
- Small-sample Last 90 Days zoom & Deflated Sharpe / FDR edge cases: `N < 30` windows or zero-variance series must return finite metrics (`0.0` or `None`) without `NaN`/`ZeroDivisionError` in JSON serialization.

---

### Task 1: Write Failing Unit Tests for Math, Micro-Capital Execution, Strategies & Stats

**Files:**
- Create: `tests/test_etf_micro_kaggle.py`

**Interfaces:**
- Consumes from `research/quant_lab/etf_micro/etf_micro_kaggle.py`:
  - `compute_net_tax_returns(close: np.ndarray, adj_close: np.ndarray, tax_rate: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]`
  - `simulate_portfolio(open_px: np.ndarray, close_px: np.ndarray, r_gross: np.ndarray, r_net: np.ndarray, target_weights: np.ndarray, init_capital: float, spread_bps: float, ibkr_pro_1pct: bool, min_order_usd: float, use_net_tax: bool) -> Dict[str, Any]`
  - `build_strategy_weights(prices_adj: Dict[str, np.ndarray], high_adj: Dict[str, np.ndarray], low_adj: Dict[str, np.ndarray], close_raw: Dict[str, np.ndarray], high_raw: Dict[str, np.ndarray], low_raw: Dict[str, np.ndarray], dates: List[str], universe: List[str], cash_ticker: str) -> Dict[str, np.ndarray]`
  - `deflated_sharpe_ratio(returns: np.ndarray, n_trials: int, ann_factor: float = 252.0) -> float`
  - `benjamini_yekutieli(p_values: List[float]) -> List[float]`

- [ ] **Step 1: Write failing tests in `tests/test_etf_micro_kaggle.py`**
  Cover: (a) 30% dividend tax math (`r_gross` vs `r_net`), (b) causal `t` close -> `t+1` open gap vs intrabar attribution, (c) `$1.00` min order filter skipping `< $1.00` rebalance deltas in `$10` multi-asset vs filling `$10` single-asset rotation, (d) IBKR Pro 1% fee drag on `$10` orders vs Nomad `$0` + `3 bps` spread, (e) strategy causal signal generation (Dual Momentum, SMA200 Trend, Connors RSI(2), IBS, Risk Parity), and (f) DSR + BY-FDR + zero-variance edge cases.
- [ ] **Step 2: Run pytest to verify RED**
  Run: `./.venv_tools/bin/pytest tests/test_etf_micro_kaggle.py -v`
  Expected: FAIL (`ModuleNotFoundError`).

---

### Task 2: Implement Self-Contained Kaggle Backtest Module (`etf_micro_kaggle.py`)

**Files:**
- Create: `research/quant_lab/etf_micro/__init__.py`
- Create: `research/quant_lab/etf_micro/etf_micro_kaggle.py`

**Interfaces:**
- Produces all functions tested in Task 1 plus:
  - `fetch_yahoo_daily(ticker: str, start_unix: int, end_unix: int) -> Dict[str, Any]`
  - `run_walk_forward(...) -> Dict[str, Any]`
  - `run_full_study() -> Dict[str, Any]` writing compact `metrics.json` and `report.md` in CWD.

- [ ] **Step 1: Create `research/quant_lab/etf_micro/__init__.py` and `etf_micro_kaggle.py`**
  Implement pure numpy/pandas/scipy/stdlib pipeline covering:
  - Yahoo Finance v8 chart JSON downloader (`query1`/`query2` fallback, bounded retries, integrity check on alignment & missing values).
  - Full 2007–2026 study (`SPY`, `QQQ`, `IWM`, `EFA`, `TLT`, `IEF`, `GLD`, `SHV`), 2020–2026 modern retail parity (`VOO`, `SGOV`, `QQQ`, `IWM`, `EFA`, `TLT`, `GLD`), and dedicated Last 90 Calendar Days zoom at `$10.00`.
  - All 14 active strategies + 3 benchmarks across `$10`, `$100`, `$10,000`, cost scenarios `C0..C3`, Gross vs Net 30% US dividend tax, expanding Walk-Forward, 2,000-draw Stationary Block Bootstrap, DSR, BH/BY-FDR, and regime breakdown (2008, 2010–2019, 2020, 2022, 2023–2026).
- [ ] **Step 2: Run pytest + `py_compile` + `system1_audit.py` to verify GREEN**
  Run: `./.venv_tools/bin/pytest tests/test_etf_micro_kaggle.py -v && ./.venv_tools/bin/python3 -m py_compile research/quant_lab/etf_micro/etf_micro_kaggle.py && python3 system1_audit.py code "$(cat research/quant_lab/etf_micro/etf_micro_kaggle.py)" python`
  Expected: All unit tests PASS, `py_compile` exits 0, `system1_audit.py` returns `PASS`.

---

### Task 3: Checkpoint, Dispatch to Kaggle, Fetch Results & Consolidate Report

**Files:**
- Create: `research/quant_lab/reports/etf-micro-10usd-backtest-20261227.md`

- [ ] **Step 1: Create git checkpoint of new plan, module, and tests before Kaggle dispatch**
- [ ] **Step 2: Dispatch `etf_micro_kaggle.py` via `kaggle:save_notebook`**
  Parameters: private (`isPrivate=True`), CPU (`enableGpu=False`, `enableTpu=False`), `enableInternet=True`, `kernelType="script"`, `language="python"`, `kernelExecutionType="SaveAndRunAll"`, slug `etf-micro-10usd-advanced-backtest`.
- [ ] **Step 3: Monitor completion via `kaggle:get_notebook_session_status` and download compact `metrics.json` and `report.md` (verify <= 100 KB) without retaining raw datasets locally**
- [ ] **Step 4: Save consolidated report at `research/quant_lab/reports/etf-micro-10usd-backtest-20261227.md` and run final verification**
  Run: `./.venv_tools/bin/pytest tests/test_etf_micro_kaggle.py tests/test_core_smoke.py -v`
  Commit final report and report verified results to user.
