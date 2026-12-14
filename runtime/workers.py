"""Child-process entrypoints: trading engine and dashboard server.

Both run in isolated OS processes spawned by the supervisor. The trading worker
owns exchange/strategy/order state; the dashboard worker only reads snapshots
from IPC and local read-only data.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from runtime.ipc import SnapshotFeed, SnapshotPublisher

BASE_DIR = Path(__file__).resolve().parents[1]
log = logging.getLogger("runtime.workers")


def _ensure_paths() -> None:
    for part in (BASE_DIR, BASE_DIR / "core", BASE_DIR / "strategies", BASE_DIR / "tui"):
        if str(part) not in sys.path:
            sys.path.insert(0, str(part))


def _iso(epoch: Optional[float]) -> Optional[str]:
    if not epoch:
        return None
    return datetime.fromtimestamp(float(epoch), tz=timezone.utc).isoformat()


def build_live_snapshot(bot: Any) -> Dict[str, Any]:
    """Cheap status payload built only from cached values (no exchange calls)."""
    agora = time.time()
    cb_ate = float((bot.cb or {}).get("suspenso_ate", 0.0) or 0.0)
    posicao = asdict(bot.posicao) if bot.posicao else None
    return {
        "ts": datetime.now(timezone.utc).isoformat(),
        "heartbeat_epoch": agora,
        "pid": os.getpid(),
        "started_at_epoch": bot.iniciado_em,
        "bot_running": True,
        "strategy_id": getattr(bot.estrategia, "name", "apex_dinamics"),
        "strategy_name": getattr(bot.estrategia, "display_name", getattr(bot.estrategia, "name", "Apex Dinamics")),
        "symbol": bot.cfg.symbol,
        "timeframe": bot.cfg.timeframe,
        "price": bot.ultimo_preco,
        "balance": bot.ultimo_capital,
        "open_position": posicao,
        "pnl_today": bot.pnl_dia,
        "pending_entry": bool(bot.pendente),
        "circuit_breaker_active": cb_ate > agora,
        "circuit_breaker_until_epoch": cb_ate if cb_ate > agora else None,
        "market_type": bot.exchange.market_type,
        "modo": bot.exchange.modo,
    }


def run_trading_worker(snapshot_queue: Any, stop_event: Any, ready_event: Any = None) -> None:
    """Owns the trading engine. Never blocks on the dashboard."""
    _ensure_paths()
    from dotenv import load_dotenv
    import main as bot_main

    load_dotenv(BASE_DIR / ".env")
    bot_main.configurar_logs()
    publisher = SnapshotPublisher(snapshot_queue)
    bot = bot_main.Bot()
    log.info("Trading worker pronto (pid=%s, modo=%s).", os.getpid(), bot.exchange.modo)
    if ready_event is not None:
        ready_event.set()
    publisher.publish(build_live_snapshot(bot))
    try:
        bot.executar(stop_event=stop_event, on_cycle=lambda b: publisher.publish(build_live_snapshot(b)))
    finally:
        bot.shutdown()
        final = build_live_snapshot(bot)
        final.update({"bot_running": False, "stopped": True})
        publisher.publish(final)
        log.info("Trading worker encerrado; stats de IPC: %s", publisher.stats())


def run_dashboard_worker(snapshot_queue: Any, stop_event: Any, settings_dict: Dict[str, Any],
                         ready_event: Any = None) -> None:
    """Owns the web server. A crash here never touches the trading process."""
    _ensure_paths()
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )
    import fast_dashboard

    feed = SnapshotFeed(snapshot_queue, stop_event).start()
    try:
        fast_dashboard.serve(settings_dict, feed=feed, stop_event=stop_event, ready_event=ready_event)
    finally:
        feed.stop()
        log.info("Dashboard worker encerrado.")
