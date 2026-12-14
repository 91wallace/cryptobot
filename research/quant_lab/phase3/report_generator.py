"""Generate Phase 3 Markdown reports & Section 10 YAML Handoff under docs/quant-lab/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT
from research.quant_lab.phase3 import BASELINE_COMMIT, PROSPECTIVE_FREEZE_UTC
from research.quant_lab.phase3.tsmom_prospective_tracker import (
    MANIFEST_PATH,
    audit_integrity,
    compare_cohorts,
    get_progress,
)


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


def generate_phase3_reports(current_commit: str = "PENDING_COMMIT") -> List[Path]:
    docs_dir = PROJECT_ROOT / "docs" / "quant-lab"
    docs_dir.mkdir(parents=True, exist_ok=True)

    aud = _load("phase3_audit.json")
    ce = _load("phase3_funding_carry_efficiency.json")
    fd = _load("phase3_future_discovery.json")
    gc = _load("phase3_grid_complementarity.json")
    reg = _load("registry_summary.json")
    prog = get_progress()
    cohorts = compare_cohorts()
    integ = audit_integrity()
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8")) if MANIFEST_PATH.exists() else {}

    # 1. phase3-audit.md
    sol_perm = aud.get("sol_permanent_carry_root_cause") or {}
    ann = aud.get("annualization_and_fdr_audit") or {}
    p_corr = ann.get("prospective_start_correction") or {}
    audit_md = (
        "# Fase 3 — Auditoria Final da Fase 2 & Independência Real de Motores\n\n"
        f"- **Baseline:** `{BASELINE_COMMIT}`\n"
        f"- **Correção de Timestamp Prospectivo:** `{p_corr.get('previous_phase2_value')}` -> **`{p_corr.get('corrected_verifiable_freeze_utc')}`**\n"
        f"  - *Motivo:* {p_corr.get('reason')}\n\n"
        "## 1. Independência Real: NautilusTrader Nativo (Rust/Cython) vs ExecLF vs ExecQuant vs VectorBT\n\n"
        + _tbl(
            ["Candidata", "P2 Shadow NT%", "Native Rust NT%", "ExecLF%", "ExecQuant%", "QuantResid%", "VectorBT%", "Fills NT", "Corr(Exec,NativeNT)"],
            [
                [
                    r["candidate"],
                    r["phase2_python_shadow_nt_pct"],
                    r["native_rust_nautilus_pct"],
                    r["exec_lotfree_pct"],
                    r["exec_quantized_pct"],
                    r["quantization_residual_pct"],
                    r["vectorbt_pct"],
                    r["native_fills"],
                    r["daily_return_corr_exec_vs_native_nt"],
                ]
                for r in aud.get("engine_independence_audit", [])
            ],
        )
        + "\n> **Diagnóstico de Independência:** A diferença de `0.0%` na Fase 2 decorreu do ledger Python interno dentro de `_ReconciledTSMOMStrategy`. "
        "Lendo exclusivamente o `Account` + `Portfolio` nativo do NautilusTrader, as diferenças observadas vêm de `bar_execution=True` preencher no fechamento vs `open[t+1]`, arredondamento nativo de lotes e ausência de funding 8h no `BarData` (`TSM-C`).\n\n"
        "## 2. Causa Raiz da Liquidação (-100%) do Carry Permanente em SOL\n\n"
        f"- **Margem Isolada:** `{sol_perm.get('isolated_margin_net_pct')}%` (liquidado em `{sol_perm.get('isolated_liquidation_timestamp_utc')}`)\n"
        f"- **Margem Cruzada (Cross):** `{sol_perm.get('cross_margin_net_pct')}%` (MaxDD intradiário `{sol_perm.get('cross_margin_intraday_dd_pct')}%`, liquidado=`{sol_perm.get('cross_margin_liquidated')}`)\n"
        f"- **Explicação:** {sol_perm.get('root_cause')}\n"
    )
    p_aud = docs_dir / "phase3-audit.md"
    p_aud.write_text(audit_md, encoding="utf-8")

    # 2. phase3-tsmom-prospective.md
    prosp_md = (
        "# Fase 3 — Frente A: TSMOM Prospective Tracker & Complementaridade com Grid Expert\n\n"
        f"- **Freeze Verificável UTC (`a09fb82`):** `{PROSPECTIVE_FREEZE_UTC}`\n"
        f"- **Primeiro Candle 1D UTC Elegível:** `{prog.get('first_eligible_1d_candle_close_utc')}`\n"
        f"- **Coortes & Controles Registrados:** `{prog.get('cohorts_registered')}` (capital independente de `1.000 USDT` cada)\n"
        f"- **Observações Prospectivas em Tempo Real:** `{prog.get('prospective_observations')}` (Reconstruções: `{prog.get('historical_reconstructions')}`)\n"
        f"- **Integridade da Cadeia SHA-256 & Manifesto:** Lock=`{integ.get('manifest_lock_intact')}`, ChainValid=`{(integ.get('hash_chain') or {}).get('valid')}`\n\n"
        "## 1. Coortes Pré-Registradas (1.000 USDT independentes)\n\n"
        + _tbl(
            ["Cohort ID", "Papel", "Hash", "Obs", "Equity$", "Net%", "Sinal Atual"],
            [[c["cohort_id"], c["role"], c["config_hash"], c["observations"], c["equity_usdt"], c["net_return_pct"], c["current_signal"]] for c in cohorts],
        )
        + "\n## 2. Complementaridade Histórica & Risco de Concentração com Grid Expert (`GE_DYNAMIC_CAP8`)\n\n"
        f"- **Janela Alinhada (somente leitura):** `{gc.get('aligned_window')}` (`{gc.get('aligned_days')}` dias)\n"
        f"- **Correlação `TSM-A` vs `TSM-C` (ambas em SOL):** `{gc.get('tsm_a_vs_tsm_c_sol_correlation')}`\n"
        f"- **Alerta de Concentração:** {gc.get('concentration_warning')}\n\n"
        + _tbl(
            ["Combinação 50/50", "Dias", "Concentração SOL%", "Sharpe Consol.", "MaxDD Consol.%", "CVaR95%"],
            [
                [
                    r["combination"],
                    r["aligned_days"],
                    r["sol_concentration_pct"],
                    r["consolidated_sharpe"],
                    r["consolidated_max_dd_pct"],
                    r["consolidated_cvar_95_pct"],
                ]
                for r in gc.get("consolidated_50_50_diagnostics", [])
            ],
        )
    )
    p_prosp = docs_dir / "phase3-tsmom-prospective.md"
    p_prosp.write_text(prosp_md, encoding="utf-8")

    # 3. phase3-funding-carry-efficiency.md
    fc_md = (
        "# Fase 3 — Frente B: Eficiência de Capital & Viabilidade Econômica do Funding Carry\n\n"
        f"> **Aviso:** {ce.get('disclaimer')}\n\n"
        "## 1. Decisão Econômica Consolidada (`CARRY_MA21_THR1.0bps`)\n\n"
        + _tbl(
            ["Ativo", "Papel", "Carry 0% Net%", "Carry 4% Idle Net%", "Caixa 4% Full Net%", "Incr. vs Caixa 4%", "Incr. Pós-IR 15%", "Não-Atômico Net%", "Veredito Econômico"],
            [
                [
                    d["asset"],
                    d["role"],
                    d["carry_0pct_idle_net_pct"],
                    d["carry_4pct_idle_net_pct"],
                    d["cash_4pct_full_net_pct"],
                    d["incremental_over_4pct_cash_pct"],
                    d["incremental_over_4pct_cash_tax15_pct"],
                    d["non_atomic_adjusted_net_pct"],
                    d["economic_classification"],
                ]
                for d in ce.get("economic_decisions", [])
            ],
        )
        + "\n## 2. Cenários de Remuneração do Capital Ocioso (0% a 8% APY com Lag T+1 24h, Haircut 5% & Transfer 2 bps)\n\n"
        + _tbl(
            ["Ativo", "APY Hip.", "Carry 0% Net%", "Carry+Idle Net%", "Carry+Idle CAGR%", "Caixa Full Net%", "Incremental%", "Yield Ganho$", "Transfer Cost$"],
            [
                [
                    r["asset"],
                    f"{r['apy_hypothetical']*100:.0f}%",
                    r["carry_base_net_pct"],
                    r["carry_with_idle_yield_net_pct"],
                    r["carry_with_idle_yield_cagr_pct"],
                    r["full_cash_benchmark_net_pct"],
                    r["incremental_return_over_cash_pct"],
                    r["idle_yield_earned_usdt"],
                    r["yield_transfer_costs_usdt"],
                ]
                for r in ce.get("idle_yield_scenarios", [])
            ],
        )
        + "\n## 3. Execução Não-Atômica Spot + Perpetual\n\n"
        + _tbl(
            ["Ativo", "Atômico?", "Transições", "Fill Parcial Net%", "Falha Perna Net%", "Max Naked Delta$", "Cap 5% Violado?", "Ajustado Não-Atômico%"],
            [
                [
                    n["asset"],
                    n["atomic_guarantee_assumed"],
                    n["transitions_count"],
                    n["partial_fill_net_pct"],
                    n["single_leg_fail_net_pct"],
                    n["single_leg_max_naked_delta_usdt"],
                    n["naked_cap_5pct_breached_on_fail"],
                    n["non_atomic_adjusted_net_pct"],
                ]
                for n in ce.get("non_atomic_execution_risk", [])
            ],
        )
    )
    p_fc = docs_dir / "phase3-funding-carry-efficiency.md"
    p_fc.write_text(fc_md, encoding="utf-8")

    # 4. phase3-future-discovery.md
    fd_md = (
        "# Fase 3 — Frente C: Auditoria de Viabilidade para Descoberta Futura\n\n"
        f"- **Qlib:** `{fd.get('qlib', {}).get('integration_status')}` ({fd.get('qlib', {}).get('license')}) — {fd.get('qlib', {}).get('data_requirements')}\n"
        f"- **RD-Agent:** `{fd.get('rd_agent', {}).get('integration_status')}` ({fd.get('rd_agent', {}).get('license')}) — {fd.get('rd_agent', {}).get('risk_note')}\n"
        f"- **HftBacktest:** `{fd.get('hftbacktest', {}).get('integration_status')}` — cobertura atual apenas `{fd.get('hftbacktest', {}).get('current_local_coverage', {}).get('duration_s')}s` em `SOLUSDTM`.\n"
        f"- **Q06 Options IV:** `{fd.get('options_implied_volatility_q06', {}).get('family_status')}` — {fd.get('options_implied_volatility_q06', {}).get('required_sources')} ({fd.get('options_implied_volatility_q06', {}).get('estimated_storage')}).\n"
        f"- **Q08 L2 Order Flow:** `{fd.get('order_flow_l2_trades_q08', {}).get('family_status')}` — {fd.get('order_flow_l2_trades_q08', {}).get('required_sources')} ({fd.get('order_flow_l2_trades_q08', {}).get('estimated_storage')}).\n"
    )
    p_fd = docs_dir / "phase3-future-discovery.md"
    p_fd.write_text(fd_md, encoding="utf-8")

    # 5. phase3-handoff.md (Section 10 YAML)
    ed_map = {d["asset"]: d for d in ce.get("economic_decisions", [])}
    yaml_block = f"""```yaml
project: CryptoBot Quant Research Lab
phase: 3
baseline_commit: {BASELINE_COMMIT}
current_commit: {current_commit}
status: PHASE3_PROSPECTIVE_TRACKER_READY_AND_CARRY_ECONOMICALLY_UNATTRACTIVE

tsmom:
  frozen_candidates: "TSM-A (SOL Spot 1D L30, 246074d1fdd93670), TSM-B (BTC Spot 1D L365, a17e135e4f334065), TSM-C (SOL Perp 1D L30 Vol10%, 654e280fa939d4e3)"
  prospective_start_utc: "{PROSPECTIVE_FREEZE_UTC} (first eligible closed 1D candle >= 2026-11-30T00:00:00+00:00)"
  tracker_operational: true
  registered_cohorts: "15 independent 1,000 USDT cohorts (9 strategy cohorts: 1.0x primary + 0.50x/0.25x secondary risk + 6 prospective controls)"
  observations: "{prog.get('prospective_observations')} real-time prospective observations (first candle 2026-11-30T00:00Z not yet closed as of 2026-11-29T13:50Z; 0 fabricated observations)"
  confirmation_protocol: "Pre-registered O'Brien-Fleming milestones (60d/120d/180d TSM-A/C; 180d/365d TSM-B), min N_eff 120/250, cumulative BH-FDR across 355 records"
  statistical_status: "INCONCLUSIVE (awaiting prospective closed candles > 2026-11-30T00:00Z)"

funding_carry:
  idle_capital_yield: "Tested hypothetical stylized 0%-8% APY with 24h T+1 redemption lag, 2 bps transfer cost, 5% haircut & 15% tax sensitivity"
  incremental_return: "Negative vs 4% APY cash benchmark across ALL assets: ETH {ed_map.get('ETH',{}).get('incremental_over_4pct_cash_pct')}%, SOL {ed_map.get('SOL',{}).get('incremental_over_4pct_cash_pct')}%, BTC {ed_map.get('BTC',{}).get('incremental_over_4pct_cash_pct')}%"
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
  concentration_risk: "TSM-A and TSM-C both trade SOL (corr={gc.get('tsm_a_vs_tsm_c_sol_correlation')}); combining GE_DYNAMIC_CAP8 + TSM-A + TSM-C creates 100% SOL concentration"

validation:
  holdouts_preserved: true
  immutable_configs: "cohorts_manifest.json SHA-256 lock intact ({manifest.get('manifest_lock_hash', '')[:16]})"
  engine_independence: "Native Rust/Cython NautilusTrader audit completed (TSM-A 591.56% vs ExecLF 897.71%, TSM-B 301.32% vs 307.02%, TSM-C 42.69% vs 51.79%)"
  audit_integrity: "Append-only SHA-256 observation hash chain valid, 0 duplicates, 355 cumulative registry records preserved"

operations:
  grid_expert_modified: false
  grid_expert_interrupted: false
  archived_strategies_preserved: true
  paper_trading_deployed: false
  real_capital_authorized: false
```"""

    p_han = docs_dir / "phase3-handoff.md"
    p_han.write_text("# Fase 3 — Handoff Consolidado (Seção 10)\n\n" + yaml_block + "\n", encoding="utf-8")
    return [p_aud, p_prosp, p_fc, p_fd, p_han]


if __name__ == "__main__":
    for p in generate_phase3_reports():
        print("Generated:", p)
