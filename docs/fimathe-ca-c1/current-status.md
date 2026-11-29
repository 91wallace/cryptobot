# Estado Atual — Fimathe CA+C1 (`STRAT_FIMATHE_CA_C1_V1`)

- **Status:** `PHASE_2_COMPLETE_EDGE_NOT_DEMONSTRATED`
- **Strategy ID:** `STRAT_FIMATHE_CA_C1_V1`
- **Backtester Version:** `2.0.0`
- **Baseline Hash (Fase 1 Congelada):** `a525ccc4dd5afe8e`
- **Checkpoint Fase 1:** `d6425f4`
- **Paper Trading / Capital Real:** `false` / `false` (não autorizado)

---

## Handoff Obrigatório (Fase 2 — Seção 19)

```yaml
project: Fimathe CA+C1
strategy_id: STRAT_FIMATHE_CA_C1_V1
phase: 2
baseline_commit: d6425f4
current_commit: PENDING_SELECTIVE_COMMIT
backtester_version: 2.0.0
status: PHASE_2_COMPLETE_EDGE_NOT_DEMONSTRATED

pcm_continuity:
  original_deadlock: Cycle #635 after trade #634 (2025-11-03 03:50 UTC TP1 @ 176.625); box [172.55, 178.61] H=3.03 C1=DOWN; bar #97870 (2025-11-03 15:25 UTC, range=8.40=11.6x ATR, ext=78.71%) entered AGUARDANDO_RETORNO_CAIXA permanently
  lost_history: 49,298 bars (33.50%) in Dev+Val 70%; 112,369 bars (53.45%) in 730d
  K0_legacy: trades=634, net=-13.16%, gross=+32.24%, PF=0.9409, eligible=66.50%, stalled=49,297
  K1_new_channel: trades=788, net=-36.67%, gross=+6.77%, PF=0.8554, eligible=100.0%, stalled=0
  K2_abort_restart: trades=971, net=-38.49%, gross=+20.15%, PF=0.8734, eligible=100.0%, stalled=0
  K3_expiration: exp4=-47.43% (987t), exp12=-11.55% (980t, +56.93% gross, PF=0.9657), exp24=-36.34% (1072t); eligible=100.0%, stalled=0
  K4_daily_reanchor: trades=996, net=-17.15%, gross=+56.39%, PF=0.9530, eligible=100.0%, stalled=0
  selected_policy: K3_WAIT_EXP_12 (config_hash=ad8d269f90609574)
  remaining_stalls: 0 across all K1..K4 policies (100% history eligible)

financial_reconciliation:
  gross_return: +32.236% on K0 634 trades (+56.933% on K3_WAIT_EXP_12 980 trades)
  zero_cost_return: Eval A fixed-634 replay=+32.236% (no equity drift); Eval B K0 sequential=+50.984% (K3_12 sequential=+109.416%)
  net_return: K0 C1=-13.158% (C2=-2.977% fixed / -1.886% seq); K3_12 C1=-11.550%
  fixed_trade_replay: Verified C0=+32.236%, C1=-13.158%, C2=-2.977% on identical 634 trades
  sequential_simulation: Verified equity-dependent 1%-risk compounding explains +50.984% vs +32.236%
  cost_attribution: K0 C1 fees=363.30, spread=30.27, slip=60.55, funding=+0.18; K3_12 C1 fees=547.78, spread=45.65, slip=91.30, funding=-0.11

datasets:
  assets: [SOL/USDT:USDT, BTC/USDT:USDT, ETH/USDT:USDT, BNB/USDT:USDT]
  timeframes: [5m, 15m (causal 3-bar UTC aggregation)]
  exchanges: binanceusdm historical proxy aligned to 730d + KuCoin Futures live contract specs
  coverage: 210,240 5m bars (730d), 70,079 15m bars, 100.0% 8h funding coverage per asset
  data_quality: 0 gaps, 0 duplicates, 0 NaNs, strict UTC monotonicity verified
  contract_specs: SOLUSDTM (0.1 / 0.001 / 0.7% MM), XBTUSDTM (0.001 / 0.1 / 0.4% MM), ETHUSDTM (0.01 / 0.01 / 0.5% MM), BNBUSDTM (0.01 / 0.01 / 0.7% MM)

execution:
  C0_zero_cost: K3_12 SOL M5 +109.42% (PF 1.2172, +0.0798R)
  C1_taker_taker: K3_12 SOL M5 -11.55% (PF 0.9657, -0.0103R)
  C2_taker_maker: K3_12 SOL M5 +4.77% (PF 1.0132, +0.0082R)
  C3_conservative_maker: K3_12 SOL M5 +8.82% (PF 1.0243, +0.0121R); fails across other 7 asset-TF cells (-2.33% to -67.98%)
  C4_stress: K3_12 SOL M5 C4a(1.5x/2x)=-42.19%, C4b(2x/3x)=-61.39%, C4c(1-bar delay)=-5.42%
  partial_fills: SOL M5 C3=2, SOL M15 C3=1, ETH M5 C3=1, BNB M5 C3=4
  missed_tp_touches: SOL M5 C3=5, SOL M15 C3=2, BTC M5 C3=8, BTC M15 C3=6, ETH M5 C3=7, ETH M15 C3=7, BNB M5 C3=15, BNB M15 C3=2
  funding: Real 8h historical funding applied across all assets

economic_edge:
  pcm_gross_expectancy: +0.0709R/+0.0747R (SOL M5 C1/C3); -0.0330R to +0.0374R across all other cells
  pcm_net_expectancy: 15/16 cells negative (-0.0039R to -0.1673R); SOL M5 C3 +0.0121R (not significant)
  sequential_random_control: PCM beats 5-seed sequential random direction by +0.0087R..+0.0747R, but payoff asymmetry prevents net profitability
  cost_to_box: M5 7.7%-18.9% vs M15 4.4%-10.1%; max_cost_to_box filters did not produce positive net edge
  breakout_extension: 0.15/0.25 degraded SOL M5 C3 (-15.59% / -10.41% vs +8.82% at 0.35)
  confidence_intervals: SOL M5 C3 95% CI [-0.0413R, +0.0644R] (p_gt_0=0.656); all other 15 cells negative mean
  fdr_adjustment: Benjamini-Hochberg across 16 cells -> q_fdr=1.000 for all 16 cells (0 significant)

pcm_results:
  SOL:
    M5: C1 -11.55% (-0.0103R, PF 0.9657) | C3 +8.82% (+0.0121R, PF 1.0243)
    M15: C1 -13.70% (-0.0453R, PF 0.8903) | C3 -9.79% (-0.0305R, PF 0.9238)
  BTC:
    M5: C1 -73.53% (-0.1673R, PF 0.6121) | C3 -65.19% (-0.1328R, PF 0.6725)
    M15: C1 -20.34% (-0.0720R, PF 0.8179) | C3 -15.75% (-0.0536R, PF 0.8630)
  ETH:
    M5: C1 -55.21% (-0.1003R, PF 0.7813) | C3 -51.92% (-0.0909R, PF 0.8074)
    M15: C1 -8.00% (-0.0273R, PF 0.9356) | C3 -2.33% (-0.0039R, PF 0.9821)
  BNB:
    M5: C1 -74.37% (-0.1312R, PF 0.6675) | C3 -67.98% (-0.1072R, PF 0.7240)
    M15: C1 -16.40% (-0.0492R, PF 0.8710) | C3 -10.72% (-0.0301R, PF 0.9174)

abertura_dia:
  M5_TP1: C1 -60.88% (-0.1954R) | C3 -56.83% (-0.1748R)
  M5_TP2: C1 -63.64% (-0.2141R) | C3 -62.23% (-0.2055R)
  M15_TP1: C1 -24.88% (-0.0834R) | C3 -21.93% (-0.0701R)
  M15_TP2: C1 -25.33% (-0.0964R) | C3 -24.04% (-0.0904R)
  breakeven_after_TP1: Price BE triggered 134x (M5) and 91x (M15) on TP2, realizing negative net PnL after costs

tres_sessoes:
  virtual_positions: Up to 3 independent logical machines (ASIA, LONDRES, NOVA_YORK)
  one_way_compatibility: INCOMPATIBLE when opposite legs overlap (4,580 bars in Dev+Val; 1,932 in Frozen Test)
  hedge_mode_compatibility: Requires separate long/short netting management; still cannot isolate same-direction sessions
  remaining_limitations: Net expectancy strictly negative (-0.1281R Dev+Val, -0.1664R Test)

risk:
  configured_risk: 1.0% per trade (0.5% checked on SOL M5 C3 -> +5.63%, DD 10.45%), max 5x leverage, max 3% aggregate
  effective_risk: <= 1.000% enforced across all trades
  payoff: 0.5139 to 0.7210 across all 16 PCM cells (structural asymmetry < 1.0)
  breakeven_win_rate: 58.11% to 66.05% across all 16 PCM cells
  max_drawdown: 15.84% to 74.98% across 16 cells (22.02% on SOL M5 C3; 10.45% at 0.5% risk)
  margin_constraints: Verified KuCoin specs per asset enforced

validation:
  development: 50% (0..105,120 5m; 0..35,039 15m)
  validation: 20% (105,120..147,168 5m; 35,039..49,055 15m)
  walk_forward: 4 windows in Dev+Val (SOL M5 C3 2/4 positive; ETH M15 C3 2/4 positive; BTC M15 C3 0/4 positive)
  frozen_periods_preserved: BTC, ETH, BNB final 30% strictly untouched (0 queries)
  state_continuity: Verified reset vs continuous across boundaries without silent trade exclusion
  multiple_testing_control: Benjamini-Hochberg FDR (alpha=0.10) across 16 pre-registered cells
  experiment_count: 212 sequential backtest runs (plus 3 fixed-trade replays and 2 event studies)

candidates:
  edge_not_demonstrated: 16/16 multi-asset x multi-TF x cost cells
  inconclusive: 0/16 (all cells N_eff >= 232)
  promising_research: 0/16
  robust_candidates: 0/16
  primary_candidate: NONE

tests:
  fimathe_passed: 13/13 passed in tests/test_fimathe_ca_c1.py
  apex_regressions: 16/16 test functions (37 checks) passed in tests/test_apex_backtester.py
  grid_regressions: 23/23 passed in tests/test_grid_backtester_v2.py (13), test_grid_phase14.py (6), test_grid_phase15.py (4)

operations:
  grid_expert_modified: false
  grid_expert_interrupted: false
  legacy_apex_restarted: false
  paper_trading_deployed: false
  real_capital_authorized: false

identified_defects:
  - Geometric payoff (0.51-0.72) requires >58%-66% breakeven win rate due to entry beyond Box_top/bottom + 0.05H SL buffer + 0.10H TP shrink, neutralizing PCM's directional lift after realistic fees/slippage.
  - K1_CRIAR_NOVO_CANAL distorts CA width when seeding from extreme Kid Bengala bars (+6.77% gross vs +56.93% under K3_WAIT_EXP_12).
  - TRES_SESSOES opposing-leg overlaps (4,580 bars Dev+Val) are incompatible with KuCoin Futures one-way accounts.

rejected_hypotheses:
  - PCM continuity under K1_CRIAR_NOVO_CANAL (-36.67%) and K2_ABORTAR_CICLO (-38.49%)
  - K3 expiration horizons 4 bars (-47.43%) and 24 bars (-36.34%)
  - Multi-asset/M15 generalization of Fimathe CA+C1 PCM (BTC/ETH/BNB negative across all 12 cells)
  - Cost-to-box filtering (10%/15%/20%) and tighter breakout extensions (0.15/0.25) on SOL M5/M15
  - ABERTURA_DIA TP2 with post-TP1 price breakeven (-63.64% M5 / -25.33% M15)

remaining_limitations:
  - Binance Futures 5m used as 730d proxy for KuCoin Futures (aligned contracts and verified KuCoin specs applied).
  - SOL/USDT:USDT 30% tail was previously exposed in Apex/Grid; BTC/ETH/BNB 30% tails remain untouched.
  - No L2 queue simulation for maker TP beyond conservative tick penetration and partial-fill rules.

evidence_paths:
  - backtests/fimathe_ca_c1/state_machine.py
  - backtests/fimathe_ca_c1/engine.py
  - backtests/fimathe_ca_c1/event_study.py
  - backtests/fimathe_ca_c1/run_phase_2.py
  - backtests/fimathe_ca_c1/results/phase_2_1_datasets_and_deadlock.json
  - backtests/fimathe_ca_c1/results/phase_2_2_continuity_and_reconciliation.json
  - backtests/fimathe_ca_c1/results/phase_2_3_cost_models.json
  - backtests/fimathe_ca_c1/results/phase_2_4_multiasset_pcm.json
  - backtests/fimathe_ca_c1/results/phase_2_5_viability_abertura_wf.json
  - backtests/fimathe_ca_c1/results/phase_2_summary.json
  - tests/test_fimathe_ca_c1.py
  - docs/fimathe-ca-c1/strategy.md
  - docs/fimathe-ca-c1/validation-methodology.md
  - docs/fimathe-ca-c1/experiment-log.md
  - docs/fimathe-ca-c1/current-status.md

recommended_phase_3:
  - Formal archival of STRAT_FIMATHE_CA_C1_V1 under ARCHIVED_NO_ECONOMIC_EDGE_DEMONSTRATED (preserving BTC/ETH/BNB 30% holdout tails untouched), OR pivot only if a distinct entry/execution hypothesis (e.g. passive limit entry inside box to restore payoff >= 1.0) is formally specified without brute-forcing Phase 2 parameters.
```
