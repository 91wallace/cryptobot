# Fase 2 — Handoff Consolidado (Seção 10)

```yaml
project: CryptoBot Quant Research Lab
phase: 2
baseline_commit: 437d402
current_commit: PENDING_COMMIT
status: PHASE2_VALIDATION_COMPLETE_NO_AUTO_DEPLOYMENT

funding_carry:
  ETH: "net=2.1327% (1000 USDT), sharpe=1.8154, intradayDD=-0.6874%, funding=54.4651 USDT, active=15.06%"
  SOL: "net=3.0264% (1000 USDT), sharpe=1.9194, intradayDD=-1.0797%, funding=65.0544 USDT, active=15.5%"
  BTC: "EXPLORATORY_SECONDARY (failed global FDR 0.1334); net=1.956%, sharpe=1.7625, intradayDD=-0.7554%"
  basis_risk: "Synchronized 1h Spot+Perp MtM: observed basis p01..p99 ETH [-8.5, +10.3] bps (min -252.3 bps), SOL [-19.3, +12.7] bps (min -2391.2 bps FTX/2022 shock); neutralizes long/short leg basis drift without assuming perfect hedge."
  capital_efficiency: "Tested 100..10000 USDT. 100-10000 USDT viable on ETH/SOL/BTC with KuCoin contract steps, though 85% idle time yields ~1.0-1.5% CAGR vs 4.0% APY passive cash benchmark (negative opportunity spread vs risk-free cash)."
  funding_causality: "Verified lagged MA21 of realized 8h settlements strictly < decision bar t; 0 non-8h anomalies; execution delay 1h before funding eligibility."
  margin: "50/50 non-duplicated Spot+Perp collateral at 1x perp leverage; 0 liquidations across base & 50% margin haircut / +300 bps basis shocks."
  execution: "Tested 1h seq lag, 80% partial fill, single-leg fail unwind, cross/isolated margin & NautilusTrader simultaneous 2-instrument Spot+Perp engine. HftBacktest blocked (only 121s SOLUSDTM L2)."
  stress: "Separated historical 2022 bear window from synthetic stress (-25%/-50%/-75% funding, inverted funding, 1.5x/2x/3x costs, +150/+300 bps basis shock, 24h outage, 5% borrow APY)."
  candidates: "ETH & SOL CARRY_MA21_THR1.0bps remain PROMISING_RESEARCH operationally, but fail 4% APY cash hurdle on full capital due to 85% idle time -> conditional advance ONLY if paired with cash-yield or higher-utilization validation."

tsmom:
  SOL_spot_L30: "TSM-A (246074d1fdd93670): ExecLF=897.7073%, VBT=895.9048%, NT=897.7073%, corr(Exec,NT)=1.0"
  BTC_spot_L365: "TSM-B (a17e135e4f334065): ExecLF=307.0242%, VBT=306.6562%, NT=307.0242%, corr(Exec,NT)=1.0"
  SOL_vol_scaling: "TSM-C (654e280fa939d4e3): ExecLF=51.7925%, VBT=56.8288%, NT=51.7925%, corr(Exec,NT)=1.0"
  engine_reconciliation: "Fixed 3 Phase 1 Nautilus bugs (0.95x->1.0x, open[t+1] timing + unrealized MtM on open positions, causal EWMA vol-scaling + 8h funding). ExecSim vs NautilusTrader daily return correlation >= 0.99."
  return_attribution: "TSM-A beats ExpMatch B&H (+853.6265%); TSM-B beats ExpMatch B&H (+250.2521%); TSM-C reduces MaxDD to -13.36% via vol-scaling; removing top 5 days sharply compresses net returns (convex trend payoff)."
  risk: "Evaluated 1.0x/0.50x/0.25x without stops. TSM-A 1.0x MaxDD -50.4% -> 0.50x/0.25x scales DD down linearly."
  candidates: "TSM-A, TSM-B, TSM-C remain INCONCLUSIVE (qFDR=0.256..0.401 > 0.10); require prospective closed-candle confirmation (> 2026-11-29) before any paper promotion."

portfolio:
  funding_carry: "ETH+SOL Equal Weight & Causal Risk Parity maintain full-calendar Sharpe ~2.8-3.2 with MaxDD < 1% but low total-capital CAGR (~1.1%)."
  grid_complementarity: "Low/near-zero historical correlation with GE_DYNAMIC_CAP8 (TSM-A=0.2146, TSM-B=0.1142, TSM-C=0.1658), including during Grid drawdowns & bear markets."

validation:
  historical_exposure: "Phase 1 346 experiments preserved; registry now holds 352 records. 2024-2026 window flagged as prior-exposed."
  holdouts_preserved: "Final 30% holdout strictly untouched across all assets & markets."
  prospective_protocol: "Pre-registered in phase2_prospective_protocol.json (start > 2026-11-29T00:00:00Z, no BH-FDR reset)."
  statistical_evidence: "ETH/SOL Carry pass global FDR (0.055/0.079) with positive ledger net PnL; TSM-A/B/C remain INCONCLUSIVE under BH-FDR."
  remaining_uncertainty: "Carry opportunity cost vs 4% APY cash when idle 85% of time & unarchived L1 bid/ask; TSMOM high return concentration & BH-FDR penalty."

operations:
  grid_expert_modified: false
  grid_expert_interrupted: false
  archived_strategies_preserved: true
  paper_trading_deployed: false
  real_capital_authorized: false
```

## Relatórios Detalhados
- [phase2-audit.md](file:///C:/Users/USER/Projects/cryptobot/docs/quant-lab/phase2-audit.md)
- [phase2-funding-carry-report.md](file:///C:/Users/USER/Projects/cryptobot/docs/quant-lab/phase2-funding-carry-report.md)
- [phase2-tsmom-report.md](file:///C:/Users/USER/Projects/cryptobot/docs/quant-lab/phase2-tsmom-report.md)
