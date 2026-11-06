from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.text import Text
from rich import box

from tui.fetcher import BotSnapshot


def render_plain_dashboard(snap: BotSnapshot, console: Console = None) -> None:
    if console is None:
        console = Console()

    # Header / Title
    title = Text(" 🤖 CRYPTOBOT APEX DINAMICS — VM DASHBOARD ", style="bold white on blue")
    subtitle = Text(f" Par: {snap.symbol} ({snap.timeframe}) | Atualizado: {snap.last_updated} ", style="italic dim")
    console.print(Panel(Text.assemble(title, "\n", subtitle), border_style="blue", box=box.ROUNDED))

    # Top Metrics Grid
    grid = Table.grid(expand=True)
    grid.add_column(ratio=1)
    grid.add_column(ratio=1)
    grid.add_column(ratio=1)
    grid.add_column(ratio=1)

    # 1. Process
    if snap.bot_running:
        status_text = Text.assemble(
            ("● ATIVO\n", "bold green"),
            (f"PID: {snap.pid} | Up: {snap.uptime_str}\n", "white"),
            (f"RAM: {snap.memory_str}", "dim")
        )
        p1 = Panel(status_text, title="[bold]PROCESSO[/bold]", border_style="green", box=box.ROUNDED)
    else:
        status_text = Text.assemble(("● PARADO\n", "bold red"), ("Processo offline", "dim"))
        p1 = Panel(status_text, title="[bold]PROCESSO[/bold]", border_style="red", box=box.ROUNDED)

    # 2. Market / Price
    price_str = f"${snap.price:.3f}" if snap.price else "Consultando..."
    p2_text = Text.assemble(
        (f"{price_str}\n", "bold cyan"),
        (f"{snap.symbol} ({snap.timeframe})\n", "white"),
        (f"Estratégia: {snap.strategy_name}", "dim")
    )
    p2 = Panel(p2_text, title="[bold]PREÇO MERCADO[/bold]", border_style="cyan", box=box.ROUNDED)

    # 3. Balance & Daily PnL
    total_val = snap.balance_total if snap.balance_total is not None else snap.balance
    bal_str = f"{total_val:.2f} USDT" if total_val is not None else "Consultando..."
    free_str = f"Livre: {snap.balance:.2f}" if snap.balance is not None else ""
    pnl_color = "green" if snap.pnl_today > 0 else ("red" if snap.pnl_today < 0 else "white")
    pnl30_color = "green" if snap.pnl_30d_usdt > 0 else ("red" if snap.pnl_30d_usdt < 0 else "white")
    p3_text = Text.assemble(
        (f"{bal_str} ", "bold magenta"),
        (f"({free_str})\n" if free_str else "\n", "dim"),
        (f"Hoje: ", "dim"),
        (f"{snap.pnl_today:+.4f} ({snap.pnl_today_pct:+.2f}%)\n", f"bold {pnl_color}"),
        (f"30d:  ", "dim"),
        (f"{snap.pnl_30d_usdt:+.4f} ({snap.pnl_30d_pct:+.2f}%)", f"bold {pnl30_color}")
    )
    p3 = Panel(p3_text, title="[bold]PATRIMÔNIO & PNL[/bold]", border_style="magenta", box=box.ROUNDED)

    # 4. Position & Circuit Breaker
    if snap.open_position:
        pos_side = snap.open_position.get("side", "").upper()
        pos_ent = snap.open_position.get("entrada", 0)
        pos_color = "green" if pos_side == "BUY" else "red"
        pos_str = f"{pos_side} @ {pos_ent:.3f}\n"
    else:
        pos_color = "white"
        pos_str = "FLAT (Nenhuma)\n"

    if snap.circuit_breaker_active:
        cb_str = f"🔴 CB: Pausado até {snap.circuit_breaker_until}"
        cb_color = "red"
    else:
        cb_str = "🟢 CB: Liberado"
        cb_color = "green"

    p4_text = Text.assemble(
        (pos_str, f"bold {pos_color}"),
        ("Proteção: ", "dim"),
        (cb_str, cb_color)
    )
    p4 = Panel(p4_text, title="[bold]POSIÇÃO / CB[/bold]", border_style="yellow", box=box.ROUNDED)

    grid.add_row(p1, p2, p3, p4)
    console.print(grid)

    # Middle Section: Config/Details + Daily PnL & Last Trade
    mid_table = Table(box=box.ROUNDED, expand=True, border_style="bright_black")
    mid_table.add_column("⚙️ Configurações & Último Trade", ratio=1)
    mid_table.add_column("📊 PnL Diário & Acumulado (Últimos 30 Dias)", ratio=1)

    cfg_text = (
        f"• [bold]Mercado:[/bold] {snap.market_type} | [bold]TF:[/bold] {snap.timeframe}\n"
        f"• [bold]Estratégia:[/bold] Apex Dinamics ({snap.strategy_name}) (Stop: Fora da caixinha)\n"
        f"• [bold]Gestão Risco:[/bold] 1.0% trade | 3.0% perda máx dia | RR mín 1.0\n"
    )

    if snap.last_trade:
        lt = snap.last_trade
        lt_color = "red" if "stop" in str(lt.get("papel", "")) else "green"
        price_val = f"{lt['price']:.3f} USDT" if lt.get("price") is not None else "A mercado"
        amount_val = f" ({lt['amount']} cont.)" if lt.get("amount") is not None else ""
        side_val = f" ({lt['side']})" if lt.get("side") else ""
        cfg_text += (
            f"\n[bold]📜 Última Operação Fechada:[/bold]\n"
            f"• [{lt_color}]{str(lt.get('papel', '')).upper()}[/{lt_color}]{side_val} em {lt.get('ts', 'N/A')} @ [bold]{price_val}[/bold]{amount_val}"
        )
    else:
        cfg_text += "\n[dim]Nenhuma operação encerrada recentemente no banco.[/dim]"

    if snap.daily_pnl_history:
        pnl_lines = []
        for d_item in snap.daily_pnl_history[-10:]:
            d_str = d_item["day"]
            u_val = d_item["pnl_usdt"]
            p_val = d_item["pnl_pct"]
            c_col = "green" if u_val > 0 else ("red" if u_val < 0 else "white")
            pnl_lines.append(f"• [bold]{d_str}:[/bold] [{c_col}]{u_val:+.4f} USDT ({p_val:+.2f}%)[/{c_col}]")
        tot_col = "green" if snap.pnl_30d_usdt > 0 else ("red" if snap.pnl_30d_usdt < 0 else "white")
        pnl_lines.append(f"\n[bold]Σ Total 30 Dias:[/bold] [bold {tot_col}]{snap.pnl_30d_usdt:+.4f} USDT ({snap.pnl_30d_pct:+.2f}%)[/bold {tot_col}]")
        pnl_summary_text = "\n".join(pnl_lines)
    else:
        pnl_summary_text = "[dim]Sem histórico de PnL nos últimos 30 dias.[/dim]"

    mid_table.add_row(cfg_text, pnl_summary_text)
    console.print(mid_table)

    # Recent Orders Table
    if snap.recent_orders:
        ord_table = Table(title="📋 Ordens Recentes (data/bot.db)", box=box.ROUNDED, expand=True, border_style="blue")
        ord_table.add_column("ID", justify="center", style="dim", width=6)
        ord_table.add_column("Data/Hora (UTC)", justify="center", width=20)
        ord_table.add_column("Papel", justify="left", width=16)
        ord_table.add_column("Lado", justify="center", width=8)
        ord_table.add_column("Tipo", justify="center", width=10)
        ord_table.add_column("Preço", justify="right", width=12)
        ord_table.add_column("Contratos", justify="right", width=12)
        ord_table.add_column("Status", justify="center", width=10)

        for o in snap.recent_orders:
            papel = o["papel"]
            p_style = "green" if papel == "entrada" else ("red" if "stop" in papel else "yellow")
            ord_table.add_row(
                str(o["id"]),
                o["ts"],
                f"[{p_style}]{papel}[/{p_style}]",
                o["side"] or "-",
                o["tipo"] or "-",
                f"{o['price']:.3f}" if o["price"] else "-",
                str(o["amount"]) if o["amount"] else "-",
                f"[bold]{o['status']}[/bold]" if o["status"] else "-"
            )
        console.print(ord_table)

    # Recent Logs
    if snap.recent_logs:
        log_panel_text = ""
        for line in snap.recent_logs[-8:]:
            # Clean log colorizer
            if " ERROR " in line:
                log_panel_text += f"[bold red]{line}[/bold red]\n"
            elif " WARNING " in line:
                log_panel_text += f"[yellow]{line}[/yellow]\n"
            elif " SINAL " in line or " Sinal:" in line:
                log_panel_text += f"[bold cyan]{line}[/bold cyan]\n"
            elif " Posição aberta:" in line:
                log_panel_text += f"[bold green]{line}[/bold green]\n"
            elif " Posição encerrada" in line:
                log_panel_text += f"[bold magenta]{line}[/bold magenta]\n"
            else:
                log_panel_text += f"[dim]{line}[/dim]\n"

        console.print(Panel(log_panel_text.strip(), title="📜 Últimos Registros do Log (logs/bot.log)", border_style="dim", box=box.ROUNDED))
