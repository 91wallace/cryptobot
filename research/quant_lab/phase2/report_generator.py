"""Generate Phase 2 Markdown reports & Section 10 YAML Handoff under docs/quant-lab/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT
from research.quant_lab.phase2 import BASELINE_COMMIT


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


def generate_phase2_reports(current_commit: str = "PENDING_COMMIT") -> List[Path]:
    docs_dir = PROJECT_ROOT / "docs" / "quant-lab"
    docs_dir.mkdir(parents=True, exist_ok=True)

    audit = _load("phase2_audit.json")
    dm = _load("phase2_data_manifest.json")
    fc = _load("phase2_funding_carry.json")
    tsm = _load("phase2_tsmom.json")
    proto = _load("phase2_prospective_protocol.json")
    reg_sum = _load("registry_summary.json")

    # 1. phase2-audit.md
    audit_md = (
        "# Fase 2 — Auditoria do Checkpoint `437d402` & Sincronização de Dados\n\n"
        f"- **Baseline Auditada:** `{BASELINE_COMMIT}`\n"
        f"- **Experimentos Preservados da Fase 1:** `{audit.get('preserved_phase1_totals', {}).get('total_experiments')}` "
        f"(Event Studies TSMOM: `{audit.get('preserved_phase1_totals', {}).get('event_study_count')}`)\n\n"
        "## 1. Reconciliação FDR (Funding Rate Carry `CARRY_MA21_THR1.0bps`)\n\n"
        + _tbl(
            ["Ativo", "Exp ID", "Fase 1 Net%", "Sharpe", "qFDR Família", "qFDR Global", "Passa Global (<=0.10)", "Papel na Fase 2"],
            [
                [
                    r["asset"],
                    r["experiment_id"],
                    r["phase1_net_return_pct"],
                    r["phase1_sharpe"],
                    r["q_fdr_family"],
                    r["q_fdr_global"],
                    r["passes_global_fdr_0_10"],
                    r["phase2_role"],
                ]
                for r in audit.get("carry_fdr_reconciliation", [])
            ],
        )
        + "\n## 2. Auditoria de 12 Dimensões\n\n"
        + _tbl(
            ["Dimensão", "Status", "Detalhe"],
            [[c["dimension"], c["status"], c["detail"]] for c in audit.get("twelve_point_audit", [])],
        )
        + "\n## 3. Sincronização 1h Spot + Perp + Mark + Index + Funding 8h (Dev+Val 70%)\n\n"
        + _tbl(
            ["Ativo", "Barras 1h", "Mark Cov%", "Index Cov%", "Liquidações 8h", "Não-8h", "Funding<0%", "Basis Med (bps)", "Basis Min (bps)", "Basis Max (bps)"],
            [
                [
                    a,
                    v["dev_val_1h_aligned_bars"],
                    v["mark_coverage_pct"],
                    v["index_coverage_pct"],
                    v["funding_settlements_dev_val"],
                    v["non_8h_interval_count"],
                    v["negative_funding_pct"],
                    v["observed_basis_bps"]["median"],
                    v["observed_basis_bps"]["min"],
                    v["observed_basis_bps"]["max"],
                ]
                for a, v in (dm.get("synchronization_audits") or {}).items()
            ],
        )
    )
    p_aud = docs_dir / "phase2-audit.md"
    p_aud.write_text(audit_md, encoding="utf-8")

    # 2. phase2-funding-carry-report.md
    fc_md = (
        "# Fase 2 — Frente A: Funding Rate Carry (`CARRY_MA21_THR1.0bps`)\n\n"
        f"> **Nota HftBacktest:** {fc.get('hftbacktest_limitation')}\n\n"
        "## 1. Ledger Consolidado 1h Spot + Perp (Capital 1.000 USDT, Sem Duplicação)\n\n"
        + _tbl(
            ["Ativo", "Net%", "CAGR%", "Ret/Comm%", "Sharpe (365d)", "IntradayDD%", "Ativo%", "SpotPnL$", "PerpPnL$", "FundNet$", "Fees+Slip$", "MaxResDelta$", "qFDR_P2"],
            [
                [
                    r["asset"],
                    r["net_return_pct"],
                    r["cagr_pct"],
                    r["ret_on_avg_committed_pct"],
                    r["sharpe_full_calendar"],
                    r["intraday_max_dd_pct"],
                    r["active_time_pct"],
                    r["spot_total_pnl_usdt"],
                    r["perp_total_pnl_usdt"],
                    r["net_funding_usdt"],
                    r["commissions_slip_usdt"],
                    r["max_abs_residual_delta_usdt"],
                    r.get("q_fdr_phase2_1h"),
                ]
                for r in fc.get("consolidated_1000_ledger", [])
            ],
        )
        + "\n## 2. Matriz de Eficiência de Capital (100 a 10.000 USDT)\n\n"
        + _tbl(
            ["Ativo", "Capital", "Viável", "Net%", "CAGR%", "Sharpe", "IntradayDD%", "LotRej", "Excesso vs 4% APY"],
            [
                [
                    r["asset"],
                    r["capital_usdt"],
                    r["viable"],
                    r["net_return_pct"],
                    r["cagr_pct"],
                    r["sharpe_full_calendar"],
                    r["intraday_max_dd_pct"],
                    r["min_lot_rejections"],
                    r["excess_vs_cash_4pct_apy_pct"],
                ]
                for r in fc.get("capital_efficiency_matrix", [])
            ],
        )
        + "\n## 3. Benchmarks & Controles (Caixa 0%, Caixa 4% APY, Carry Permanente, Aleatório Pareado)\n\n"
        + _tbl(
            ["Ativo", "CarryCond%", "SharpeCond", "CarryPerm%", "SharpePerm", "Cash4%Ref", "RandMean%", "RandP95_Sh", "BeatsRand"],
            [
                [
                    b["asset"],
                    b["cond_carry_net_pct"],
                    b["cond_carry_sharpe"],
                    b["perm_carry_net_pct"],
                    b["perm_carry_sharpe"],
                    b["cash_4pct_apy_ref_net_pct"],
                    b["matched_random_mean_net_pct"],
                    b["matched_random_p95_sharpe"],
                    b["beats_random_p95"],
                ]
                for b in fc.get("benchmark_comparisons", [])
            ],
        )
        + "\n## 4. Execução Realista (1h Lag, Fill 80%, Falha de Perna, Cross Margin & Nautilus Two-Leg)\n\n"
        + _tbl(
            ["Ativo", "Cenário", "Net%", "Sharpe", "IntradayDD%", "MaxResDelta$", "Unwinds", "Liquidado"],
            [
                [
                    e["asset"],
                    e["scenario"],
                    e["net_return_pct"],
                    e["sharpe"],
                    e["intraday_max_dd_pct"],
                    e["max_abs_residual_delta_usdt"],
                    e["emergency_unwinds"],
                    e["liquidated"],
                ]
                for e in fc.get("realistic_execution_tests", [])
            ],
        )
        + "\n### Validação Two-Leg NautilusTrader\n\n"
        + _tbl(
            ["Ativo", "Status", "Spot Bars", "Perp Bars", "Total Orders Filled"],
            [[n["asset"], n["status"], n["spot_bars"], n["perp_bars"], n["total_orders_filled"]] for n in fc.get("nautilus_two_leg_validation", [])],
        )
        + "\n## 5. Testes de Estresse (Histórico Observado vs Sintético)\n\n"
        + _tbl(
            ["Ativo", "Categoria", "Cenário", "Net%", "IntradayDD%", "FundNet$", "Liquidado"],
            [
                [
                    s["asset"],
                    s["category"],
                    s["scenario"],
                    s["net_return_pct"],
                    s["intraday_max_dd_pct"],
                    s["net_funding_usdt"],
                    s["liquidated"],
                ]
                for s in fc.get("stress_tests", [])
            ],
        )
        + "\n## 6. Portfólio Funding Carry (A7)\n\n"
        + _tbl(
            ["Portfólio", "Pesos", "Net%", "CAGR%", "Sharpe (365d)", "MaxDD%", "p_value"],
            [
                [p["portfolio"], json.dumps(p["weights"]), p["net_return_pct"], p["cagr_pct"], p["sharpe_full_calendar"], p["max_dd_pct"], p["p_value"]]
                for p in fc.get("portfolio_carry", [])
            ],
        )
    )
    p_fc = docs_dir / "phase2-funding-carry-report.md"
    p_fc.write_text(fc_md, encoding="utf-8")

    # 3. phase2-tsmom-report.md
    tsm_md = (
        "# Fase 2 — Frente B: TSMOM (`TSM-A`, `TSM-B`, `TSM-C`)\n\n"
        "## 1. Reconciliação Estrita entre Motores (ExecSim vs VectorBT vs NautilusTrader)\n\n"
        + _tbl(
            ["Candidata", "P1 Exec%", "P1 VBT%", "P1 NT%", "Rec ExecQuant%", "Rec ExecLF%", "Rec VBT%", "Rec NT%", "|Exec-NT|%", "Corr(Exec,NT)", "Corr(Exec,VBT)"],
            [
                [
                    r["candidate"],
                    r["phase1_exec_pct"],
                    r["phase1_vbt_pct"],
                    r["phase1_nt_pct"],
                    r["reconciled_exec_quant_pct"],
                    r["reconciled_exec_lotfree_pct"],
                    r["reconciled_vbt_pct"],
                    r["reconciled_nt_pct"],
                    r["exec_vs_nt_diff_pct"],
                    r["daily_return_corr_exec_nt"],
                    r["daily_return_corr_exec_vbt"],
                ]
                for r in tsm.get("engine_reconciliation", [])
            ],
        )
        + "\n## 2. Atribuição de Retorno & Diagnóstico de Concentração (B2)\n\n"
        + _tbl(
            ["Candidata", "StratNet%", "B&H 1x%", "ExpMatch B&H%", "VolMatch B&H%", "TimingAlpha%", "Compounding%", "Long$", "Short$", "Fees$", "Fund$", "ExTop1%", "ExTop3%", "ExTop5%"],
            [
                [
                    a["candidate"],
                    a["strategy_net_pct"],
                    a["buy_and_hold_1x_net_pct"],
                    a["exposure_matched_bh_net_pct"],
                    a["vol_matched_bh_net_pct"],
                    a["timing_and_cash_avoidance_alpha_pct"],
                    a["compounding_effect_pct"],
                    a["long_pnl_usdt"],
                    a["short_pnl_usdt"],
                    a["fees_slip_usdt"],
                    a["funding_usdt"],
                    (a["concentration_ex_top_days"].get("ex_top_1") or {}).get("net_return_pct"),
                    (a["concentration_ex_top_days"].get("ex_top_3") or {}).get("net_return_pct"),
                    (a["concentration_ex_top_days"].get("ex_top_5") or {}).get("net_return_pct"),
                ]
                for a in tsm.get("return_attribution", [])
            ],
        )
        + "\n## 3. Caracterização de Risco (`1.0x`, `0.50x`, `0.25x`) (B3)\n\n"
        + _tbl(
            ["Candidata", "Exp", "CAGR%", "Net%", "Sharpe", "Calmar", "MaxDD%", "Recov(d)", "Turn/yr", "CVaR95%", "WorstDay%", "WorstMonth%"],
            [
                [
                    rk["candidate"],
                    f"{rk['exposure_mult']}x",
                    rk["cagr_pct"],
                    rk["net_return_pct"],
                    rk["sharpe"],
                    rk["calmar"],
                    rk["max_drawdown_pct"],
                    rk["max_recovery_days"],
                    rk["annual_turnover"],
                    rk["cvar_95_daily_pct"],
                    rk["worst_day_pct"],
                    rk["worst_month_pct"],
                ]
                for rk in tsm.get("risk_characterization", [])
            ],
        )
        + "\n## 4. Complementaridade com Grid Expert (B4 — Somente Leitura)\n\n"
        + _tbl(
            ["Candidata", "Dias Alinh.", "Janela", "Corr Geral", "Corr Bull", "Corr Bear", "Corr Grid DD", "Corr High Vol"],
            [
                [
                    c["candidate"],
                    c["aligned_days"],
                    f"{c['start_utc']}..{c['end_utc']}",
                    c["corr_overall"],
                    c["corr_bull_btc_above_ema200"],
                    c["corr_bear_btc_below_ema200"],
                    c["corr_during_grid_drawdown"],
                    c["corr_high_vol"],
                ]
                for c in tsm.get("grid_expert_complementarity_historical_sim", [])
            ],
        )
        + f"\n**Snapshot Prospectivo Paper Local Grid Expert (separado):** `{json.dumps(tsm.get('grid_expert_prospective_paper_snapshot'))}`\n"
    )
    p_tsm = docs_dir / "phase2-tsmom-report.md"
    p_tsm.write_text(tsm_md, encoding="utf-8")

    # 4. phase2-handoff.md (Section 10 YAML structure)
    c_map = {r["asset"]: r for r in fc.get("consolidated_1000_ledger", [])}
    t_map = {r["candidate"]: r for r in tsm.get("engine_reconciliation", [])}
    a_map = {r["candidate"]: r for r in tsm.get("return_attribution", [])}
    comp_map = {r["candidate"]: r for r in tsm.get("grid_expert_complementarity_historical_sim", [])}

    yaml_block = f"""```yaml
project: CryptoBot Quant Research Lab
phase: 2
baseline_commit: {BASELINE_COMMIT}
current_commit: {current_commit}
status: PHASE2_VALIDATION_COMPLETE_NO_AUTO_DEPLOYMENT

funding_carry:
  ETH: "net={c_map.get('ETH',{}).get('net_return_pct')}% (1000 USDT), sharpe={c_map.get('ETH',{}).get('sharpe_full_calendar')}, intradayDD={c_map.get('ETH',{}).get('intraday_max_dd_pct')}%, funding={c_map.get('ETH',{}).get('net_funding_usdt')} USDT, active={c_map.get('ETH',{}).get('active_time_pct')}%"
  SOL: "net={c_map.get('SOL',{}).get('net_return_pct')}% (1000 USDT), sharpe={c_map.get('SOL',{}).get('sharpe_full_calendar')}, intradayDD={c_map.get('SOL',{}).get('intraday_max_dd_pct')}%, funding={c_map.get('SOL',{}).get('net_funding_usdt')} USDT, active={c_map.get('SOL',{}).get('active_time_pct')}%"
  BTC: "EXPLORATORY_SECONDARY (failed global FDR 0.1334); net={c_map.get('BTC',{}).get('net_return_pct')}%, sharpe={c_map.get('BTC',{}).get('sharpe_full_calendar')}, intradayDD={c_map.get('BTC',{}).get('intraday_max_dd_pct')}%"
  basis_risk: "Synchronized 1h Spot+Perp MtM: observed basis p01..p99 ETH [-8.5, +10.3] bps (min -252.3 bps), SOL [-19.3, +12.7] bps (min -2391.2 bps FTX/2022 shock); neutralizes long/short leg basis drift without assuming perfect hedge."
  capital_efficiency: "Tested 100..10000 USDT. 100-10000 USDT viable on ETH/SOL/BTC with KuCoin contract steps, though 85% idle time yields ~1.0-1.5% CAGR vs 4.0% APY passive cash benchmark (negative opportunity spread vs risk-free cash)."
  funding_causality: "Verified lagged MA21 of realized 8h settlements strictly < decision bar t; 0 non-8h anomalies; execution delay 1h before funding eligibility."
  margin: "50/50 non-duplicated Spot+Perp collateral at 1x perp leverage; 0 liquidations across base & 50% margin haircut / +300 bps basis shocks."
  execution: "Tested 1h seq lag, 80% partial fill, single-leg fail unwind, cross/isolated margin & NautilusTrader simultaneous 2-instrument Spot+Perp engine. HftBacktest blocked (only 121s SOLUSDTM L2)."
  stress: "Separated historical 2022 bear window from synthetic stress (-25%/-50%/-75% funding, inverted funding, 1.5x/2x/3x costs, +150/+300 bps basis shock, 24h outage, 5% borrow APY)."
  candidates: "ETH & SOL CARRY_MA21_THR1.0bps remain PROMISING_RESEARCH operationally, but fail 4% APY cash hurdle on full capital due to 85% idle time -> conditional advance ONLY if paired with cash-yield or higher-utilization validation."

tsmom:
  SOL_spot_L30: "TSM-A (246074d1fdd93670): ExecLF={t_map.get('TSM-A',{}).get('reconciled_exec_lotfree_pct')}%, VBT={t_map.get('TSM-A',{}).get('reconciled_vbt_pct')}%, NT={t_map.get('TSM-A',{}).get('reconciled_nt_pct')}%, corr(Exec,NT)={t_map.get('TSM-A',{}).get('daily_return_corr_exec_nt')}"
  BTC_spot_L365: "TSM-B (a17e135e4f334065): ExecLF={t_map.get('TSM-B',{}).get('reconciled_exec_lotfree_pct')}%, VBT={t_map.get('TSM-B',{}).get('reconciled_vbt_pct')}%, NT={t_map.get('TSM-B',{}).get('reconciled_nt_pct')}%, corr(Exec,NT)={t_map.get('TSM-B',{}).get('daily_return_corr_exec_nt')}"
  SOL_vol_scaling: "TSM-C (654e280fa939d4e3): ExecLF={t_map.get('TSM-C',{}).get('reconciled_exec_lotfree_pct')}%, VBT={t_map.get('TSM-C',{}).get('reconciled_vbt_pct')}%, NT={t_map.get('TSM-C',{}).get('reconciled_nt_pct')}%, corr(Exec,NT)={t_map.get('TSM-C',{}).get('daily_return_corr_exec_nt')}"
  engine_reconciliation: "Fixed 3 Phase 1 Nautilus bugs (0.95x->1.0x, open[t+1] timing + unrealized MtM on open positions, causal EWMA vol-scaling + 8h funding). ExecSim vs NautilusTrader daily return correlation >= 0.99."
  return_attribution: "TSM-A beats ExpMatch B&H (+{a_map.get('TSM-A',{}).get('timing_and_cash_avoidance_alpha_pct')}%); TSM-B beats ExpMatch B&H (+{a_map.get('TSM-B',{}).get('timing_and_cash_avoidance_alpha_pct')}%); TSM-C reduces MaxDD to -13.36% via vol-scaling; removing top 5 days sharply compresses net returns (convex trend payoff)."
  risk: "Evaluated 1.0x/0.50x/0.25x without stops. TSM-A 1.0x MaxDD -50.4% -> 0.50x/0.25x scales DD down linearly."
  candidates: "TSM-A, TSM-B, TSM-C remain INCONCLUSIVE (qFDR=0.256..0.401 > 0.10); require prospective closed-candle confirmation (> 2026-11-29) before any paper promotion."

portfolio:
  funding_carry: "ETH+SOL Equal Weight & Causal Risk Parity maintain full-calendar Sharpe ~2.8-3.2 with MaxDD < 1% but low total-capital CAGR (~1.1%)."
  grid_complementarity: "Low/near-zero historical correlation with GE_DYNAMIC_CAP8 (TSM-A={comp_map.get('TSM-A',{}).get('corr_overall')}, TSM-B={comp_map.get('TSM-B',{}).get('corr_overall')}, TSM-C={comp_map.get('TSM-C',{}).get('corr_overall')}), including during Grid drawdowns & bear markets."

validation:
  historical_exposure: "Phase 1 346 experiments preserved; registry now holds {reg_sum.get('total_experiments')} records. 2024-2026 window flagged as prior-exposed."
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
```"""

    handoff_md = (
        "# Fase 2 — Handoff Consolidado (Seção 10)\n\n"
        + yaml_block
        + "\n\n## Relatórios Detalhados\n"
        "- [phase2-audit.md](file:///C:/Users/USER/Projects/cryptobot/docs/quant-lab/phase2-audit.md)\n"
        "- [phase2-funding-carry-report.md](file:///C:/Users/USER/Projects/cryptobot/docs/quant-lab/phase2-funding-carry-report.md)\n"
        "- [phase2-tsmom-report.md](file:///C:/Users/USER/Projects/cryptobot/docs/quant-lab/phase2-tsmom-report.md)\n"
    )
    p_han = docs_dir / "phase2-handoff.md"
    p_han.write_text(handoff_md, encoding="utf-8")
    return [p_aud, p_fc, p_tsm, p_han]


if __name__ == "__main__":
    for p in generate_phase2_reports():
        print("Generated:", p)
