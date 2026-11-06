import os
import sys
from pathlib import Path
from datetime import datetime, timezone

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, Grid, ScrollableContainer
from textual.widgets import Header, Footer, Static, DataTable, Label, RichLog, Rule
from textual.binding import Binding
from textual import work
from rich.text import Text
from rich import box

from tui.fetcher import BotDataFetcher, BotSnapshot

CSS = """
Screen {
    background: #0f1117;
    color: #e0e6ed;
    layout: vertical;
}

Header {
    background: #161b22;
    color: #58a6ff;
    dock: top;
    height: 1;
}

Footer {
    background: #161b22;
    color: #8b949e;
    dock: bottom;
    height: 1;
}

#top-banner {
    height: 3;
    background: #161b22;
    border-bottom: solid #30363d;
    padding: 0 1;
    align: center middle;
    content-align: center middle;
}

.banner-title {
    text-style: bold;
    color: #58a6ff;
}

.banner-sub {
    color: #8b949e;
    text-style: italic;
}

#cards-grid {
    grid-size: 4;
    grid-gutter: 1;
    height: 7;
    margin: 1 1 0 1;
}

.stat-card {
    background: #161b22;
    border: round #30363d;
    padding: 0 1;
    height: 6;
    content-align: left middle;
}

.card-title {
    color: #8b949e;
    text-style: bold;
    height: 1;
}

.card-value {
    text-style: bold;
    height: 2;
    content-align: left middle;
}

.card-sub {
    color: #8b949e;
    height: 1;
}

#middle-container {
    height: 15;
    margin: 1 1 0 1;
    layout: horizontal;
}

#left-panel {
    width: 45%;
    height: 100%;
    margin-right: 1;
    background: #161b22;
    border: round #30363d;
    padding: 0 1;
}

#right-panel {
    width: 55%;
    height: 100%;
    background: #161b22;
    border: round #30363d;
    padding: 0 1;
}

.panel-header {
    text-style: bold;
    color: #58a6ff;
    border-bottom: solid #30363d;
    padding: 0 0 0 0;
    margin-bottom: 0;
    height: 1;
}

#orders-table {
    height: 100%;
    background: #161b22;
}

#bottom-panel {
    height: 1fr;
    margin: 1 1 1 1;
    background: #161b22;
    border: round #30363d;
    padding: 0 1;
}

#log-view {
    height: 100%;
    background: #0d1117;
    border: solid #21262d;
    padding: 0 1;
}
"""


class CryptoBotDashboardApp(App):
    TITLE = "CryptoBot Apex Dinamics"
    SUB_TITLE = "VM Monitor & Dashboard"
    CSS = CSS

    BINDINGS = [
        Binding("q", "quit", "Sair", show=True),
        Binding("r", "refresh_data", "Atualizar", show=True),
        Binding("p", "toggle_auto_refresh", "Pausar Auto", show=True),
        Binding("l", "focus_logs", "Logs", show=True),
    ]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.fetcher = BotDataFetcher()
        self.snapshot: BotSnapshot = BotSnapshot()
        self.auto_refresh = True
        self.refresh_interval = 4.0

    def compose(self) -> ComposeResult:
        yield Header(show_clock=True)

        with Vertical(id="top-banner"):
            yield Label("🤖 CRYPTOBOT APEX DINAMICS — VM MONITOR", classes="banner-title")
            yield Label("Estratégia Apex Dinamics (Rompimento & Trailing Stop) | KuCoin Futures", classes="banner-sub", id="banner-sub-label")

        with Grid(id="cards-grid"):
            with Vertical(classes="stat-card", id="card-proc"):
                yield Label("PROCESSO", classes="card-title")
                yield Label("Carregando...", classes="card-value", id="val-proc")
                yield Label("PID: - | Up: -", classes="card-sub", id="sub-proc")

            with Vertical(classes="stat-card", id="card-price"):
                yield Label("PREÇO MERCADO", classes="card-title")
                yield Label("---", classes="card-value", id="val-price")
                yield Label("SOL/USDT (5m)", classes="card-sub", id="sub-price")

            with Vertical(classes="stat-card", id="card-balance"):
                yield Label("SALDO & PNL", classes="card-title")
                yield Label("---", classes="card-value", id="val-balance")
                yield Label("PnL Hoje: 0.00", classes="card-sub", id="sub-balance")

            with Vertical(classes="stat-card", id="card-pos"):
                yield Label("POSIÇÃO / CB", classes="card-title")
                yield Label("---", classes="card-value", id="val-pos")
                yield Label("CB: Verificando...", classes="card-sub", id="sub-pos")

        with Horizontal(id="middle-container"):
            with Vertical(id="left-panel"):
                yield Label("⚙️ CONFIGURAÇÕES & ÚLTIMO TRADE", classes="panel-header")
                yield ScrollableContainer(
                    Static("Carregando parâmetros...", id="info-details"),
                    id="details-scroll"
                )

            with Vertical(id="right-panel"):
                yield Label("📋 ÚLTIMAS ORDENS (SQLITE)", classes="panel-header")
                yield DataTable(id="orders-table")

        with Vertical(id="bottom-panel"):
            yield Label("📜 LOGS DO BOT EM TEMPO REAL (logs/bot.log)", classes="panel-header")
            yield RichLog(id="log-view", highlight=True, markup=True, wrap=True)

        yield Footer()

    def on_mount(self) -> None:
        # Configure table columns
        table = self.query_one(DataTable)
        table.cursor_type = "row"
        table.zebra_stripes = True
        table.add_columns("ID", "Data/Hora", "Papel", "Lado", "Preço", "Qtd", "Status")

        # Initial fetch in background thread
        self.trigger_refresh()

        # Set periodic refresh timer
        self.set_interval(self.refresh_interval, self._timer_tick)

    def _timer_tick(self) -> None:
        if self.auto_refresh:
            self.trigger_refresh()

    def action_refresh_data(self) -> None:
        self.notify("Atualizando dados do bot e KuCoin...", timeout=2)
        self.trigger_refresh()

    def action_toggle_auto_refresh(self) -> None:
        self.auto_refresh = not self.auto_refresh
        status = "Ativo" if self.auto_refresh else "Pausado"
        self.notify(f"Auto-refresh: {status}", timeout=2)

    def action_focus_logs(self) -> None:
        log_view = self.query_one(RichLog)
        log_view.focus()

    @work(exclusive=True, thread=True)
    def trigger_refresh(self) -> None:
        # Network and DB I/O in worker thread
        snap = self.fetcher.fetch_snapshot(fetch_network=True)
        self.app.call_from_thread(self._update_ui, snap)

    def _update_ui(self, snap: BotSnapshot) -> None:
        self.snapshot = snap

        # Update Banner
        banner_sub = self.query_one("#banner-sub-label", Label)
        banner_sub.update(f"Par: {snap.symbol} ({snap.timeframe}) | Atualizado: {snap.last_updated}")

        # 1. Process Card
        val_proc = self.query_one("#val-proc", Label)
        sub_proc = self.query_one("#sub-proc", Label)
        card_proc = self.query_one("#card-proc")
        if snap.bot_running:
            val_proc.update(Text("● ONLINE ATIVO", style="bold green"))
            sub_proc.update(f"PID: {snap.pid} | Up: {snap.uptime_str} | RAM: {snap.memory_str}")
            card_proc.styles.border = ("round", "#388e3c")
        else:
            val_proc.update(Text("● PARADO", style="bold red"))
            sub_proc.update("Processo offline")
            card_proc.styles.border = ("round", "#d32f2f")

        # 2. Price Card
        val_price = self.query_one("#val-price", Label)
        sub_price = self.query_one("#sub-price", Label)
        if snap.price:
            val_price.update(Text(f"${snap.price:.3f}", style="bold #00d2ff"))
        else:
            val_price.update("Consultando...")
        sub_price.update(f"{snap.symbol} ({snap.timeframe}) | {snap.strategy_name}")

        # 3. Balance Card
        val_balance = self.query_one("#val-balance", Label)
        sub_balance = self.query_one("#sub-balance", Label)
        if snap.balance is not None:
            val_balance.update(Text(f"{snap.balance:.4f} USDT", style="bold #e040fb"))
        else:
            val_balance.update("Consultando...")

        pnl_style = "green" if snap.pnl_today > 0 else ("red" if snap.pnl_today < 0 else "white")
        pnl30_style = "green" if snap.pnl_30d_usdt > 0 else ("red" if snap.pnl_30d_usdt < 0 else "white")
        sub_balance.update(Text.assemble(
            ("Hoje: ", "dim"),
            (f"{snap.pnl_today_pct:+.2f}%", f"bold {pnl_style}"),
            (" | 30d: ", "dim"),
            (f"{snap.pnl_30d_pct:+.2f}%", f"bold {pnl30_style}")
        ))

        # 4. Position / CB Card
        val_pos = self.query_one("#val-pos", Label)
        sub_pos = self.query_one("#sub-pos", Label)
        if snap.open_position:
            side = snap.open_position.get("side", "").upper()
            ent = snap.open_position.get("entrada", 0)
            p_style = "green" if side == "BUY" else "red"
            val_pos.update(Text(f"● {side} @ {ent:.3f}", style=f"bold {p_style}"))
        else:
            val_pos.update(Text("● FLAT (Nenhuma)", style="white"))

        if snap.circuit_breaker_active:
            sub_pos.update(Text(f"🔴 CB: Pausa até {snap.circuit_breaker_until}", style="bold red"))
        else:
            sub_pos.update(Text("🟢 CB: Liberado", style="green"))

        # 5. Middle Left: Details, Daily PnL & Last trade
        details = self.query_one("#info-details", Static)
        cfg_lines = [
            f"[bold cyan]• Mercado:[/bold cyan] {snap.market_type} ({snap.timeframe}) | Apex Dinamics ({snap.strategy_name})",
            f"[bold cyan]• Gestão Risco:[/bold cyan] 1.0% trade | Max Perda Dia: 3.0% | Stop: Fora caixinha",
            "",
            "[bold magenta]📊 PnL Diário & Acumulado (30 Dias):[/bold magenta]",
        ]
        if snap.daily_pnl_history:
            for d_item in snap.daily_pnl_history[-6:]:
                d_str = d_item["day"]
                u_val = d_item["pnl_usdt"]
                p_val = d_item["pnl_pct"]
                c_col = "green" if u_val > 0 else ("red" if u_val < 0 else "white")
                cfg_lines.append(f"  • {d_str}: [{c_col}]{u_val:+.4f} USDT ({p_val:+.2f}%)[/{c_col}]")
            tot_col = "green" if snap.pnl_30d_usdt > 0 else ("red" if snap.pnl_30d_usdt < 0 else "white")
            cfg_lines.append(f"  [bold]Σ Total 30d:[/bold] [bold {tot_col}]{snap.pnl_30d_usdt:+.4f} USDT ({snap.pnl_30d_pct:+.2f}%)[/bold {tot_col}]")
        else:
            cfg_lines.append("  [dim]Sem histórico nos últimos 30 dias.[/dim]")

        cfg_lines.append("")
        cfg_lines.append("[bold yellow]📜 Última Operação Realizada:[/bold yellow]")
        if snap.last_trade:
            lt = snap.last_trade
            lt_color = "red" if "stop" in lt["papel"] else "green"
            cfg_lines.append(f"  • [{lt_color}]{lt['papel'].upper()}[/{lt_color}] {lt['side']} @ [bold]{lt['price']:.3f} USDT[/bold] ({lt['amount']} cont.) em {lt['ts']}")
        else:
            cfg_lines.append("  [dim]Nenhuma operação encerrada recentemente no histórico.[/dim]")

        details.update("\n".join(cfg_lines))

        # 6. Middle Right: Orders Table
        table = self.query_one(DataTable)
        table.clear()
        for o in snap.recent_orders:
            papel = o["papel"]
            p_style = "green" if papel == "entrada" else ("red" if "stop" in papel else "yellow")
            table.add_row(
                str(o["id"]),
                o["ts"][5:] if len(o["ts"]) > 5 else o["ts"],
                Text(papel, style=p_style),
                o["side"] or "-",
                f"{o['price']:.3f}" if o["price"] else "-",
                str(o["amount"]) if o["amount"] else "-",
                o["status"] or "-"
            )

        # 7. Bottom Logs
        log_view = self.query_one(RichLog)
        log_view.clear()
        for line in snap.recent_logs:
            if " ERROR " in line:
                log_view.write(Text(line, style="bold red"))
            elif " WARNING " in line:
                log_view.write(Text(line, style="yellow"))
            elif " SINAL " in line or " Sinal:" in line:
                log_view.write(Text(line, style="bold cyan"))
            elif " Posição aberta:" in line:
                log_view.write(Text(line, style="bold green"))
            elif " Posição encerrada" in line:
                log_view.write(Text(line, style="bold magenta"))
            else:
                log_view.write(Text(line, style="#8b949e"))
