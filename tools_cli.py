"""Unified CLI for all operational trading & quantitative tools in ferramentas/."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
from rich.console import Console
from rich.table import Table

from tools import (
    analyze_grid_regime,
    compute_glft_skew,
    compute_indicators,
    compute_metrics,
    design_grid_plan,
    fetch_contract_info,
    fetch_ohlcv_df,
    fetch_ticker,
    generate_html_report,
    load_returns_from_bot_db,
    optimize_portfolio,
    price_european_option,
    probe_all,
    run_hft_smoke,
    run_ma_crossover,
    run_nautilus_smoke,
    simulate_grid_backtest,
)
from tools.notebooklm_bridge import (
    DEFAULT_CATALOG_PATH,
    NotebookLMBridge,
    NotebookLMError,
)

console = Console()


def _print_json(data: Dict[str, Any]) -> None:
    console.print_json(json.dumps(data, ensure_ascii=False, default=str))


def cmd_status(_args: argparse.Namespace) -> int:
    results = probe_all()
    table = Table(title="Ferramentas do Ecossistema CryptoBot (ferramentas/)", show_lines=True)
    table.add_column("Ferramenta", style="bold cyan", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Versao", style="magenta", no_wrap=True)
    table.add_column("Licenca", no_wrap=True)
    table.add_column("O que faz / Comandos")

    op_count = 0
    for item in results:
        if item["status"] == "OPERACIONAL":
            op_count += 1
            status_txt = "[bold green]OPERACIONAL[/bold green]"
        else:
            status_txt = "[yellow]AMBIENTE ISOLADO[/yellow]"

        cmds_txt = ""
        if item["commands"]:
            cmds_txt = "\n[dim]Cmds: " + " | ".join(item["commands"]) + "[/dim]"
        elif item["notes"]:
            cmds_txt = f"\n[dim]{item['notes']}[/dim]"

        table.add_row(
            item["name"],
            status_txt,
            str(item["version"]),
            item["license"],
            f"{item['summary']}{cmds_txt}",
        )

    console.print(table)
    console.print(
        f"\n[bold]Resumo:[/bold] {op_count}/{len(results)} ferramentas operacionais no ambiente `.venv_tools`."
    )
    return 0


def cmd_ticker(args: argparse.Namespace) -> int:
    data = fetch_ticker(symbol=args.symbol, exchange_id=args.exchange)
    _print_json(data)
    return 0


def cmd_kucoin_contract(args: argparse.Namespace) -> int:
    data = fetch_contract_info(symbol=args.symbol)
    _print_json(data)
    return 0


def cmd_indicators(args: argparse.Namespace) -> int:
    df = fetch_ohlcv_df(
        symbol=args.symbol,
        timeframe=args.tf,
        limit=args.limit,
        exchange_id=args.exchange,
    )
    data = compute_indicators(df)
    data["symbol"] = args.symbol
    data["timeframe"] = args.tf
    data["exchange"] = args.exchange
    _print_json(data)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    returns = load_returns_from_bot_db(db_path=args.db)
    if len(returns) < 2:
        console.print(
            f"[yellow]Aviso:[/yellow] '{args.db}' nao possui >= 2 dias de trades fechados para gerar QuantStats."
        )
        return 0
    metrics = compute_metrics(returns)
    if args.html:
        html_path = generate_html_report(returns, output_path=args.html)
        metrics["html_report"] = html_path
    _print_json(metrics)
    return 0


def cmd_optimize(args: argparse.Namespace) -> int:
    symbols: List[str] = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if len(symbols) < 2:
        raise ValueError("Informe pelo menos 2 simbolos separados por virgula.")

    closes: Dict[str, pd.Series] = {}
    for sym in symbols:
        df = fetch_ohlcv_df(
            symbol=sym,
            timeframe=args.tf,
            limit=args.limit,
            exchange_id=args.exchange,
        )
        closes[sym] = df["close"]

    prices_df = pd.DataFrame(closes).dropna()
    returns_df = prices_df.pct_change().dropna()
    weights = optimize_portfolio(returns_df, model=args.model, rm=args.rm)
    _print_json({"model": args.model, "rm": args.rm, "exchange": args.exchange, "weights": weights})
    return 0


def cmd_price_option(args: argparse.Namespace) -> int:
    res = price_european_option(
        spot=args.spot,
        strike=args.strike,
        rate=args.rate,
        volatility=args.vol,
        days_to_maturity=args.days,
        option_type=args.type,
    )
    _print_json(res)
    return 0


def cmd_backtest_vbt(args: argparse.Namespace) -> int:
    df = fetch_ohlcv_df(
        symbol=args.symbol,
        timeframe=args.tf,
        limit=args.limit,
        exchange_id=args.exchange,
    )
    res = run_ma_crossover(
        df["close"],
        fast_window=args.fast,
        slow_window=args.slow,
    )
    res["symbol"] = args.symbol
    res["timeframe"] = args.tf
    _print_json(res)
    return 0


def cmd_nautilus_check(_args: argparse.Namespace) -> int:
    _print_json(run_nautilus_smoke())
    return 0


def cmd_hft_check(_args: argparse.Namespace) -> int:
    _print_json(run_hft_smoke())
    return 0


def cmd_grid_regime(args: argparse.Namespace) -> int:
    df = fetch_ohlcv_df(symbol=args.symbol, timeframe=args.tf, limit=args.limit, exchange_id=args.exchange)
    res = analyze_grid_regime(df)
    res["symbol"] = args.symbol
    res["timeframe"] = args.tf
    _print_json(res)
    return 0


def cmd_grid_plan(args: argparse.Namespace) -> int:
    df = fetch_ohlcv_df(symbol=args.symbol, timeframe=args.tf, limit=args.limit, exchange_id=args.exchange)
    res = design_grid_plan(
        df,
        capital_usdt=args.capital,
        leverage=args.leverage,
        mode=args.mode,
    )
    res["symbol"] = args.symbol
    res["timeframe"] = args.tf
    _print_json(res)
    return 0


def cmd_grid_backtest(args: argparse.Namespace) -> int:
    df = fetch_ohlcv_df(symbol=args.symbol, timeframe=args.tf, limit=args.limit, exchange_id=args.exchange)
    plan = design_grid_plan(df, capital_usdt=args.capital, leverage=args.leverage, mode=args.mode)
    num_levels = args.levels if args.levels is not None else plan["num_levels"]
    res = simulate_grid_backtest(
        df,
        lower_price=plan["lower_price"],
        upper_price=plan["upper_price"],
        num_levels=num_levels,
        grid_type=plan["grid_type"],
        capital_usdt=args.capital,
        leverage=args.leverage,
    )
    res["symbol"] = args.symbol
    res["timeframe"] = args.tf
    res["regime_decision"] = plan["regime"]["decision"]
    _print_json(res)
    return 0


def cmd_grid_paper_status(args: argparse.Namespace) -> int:
    from tools.grid_paper_runner import generate_prospective_report, load_paper_state
    if getattr(args, "report", False):
        _print_json(generate_prospective_report())
    else:
        st = load_paper_state()
        _print_json({
            "version": st.get("version"),
            "observation_cycles": st.get("observation_cycles"),
            "heartbeat_utc": st.get("heartbeat_utc"),
            "ws_telemetry": st.get("ws_telemetry"),
            "shadows": {
                k: {
                    "equity_mtm": v.get("equity_mtm"),
                    "dir": v.get("active_dir"),
                    "maker": v.get("maker_fills", 0),
                    "taker": v.get("taker_fills", 0),
                }
                for k, v in st.get("shadows", {}).items()
            },
        })
    return 0


def cmd_quant_lab(args: argparse.Namespace) -> int:
    """Manage Quant Research Lab frozen candidates, prospective observations & Alpha Discovery."""
    from research.quant_lab import ARTIFACTS_DIR
    from research.quant_lab.phase3 import FROZEN_CARRY_CANDIDATES, FROZEN_TSMOM_CANDIDATES, PROSPECTIVE_FREEZE_UTC
    from research.quant_lab.phase3.report_generator import generate_phase3_reports
    from research.quant_lab.phase3.tsmom_prospective_tracker import (
        audit_integrity,
        compare_cohorts,
        get_progress,
        init_cohorts,
        update_prospective,
    )
    from research.quant_lab.phase4.alpha_discovery import (
        FACTOR_CATALOG,
        run_alpha_discovery_pipeline,
        verify_factor_prefix_invariance,
    )
    from research.quant_lab.phase4.qlib_crypto_provider import CryptoQlibDataProvider
    from research.quant_lab.phase4.report_generator import generate_phase4_reports

    act = args.action
    if act == "candidates":
        manifest = init_cohorts(force=False)
        _print_json(
            {
                "prospective_freeze_utc": PROSPECTIVE_FREEZE_UTC,
                "tsmom_frozen_candidates": FROZEN_TSMOM_CANDIDATES,
                "carry_frozen_candidates": FROZEN_CARRY_CANDIDATES,
                "manifest_lock_hash": manifest["manifest_lock_hash"],
                "cohorts_count": len(manifest["cohorts"]),
            }
        )
    elif act == "update":
        _print_json(update_prospective())
    elif act == "status":
        _print_json(get_progress())
    elif act == "compare":
        _print_json({"cohorts": compare_cohorts()})
    elif act == "audit":
        _print_json(audit_integrity())
    elif act == "report":
        paths = generate_phase3_reports() + generate_phase4_reports()
        _print_json({"generated": [str(p) for p in paths]})
    elif act == "factors":
        _print_json({"count": len(FACTOR_CATALOG), "factors": [f.__dict__ for f in FACTOR_CATALOG]})
    elif act == "discover":
        res = run_alpha_discovery_pipeline()
        _print_json({"budget": res["budget_consumed"], "promising": res["promising_factors_count"], "rejected": res["rejected_factors_count"]})
    elif act == "models":
        p4 = ARTIFACTS_DIR / "phase4_alpha_discovery.json"
        if p4.exists():
            d = json.loads(p4.read_text(encoding="utf-8"))
            _print_json({"models": d.get("model_comparisons_val_oos", [])})
        else:
            _print_json({"error": "Run 'quant-lab discover' first."})
    elif act == "causality-audit":
        prov = CryptoQlibDataProvider("dev_val")
        panel = prov.load_features_panel("1d", "perp")
        sol = panel.xs("SOL", level="instrument").copy()
        sol["timestamp"] = sol.index
        _print_json(verify_factor_prefix_invariance(sol, panel.xs("BTC", level="instrument")["close"], "1d"))
    elif act == "overview":
        from research.quant_lab.phase9.consolidation import get_consolidated_observability_view
        _print_json(get_consolidated_observability_view())
    elif act == "monthly-metrics":
        from research.quant_lab.phase10.monthly_reporting import get_phase10_monthly_cli_view
        _print_json(get_phase10_monthly_cli_view())
    elif act == "scheduler-status":
        from research.quant_lab.phase10.tsmom_daily_scheduler import inspect_scheduler_state
        _print_json(inspect_scheduler_state())
    elif act == "financial-audit":
        from research.quant_lab.phase10.financial_audit import run_financial_consistency_audit
        _print_json(run_financial_consistency_audit(write_artifact=False))
    return 0


def cmd_notebooklm(args: argparse.Namespace) -> int:
    """Use NotebookLM as cited research memory; never logs CLI credential output."""
    action = args.notebook_action
    if action == "catalog":
        try:
            data = json.loads(DEFAULT_CATALOG_PATH.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            console.print("[red]Catálogo local NotebookLM indisponível.[/red]")
            return 2
        _print_json({"local_catalog": data})
        return 0
    try:
        bridge = NotebookLMBridge()
        if action == "status":
            result = bridge.status()
        elif action == "notebooks":
            result = {"notebooks": bridge.list_notebooks()}
        elif action == "init":
            result = {"notebooks": bridge.ensure_seed_notebooks()}
        elif action == "seed":
            result = {"published_sources": bridge.seed_knowledge()}
        elif action == "create":
            result = bridge.create_notebook(args.title)
        elif action == "sources":
            result = {"sources": bridge.list_sources(args.notebook)}
        elif action == "add-source":
            result = bridge.add_source(args.notebook, args.title or "CryptoBot source",
                                       url=args.url, file_path=args.file, text=args.text)
        elif action in {"search", "ask"}:
            result = bridge.search(args.notebook, " ".join(args.question))
        elif action == "publish":
            result = bridge.publish_report(args.notebook, args.file)
        elif action == "verify-source":
            result = bridge.verify_source(args.notebook, args.source_id)
        elif action == "usage":
            result = {"usage": bridge.usage()}
        else:
            raise ValueError("Ação NotebookLM desconhecida.")
        _print_json(result)
        return 0
    except (NotebookLMError, ValueError, OSError) as exc:
        console.print("[yellow]NotebookLM indisponível:[/yellow] {}".format(str(exc)))
        console.print("Use `tools_cli.py notebooklm catalog` para consultar o catálogo local.")
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tools_cli.py",
        description="CLI unificada das ferramentas quantitativas e de trading do projeto CryptoBot.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", aliases=["list"], help="Lista ferramentas e integrações registradas e seu status real.")
    p_status.set_defaults(func=cmd_status)

    p_ticker = sub.add_parser("ticker", help="Consulta preco e volume atual via CCXT.")
    p_ticker.add_argument("symbol", nargs="?", default="SOL/USDT:USDT")
    p_ticker.add_argument("--exchange", default="kucoinfutures")
    p_ticker.set_defaults(func=cmd_ticker)

    p_kc = sub.add_parser("kucoin-contract", help="Consulta especificacoes do contrato KuCoin Futures.")
    p_kc.add_argument("symbol", nargs="?", default="SOL/USDT:USDT")
    p_kc.set_defaults(func=cmd_kucoin_contract)

    p_ind = sub.add_parser("indicators", help="Calcula indicadores TA-Lib e padroes de candles.")
    p_ind.add_argument("symbol", nargs="?", default="SOL/USDT:USDT")
    p_ind.add_argument("--tf", default="5m")
    p_ind.add_argument("--limit", type=int, default=200)
    p_ind.add_argument("--exchange", default="kucoinfutures")
    p_ind.set_defaults(func=cmd_indicators)

    p_rep = sub.add_parser("report", help="Calcula metricas QuantStats e gera tear sheet HTML.")
    p_rep.add_argument("--db", default="data/bot.db")
    p_rep.add_argument("--html", default="logs/quantstats_report.html")
    p_rep.set_defaults(func=cmd_report)

    p_opt = sub.add_parser("optimize", help="Otimiza alocacao de portfolio com Riskfolio-Lib.")
    p_opt.add_argument("--symbols", default="BTC/USDT,ETH/USDT,SOL/USDT")
    p_opt.add_argument("--tf", default="1d")
    p_opt.add_argument("--limit", type=int, default=90)
    p_opt.add_argument("--model", default="HRP", choices=["HRP", "Classic"])
    p_opt.add_argument("--rm", default="MV")
    p_opt.add_argument("--exchange", default="binance")
    p_opt.set_defaults(func=cmd_optimize)

    p_opt_pr = sub.add_parser("price-option", help="Precifica opcao europeia e gregas via QuantLib.")
    p_opt_pr.add_argument("--spot", type=float, required=True)
    p_opt_pr.add_argument("--strike", type=float, required=True)
    p_opt_pr.add_argument("--rate", type=float, default=0.05)
    p_opt_pr.add_argument("--vol", type=float, default=0.6)
    p_opt_pr.add_argument("--days", type=int, default=30)
    p_opt_pr.add_argument("--type", default="call", choices=["call", "put"])
    p_opt_pr.set_defaults(func=cmd_price_option)

    p_vbt = sub.add_parser("backtest-vbt", help="Executa backtest vetorizado MA crossover via VectorBT.")
    p_vbt.add_argument("symbol", nargs="?", default="SOL/USDT:USDT")
    p_vbt.add_argument("--tf", default="1h")
    p_vbt.add_argument("--limit", type=int, default=500)
    p_vbt.add_argument("--fast", type=int, default=10)
    p_vbt.add_argument("--slow", type=int, default=30)
    p_vbt.add_argument("--exchange", default="kucoinfutures")
    p_vbt.set_defaults(func=cmd_backtest_vbt)

    p_nau = sub.add_parser("nautilus-check", help="Valida motor NautilusTrader em runtime.")
    p_nau.set_defaults(func=cmd_nautilus_check)

    p_hft = sub.add_parser("hft-check", help="Valida simulador HftBacktest L2/L3 em runtime.")
    p_hft.set_defaults(func=cmd_hft_check)

    p_gr = sub.add_parser("grid-regime", help="Avalia se o regime de mercado favorece Grid Trading.")
    p_gr.add_argument("symbol", nargs="?", default="SOL/USDT:USDT")
    p_gr.add_argument("--tf", default="15m")
    p_gr.add_argument("--limit", type=int, default=200)
    p_gr.add_argument("--exchange", default="kucoinfutures")
    p_gr.set_defaults(func=cmd_grid_regime)

    p_gp = sub.add_parser("grid-plan", help="Gera plano quantitativo de Grid Trading calibrado por ATR e taxas.")
    p_gp.add_argument("symbol", nargs="?", default="SOL/USDT:USDT")
    p_gp.add_argument("--tf", default="15m")
    p_gp.add_argument("--limit", type=int, default=200)
    p_gp.add_argument("--capital", type=float, default=100.0)
    p_gp.add_argument("--leverage", type=float, default=3.0)
    p_gp.add_argument("--mode", default="auto", choices=["auto", "arithmetic", "geometric"])
    p_gp.add_argument("--exchange", default="kucoinfutures")
    p_gp.set_defaults(func=cmd_grid_plan)

    p_gb = sub.add_parser("grid-backtest", help="Simula backtest deterministico de Grid Trading.")
    p_gb.add_argument("symbol", nargs="?", default="SOL/USDT:USDT")
    p_gb.add_argument("--tf", default="15m")
    p_gb.add_argument("--limit", type=int, default=300)
    p_gb.add_argument("--capital", type=float, default=100.0)
    p_gb.add_argument("--leverage", type=float, default=3.0)
    p_gb.add_argument("--levels", type=int, default=None)
    p_gb.add_argument("--mode", default="auto", choices=["auto", "arithmetic", "geometric"])
    p_gb.add_argument("--exchange", default="kucoinfutures")
    p_gb.set_defaults(func=cmd_grid_backtest)

    p_gps = sub.add_parser("grid-paper-status", help="Consulta status/relatorio prospectivo do Grid Paper Runner.")
    p_gps.add_argument("--report", action="store_true")
    p_gps.set_defaults(func=cmd_grid_paper_status)

    p_ql = sub.add_parser("quant-lab", help="Gerencia e consulta o Quant Research Lab (TSMOM prospectivo & Alpha Discovery).")
    p_ql.add_argument(
        "action",
        choices=[
            "candidates",
            "update",
            "status",
            "compare",
            "audit",
            "report",
            "factors",
            "discover",
            "models",
            "causality-audit",
            "overview",
            "monthly-metrics",
            "scheduler-status",
            "financial-audit",
        ],
        help="Acao do Quant Research Lab.",
    )
    p_ql.set_defaults(func=cmd_quant_lab)

    p_nlm = sub.add_parser("notebooklm", aliases=["nlm"], help="Memória científica NotebookLM com catálogo local e publicação idempotente.")
    nlm_sub = p_nlm.add_subparsers(dest="notebook_action", required=True)
    nlm_sub.add_parser("status", help="Estado da CLI, autenticação e MCP Codex").set_defaults(func=cmd_notebooklm)
    nlm_sub.add_parser("catalog", help="Catálogo local compacto; funciona sem autenticação").set_defaults(func=cmd_notebooklm)
    nlm_sub.add_parser("notebooks", aliases=["list"], help="Lista notebooks").set_defaults(func=cmd_notebooklm)
    nlm_sub.add_parser("init", help="Cria os cinco notebooks, reutilizando títulos existentes").set_defaults(func=cmd_notebooklm)
    nlm_sub.add_parser("seed", help="Publica somente as fontes Markdown selecionadas no catálogo").set_defaults(func=cmd_notebooklm)
    nlm_create = nlm_sub.add_parser("create", help="Cria ou reutiliza um notebook por título"); nlm_create.add_argument("title"); nlm_create.set_defaults(func=cmd_notebooklm)
    nlm_sources = nlm_sub.add_parser("sources", help="Lista fontes do notebook"); nlm_sources.add_argument("notebook"); nlm_sources.set_defaults(func=cmd_notebooklm)
    nlm_add = nlm_sub.add_parser("add-source", help="Adiciona uma fonte idempotente"); nlm_add.add_argument("notebook"); nlm_add.add_argument("--title"); nlm_group = nlm_add.add_mutually_exclusive_group(required=True); nlm_group.add_argument("--url"); nlm_group.add_argument("--file", type=Path); nlm_group.add_argument("--text"); nlm_add.set_defaults(func=cmd_notebooklm)
    for action_name in ("search", "ask"):
        nlm_query = nlm_sub.add_parser(action_name, help="Consulta o notebook com referências"); nlm_query.add_argument("notebook"); nlm_query.add_argument("question", nargs="+"); nlm_query.set_defaults(func=cmd_notebooklm)
    nlm_publish = nlm_sub.add_parser("publish", help="Publica relatório Markdown permitido por allowlist"); nlm_publish.add_argument("notebook"); nlm_publish.add_argument("file", type=Path); nlm_publish.set_defaults(func=cmd_notebooklm)
    nlm_verify = nlm_sub.add_parser("verify-source", help="Confirma que a fonte foi listada e processada"); nlm_verify.add_argument("notebook"); nlm_verify.add_argument("source_id"); nlm_verify.set_defaults(func=cmd_notebooklm)
    nlm_sub.add_parser("usage", help="Consulta cotas do plano autenticado").set_defaults(func=cmd_notebooklm)

    return parser


def main(argv: List[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
