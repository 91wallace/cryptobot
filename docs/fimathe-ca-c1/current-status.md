# Estado Atual — Fimathe CA+C1 (`STRAT_FIMATHE_CA_C1_V1`)

- **Status Final:** `ARCHIVED_NO_ECONOMIC_EDGE_DEMONSTRATED`
- **Strategy ID:** `STRAT_FIMATHE_CA_C1_V1`
- **Backtester Version:** `3.0.0` (Fases 1 `v1.0.0`, 2 `v2.0.0` e 3 `v3.0.0` concluídas e preservadas)
- **Checkpoints Históricos:** Fase 1 `d6425f4` (`a525ccc4dd5afe8e`), Fase 2 `b29396c` (`ad8d269f90609574`)
- **Paper Trading / Capital Real:** `false` / `false` (explicitamente rejeitados)

---

## Handoff Obrigatório (Fase 3 — Seção 18)

```yaml
project: Fimathe CA+C1
strategy_id: STRAT_FIMATHE_CA_C1_V1
phase: 3
phase1_commit: d6425f4
phase2_commit: b29396c
backtester_version: 3.0.0
final_status: ARCHIVED_NO_ECONOMIC_EDGE_DEMONSTRATED

datasets:
  provider: HistData (histdata.com, direct HTTPS ZIPs; Dukascopy timed out locally)
  assets: [XAUUSD, EURUSD, GBPUSD]
  timeframes: [1m, 5m (causal complete bins), 15m (causal complete bins)]
  span_utc: "2021-01-03 to 2025-12-31 (5 years)"
  bars_m1_m5_m15:
    XAUUSD: [1726249, 344958, 114763]
    EURUSD: [1809228, 356706, 115876]
    GBPUSD: [1808257, 357051, 116353]
  real_bid_ask_ticks:
    XAUUSD_2025_Q1: 17049249 ticks (median spread 0.530, mean 0.541, p90 0.640 USD)
    EURUSD_2025_01_02: 4336496 ticks (median spread 0.00004, mean 0.000043, p90 0.00007)
    GBPUSD_2025_01_02: 4853370 ticks (median spread 0.00009, mean 0.000098, p90 0.00012)
  data_integrity: 0 duplicates, 0 NaNs, 0 price anomalies, 260 weekend closures preserved without synthetic fill

market_mechanics:
  broker_reference: IC_MARKETS_RAW_ECN_REF ($7/lot RT commission, Bid OHLC + Bid/Ask spread execution without double counting)
  dst_sessions: IANA zones Asia/Tokyo 09:00, Europe/London 08:00, America/New_York 08:00 and 18:00/17:00 rollover
  swap_rollover: 17:00 America/New_York (3x Wednesday)
  min_lot_impact: XAUUSD 0.01 lot ($1/USD) triggered 212..4656 min-lot rejections on wide boxes at $1,000 capital (1% risk)

results_dev_val_70pct:
  total_unique_configurations: 66 (30 baselines + 36 flip variants)
  promising_research_count: 0
  inconclusive_count: 1 (XAUUSD PCM_K0_M15: 32 trades, N_eff=17.8, net=-0.38%, PF=0.9649, q_fdr=1.0)
  edge_not_demonstrated_count: 65
  bh_fdr_alpha_0_10_discoveries: 0 (q_fdr=1.000 across all 66 configurations)
  event_study_vs_random: Random sequential direction matched or beat CA+C1 in 9/12 pair-TF-mode studies
  dst_vs_fixed_utc: Neither DST-aware anchors nor fixed-UTC controls showed positive net expectancy
  pcm_m1: Severely negative across all pairs (-49.62% to -96.08%; cost_in_r=0.134..0.289R)
  flips_v1_v2_v3: Post-stop flips triggered 132..258 consecutive double-stops and deepened maxDD (up to 91.15%); V3 post-TP1 did not create positive net edge
  tick_touch_vs_close_xauusd_q1_2025: TOQUE_PRECO=-12.04% (-0.2779R, PF 0.527, 61.4% SL) vs FECHAMENTO_CANDLE=-11.32% (-0.2899R, PF 0.483, 56.6% SL)
  walk_forward_and_stress_top4: All 4 failed cost stress scenarios (spread/comm 1.5x/2.0x, slippage 3 ticks)

frozen_holdout_status:
  xauusd_eurusd_gbpusd_30pct_consulted: false (strictly untouched)
  btc_eth_bnb_30pct_consulted: false (strictly untouched from Phase 2)

preserved_hashes:
  phase1_baseline: a525ccc4dd5afe8e
  phase2_pcm_k3_12: ad8d269f90609574

tests:
  fimathe_passed: 17/17 in tests/test_fimathe_ca_c1.py
  apex_regressions: 16/16 in tests/test_apex_backtester.py
  grid_regressions: 23/23 in tests/test_grid_backtester_v2.py + test_grid_phase14.py + test_grid_phase15.py

operations:
  grid_expert_modified: false
  grid_expert_interrupted: false
  legacy_apex_restarted: false
  paper_trading_authorized: false
  real_capital_authorized: false

conclusion:
  verdict: Definite research archival (ARCHIVED_NO_ECONOMIC_EDGE_DEMONSTRATED). Canonical Fimathe CA+C1 geometric channel breakout exhibits ~0 gross predictive edge (random-like directionality) paired with structural payoff < 1.0 (BE WR ~58-66%) that cannot overcome realistic maker/taker fees or Bid/Ask spreads across Crypto, Gold, or Forex.
```
