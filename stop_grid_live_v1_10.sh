#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
if [ -f data/grid_live_v1_10.pid ]; then
    PID=$(cat data/grid_live_v1_10.pid)
    if kill -0 "$PID" 2>/dev/null; then
        kill "$PID"
        echo "Shadow H V1.10 Live Runner encerrado (PID $PID)"
    else
        echo "Processo $PID nao estava ativo."
    fi
    rm -f data/grid_live_v1_10.pid
else
    pkill -f "tools/grid_live_runner_v1_10.py" && echo "Shadow H V1.10 Live Runner encerrado." || echo "Nenhum live runner V1.10 em execucao."
fi
