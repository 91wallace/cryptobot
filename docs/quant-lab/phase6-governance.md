# Phase 6 Governance & Cumulative Hypothesis Ledger Audit

- **Generated (UTC):** 2026-11-29T18:56:38.868000+00:00
- **Baseline Commit:** `e5493f7`
- **Prior Reconstructed Entries:** 493 (447 active)
- **Phase 5 Trade Flow Active Entries:** 210
- **Phase 5 Trade Flow Controls Persisted:** 105 (all individual IDs persisted)
- **Total Reconciled Ledger Entries:** 808
- **Cumulative Active FDR Denominator:** 657 (FDR reset: `False`)
- **`registry.jsonl` Records:** 367 (preserved: `True`)

## P-Value Validity & Family Coherence Audit

- **Prior Missing (`None`) P-Values:** 8 (imputed conservatively as `1.0`)
- **Prior Exact-Zero (`0.0`) P-Values:** 5
- **Trade Flow Valid HAC P-Values:** 210 / 210
- **BH Pool Distortion Detected:** `True`
- **Explanation:** Pooling 447 heterogeneous daily/multi-hour hypotheses (containing 34 strong rejections with p<=0.01, including 5 exact-zero and 8 None p-values) with 210 Trade Flow hypotheses artificially lowers Trade Flow BH q-values (e.g., BTCUSDT 5m F06 h=3 drops from q_bh_family=0.0415 to q_bh_cum=0.0164), even though 17 survive BH<=0.10 in both pools. Moreover, the 210 Trade Flow tests share overlapping bars, 3 correlated assets, and 7 nested timeframe/horizon pairs, violating BH independence: under dependent Benjamini-Yekutieli (BY) or Holm-Bonferroni, 0 of the 17 survive at <=0.10 (best BY q=0.2457 family / 0.1159 cumulative; best Holm p=0.1205 family / 0.3645 cumulative).

## Survival Counts Across Corrections (q <= 0.10 or Holm p <= 0.10)

| Method | Pool Size | Survivors |
|---|---:|---:|
| BH (Coherent Q08-A Family) | 210 | 17 |
| BH (Pooled Cumulative) | 657 | 17 |
| BH (Pooled Valid-p Only) | 649 | 17 |
| **BY (Coherent Family, Dependent)** | 210 | **0** |
| **BY (Pooled Cumulative, Dependent)** | 657 | **0** |
| **Holm-Bonferroni (Family)** | 210 | **0** |
| **Holm-Bonferroni (Cumulative)** | 657 | **0** |
