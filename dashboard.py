#!/usr/bin/env python3
"""
Dashboard TUI para monitoramento do CryptoBot Fimathe na VM.
Uso:
    python3 dashboard.py          # Abre o dashboard interativo TUI (Textual)
    python3 dashboard.py --plain  # Imprime resumo direto no terminal e sai
"""

import sys
import os
from pathlib import Path

# Configurar caminhos do projeto
BASE_DIR = Path(__file__).resolve().parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from tui.fetcher import BotDataFetcher
from tui.plain_view import render_plain_dashboard


def main():
    args = sys.argv[1:]
    is_plain = "--plain" in args or "--dump" in args or "-p" in args

    # Se não for terminal TTY ou usuário pediu modo direto/plain:
    if is_plain or not sys.stdout.isatty():
        fetcher = BotDataFetcher(BASE_DIR)
        snapshot = fetcher.fetch_snapshot(fetch_network=True)
        render_plain_dashboard(snapshot)
        return

    # Caso interativo: roda a aplicação Textual
    from tui.app import CryptoBotDashboardApp
    app = CryptoBotDashboardApp()
    app.run()


if __name__ == "__main__":
    main()
