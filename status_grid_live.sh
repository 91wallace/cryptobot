#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
if [ -f data/grid_live.pid ] && kill -0 "$(cat data/grid_live.pid)" 2>/dev/null; then
    echo "SHADOW H LIVE: RODANDO (PID $(cat data/grid_live.pid))"
else
    echo "SHADOW H LIVE: PARADO"
fi
if [ -f data/grid_live_h_state.json ]; then
    .venv/bin/python3 tools/grid_live_runner.py --status
fi
