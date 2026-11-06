#!/usr/bin/env bash
# ==============================================================================
# Controle do Fast Dashboard Web Mobile para o CryptoBot Fimathe
# Uso:
#   ./dashboard_web.sh start   -> Inicia o serviço do dashboard
#   ./dashboard_web.sh stop    -> Para o serviço do dashboard
#   ./dashboard_web.sh status  -> Verifica o status e porta de acesso
#   ./dashboard_web.sh restart -> Reinicia o dashboard web
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PORT="${PORT:-8501}"
HOST="${HOST:-0.0.0.0}"

status() {
    if systemctl is-active cryptobot-dashboard.service >/dev/null 2>&1; then
        echo "🟢 Fast Dashboard ATIVO via systemd (http://$HOST:$PORT)"
        return 0
    else
        RUNNING_PID=$(pgrep -f "fast_dashboard.py" | head -n 1 || true)
        if [ -n "$RUNNING_PID" ]; then
            echo "🟢 Fast Dashboard ATIVO (PID: $RUNNING_PID) rodando em http://$HOST:$PORT"
            return 0
        else
            echo "🔴 Fast Dashboard PARADO."
            return 1
        fi
    fi
}

start() {
    if status >/dev/null 2>&1; then
        echo "⚠️ Fast Dashboard já está em execução."
        status
        exit 0
    fi

    echo "🚀 Iniciando Fast Dashboard..."
    if command -v systemctl >/dev/null 2>&1; then
        sudo systemctl start cryptobot-dashboard.service
    else
        nohup "$SCRIPT_DIR/.venv/bin/python3" "$SCRIPT_DIR/fast_dashboard.py" --port "$PORT" --host "$HOST" > "$SCRIPT_DIR/logs/web_dashboard.log" 2>&1 &
    fi
    sleep 1

    if status >/dev/null 2>&1; then
        echo "✅ Fast Dashboard iniciado com sucesso!"
    else
        echo "❌ Falha ao iniciar Fast Dashboard."
        exit 1
    fi
}

stop() {
    echo "🛑 Parando Fast Dashboard..."
    if command -v systemctl >/dev/null 2>&1; then
        sudo systemctl stop cryptobot-dashboard.service || true
    fi
    pkill -f "fast_dashboard.py" 2>/dev/null || true
    pkill -f "streamlit run web_dashboard.py" 2>/dev/null || true
    echo "✅ Fast Dashboard finalizado."
}

restart() {
    stop
    sleep 1
    start
}

case "${1:-status}" in
    start)
        start
        ;;
    stop)
        stop
        ;;
    restart)
        restart
        ;;
    status)
        status
        ;;
    *)
        echo "Uso: $0 {start|stop|restart|status}"
        exit 1
        ;;
esac
