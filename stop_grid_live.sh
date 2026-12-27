#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
if [ -f data/grid_live.pid ]; then
    PID=$(cat data/grid_live.pid)
    if kill -0 "$PID" 2>/dev/null; then
        kill "$PID"
        echo "Shadow H Live Runner encerrado (PID $PID)"
    else
        echo "Processo $PID não estava ativo."
    fi
    rm -f data/grid_live.pid
else
    pkill -f "tools/grid_live_runner.py" && echo "Shadow H Live Runner encerrado." || echo "Nenhum live runner em execução."
fi
