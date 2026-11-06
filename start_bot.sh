#!/bin/bash
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
mkdir -p logs data
source .venv/bin/activate

# Garante que nenhuma instância anterior de main.py continue rodando
pkill -f "python3 main.py" 2>/dev/null || true
sleep 1

PYTHONPATH=.:core:strategies:tui python3 -c "
import subprocess, os, sys
with open('logs/bot_stdout.log', 'a') as out, open('logs/bot_stderr.log', 'a') as err:
    p = subprocess.Popen(
        [sys.executable, 'main.py'],
        cwd='$DIR',
        stdout=out,
        stderr=err,
        start_new_session=True,
        close_fds=True
    )
    with open('data/bot.pid', 'w') as f:
        f.write(str(p.pid))
"
PID=$(cat data/bot.pid)
echo "Bot iniciado com sucesso na VM (PID $PID)"
