# Estado Atual — Fimathe CA+C1 (`STRAT_FIMATHE_CA_C1_V1`)

- **Status:** `PHASE_1_COMPLETE_NO_NET_EDGE_IN_BASELINE`
- **Strategy ID:** `STRAT_FIMATHE_CA_C1_V1`
- **Backtester Version:** `1.0.0`
- **Baseline Hash:** `a525ccc4dd5afe8e`
- **Checkpoint Git:** *(será atualizado após commit seletivo)*
- **Paper Trading / Capital Real:** `false` / `false` (estritamente pesquisa local)

---

## Handoff Obrigatório (Seção 18)

```yaml
project: Fimathe CA+C1
strategy_id: STRAT_FIMATHE_CA_C1_V1
phase: 1
status: PHASE_1_COMPLETE_NO_NET_EDGE_IN_BASELINE
checkpoint_commit: PENDING_SELECTIVE_COMMIT
backtester_version: 1.0.0
baseline_hash: a525ccc4dd5afe8e

specification:
  canonical_path: docs/fimathe-ca-c1/strategy.md
  rules_implemented:
    - CA formation from 4 closed candles using full wicks (H = max_high - min_low, reject H <= 0 / NaN)
    - C1 projection UP (Box_top=CA_high+H, Box_bottom=CA_low) and DOWN (Box_top=CA_high, Box_bottom=CA_low-H) with Box_height=2H invariant
    - Box breakout entry (LONG > Box_top, SHORT < Box_bottom), continuity and opposite-side breakouts
    - Kid Bengala causal ATR(14) opening restart and symmetric 0.35*2H breakout guard (ESPERAR_RETORNO_CAIXA, CRIAR_NOVO_CANAL, ABORTAR_CICLO)
    - Geometric SL (Box +/- 0.05*H), TP1 (+/- 2H shrink 0.05*2H), TP2 (+/- 4H shrink 0.05*2H), no premature BE before TP1
    - Three operational modes (ABERTURA_DIA, TRES_SESSOES, PCM) and configurable flips (disabled in baseline, prohibited in PCM)
  interpretation_decisions:
    - C1 establishment candle cannot simultaneously trigger entry (causal convention 5.1)
    - Strict inequality for breakouts; equality with boundary does not trigger; no repeated signals while outside box
    - Causal ATR(14) evaluated at t-1 (atr[t-1]) for Kid Bengala on bar t
    - Unentered cycles expire on next temporal trigger in ABERTURA_DIA/TRES_SESSOES; open positions never closed by session change
    - Experimental UTC anchors 00:00 (Asia), 08:00 (London), 13:00 (NY)
    - Non-retroactive next-bar-open execution for entries and flips
  unresolved_ambiguities:
    - Classic 50% sustained/consecutive-loss filter left DESATIVADO pending full algorithmic definition
    - M15-to-M5 distorted-H fallback implemented as disabled flag pending objective quantitative threshold
    - PCM mode lacks explicit max-wait expiration for AGUARDANDO_RETORNO_CAIXA when price trends away permanently

state_machine:
  deterministic: true
  causal: true
  prefix_invariance: verified_identical_across_all_3_modes_under_extreme_future_shock
  transitions_verified: 9/9 pytest unit and integration tests passed in tests/test_fimathe_ca_c1.py

geometry:
  ca_formation: 4 closed candles max(high)-min(low), H>0
  c1_projection: +1.0*H or -1.0*H from CA boundaries
  box_height: 2.0*H invariant enforced
  stop_loss: Box opposite bound +/- 0.05*H
  take_profit_1: Box breakout bound +/- (2.0*H - 0.05*2.0*H)
  take_profit_2: Box breakout bound +/- (4.0*H - 0.05*2.0*H)

modes:
  abertura_dia: implemented_and_evaluated (F0/F3)
  tres_sessoes: implemented_and_evaluated (F1/F4, 3 independent logical machines + central risk cap)
  pcm: implemented_and_evaluated (F2/F5, TP1 only, flips prohibited, causal exit candle 1/4)

kid_bengala:
  opening_behavior: RESTART_AFTER_ANOMALOUS_CANDLE (excludes anomalous bar, causal ATR[t-1] > 2.5x)
  breakout_behavior: ESPERAR_RETORNO_CAIXA in baseline (CRIAR_NOVO_CANAL and ABORTAR_CICLO implemented & tested)
  rejected_signals: Dev+Val F0=84, F1=360, F2=113 breakout rejections; F0=64, F1=168, F2=260 formation restarts
  incremental_value: Positive in PCM (F2 -13.16% vs F5 -27.53% Dev+Val; -8.42% vs -18.99% Frozen Test); negligible/mixed in ABERTURA_DIA & TRES_SESSOES

event_study:
  events: ABERTURA_DIA n=504 (n_eff=390.9); TRES_SESSOES n=1481 (n_eff=1336.9); PCM sequential n=634 (n_eff=518.1) in Dev+Val 70%
  directional_edge: Negative net expectancy across all event universes after costs
  tp1_before_sl: ABERTURA_DIA 51.39%, TRES_SESSOES 55.98%, PCM 60.09%
  tp2_before_sl: ABERTURA_DIA 30.95%, TRES_SESSOES 35.72%
  continuity_breakouts: ABERTURA_DIA n=256 TP1=56.25% NetR=-0.1059; TRES_SESSOES n=831 TP1=55.96% NetR=-0.1249
  opposite_breakouts: ABERTURA_DIA n=248 TP1=46.37% NetR=-0.2618; TRES_SESSOES n=650 TP1=56.00% NetR=-0.1223
  random_control: Matched hour/vol/side random NetR=-0.1102 (Abertura), -0.0667 (Sessoes) — outperforms CA+C1
  donchian_control: Causal Donchian-8 n=1941 TP1=42.97% GrossR=+0.0261 NetR=-0.1007 — outperforms CA+C1
  statistical_uncertainty: Stationary bootstrap 95% CI NetR strictly negative for F0/F1/F3/F4; F2_PCM Dev+Val [-0.0827, +0.0453] (p_gt_0=0.258)

baselines:
  F0_abertura: Dev+Val trades=480 net=-60.88% PF=0.6240 ExpR=-0.1954 DD=61.81% | Test trades=200 net=-27.98% PF=0.6196 ExpR=-0.1625 DD=30.13%
  F1_sessoes: Dev+Val trades=1439 net=-84.03% PF=0.7370 ExpR=-0.1281 DD=85.05% | Test trades=597 net=-63.27% PF=0.6087 ExpR=-0.1664 DD=63.45%
  F2_pcm: Dev+Val trades=634 net=-13.16% gross=+32.24% PF=0.9409 ExpR=-0.0186 DD=22.20% | Test trades=186 net=-8.42% gross=+10.34% PF=0.8831 ExpR=-0.0441 DD=14.21%
  F3_abertura_no_kid: Dev+Val trades=481 net=-59.69% PF=0.6264 ExpR=-0.1904 DD=60.53% | Test trades=191 net=-17.57% PF=0.7382 ExpR=-0.1001 DD=22.43%
  F4_sessoes_no_kid: Dev+Val trades=1463 net=-85.64% PF=0.7179 ExpR=-0.1343 DD=86.52% | Test trades=597 net=-57.76% PF=0.6364 ExpR=-0.1427 DD=58.46%
  F5_pcm_no_kid: Dev+Val trades=476 net=-27.53% PF=0.8232 ExpR=-0.0660 DD=34.26% | Test trades=164 net=-18.99% PF=0.7203 ExpR=-0.1271 DD=21.93%

risk:
  configured_risk: 1.0% per trade (risk_pct=0.01), max 3.0% aggregate (max_concurrent_risk_pct=0.03), max 5x leverage
  effective_risk: Verified <= 1.000% across all trades (mean 0.967%-0.994%)
  aggregated_risk: Enforced across TRES_SESSOES with pending reservations (F1 rejected 2 trades in Dev+Val)
  margin_constraints: KuCoin SOLUSDTM 0.1 SOL step, >=1 contract, >=5 USDT notional, maintMargin 0.007 enforced
  position_sizing: Cost-inclusive risk-per-unit sizing, floor contract quantization, zero forced min-lots

execution:
  fees: maker=0.02%, taker=0.06% (baseline uses taker entry & exit)
  spread: half_spread=0.005% per side (0.01% round-trip)
  slippage: 0.01% per side (0.02% round-trip)
  funding: Real 8h Binance/KuCoin funding applied to open positions across settlement timestamps (100% coverage)
  intrabar_ambiguity: 0 ambiguous bars observed across all F0..F5 runs (CONSERVATIVE_SL_FIRST == OPTIMISTIC_TP_FIRST)

validation:
  development: 50% (105,120 bars, 2024-11-28..2025-11-28)
  validation: 20% (42,048 bars, 2025-11-28..2026-04-23) evaluated both reset and continuous
  frozen_test: 30% (63,072 bars, 2026-04-23..2026-11-28) read-only post-hoc (prior SOL exposure disclosed)
  independent_holdout: BTC/USDT:USDT, ETH/USDT:USDT, BNB/USDT:USDT final 30% remain completely untouched (0 queries)
  walk_forward: 4 chronological windows in Dev+Val (F0 0/4 positive, F1 0/4 positive, F2 1/4 positive W2 +11.46%)

tests:
  fimathe_passed: 9/9 passed in tests/test_fimathe_ca_c1.py
  apex_regressions: 21/21 passed in tests/test_apex_backtester.py
  grid_regressions: 18/18 passed in tests/test_grid_backtester_v2.py, test_grid_phase14.py, test_grid_phase15.py

operations:
  grid_expert_modified: false
  grid_expert_interrupted: false
  legacy_apex_restarted: false
  paper_trading_deployed: false
  real_capital_authorized: false

identified_defects:
  - In PCM mode (no temporal trigger), ESPERAR_RETORNO_CAIXA deadlocks the state machine indefinitely if price trends away without returning to the old box (observed after trade #634 on 2025-11-03 in F2_PCM Dev+Val/full_730d).
  - Geometric payoff is structurally asymmetric below 1.0 (~0.58-0.63) because breakout entry beyond Box_top/Box_bottom places SL > 2.05H away while TP1 is < 1.90H away.
  - TRES_SESSOES generates 4,580 bars of simultaneous opposing LONG+SHORT exposure in Dev+Val, incompatible with KuCoin Futures one-way consolidated positioning.

limitations:
  - Phase 1 baseline evaluated only SOL/USDT:USDT 5m with TAKER_CONSERVATIVE TP1 and flips disabled.
  - SOL/USDT:USDT 5m 730d was previously inspected in Apex Phase 1; BTC/ETH/BNB 30% tails remain untouched.
  - No L2 orderbook queue simulation (mitigated by conservative taker assumption and maker-TP sensitivity check).

evidence_paths:
  - backtests/fimathe_ca_c1/configs/fimathe_ca_c1_baseline.json
  - backtests/fimathe_ca_c1/state_machine.py
  - backtests/fimathe_ca_c1/engine.py
  - backtests/fimathe_ca_c1/event_study.py
  - backtests/fimathe_ca_c1/run_phase_1.py
  - backtests/fimathe_ca_c1/results/phase_1_1_audit_and_dataset.json
  - backtests/fimathe_ca_c1/results/phase_1_2_event_study.json
  - backtests/fimathe_ca_c1/results/phase_1_3_baselines_f0_f5.json
  - backtests/fimathe_ca_c1/results/phase_1_4_validation_splits.json
  - backtests/fimathe_ca_c1/results/phase_1_summary.json
  - tests/test_fimathe_ca_c1.py
  - docs/fimathe-ca-c1/strategy.md
  - docs/fimathe-ca-c1/validation-methodology.md
  - docs/fimathe-ca-c1/experiment-log.md
  - docs/fimathe-ca-c1/current-status.md

recommended_phase_2:
  - Define and test an objective cycle-expiration policy for AGUARDANDO_RETORNO_CAIXA in PCM (or compare CRIAR_NOVO_CANAL / ABORTAR_CICLO)
  - Evaluate higher timeframes (15m) and untouched multi-asset Dev+Val universes (BTC/ETH/BNB, preserving 30% tails) to test whether wider channels overcome transaction cost drag
  - Evaluate TP_2 with post-TP1 breakeven, maker-limit TP execution, and explicit FDR control across any Phase 2 hypotheses
```
