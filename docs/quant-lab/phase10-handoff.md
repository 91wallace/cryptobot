# Phase 10 Handoff — Monthly Net Return Standardization (`% a.m.`) & Dashboard Preservation

**Status:** `MONTHLY_METRICS_STANDARDIZED_DASHBOARD_PRESERVED`  
**Baseline Commit:** `9af334e`  
**Contract Version:** `1.0.0`

---

## 1. Summary of Implemented Changes (Metrics, CLI & Reports Only)

1. **Single Canonical Implementation (`tools/metrics.py` & `tools/__init__.py`):**
   - Added `compute_monthly_return_metrics(returns, min_span_days_for_compound=7)` and `compute_monthly_return_metrics_from_equity(equity_curve, min_span_days_for_compound=7)`.
   - Standardized the 7 required metrics additively onto `tools.metrics.compute_metrics(returns)`:
     - `monthly_return_pct` (`% a.m.` latest month)
     - `compound_monthly_return_pct` (normalized compound monthly return with `<7d` annualization guard)
     - `median_monthly_return_pct`
     - `monthly_returns_history` (`[{month, return_pct, obs_days, is_partial}]`)
     - `best_month` (`{month, return_pct}`)
     - `worst_month` (`{month, return_pct}`)
     - `profitable_months_pct` (`0..100`)
     - `return_last_30d_pct` (trailing 30 calendar days)
   - All pre-existing QuantStats keys (`periods`, `cumulative_return_pct`, `sharpe`, `sortino`, `calmar`, `max_drawdown_pct`, `win_rate_pct`, `profit_factor`, `var_95_pct`, `cvar_95_pct`) preserved identically.

2. **Reused Across Quant Lab (`research/quant_lab/stats.py`):**
   - `compute_performance_suite(sim_res)` directly imports and calls `tools.metrics.compute_monthly_return_metrics(daily_rets)` and attaches the standardized monthly fields additively alongside all existing metrics.

3. **Phase 10 Reports & CLI (`research/quant_lab/phase10/monthly_reporting.py`, `tools_cli.py`):**
   - Generated `research/quant_lab/artifacts/phase10_monthly_metrics_report.json` and `research/quant_lab/artifacts/phase10_summary.json` reporting Dev+Val (`< 2025-05-30`) monthly metrics for `TSM-A`, `TSM-B`, `TSM-C`, prospective TSMOM status (`AWAITING_FIRST_OBSERVATION`), and local `data/bot.db` status (`INSUFFICIENT_LOCAL_DB_TRADES`).
   - Added read-only CLI action `tools_cli.py quant-lab monthly-metrics`. Existing `tools_cli.py report` also inherits additive monthly metrics via `compute_metrics()`.

4. **Data Contracts & Future Dashboard Integration (`docs/quant-lab/phase10-monthly-metrics-contract.md`):**
   - Documented complete JSON schema (`contract_version: "1.0.0"`), exact formulas, edge-case rules (`<7d` guard, partial months), backward-compatibility guarantees, and deferred dashboard UI dependencies.

---

## 2. Preserved Historical Dev+Val Snapshot (`< 2025-05-30`, Holdout Sealed)

| Candidate | Compound `% a.m.` | Median `% a.m.` | Best Month | Worst Month | Profitable Months | Trailing 30d | Months |
|---|---|---|---|---|---|---|---|
| `TSM-A` (SOL Spot L30) | `+5.6352%` | `0.0000%` | `2023-10` (`+79.4342%`) | `2024-04` (`-24.4682%`) | `44.19%` | `+13.9611%` | `43` |
| `TSM-B` (BTC Spot L365) | `+3.3752%` | `0.0000%` | `2024-02` (`+43.2117%`) | `2025-02` (`-17.5906%`) | `37.21%` | `+11.9789%` | `43` |
| `TSM-C` (SOL Perp L30 Vol10%) | `+0.9643%` | `+0.8335%` | `2023-10` (`+9.1270%`) | `2023-02` (`-3.6283%`) | `58.14%` | `+2.0117%` | `43` |

---

## 3. Strict Preservation Verification

- **Dashboards Modified:** None (`web_dashboard.py`, `dashboard.py`, `fast_dashboard.py`, `tui/*` untouched by Phase 10).
- **Database / WebSockets / APIs / Grid Expert / Shadows:** Untouched and uninterrupted.
- **Prior Research Ledgers & Holdouts:** `1,215` ledger entries, `987` active hypotheses, `367` `registry.jsonl` records, 15 TSMOM cohorts, and Holdout `>= 2025-05-30` preserved intact.
- **Deferred Action:** Dashboard visual consumption of Contract `1.0.0` is queued for a future dedicated Dashboard Phase following functional, architectural, and visual audits.
