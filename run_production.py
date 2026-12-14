#!/usr/bin/env python3
"""Production entrypoint: one supervisor, two isolated processes.

    python run_production.py                 # trading engine + dashboard
    python run_production.py --self-test     # joint startup without exchange

The trading engine owns the exchange, strategy and orders. The dashboard owns
the web server and is restarted by a watchdog if it dies. SIGINT/SIGTERM request
a graceful shutdown of both.
"""
from __future__ import annotations

import argparse
import logging
import signal
from dataclasses import replace
from pathlib import Path

from dotenv import load_dotenv

from runtime.settings import RuntimeSettings
from runtime.supervisor import Supervisor

BASE_DIR = Path(__file__).resolve().parent


def _configure_logs() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CryptoBot production supervisor")
    parser.add_argument("--self-test", action="store_true",
                        help="Start the real dashboard plus a stub trading worker for 5s.")
    parser.add_argument("--host", help="Override DASHBOARD_HOST")
    parser.add_argument("--port", type=int, help="Override DASHBOARD_PORT")
    parser.add_argument("--runtime-sec", type=float, default=None,
                        help="Stop after N seconds (self-test uses 5).")
    args = parser.parse_args(argv)
    _configure_logs()
    # Same dotenv semantics as the trading worker; systemd passes no EnvironmentFile.
    load_dotenv(BASE_DIR / ".env")

    settings = RuntimeSettings.from_env()
    overrides = {}
    if args.host:
        overrides["dashboard_host"] = args.host
    if args.port is not None:
        overrides["dashboard_port"] = args.port
    if args.self_test:
        overrides["dashboard_port"] = 0
        overrides["dashboard_host"] = "127.0.0.1"
    if overrides:
        settings = replace(settings, **overrides)

    if args.self_test:
        from runtime.selftest import dashboard_stub, trading_stub
        supervisor = Supervisor(settings, trading_target=trading_stub, dashboard_target=dashboard_stub)
    else:
        supervisor = Supervisor(settings)

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: supervisor.request_stop())
        except (ValueError, OSError):
            pass

    runtime_sec = args.runtime_sec if args.runtime_sec is not None else (5.0 if args.self_test else None)
    supervisor.run(max_runtime_sec=runtime_sec)

    if args.self_test:
        print({
            "self_test": True,
            "dashboard_restarts": supervisor.dashboard_restarts,
            "trading_exitcode": supervisor.trading_exitcode,
        })
    return 1 if supervisor.trading_exitcode not in (None, 0) else 0


if __name__ == "__main__":
    raise SystemExit(main())
