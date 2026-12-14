"""Generate Markdown research reports under docs/quant-lab/ from verified JSON artifacts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from research.quant_lab import ARTIFACTS_DIR, PROJECT_ROOT


def _load_json(name: str) -> Dict[str, Any]:
    p = ARTIFACTS_DIR / name
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8"))


def _md_table(headers: List[str], rows: List[List[Any]]) -> str:
    if not rows:
        return "_No records._\n"
    head = "| " + " | ".join(headers) + " |"
    sep = "| " + " | ".join(["---"] * len(headers)) + " |"
    body = ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join([head, sep, *body]) + "\n"


def generate_all_reports() -> List[Path]:
    docs_dir = PROJECT_ROOT / "docs" / "quant-lab"
    docs_dir.mkdir(parents=True, exist_ok=True)

    catalog = _load_json("catalog.json")
    manifest = _load_json("data_manifest.json")
    specs = _load_json("kucoin_contract_specs.json")
    q01 = _load_json("q01_tsmom_results.json")
    q02 = _load_json("q02_mean_reversion_results.json")
    q03 = _load_json("q03_csmom_results.json")
    q04 = _load_json("q04_stat_arb_results.json")
    q05 = _load_json("q05_funding_carry_results.json")
    q06 = _load_json("q06_vrp_results.json")
    q07 = _load_json("q07_liquidity_sweep_results.json")
    q08 = _load_json("q08_ofi_results.json")
    handoff = _load_json("handoff_summary.json")

    prio_lines: List[Dict[str, Any]] = []
    prio_path = ARTIFACTS_DIR / "priority_log.jsonl"
    if prio_path.exists():
        for line in prio_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                prio_lines.append(json.loads(line))

    # 1. catalog.md
    fam_rows = []
    for fid, f in sorted((catalog.get("families") or {}).items()):
        fam_rows.append(
            [
                fid,
                f["wave"],
                f["name"],
                ", ".join(f["markets"]),
                ", ".join(f["timeframes"]),
                f["max_budget_experiments"],
                f["priority_rank"],
            ]
        )

    ds_rows = []
    for k, d in sorted((manifest.get("datasets") or {}).items()):
        if "integrity" in d:
            sp = d["splits"]
            integ = d["integrity"]
            ds_rows.append(
                [
                    k,
                    d["source"],
                    integ["rows"],
                    sp["start_utc"][:10],
                    sp["val_end_utc"][:10],
                    sp["holdout_start_utc"][:10] + ".." + sp["end_utc"][:10],
                    integ["gap_count"],
                    "YES" if sp.get("holdout_overlaps_prior_research") else "NO",
                ]
            )
        else:
            ds_rows.append(
                [
                    k,
                    d["source"],
                    d["rows"],
                    d["start_utc"][:10],
                    "-",
                    d["end_utc"][:10],
                    0,
                    "YES",
                ]
            )

    spec_rows = [
        [
            a,
            s.get("native_id"),
            s.get("contract_size"),
            s.get("lot_size"),
            s.get("tick_size"),
            s.get("min_amount"),
            s.get("max_leverage"),
            s.get("taker_fee_rate"),
            s.get("maker_fee_rate"),
        ]
        for a, s in sorted(specs.items())
    ]

    prio_rows = [[p["timestamp_utc"][:19], p["wave"], p["family_id"], p["action"], p["reason"]] for p in prio_lines]

    catalog_md = (
        "# CryptoBot Quant Research Lab — Catálogo, Dados & Governança\n\n"
        f"**Gerado em (UTC):** {manifest.get('generated_at_utc', '')}\n\n"
        "## 1. Famílias Registradas (3 Ondas)\n\n"
        + _md_table(
            ["Family ID", "Wave", "Nome", "Mercados", "Timeframes", "Orçamento Máx.", "Prioridade"],
            fam_rows,
        )
        + "\n## 2. Especificações Operacionais KuCoin Futures\n\n"
        + _md_table(
            ["Ativo", "Contrato", "Contract Size", "Lot Size", "Tick Size", "Min Amount", "Max Lev", "Taker Fee", "Maker Fee"],
            spec_rows,
        )
        + "\n## 3. Manifesto de Datasets Imutáveis & Governança de Holdout (50% Dev / 20% Val / 30% Holdout)\n\n"
        + _md_table(
            ["Dataset", "Fonte", "Linhas", "Início", "Fim Dev+Val (70%)", "Holdout Selado (30%)", "Gaps", "Sobrepõe Pesquisa Prévia"],
            ds_rows,
        )
        + "\n> **Nota de Exposição Prévia:** O bloco histórico recente (`2024-06-11..2026-11-28`) foi examinado por Grid Expert / Apex / Fimathe. "
        "Datas prospectivas (`> 2026-11-29`) permanecem reservadas como holdout genuinamente independente.\n\n"
        "## 4. Log Dinâmico de Prioridades\n\n"
        + _md_table(["Timestamp UTC", "Onda", "Família/Etapa", "Ação", "Motivo"], prio_rows)
    )
    p_cat = docs_dir / "catalog.md"
    p_cat.write_text(catalog_md, encoding="utf-8")

    # 2. q01-tsmom-report.md
    es_rows_all = q01.get("event_study") or []
    es_top = sorted(es_rows_all, key=lambda x: (x.get("q_fdr", 1.0), -abs(x.get("ic_spearman", 0.0))))[:25]
    es_tbl = [
        [
            r["asset"],
            r["market"],
            r["timeframe"],
            r["lookback"],
            r["horizon_bars"],
            r["n_events"],
            r["n_eff"],
            r["ic_spearman"],
            r["directional_persistence"],
            r["gross_mean_bps"],
            r["net_mean_bps_1x"],
            r["long_gross_bps"],
            r["short_gross_bps"],
            r["hac_t_stat"],
            r.get("q_fdr"),
        ]
        for r in es_top
    ]

    ranked_q01 = (q01.get("ranked_strategies") or [])[:30]
    rank_tbl = [
        [
            r["variant"],
            r["asset"],
            r["market"],
            r["timeframe"],
            json.dumps(r["params"], separators=(",", ":")),
            r["net_return_pct"],
            r["cagr_pct"],
            r["sharpe"],
            f"[{r['sharpe_ci_low']}, {r['sharpe_ci_high']}]",
            r["max_drawdown_pct"],
            r["annual_turnover"],
            r["avg_exposure"],
            r["long_pnl_usdt"],
            r["short_pnl_usdt"],
            r.get("grid_expert_corr"),
            r.get("q_fdr"),
        ]
        for r in ranked_q01
    ]

    # Best per variant TSM01..TSM07
    best_by_var: Dict[str, Dict[str, Any]] = {}
    for r in q01.get("ranked_strategies") or []:
        v = r["variant"]
        if v not in best_by_var:
            best_by_var[v] = r
    var_tbl = [
        [
            v,
            r["asset"],
            r["market"],
            r["timeframe"],
            r["net_return_pct"],
            r["cagr_pct"],
            r["sharpe"],
            r["sortino"],
            r["calmar"],
            r["max_drawdown_pct"],
            r["annual_cost_drag_pct"],
            r["return_per_unit_exposure_pct"],
            r.get("q_fdr"),
        ]
        for v, r in sorted(best_by_var.items())
    ]

    ctrl_tbl = [
        [
            r["variant"],
            r["asset"],
            r["timeframe"],
            r["net_return_pct"],
            r["cagr_pct"],
            r["sharpe"],
            r["max_drawdown_pct"],
            r["avg_exposure"],
        ]
        for r in (q01.get("controls") or [])[:24]
    ]

    deep_tbl = [
        [
            d["variant"],
            d["asset"],
            d["market"],
            d["tf"],
            d["metrics"]["net_return_pct"],
            d["metrics"]["sharpe"],
            d["matched_random"]["random_p95_sharpe"],
            d["beats_random_p95"],
            d["walk_forward"]["positive_folds_ratio"],
            d["breakeven_cost_mult"],
            d["lot_free_net_pct"],
            d["classification"],
        ]
        for d in (q01.get("deep_validations") or [])
    ]

    ext_tbl = [
        [
            e["base_variant"],
            e["asset"],
            e["tf"],
            e["extension"],
            e["base_net_pct"],
            e["ext_net_pct"],
            e["delta_net_pct"],
            e["base_sharpe"],
            e["ext_sharpe"],
            e["base_max_dd_pct"],
            e["ext_max_dd_pct"],
            e["stop_hits"],
        ]
        for e in (q01.get("operational_extensions") or [])
    ]

    lev_tbl = [
        [
            l["variant"],
            l["asset"],
            l["market"],
            l["tf"],
            f"{l['leverage']}x",
            l["net_return_pct"],
            l["cagr_pct"],
            l["sharpe"],
            l["max_drawdown_pct"],
            l["liquidated"],
            l["lot_rejections"],
        ]
        for l in (q01.get("leverage_matrix") or [])
    ]

    parity_tbl = [
        [
            p["variant"],
            p["asset"],
            p["market"],
            p["tf"],
            p["lookback"],
            p["executable_sim_net_pct"],
            p["vectorbt_net_pct"],
            p["nautilus_net_pct"],
            p["nautilus_orders_filled"],
            p["vbt_vs_nt_diff_pct"],
            p["lot_free_diag_net_pct"],
        ]
        for p in (q01.get("cross_engine_parity") or [])
    ]

    tsm08_tbl = [
        [
            m["variant"],
            m["timeframe"],
            m["lookback"],
            m["days"],
            m["net_return_pct"],
            m["cagr_pct"],
            m["sharpe"],
            m["max_drawdown_pct"],
            m["avg_pairwise_corr"],
            m["p_value"],
        ]
        for m in (q01.get("tsm08_multi_asset") or [])
    ]

    cad_tbl = [
        [c["asset"], c["tf"], c["lookback"], c["cadence"], c["net_return_pct"], c["sharpe"], c["annual_turnover"], c["max_drawdown_pct"]]
        for c in (q01.get("cadence_comparisons") or [])
    ]

    ema_ng = q01.get("ema_without_grid_control") or {}
    qs_links = "\n".join(f"- [{Path(p).name}](file:///{str(PROJECT_ROOT / p).replace(chr(92), '/')})" for p in (q01.get("quantstats_reports") or []))

    q01_md = (
        "# Q01 — Time-Series Momentum (TSMOM): Relatório Científico Completo\n\n"
        f"> {q01.get('academic_vs_crypto_note', '')}\n\n"
        f"- **Total de linhas no Event Study:** {q01.get('event_study_count', 0)}\n"
        f"- **Total de simulações de variantes & controles:** {q01.get('total_variant_experiments', 0)}\n\n"
        "## 1. Event Study Causal (Top 25 por qFDR / IC)\n\n"
        + _md_table(
            ["Asset", "Mkt", "TF", "L", "h", "N", "N_eff", "IC_S", "Persist.", "Gross(bps)", "Net1x(bps)", "Long(bps)", "Short(bps)", "HAC t", "q_FDR"],
            es_tbl,
        )
        + "\n## 2. Comparação de Variantes TSMOM (Melhor por Variante)\n\n"
        + _md_table(
            ["Variante", "Asset", "Mkt", "TF", "Net%", "CAGR%", "Sharpe", "Sortino", "Calmar", "MaxDD%", "CostDrag%/yr", "Ret/Exp%", "q_FDR"],
            var_tbl,
        )
        + "\n## 3. Top 30 Execuções Rankeadas (1.000 USDT Executável, Dev+Val 70%)\n\n"
        + _md_table(
            ["Variante", "Asset", "Mkt", "TF", "Params", "Net%", "CAGR%", "Sharpe", "IC 95% Sharpe", "MaxDD%", "Turn/yr", "AvgExp", "Long$", "Short$", "CorrGrid", "q_FDR"],
            rank_tbl,
        )
        + "\n## 4. Controles Obrigatórios (Passivos, EMA50/200 & EMA sem Grid)\n\n"
        + _md_table(
            ["Controle", "Asset", "TF", "Net%", "CAGR%", "Sharpe", "MaxDD%", "AvgExp"],
            ctrl_tbl,
        )
        + f"\n**Controle EMA sem Grid (Grid Expert repo SOL 15m/4h KISS):** `{json.dumps(ema_ng)}`\n\n"
        + "## 5. Cadência de Rebalanceamento (Candle vs Diário/Semanal)\n\n"
        + _md_table(["Asset", "TF", "L", "Cadência", "Net%", "Sharpe", "Turn/yr", "MaxDD%"], cad_tbl)
        + "\n## 6. Validação Aprofundada (Random Pareado, Walk-Forward 5-Fold, Estresse de Custos, Lot-Free)\n\n"
        + _md_table(
            ["Variante", "Asset", "Mkt", "TF", "Net%", "Sharpe", "Rand_p95", "BeatsRand", "WF_PosRatio", "CostBE_Mult", "LotFree%", "Classificação"],
            deep_tbl,
        )
        + "\n## 7. Extensões Operacionais Isoladas da Baseline (Seção 8)\n\n"
        + _md_table(
            ["Base", "Asset", "TF", "Extensão", "BaseNet%", "ExtNet%", "DeltaNet%", "BaseSharpe", "ExtSharpe", "BaseDD%", "ExtDD%", "Stops"],
            ext_tbl,
        )
        + "\n## 8. Matriz de Capital e Alavancagem (1.000 USDT @ 1x / 2x / 3x)\n\n"
        + _md_table(
            ["Variante", "Asset", "Mkt", "TF", "Lev", "Net%", "CAGR%", "Sharpe", "MaxDD%", "Liquidado", "LotRej"],
            lev_tbl,
        )
        + "\n## 9. Validação Cruzada entre Motores (Simulador Executável vs VectorBT vs NautilusTrader)\n\n"
        + _md_table(
            ["Variante", "Asset", "Mkt", "TF", "L", "ExecSim%", "VectorBT%", "Nautilus%", "NT_Fills", "|VBT-NT|%", "LotFree%"],
            parity_tbl,
        )
        + "\n## 10. TSM08 — Portfólio Multi-Ativo (Equal Weight vs Vol-Norm vs Riskfolio HRP)\n\n"
        + _md_table(
            ["Variante", "TF", "L", "Dias", "Net%", "CAGR%", "Sharpe", "MaxDD%", "AvgPairCorr", "p_value"],
            tsm08_tbl,
        )
        + "\n## 11. Relatórios QuantStats HTML\n\n"
        + (qs_links or "_Nenhum relatório gerado._")
        + "\n"
    )
    p_q01 = docs_dir / "q01-tsmom-report.md"
    p_q01.write_text(q01_md, encoding="utf-8")

    # 3. handoff-summary.md
    top_global = [
        [
            r["family"],
            r["variant"],
            r["asset"],
            r["market"],
            r["timeframe"],
            r["net_return_pct"],
            r["cagr_pct"],
            r["sharpe"],
            r["max_drawdown_pct"],
            r.get("q_fdr"),
            r.get("global_q_fdr"),
            r["classification"],
        ]
        for r in (handoff.get("global_top_hypotheses") or [])[:20]
    ]

    q02_top = (q02.get("ranked_strategies") or [])[:5]
    q03_top = (q03.get("ranked_strategies") or [])[:5]
    q04_top = (q04.get("ranked_strategies") or [])[:5]
    q05_top = (q05.get("ranked_strategies") or [])[:6]
    q07_top = (q07.get("ranked_strategies") or [])[:5]

    handoff_md = (
        "# CryptoBot Quant Research Lab — Handoff Consolidado (Ondas 1–3)\n\n"
        f"- **Gerado em (UTC):** {handoff.get('generated_at_utc')}\n"
        f"- **Famílias Registradas:** {len(catalog.get('families') or {})} (`Q01` a `Q08`)\n"
        f"- **Total de Experimentos Registrados:** {handoff.get('total_experiments')}\n"
        f"- **Distribuição por Família:** `{json.dumps(handoff.get('by_family'))}`\n"
        f"- **Distribuição por Classificação:** `{json.dumps(handoff.get('by_classification'))}`\n\n"
        "## Top 20 Hipóteses Globais (com qFDR Global)\n\n"
        + _md_table(
            ["Família", "Variante", "Ativo", "Mkt", "TF", "Net%", "CAGR%", "Sharpe", "MaxDD%", "qFDR_Fam", "qFDR_Glob", "Classificação"],
            top_global,
        )
        + "\n## Resumo das Demais Famílias (Q02–Q08)\n\n"
        "### Q02 — Mean Reversion (Onda 1)\n"
        + _md_table(
            ["Asset", "TF", "Win", "Net%", "Sharpe", "MaxDD%", "q_FDR", "Classificação"],
            [[r["asset"], r["tf"], r["window"], r["net_return_pct"], r["sharpe"], r["max_drawdown_pct"], r.get("q_fdr"), r["classification"]] for r in q02_top],
        )
        + "\n### Q03 — Cross-Sectional Momentum (Onda 1)\n"
        + _md_table(
            ["Variante", "TF", "Net%", "Sharpe", "MaxDD%", "q_FDR", "Classificação"],
            [[r["variant"], r["tf"], r["net_return_pct"], r["sharpe"], r["max_drawdown_pct"], r.get("q_fdr"), r["classification"]] for r in q03_top],
        )
        + "\n### Q04 — Statistical Arbitrage (Onda 2)\n"
        + _md_table(
            ["Par", "TF", "ADF p", "Net%", "Sharpe", "MaxDD%", "q_FDR", "Classificação"],
            [[r["pair"], r["timeframe"], r["adf_p_value"], r["net_return_pct"], r["sharpe"], r["max_drawdown_pct"], r.get("q_fdr"), r["classification"]] for r in q04_top],
        )
        + "\n### Q05 — Funding Rate Carry (Onda 2)\n"
        + _md_table(
            ["Variante", "Asset", "Ativo%", "Net%", "CAGR%", "Sharpe", "MaxDD%", "q_FDR", "Classificação"],
            [[r["variant"], r["asset"], r["active_pct"], r["net_return_pct"], r["cagr_pct"], r["sharpe"], r["max_drawdown_pct"], r.get("q_fdr"), r["classification"]] for r in q05_top],
        )
        + "\n### Q06 — Volatility Risk Premium (Onda 3)\n"
        + f"- **Status:** `{q06.get('status')}` — {((q06.get('record') or {}).get('failures') or [''])[0]}\n\n"
        + "### Q07 — Liquidity Sweep Reversal (Onda 3)\n"
        + _md_table(
            ["Asset", "TF", "SwingW", "Net%", "Sharpe", "MaxDD%", "q_FDR", "Classificação"],
            [[r["asset"], r["tf"], r["swing_window"], r["net_return_pct"], r["sharpe"], r["max_drawdown_pct"], r.get("q_fdr"), r["classification"]] for r in q07_top],
        )
        + "\n### Q08 — Order Flow Imbalance (Onda 3)\n"
        + f"- **Status:** `{q08.get('status')}` — {((q08.get('record') or {}).get('failures') or [''])[0]}\n\n"
        "## Governança Operacional\n"
        "- Grid Expert: intacto e sem interrupção.\n"
        "- Apex Dinamics e Fimathe: não reabertos.\n"
        "- Ordens reais e paper trading automático: não executados.\n"
    )
    p_han = docs_dir / "handoff-summary.md"
    p_han.write_text(handoff_md, encoding="utf-8")
    return [p_cat, p_q01, p_han]


if __name__ == "__main__":
    paths = generate_all_reports()
    for p in paths:
        print("Generated:", p)
