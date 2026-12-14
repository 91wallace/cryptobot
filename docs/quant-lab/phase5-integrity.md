# Phase 5 — Integrity, Native NautilusTrader Reconciliation & Governance

- **Generated UTC:** `2026-11-29T14:40:48.477800+00:00`
- **Baseline Commit:** `2750d77`
- **Native Nautilus Mode:** `Native QuoteTick(open[t+1] fill with half-spread slippage) + QuoteTick(close[t] MTM) + Bar(close[t] signal) + NativeFundingSimulationModule`
- **Shared External Python Ledger Used:** `False`

## A1. Multi-Engine Reconciliation (TSM-A, TSM-B, TSM-C)

| Candidate | Asset | ExecLF % | NativeNT (LF) % | Gap LF (pp) | ExecQuant % | NativeNT (Quant) % | Gap Quant (pp) | VectorBT % | Corr (ExecLF vs NT) | NT Fills | NT Funding (USDT) |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `TSM-A` | SOL (spot) | 897.71% | 897.62% | -0.0830 | 897.46% | 897.45% | -0.0106 | 895.90% | 1.000000 | 73 | 0.00 |
| `TSM-B` | BTC (spot) | 307.02% | 307.02% | -0.0006 | 302.57% | 302.57% | -0.0001 | 306.66% | 1.000000 | 1 | 0.00 |
| `TSM-C` | SOL (perp) | 51.79% | 51.77% | -0.0233 | 49.58% | 49.56% | -0.0153 | 56.83% | 0.999993 | 660 | -44.97 |

### Cause of Phase 4 Divergence & Resolution
- Phase 4's `bar_execution=True` filled orders at `bar[t].close` instead of `open[t+1]`, omitted explicit `open[t+1]` half-spread slippage ticks, omitted 8h perp funding settlements (`TSM-C`), and lacked venue margin headroom for 100% notional spot orders after fees.
- Phase 5 fixes execution natively inside NautilusTrader (`QuoteTick` at `open[t+1]` with `± half_spread_slippage`, `QuoteTick` at `close[t]` for mark-to-market, `Bar` closed event at `23:59:59`, and `NativeFundingSimulationModule.process(ts_now)` calling `exchange.adjust_account(Money(...))`) while reading equity strictly from Nautilus's native `Account` + `Portfolio`.

## A2. Experimental Registry & Statistical Hypothesis Ledger Audit

- **Central Registry Records Audited:** `361`
- **Phase 4 Individual Factor Evaluations Reconstructed:** `132` (matched Phase 4 reported `132`)
- **Total Indexed Ledger Entries:** `493` (`artifacts/phase5_hypothesis_ledger.json`)
- **Controls Excluded from Active FDR Denominator:** `40`
- **Cumulative Active FDR Denominator Prior to Phase 5:** `447`
- **BH-FDR Reset Occurred:** `False`

| Taxonomy Class | Count | Counts in Active BH-FDR? |
| :--- | ---: | :--- |
| `INDIVIDUAL_CONFIG` | 311 | Yes |
| `CONTROL` | 40 | No |
| `STATISTICAL_HYPOTHESIS` | 138 | Mixed (see `counts_in_active_fdr`) |
| `AGGREGATE_EXPERIMENT` | 4 | No |

## A3. Governance Audit & Isolated Python `<=3.12` Guide for Native Qlib/RD-Agent

- **Holdout Cutoff:** `2025-05-30T00:00:00+00:00` (Accessed: `False`)
- **Prospective Freeze UTC:** `2026-11-29T13:27:27+00:00`
- **Prospective SHA-256 Chain Valid:** `True` (`0` observations)
- **Qlib Status:** `ADAPTER_ONLY_QLIB_COMPATIBLE (CryptoQlibDataProvider serves MultiIndex panels over Parquet; native Microsoft Qlib requires Python <=3.12)`
- **RD-Agent Status:** `GOVERNANCE_ONLY_NO_DOCKER_OR_PAID_LLM_KEY`

### Native Microsoft Qlib / RD-Agent Setup Without Docker or Paid APIs
- Target environment: `3.10 - 3.12 (isolated .venv_qlib; do NOT overwrite .venv_tools Python 3.13.17)`
```powershell
py -3.11 -m venv .venv_qlib
.\.venv_qlib\Scripts\python.exe -m pip install -e .\ferramentas\qlib
.\.venv_qlib\Scripts\python.exe -m pip install rdagent  # optional loop without Docker via local LiteLLM/Ollama or BYOK
```
