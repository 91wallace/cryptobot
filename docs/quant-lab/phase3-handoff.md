# Fase 3 — Handoff Consolidado (Seção 10)

```yaml
project: CryptoBot Quant Research Lab
phase: 3
baseline_commit: a09fb82
current_commit: PENDING_COMMIT
status: PHASE3_PROSPECTIVE_TRACKER_READY_AND_CARRY_ECONOMICALLY_UNATTRACTIVE

tsmom:
  frozen_candidates: "TSM-A (SOL Spot 1D L30, 246074d1fdd93670), TSM-B (BTC Spot 1D L365, a17e135e4f334065), TSM-C (SOL Perp 1D L30 Vol10%, 654e280fa939d4e3)"
  prospective_start_utc: "2026-11-29T13:27:27+00:00 (first eligible closed 1D candle >= 2026-11-30T00:00:00+00:00)"
  tracker_operational: true
  registered_cohorts: "15 independent 1,000 USDT cohorts (9 strategy cohorts: 1.0x primary + 0.50x/0.25x secondary risk + 6 prospective controls)"
  observations: "0 real-time prospective observations (first candle 2026-11-30T00:00Z not yet closed as of 2026-11-29T13:50Z; 0 fabricated observations)"
  confirmation_protocol: "Pre-registered O'Brien-Fleming milestones (60d/120d/180d TSM-A/C; 180d/365d TSM-B), min N_eff 120/250, cumulative BH-FDR across 355 records"
  statistical_status: "INCONCLUSIVE (awaiting prospective closed candles > 2026-11-30T00:00Z)"

funding_carry:
  idle_capital_yield: "Tested hypothetical stylized 0%-8% APY with 24h T+1 redemption lag, 2 bps transfer cost, 5% haircut & 15% tax sensitivity"
  incremental_return: "Negative vs 4% APY cash benchmark across ALL assets: ETH -1.3401%, SOL -0.5321%, BTC -1.342%"
  execution_risk: "Non-atomic Spot+Perp: single-leg failure breaches 5% naked cap (~48-50% equity unhedged for 1h); 1h sequential lag destroys PnL (-81% to -92%)"
  stress_results: "Funding -50% or costs 2x turns net return negative; SOL permanent carry liquidated under isolated margin (2024-11-06) and -24.41% under cross-margin"
  economic_viability: "ECONOMICALLY_UNATTRACTIVE_UNDER_TESTED_CONDITIONS (statistical PROMISING_RESEARCH preserved, rejected economically vs idle cash)"

future_research:
  qlib: "MIT, local repo present, DEFERRED until clean 24/7 crypto calendar adapter & prospective TSMOM milestone"
  rd_agent: "MIT, local repo present, DEFERRED_NOT_ENABLED (requires Docker + LLM budget + strict FDR guard)"
  order_flow_data: "Q08 remains DATA_INSUFFICIENT (121.12s SOLUSDTM only; requires >=30-90d multi-asset WS L2+trades, ~10-25 GB compressed)"
  volatility_data: "Q06 remains DATA_INSUFFICIENT (requires Deribit/Tardis historical IV surface & Greeks, ~5-20 GB/yr)"

portfolio:
  grid_complementarity: "Read-only historical alignment (210d): low corr with GE_DYNAMIC_CAP8 (0.11..0.21), prospective schema prepared"
  concentration_risk: "TSM-A and TSM-C both trade SOL (corr=0.6832); combining GE_DYNAMIC_CAP8 + TSM-A + TSM-C creates 100% SOL concentration"

validation:
  holdouts_preserved: true
  immutable_configs: "cohorts_manifest.json SHA-256 lock intact (d65bba8d5c6cd4a5)"
  engine_independence: "Native Rust/Cython NautilusTrader audit completed (TSM-A 591.56% vs ExecLF 897.71%, TSM-B 301.32% vs 307.02%, TSM-C 42.69% vs 51.79%)"
  audit_integrity: "Append-only SHA-256 observation hash chain valid, 0 duplicates, 355 cumulative registry records preserved"

operations:
  grid_expert_modified: false
  grid_expert_interrupted: false
  archived_strategies_preserved: true
  paper_trading_deployed: false
  real_capital_authorized: false
```
