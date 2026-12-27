#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
mkdir -p logs data

pkill -f "tools/grid_live_runner_v1_10.py" 2>/dev/null || true
sleep 1

PYTHONPATH=.:backtests/grid_expert .venv/bin/python3 -c "
import subprocess, sys
with open('logs/grid_live_v1_10_stdout.log', 'a') as out, open('logs/grid_live_v1_10_stderr.log', 'a') as err:
    p = subprocess.Popen(
        [sys.executable, '-u', 'tools/grid_live_runner_v1_10.py', '--interval', '30'],
        cwd='$DIR',
        stdout=out,
        stderr=err,
        start_new_session=True,
        close_fds=True,
    )
    with open('data/grid_live_v1_10.pid', 'w') as f:
        f.write(str(p.pid))
"
PID=$(cat data/grid_live_v1_10.pid)
echo "Shadow H V1.10 Live Runner iniciado (PID $PID)"
