# Fase 4 — Handoff Consolidado (Seção 12)

```yaml
project: CryptoBot Quant Research Lab
phase: 4
baseline_commit: c56bdda
current_commit: PENDING_COMMIT
status: PHASE4_ALPHA_DISCOVERY_AND_GOVERNANCE_COMPLETE

tsmom:
  native_engine_audit: "Completed entry-by-entry vs independent Rust/Cython NautilusTrader: TSM-A NativeNT +591.56% vs ExecLF +897.71% (1st div >50bps due to bar_execution close vs open[t+1] fill + size rounding), TSM-B +301.32% vs +307.02% (corr 0.9984), TSM-C +42.69% vs +51.79% (native BarData omits 8h funding)"
  reconciliation: "No material defect found in frozen signal rules (246074d1fdd93670, a17e135e4f334065, 654e280fa939d4e3); 0 retrospective changes"
  frozen_candidates: "15 cohorts preserved intact with external SHA-256 anchor (external_anchor.json)"
  prospective_observations: "0 real-time observations (first full post-freeze 1D candle opens 2026-11-30T00:00Z)"
  statistical_protocol: "Calendar milestones (60/120/180/365d) strictly gated by N_eff >= 120/250 + O'Brien-Fleming + cumulative BH-FDR; causal exposure controls verified"

funding_carry:
  archived: "ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS (active research closed, statistical evidence preserved)"
  liquidation_accounting: "Confirmed SOL permanent carry -100% in Phase 2 reflected isolated Perp margin wallet halt at 2024-11-06T03:00Z (SOL 184.91 USDT), NOT loss of Spot SOL wallet; under cross-margin consolidated equity was -24.41%"

alpha_discovery:
  qlib_operational: "CryptoQlibDataProvider operational over immutable Parquet datasets (ferramentas/qlib MIT audited, targets Python <=3.12)"
  data_provider: "24/7 UTC Spot+Perp+Funding+Basis provider verified (max_close_abs_diff = 0.0 vs data_manager)"
  factors_registered: 22
  factors_tested: "132 evaluations (22/30 classical factor budget across 1d/4h horizons)"
  promising_factors: 0
  rejected_factors: 132
  model_comparisons: "Purged Val OOS (30d embargo): SingleFactor IC=-0.112, EqWt5 IC=-0.041, Ridge IC=-0.095, LightGBM IC=-0.0687"

rd_agent:
  operational: false
  hypotheses_generated: 0
  hypotheses_validated: 0
  budget_consumed: "{"classical_factors": "22/30", "rd_agent_hypotheses": "0/20", "factor_combinations": "1/5", "model_classes": "3/3"}"
  blockers: "Docker not installed, no LLM API keys configured, Python 3.13 vs 3.10-3.11 target; governed AST+causality workflow ready"

specialized_data:
  q06_requirements: "DATA_INSUFFICIENT — Deribit/Tardis options chain (IV, Greeks, bid/ask, >=2-3y, ~5-20 GB/yr)"
  q08_requirements: "DATA_INSUFFICIENT — WS L2 top-20 deltas+snapshots+trades with seq resync (~15-30 GB/30d across 4 assets; current 121.12s SOLUSDTM)"

validation:
  causality: "All 22 classical factors passed programmatic prefix-invariance verification (0 leaks)"
  holdouts_preserved: "true (AuthorizedDataGuard blocks holdout & prospective dates; 30% holdout untouched)"
  multiple_testing: "Cumulative BH-FDR applied preserving 356 prior trials; registry now holds 361 records"
  economic_viability: "Evaluated in VectorBT + Native NautilusTrader + ExecSim on Val OOS (IC alone never promoted)"
  engine_independence: "Native Rust/Cython NautilusTrader independently executed on TSM-A/B/C & Val OOS models"

operations:
  grid_expert_modified: false
  grid_expert_interrupted: false
  paper_trading_deployed: false
  real_capital_authorized: false
```
