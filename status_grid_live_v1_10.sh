#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
if [ -f data/grid_live_v1_10.pid ] && kill -0 "$(cat data/grid_live_v1_10.pid)" 2>/dev/null; then
    echo "SHADOW H V1.10 LIVE: RODANDO (PID $(cat data/grid_live_v1_10.pid))"
else
    echo "SHADOW H V1.10 LIVE: PARADO"
fi
if [ -f data/grid_live_h_v1_10_state.json ]; then
    .venv/bin/python3 tools/grid_live_runner_v1_10.py --status
fi
