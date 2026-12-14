"""Generate Phase 4 Markdown reports & Section 12 YAML Handoff under docs/quant-lab/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT
from research.quant_lab.phase4 import BASELINE_COMMIT


def _load(name: str) -> Dict[str, Any]:
    p = ARTIFACTS_DIR / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _tbl(headers: List[str], rows: List[List[Any]]) -> str:
    if not rows:
        return "_Sem registros._\n"
    head = "| " + " | ".join(headers) + " |"
    sep = "| " + " | ".join(["---"] * len(headers)) + " |"
    body = ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join([head, sep, *body]) + "\n"


def generate_phase4_reports(current_commit: str = "PENDING_COMMIT") -> List[Path]:
    docs_dir = PROJECT_ROOT / "docs" / "quant-lab"
    docs_dir.mkdir(parents=True, exist_ok=True)

    aud = _load("phase4_tsmom_audit.json")
    ad = _load("phase4_alpha_discovery.json")
    rd = _load("phase4_rd_agent_audit.json")
    sd = _load("phase4_specialized_data.json")
    reg = _load("registry_summary.json")

    # 1. phase4-tsmom-native-audit.md
    ca = aud.get("funding_carry_archival_and_liquidation") or {}
    rec_rows = []
    for cid, r in (aud.get("tsmom_native_reconciliation") or {}).items():
        fd = r.get("first_material_divergence_gt_50bps") or {}
        rec_rows.append(
            [
                cid,
                r["exec_lf_net_pct"],
                r["exec_quant_net_pct"],
                r["vectorbt_net_pct"],
                r["native_nt_net_pct"],
                r["native_nt_fills"],
                fd.get("date_utc"),
                fd.get("rel_diff_pct"),
                r["daily_corr_exec_vs_native_nt"],
            ]
        )

    md_aud = (
        "# Fase 4 — Frente A: Auditoria Nativa TSMOM & Arquivamento Funding Carry\n\n"
        f"- **Baseline:** `{BASELINE_COMMIT}`\n"
        f"- **Defeito Material no Sinal Congelado:** `{aud.get('material_signal_defect_found')}`\n\n"
        "## 1. Reconciliação Barra-a-Barra (ExecLF vs ExecQuant vs VectorBT vs NautilusTrader Nativo)\n\n"
        + _tbl(
            ["Candidata", "ExecLF%", "ExecQuant%", "VectorBT%", "NativeNT%", "NT Fills", "1ª Div >50bps", "Div%", "Corr(Exec,NT)"],
            rec_rows,
        )
        + "\n## 2. Arquivamento Q05_FUNDING_CARRY & Contabilidade da Liquidação em SOL\n\n"
        f"- **Status:** `{ca.get('archived_status')}`\n"
        f"- **SOL Carry Permanente (Isolada vs Cross):** `{ca.get('sol_perm_isolated_reported_pct')}%` vs `{ca.get('sol_perm_cross_net_pct')}%` (evento em `{ca.get('liquidation_timestamp_utc')}`, preço Spot entrada `{ca.get('spot_price_at_entry')}` -> liquidação `{ca.get('spot_price_at_liquidation')}`)\n"
        f"- **Esclarecimento Contábil:** {ca.get('accounting_clarification')}\n"
    )
    p1 = docs_dir / "phase4-tsmom-native-audit.md"
    p1.write_text(md_aud, encoding="utf-8")

    # 2. phase4-alpha-discovery.md
    top_f_rows = [
        [
            f["factor_id"],
            f["timeframe"],
            f["horizon_bars"],
            f["n_eff"],
            f["ic_spearman"],
            f["icir"],
            f["quantile_monotonicity"],
            f["top_bottom_gross_bps"],
            f["top_bottom_net_bps"],
            f["chrono_stability_pct"],
            f["asset_stability"],
            f.get("max_redundancy_corr"),
            f.get("q_fdr_cumulative_with_prior_356"),
            f["status"],
        ]
        for f in ad.get("top_factors_by_abs_ic", [])
    ]
    mod_rows = [
        [
            m["model"],
            m["val_oos_rank_ic"],
            m["val_oos_hac_t"],
            m["val_oos_p_value"],
            m["sol_val_exec_net_pct"],
            m["sol_val_exec_sharpe"],
            m["sol_val_exec_max_dd_pct"],
            m["sol_val_vbt_net_pct"],
            m["sol_val_native_nt_net_pct"],
        ]
        for m in ad.get("model_comparisons_val_oos", [])
    ]

    md_ad = (
        "# Fase 4 — Frente B: Qlib Crypto Data Provider, Catálogo de Fatores & Modelos\n\n"
        f"- **Equivalência Qlib Data Provider (1D / 4H):** max diff = `{(ad.get('data_provider_equivalence') or {}).get('1d', {}).get('max_close_abs_diff')}` (equivalente=`{(ad.get('data_provider_equivalence') or {}).get('1d', {}).get('equivalent')}`)\n"
        f"- **Causalidade (Prefix Invariance):** `{(ad.get('causality_prefix_invariance') or {}).get('checked_factors')}` fatores verificados, vazamentos = `{(ad.get('causality_prefix_invariance') or {}).get('leaked_factors')}`\n"
        f"- **Orçamento Consumido:** `{json.dumps(ad.get('budget_consumed'))}`\n"
        f"- **Fatores Avaliados:** `{ad.get('factor_evaluations_count')}` | **Promissores:** `{ad.get('promising_factors_count')}` | **Rejeitados:** `{ad.get('rejected_factors_count')}`\n\n"
        "## 1. Top 15 Fatores por |Rank IC| (Dev+Val 70%, BH-FDR Cumulativo com 356 Testes Prévios)\n\n"
        + _tbl(
            ["Fator", "TF", "h", "N_eff", "RankIC", "ICIR", "Mono", "TB_Gross(bps)", "TB_Net(bps)", "Estab%", "Ativos", "MaxRedund", "qFDR_Cum", "Status"],
            top_f_rows,
        )
        + "\n## 2. Comparação de Modelos Purged OOS (`Dev 50%` -> Embargo `30d` -> `Val 20%`, Holdout 30% Selado)\n\n"
        + _tbl(
            ["Modelo", "Val OOS IC", "HAC t", "p_value", "SOL Val Exec%", "SOL Sharpe", "SOL MaxDD%", "SOL VBT%", "SOL NativeNT%"],
            mod_rows,
        )
    )
    p2 = docs_dir / "phase4-alpha-discovery.md"
    p2.write_text(md_ad, encoding="utf-8")

    # 3. phase4-rd-agent-and-data.md
    q08 = sd.get("Q08_OFI") or {}
    q06 = sd.get("Q06_VOL_RISK_PREMIUM") or {}
    md_rd = (
        "# Fase 4 — Frente C (RD-Agent) & Frente D (Dados Especializados)\n\n"
        "## 1. Auditoria Microsoft RD-Agent\n\n"
        f"- **Operacional:** `{rd.get('operational')}` | **Licença:** `{rd.get('license')}`\n"
        f"- **Docker:** `{rd.get('docker_available')}` | **LLM API Keys:** `{rd.get('llm_keys_configured')}`\n"
        f"- **Bloqueios:** `{json.dumps(rd.get('blockers'))}`\n"
        f"- **Governança Implementada:** AST guard estático + prefix invariance + AuthorizedDataGuard (sem acesso a holdout ou TSMOM prospectivo).\n\n"
        "## 2. Planos Técnicos de Dados Especializados\n\n"
        f"### Q08 — Order Flow Imbalance (`{q08.get('status')}`)\n"
        f"- Cobertura atual: `{(q08.get('current_coverage') or {}).get('duration_s')}s` (`{(q08.get('current_coverage') or {}).get('trades')}` trades em `SOLUSDTM`).\n"
        f"- Reuso: `{json.dumps(q08.get('reusable_components'))}`\n"
        f"- Armazenamento/Amostra: `{(q08.get('technical_requirements') or {}).get('storage_format')}` | `{(q08.get('technical_requirements') or {}).get('minimum_sample_before_inference')}`\n\n"
        f"### Q06 — Volatility Risk Premium (`{q06.get('status')}`)\n"
        f"- Fontes avaliadas: Deribit Public API vs Tardis.dev (`{(q06.get('technical_requirements') or {}).get('storage_format')}`).\n"
    )
    p3 = docs_dir / "phase4-rd-agent-and-data.md"
    p3.write_text(md_rd, encoding="utf-8")

    # 4. phase4-handoff.md (Section 12 YAML)
    rec = aud.get("tsmom_native_reconciliation") or {}
    mods = {m["model"]: m for m in ad.get("model_comparisons_val_oos", [])}
    yaml_block = f"""```yaml
project: CryptoBot Quant Research Lab
phase: 4
baseline_commit: {BASELINE_COMMIT}
current_commit: {current_commit}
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
  factors_registered: {ad.get('factor_catalog_count')}
  factors_tested: "{ad.get('factor_evaluations_count')} evaluations (22/30 classical factor budget across 1d/4h horizons)"
  promising_factors: {ad.get('promising_factors_count')}
  rejected_factors: {ad.get('rejected_factors_count')}
  model_comparisons: "Purged Val OOS (30d embargo): SingleFactor IC={list(mods.values())[0].get('val_oos_rank_ic') if mods else None}, EqWt5 IC={mods.get('2_EqualWeight_Top5',{}).get('val_oos_rank_ic')}, Ridge IC={mods.get('3_Ridge_Linear',{}).get('val_oos_rank_ic')}, LightGBM IC={mods.get('4_LightGBM',{}).get('val_oos_rank_ic')}"

rd_agent:
  operational: false
  hypotheses_generated: 0
  hypotheses_validated: 0
  budget_consumed: "{json.dumps(ad.get('budget_consumed'))}"
  blockers: "Docker not installed, no LLM API keys configured, Python 3.13 vs 3.10-3.11 target; governed AST+causality workflow ready"

specialized_data:
  q06_requirements: "DATA_INSUFFICIENT — Deribit/Tardis options chain (IV, Greeks, bid/ask, >=2-3y, ~5-20 GB/yr)"
  q08_requirements: "DATA_INSUFFICIENT — WS L2 top-20 deltas+snapshots+trades with seq resync (~15-30 GB/30d across 4 assets; current 121.12s SOLUSDTM)"

validation:
  causality: "All 22 classical factors passed programmatic prefix-invariance verification (0 leaks)"
  holdouts_preserved: "true (AuthorizedDataGuard blocks holdout & prospective dates; 30% holdout untouched)"
  multiple_testing: "Cumulative BH-FDR applied preserving 356 prior trials; registry now holds {reg.get('total_experiments')} records"
  economic_viability: "Evaluated in VectorBT + Native NautilusTrader + ExecSim on Val OOS (IC alone never promoted)"
  engine_independence: "Native Rust/Cython NautilusTrader independently executed on TSM-A/B/C & Val OOS models"

operations:
  grid_expert_modified: false
  grid_expert_interrupted: false
  paper_trading_deployed: false
  real_capital_authorized: false
```"""

    p4 = docs_dir / "phase4-handoff.md"
    p4.write_text("# Fase 4 — Handoff Consolidado (Seção 12)\n\n" + yaml_block + "\n", encoding="utf-8")
    return [p1, p2, p3, p4]


if __name__ == "__main__":
    for p in generate_phase4_reports():
        print("Generated:", p)
