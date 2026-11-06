#!/bin/bash
# Launcher para o Dashboard TUI do CryptoBot
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

if [ -f "$DIR/.venv/bin/python3" ]; then
    PYTHON_BIN="$DIR/.venv/bin/python3"
else
    PYTHON_BIN="python3"
fi

export PYTHONPATH="$DIR:$DIR/core:$DIR/strategies:$PYTHONPATH"
exec "$PYTHON_BIN" dashboard.py "$@"
