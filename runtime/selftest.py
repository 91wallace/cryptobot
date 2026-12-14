"""Joint-startup validation workers: real dashboard server, stub trading engine.

Used by ``python run_production.py --self-test`` to prove that both processes
start, communicate over IPC and shut down without touching the exchange.
"""
from __future__ import annotations

import time


def trading_stub(snapshot_queue, stop_event, ready_event=None) -> None:
    from runtime.ipc import SnapshotPublisher

    publisher = SnapshotPublisher(snapshot_queue)
    if ready_event is not None:
        try:
            ready_event.set()
        except Exception:
            pass
    started = time.time()
    while not stop_event.is_set():
        publisher.publish({
            "heartbeat_epoch": time.time(),
            "started_at_epoch": started,
            "bot_running": True,
            "self_test": True,
            "strategy_id": "self_test",
            "strategy_name": "Self Test",
            "symbol": "SOL/USDT:USDT",
            "timeframe": "15m",
            "price": 100.0,
            "balance": 100.0,
            "pnl_today": 0.0,
            "open_position": None,
        })
        stop_event.wait(0.2)


def dashboard_stub(snapshot_queue, stop_event, settings_dict, ready_event=None) -> None:
    from runtime.ipc import SnapshotFeed
    import fast_dashboard

    feed = SnapshotFeed(snapshot_queue, stop_event).start()
    try:
        fast_dashboard.serve(settings_dict, feed=feed, stop_event=stop_event, ready_event=ready_event)
    finally:
        feed.stop()
