# Phase 10 — Monthly Net Percentage Return (`% a.m.`) Data Contract & Dashboard Integration Specification

**Contract Version:** `1.0.0`  
**Status:** `MONTHLY_METRICS_STANDARDIZED_DASHBOARD_PRESERVED`  
**Baseline Commit:** `9af334e`  
**Canonical Implementation:** `tools/metrics.py` (`compute_monthly_return_metrics`, `compute_monthly_return_metrics_from_equity`)

---

## 1. Design Principles & Preservation Guarantee

1. **Single Source of Truth (DRY):** All monthly net percentage return calculations live exclusively in `tools/metrics.py` and are reused by `research/quant_lab/stats.py`, `research/quant_lab/phase10/monthly_reporting.py`, and `tools_cli.py`. No competing parallel engine was created.
2. **Additive & Backward-Compatible:** Every existing key in `tools.metrics.compute_metrics()` and `research.quant_lab.stats.compute_performance_suite()` remains untouched in name, type, and semantics.
3. **Strict Dashboard Preservation:** No visual, layout, navigation, API, WebSocket, or database schema files (`web_dashboard.py`, `dashboard.py`, `fast_dashboard.py`, `tui/*`, `data/bot.db`) were modified in Phase 10.

---

## 2. Canonical JSON Schema (`monthly_metrics`)

```json
{
  "contract_version": "1.0.0",
  "monthly_return_pct": 4.125,
  "compound_monthly_return_pct": 2.841,
  "median_monthly_return_pct": 2.310,
  "monthly_returns_history": [
    {
      "month": "2026-01",
      "return_pct": 2.310,
      "obs_days": 31,
      "is_partial": false
    }
  ],
  "best_month": {
    "month": "2026-02",
    "return_pct": 6.420
  },
  "worst_month": {
    "month": "2026-03",
    "return_pct": -1.850
  },
  "profitable_months_pct": 66.67,
  "return_last_30d_pct": 4.125,
  "months_count": 3,
  "profitable_months_count": 2,
  "span_days": 90,
  "annualization_guard_applied": false
}
```

### Field Reference & Formulas

| Field | Type | Unit / Scale | Formula & Edge-Case Semantics |
|---|---|---|---|
| `contract_version` | `string` | SemVer | Fixed `"1.0.0"` for schema negotiation by future UI/API consumers. |
| `monthly_return_pct` | `float \| null` | `% a.m.` (4 dec) | Net compounded return of the latest calendar month in `monthly_returns_history`: `((prod(1 + r_t)) - 1) * 100`. `null` if series is empty. |
| `compound_monthly_return_pct` | `float \| null` | `% a.m.` (4 dec) | Compound geometric monthly mean normalized over elapsed calendar days: `((prod(1 + r_t))^(30.4375 / span_days) - 1) * 100`, where `30.4375 = 365.25 / 12`. Set to `null` when `span_days < 7` (`annualization_guard_applied = true`). Returns `-100.0` if total capital factor `<= 0`. |
| `median_monthly_return_pct` | `float \| null` | `% a.m.` (4 dec) | Median of `return_pct` across all calendar months in `monthly_returns_history`. `null` if empty. |
| `monthly_returns_history` | `list[object]` | Ordered `YYYY-MM` | Chronological per-month objects: `month` (`YYYY-MM`), `return_pct` (`%`), `obs_days` (unique UTC calendar days observed), `is_partial` (`obs_days < calendar_days_in_month`). |
| `best_month` | `object \| null` | `{"month", "return_pct"}` | Month entry with maximum `return_pct` (tie-broken chronologically toward latest month). `null` if empty. |
| `worst_month` | `object \| null` | `{"month", "return_pct"}` | Month entry with minimum `return_pct`. `null` if empty. |
| `profitable_months_pct` | `float \| null` | `%` (`0.0..100.0`, 2 dec) | `profitable_months_count / months_count * 100`, counting months with strictly `return_pct > 0.0`. `null` if empty. |
| `return_last_30d_pct` | `float \| null` | `%` (4 dec) | Net compounded return across the trailing 30 calendar days (`ts >= max_day - 29 days`). `null` if empty. |
| `months_count` | `int` | Count | Length of `monthly_returns_history`. |
| `profitable_months_count` | `int` | Count | Number of months with `return_pct > 0.0`. |
| `span_days` | `int` | Calendar days | `(max_day - min_day).days + 1` on clean UTC timestamps. |
| `annualization_guard_applied` | `bool` | Flag | `true` when `0 < span_days < min_span_days_for_compound` (default `7`), preventing misleading extrapolated `% a.m.` figures on short windows. |

---

## 3. Producer Interfaces (Current Phase 10 Exposure)

1. **`tools.metrics.compute_monthly_return_metrics(returns, min_span_days_for_compound=7)`** — Core canonical function accepting a return `pd.Series`.
2. **`tools.metrics.compute_monthly_return_metrics_from_equity(equity_curve, min_span_days_for_compound=7)`** — Resamples equity to daily UTC close (`resample("1D").last()`) and delegates to `compute_monthly_return_metrics`.
3. **`tools.metrics.compute_metrics(returns)`** — Adds the top-level fields (`monthly_return_pct`, `compound_monthly_return_pct`, `median_monthly_return_pct`, `monthly_returns_history`, `best_month`, `worst_month`, `profitable_months_pct`, `return_last_30d_pct`) plus nested `monthly_metrics` alongside all legacy QuantStats keys.
4. **`research.quant_lab.stats.compute_performance_suite(sim_res)`** — Additively appends all standardized monthly keys alongside existing performance/inference keys (`cagr_pct`, `sharpe`, `sharpe_ci_low`, `sharpe_ci_high`, etc.).
5. **CLI (`tools_cli.py`):**
   - `tools_cli.py report` — Outputs `compute_metrics()` JSON including the additive monthly fields.
   - `tools_cli.py quant-lab monthly-metrics` — Read-only summary combining local `bot.db`, preserved TSMOM historical Dev+Val curves, and TSMOM prospective cohort status.
6. **Artifacts:**
   - `research/quant_lab/artifacts/phase10_monthly_metrics_report.json`
   - `research/quant_lab/artifacts/phase10_summary.json`

---

## 4. Deferred Dashboard Integration Register

The following integrations are **explicitly deferred** to the dedicated future Dashboard Phase (which must be preceded by functional, architectural, and visual audits):

1. **Web Dashboard (`web_dashboard.py`) & Fast Dashboard (`fast_dashboard.py`):**
   - Consume `tools.metrics.compute_monthly_return_metrics` / `phase10_monthly_metrics_report.json` to render KPI cards (`% a.m.`, Compound `% a.m.`, Median `% a.m.`, 30d `%`, Win Months `%`), Best/Worst Month badges, and a monthly heatmap/bar chart (`monthly_returns_history`) with `is_partial` indicator.
2. **Terminal UI (`tui/`):**
   - Consume the same `tools.metrics` helper read-only in TUI performance panes while keeping existing `status_bot.sh` / daily 30d PnL rules intact.
3. **Prerequisite Before Dashboard Rollout:**
   - Verify empty-state and `<7d` (`annualization_guard_applied = true` -> `"N/A"`) UI rendering so brand-new strategies or sparse `bot.db` histories do not display extrapolated monthly percentages.
