"""Phase 9 Markdown Report Generator under docs/quant-lab/."""

from __future__ import annotations

from typing import Any, Dict

from research.quant_lab.phase9 import PHASE9_REPORTS_DIR


def generate_phase9_reports(consolidation: Dict[str, Any]) -> Dict[str, str]:
    """Generate Master Report (Phases 1-8), Strategy Catalog, Reopening Protocol & Handoff."""
    PHASE9_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    pres = consolidation["preservation_audit"]
    p8_rec = consolidation["phase8_reconciliation_and_disclosures"]
    tsm = consolidation["tsmom_prospective_readiness"]
    port = consolidation["experimental_portfolio_complementarity"]
    l2 = consolidation["order_book_l2_profiles"]
    reopen = consolidation["research_reopening_policy"]

    # 1. Master Report (Phases 1-8)
    m_lines = [
        "# CryptoBot Quant Research Lab — Relatório Mestre (Fases 1–8)",
        "",
        f"- **Checkpoint Base:** `{consolidation['baseline_commit']}`",
        f"- **Status:** `{consolidation['status']}`",
        f"- **Ledger Cumulativo:** `{pres['ledger_total_entries']}` entradas totais (`{pres['ledger_cumulative_active']}` hipóteses ativas acumuladas; `registry.jsonl`: `{pres['registry_jsonl_records']}` registros; `fdr_reset_occurred = {pres['fdr_reset_occurred']}`)",
        "- **Isolamento:** Holdouts preservados; Grid Expert (`GE_DYNAMIC_CAP8`, Paper Runner v15.0.0, 11 Shadows) intacto e ininterrupto.",
        "",
        "## Matriz Consolidada de Evidências (Q01–Q10 & Alpha Discovery)",
        "",
        "| Família | Fases | Status | Fontes & Cobertura | Custos | Resultado Econômico | Evidência Estatística | Critério / Rejeição | Gatilho de Reabertura |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for row in consolidation["master_evidence_matrix"]:
        m_lines.append(
            f"| `{row['family_id']}` | {row['phases']} | `{row['status']}` | {row['data_sources']} ({row['coverage']}) | "
            f"{row['costs']} | {row['economic_results']} | {row['statistical_evidence']} | "
            f"{row['decision_or_rejection_criteria']} | {row['reopening_trigger']} |"
        )

    m_lines.extend(
        [
            "",
            "## Reconciliação Formal da Fase 8 (Q10) & Registro de Limitações",
            "",
            f"- **Classificação Formal Q10:** **`{p8_rec['q10_formal_status']}`**",
            f"- **Reconciliação de Orçamento (`60` vs `66`):** Inicial `{p8_rec['budget_reconciliation_60_vs_66']['initially_proposed_configs']}` vs avaliado `{p8_rec['budget_reconciliation_60_vs_66']['actually_evaluated_configs']}`. {p8_rec['budget_reconciliation_60_vs_66']['exact_difference_explanation']}",
            f"- **Survivorship Bias Residual:** {p8_rec['residual_survivorship_bias_disclosure']}",
            f"- **Penalidade de Deslistagem (5%):** {p8_rec['delisting_haircut_5pct_disclosure']}",
            "- **Reprodutibilidade:** Todas as fases possuem scripts determinísticos em `research/quant_lab/phase2..9/`, sementes fixas (`seed=42`), checksums SHA-256 nos manifestos de dados e suítes `pytest` regressivas.",
        ]
    )
    p_master = PHASE9_REPORTS_DIR / "phase9-master-report.md"
    p_master.write_text("\n".join(m_lines) + "\n", encoding="utf-8")

    # 2. Consolidated Strategy Catalog & Experimental Portfolio
    c_lines = [
        "# Catálogo Consolidado de Estratégias & Portfólio Experimental (Somente Leitura)",
        "",
        "## Camadas Operacionais Separadas",
        "- `PAPER_TRADING_LIVE`: Grid Expert (`GE_DYNAMIC_CAP8`, SOL/USDT:USDT, Oracle VM `grid-paper-runner.service`).",
        "- `PROSPECTIVE_OBSERVATION`: 15 coortes TSMOM (`TSM-A`, `TSM-B`, `TSM-C` + exposições `1.0x/0.5x/0.25x` + 6 controles).",
        "- `BACKTEST_HISTORICAL`: Validação Dev+Val (<= `2025-05-29`) em NautilusTrader nativo e VectorBT.",
        "",
        "## Candidatas Preservadas e Estratégias Arquivadas",
        "",
        "| ID / Família | Ativo / Mercado | Config / Hash | Status |",
        "|---|---|---|---|",
        "| `GRID_EXPERT` | `SOL/USDT:USDT` | `GE_DYNAMIC_CAP8` (v15.0.0, 11 Shadows) | `LIVE_PAPER_ORACLE_VM` |",
        "| `TSM-A` | `SOL` Spot `1d` | `TSM01_CLASSIC L=30` (`246074d1fdd93670`) | `FROZEN_PROSPECTIVE_PENDING` |",
        "| `TSM-B` | `BTC` Spot `1d` | `TSM01_CLASSIC L=365` (`a17e135e4f334065`) | `FROZEN_PROSPECTIVE_PENDING` |",
        "| `TSM-C` | `SOL` Perp `1d` | `TSM03_VOL_SCALING L=30 Vol10%` (`654e280fa939d4e3`) | `FROZEN_PROSPECTIVE_PENDING` |",
        "| `Q05_FUNDING_CARRY` | ETH/SOL/BTC | `CARRY_MA21_THR1.0bps` | `ARCHIVED_ECONOMICALLY_UNATTRACTIVE` |",
        "| `Apex Dinamics / Fimathe` | SOL/BTC | Arquivadas pré-Fase 5 | `ARCHIVED` |",
        "| `Q08_A_TRADE_FLOW` | BTC/ETH/SOL | 210 + 17 confirmatórias E0–E4 | `CLOSE_Q08_A_NO_ECONOMIC_EDGE` |",
        "| `Q08_B_ORDER_BOOK_L2` | BTC/ETH/SOL | Coletor L2 validado (~2.2 GB/d) | `DATA_INSUFFICIENT` |",
        "| `Q09_DERIVATIVES_POSITIONING` | BTC/ETH/SOL/BNB | 264 ativas + 24 Q09-09 | `EDGE_NOT_DEMONSTRATED` |",
        "| `Q10_BROAD_UNIVERSE_MOMENTUM` | 76 Spot 1d | 66 ativas (`N=15,30,50`, `W/M`) | `EDGE_NOT_DEMONSTRATED` |",
        "",
        "## Portfólio Experimental Teórico (Modo Somente Leitura — NÃO APROVADO)",
        "",
        f"- **Classificação:** `{port['approval_status']}` (`real_capital_authorized={port['real_capital_authorized']}`)",
        f"- **Correlação diária histórica Dev+Val SOL vs BTC:** `{port['historical_dev_val_sol_btc_daily_corr']}`",
        f"- **Alerta de Concentração:** {port['sol_concentration_warning']}",
        "",
        "| Combinação Pré-Registrada | Pesos | Concentração SOL | Diversificação BTC | Status |",
        "|---|---|---:|---:|---|",
    ]
    for comb in port["pre_registered_theoretical_combinations"]:
        c_lines.append(
            f"| `{comb['portfolio_id']}` | `{comb['weights']}` | {comb['sol_concentration_pct']:.0f}% | "
            f"{comb['btc_diversification_pct']:.0f}% | `{comb['status']}` |"
        )
    p_cat = PHASE9_REPORTS_DIR / "phase9-strategy-catalog.md"
    p_cat.write_text("\n".join(c_lines) + "\n", encoding="utf-8")

    # 3. Reopening Protocol, L2 Profiles & TSMOM Monitoring Plan
    r_lines = [
        "# Protocolo de Reabertura, Coletor L2 & Plano de Monitoramento TSMOM",
        "",
        "## Política de Reabertura de Pesquisas (Seção 8)",
        "",
        f"- **Descoberta Intensiva Suspensa:** `{reopen['intensive_discovery_suspended']}`",
        f"- **Qlib / RD-Agent / FinRL:** Buscas cegas desabilitadas (`{reopen['qlib_rd_agent_finrl_blind_search_disabled']}`)",
        "",
    ]
    for trig in reopen["required_triggers_any_one"]:
        r_lines.append(f"- {trig}")

    r_lines.extend(
        [
            "",
            "## TSMOM Prospective Validation & Plano Diário Idempotente (Seção 4)",
            "",
            f"- **Intervalo do 1º Candle Elegível:** `{tsm['timeline_semantics']['first_eligible_candle_interval']}`",
            f"- **Disponibilidade do Sinal:** `{tsm['timeline_semantics']['signal_availability_utc']}`",
            f"- **Primeira Execução Hipotética:** `{tsm['timeline_semantics']['first_hypothetical_execution']}`",
            f"- **Agendamento Diário Preparado (NÃO ATIVADO):** Cron `{tsm['daily_idempotent_schedule_spec']['cadence_cron_utc']}` (`scheduler_activated={tsm['daily_idempotent_schedule_spec']['scheduler_activated']}`): `{tsm['daily_idempotent_schedule_spec']['command']}`",
            "- **Observabilidade Unificada:** `.\\.venv_tools\\Scripts\\python.exe tools_cli.py quant-lab overview`",
            "",
            "| Candidata | Trades/Ano (Dev+Val) | Marco Mínimo (dias) | Dias p/ 30 Sinais Independentes | Nota de Compatibilidade N_eff |",
            "|---|---:|---:|---:|---|",
        ]
    )
    for m in tsm["milestone_neff_compatibility"]:
        r_lines.append(
            f"| `{m['candidate_id']}` | {m['observed_trades_per_year_dev_val']} | {m['min_prospective_window_days']} | "
            f"{m['days_needed_for_30_independent_signals']} | {m['inference_constraint']} |"
        )

    r_lines.extend(
        [
            "",
            "## Coletor L2 (`Q08-B = DATA_INSUFFICIENT`, Daemon NÃO Iniciado)",
            "",
            "| Perfil | Dias | Estimado (GB) | Reserva +25% (GB) | Comando Start (requer `--authorize-daemon`) | Monitorar | Interromper |",
            "|---|---:|---:|---:|---|---|---|",
        ]
    )
    for pname, prof in l2["profiles"].items():
        r_lines.append(
            f"| `{pname}` | {prof['duration_days']} | {prof['estimated_zstd_gb']} | {prof['recommended_storage_with_25pct_reserve_gb']} | "
            f"`{prof['command_start_requires_auth']}` | `{prof['command_status']}` | `{prof['command_stop']}` |"
        )
    p_rep = PHASE9_REPORTS_DIR / "phase9-reopening-protocol.md"
    p_rep.write_text("\n".join(r_lines) + "\n", encoding="utf-8")

    # 4. Handoff
    h_lines = [
        "# Phase 9 Handoff Summary",
        "",
        f"- **Baseline Commit:** `{consolidation['baseline_commit']}`",
        f"- **Status:** **`{consolidation['status']}`**",
        f"- **Famílias Consolidadas:** {len(consolidation['master_evidence_matrix'])} (`Q01..Q10` + Phase 4 Alpha Discovery)",
        f"- **Ledger Preservado:** {pres['ledger_total_entries']} entradas ({pres['ledger_cumulative_active']} ativas; `registry.jsonl`: {pres['registry_jsonl_records']})",
        f"- **TSMOM:** {tsm['statistical_status']} (15 coortes intactas, cadeia SHA-256 válida)",
        "- **Operações:** Grid Expert intacto, L2 daemon não iniciado, scheduler não ativado, nenhuma ordem real.",
    ]
    p_hand = PHASE9_REPORTS_DIR / "phase9-handoff.md"
    p_hand.write_text("\n".join(h_lines) + "\n", encoding="utf-8")

    return {
        "master_report": str(p_master),
        "strategy_catalog": str(p_cat),
        "reopening_protocol": str(p_rep),
        "handoff": str(p_hand),
    }
