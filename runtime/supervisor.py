"""Supervisor: keeps the trading engine and the dashboard in isolated processes.

- The trading process owns the exchange, strategy and orders.
- The dashboard process owns the web server and is restarted by a watchdog if it
  dies; the trading process is never restarted automatically (a crashed trading
  engine must be inspected, not silently relaunched into a possibly open position).
- SIGINT/SIGTERM request a graceful stop: both children get a stop Event, the
  trading worker cancels pending entries and closes resources before exiting.
"""
from __future__ import annotations

import logging
import multiprocessing
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from runtime.settings import RuntimeSettings
from runtime.workers import run_dashboard_worker, run_trading_worker

log = logging.getLogger("runtime.supervisor")


class Supervisor:
    def __init__(
        self,
        settings: RuntimeSettings,
        *,
        context: Any = None,
        process_factory: Optional[Callable[..., Any]] = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        trading_target: Callable[..., None] = run_trading_worker,
        dashboard_target: Callable[..., None] = run_dashboard_worker,
    ) -> None:
        self.settings = settings
        self.context = context or multiprocessing.get_context("spawn")
        self.process_factory = process_factory
        self.clock = clock
        self.sleep = sleep
        self.trading_target = trading_target
        self.dashboard_target = dashboard_target

        self.snapshot_queue: Any = None
        self.stop_event: Any = None
        self.trading: Any = None
        self.dashboard: Any = None
        self.trading_exitcode: Optional[int] = None
        self.dashboard_restarts = 0
        self._restart_times: List[float] = []
        self._dashboard_exhausted = False
        self._stop = threading.Event()

    # ---------------- lifecycle ---------------- #
    def _spawn(self, target: Callable[..., None], args: tuple, name: str) -> Any:
        if self.process_factory is not None:
            return self.process_factory(target=target, args=args, name=name)
        return self.context.Process(target=target, args=args, name=name, daemon=False)

    def _spawn_trading(self) -> Any:
        return self._spawn(self.trading_target, (self.snapshot_queue, self.stop_event), "cryptobot-trading")

    def _spawn_dashboard(self) -> Any:
        return self._spawn(
            self.dashboard_target,
            (self.snapshot_queue, self.stop_event, self.settings.as_dict()),
            "cryptobot-dashboard",
        )

    def start(self) -> "Supervisor":
        self.snapshot_queue = self.context.Queue(maxsize=self.settings.snapshot_queue_size)
        self.stop_event = self.context.Event()
        self.trading = self._spawn_trading()
        self.trading.start()
        self.dashboard = self._spawn_dashboard()
        self.dashboard.start()
        log.info("Supervisor iniciado (pid=%s, trading=%s, dashboard=%s).",
                 __import__("os").getpid(), self.trading.pid, self.dashboard.pid)
        return self

    def request_stop(self) -> None:
        self._stop.set()

    def run(self, max_runtime_sec: Optional[float] = None) -> None:
        self.start()
        started = self.clock()
        try:
            while not self._stop.is_set():
                self._check_children()
                if max_runtime_sec is not None and (self.clock() - started) >= max_runtime_sec:
                    log.info("Tempo máximo de execução atingido; encerrando.")
                    break
                self.sleep(1.0)
        finally:
            self.shutdown()

    # ---------------- watchdog ---------------- #
    def _check_children(self) -> None:
        if self.trading is not None and not self.trading.is_alive():
            if self.trading_exitcode is None:
                self.trading_exitcode = self.trading.exitcode
                log.critical(
                    "Processo de trading encerrou (exitcode=%s). Sem restart automático: "
                    "requer inspeção. Dashboard mantido para visibilidade.", self.trading_exitcode,
                )
        if self.dashboard is None or self.dashboard.is_alive() or self._stop.is_set():
            return
        if self._dashboard_exhausted:
            return
        now = self.clock()
        window = self.settings.dashboard_restart_window_sec
        self._restart_times = [t for t in self._restart_times if now - t <= window]
        if len(self._restart_times) >= self.settings.dashboard_restart_limit:
            self._dashboard_exhausted = True
            log.error("Limite de %d restarts do dashboard em %.0fs atingido; watchdog parado.",
                      self.settings.dashboard_restart_limit, window)
            return
        self._restart_times.append(now)
        self.dashboard_restarts += 1
        log.warning("Dashboard encerrou (exitcode=%s); reiniciando (%d/%d). Motor de trading intacto.",
                    self.dashboard.exitcode, len(self._restart_times), self.settings.dashboard_restart_limit)
        self.dashboard = self._spawn_dashboard()
        self.dashboard.start()

    # ---------------- shutdown ---------------- #
    @staticmethod
    def _stop_process(proc: Any, timeout: float) -> None:
        if proc is None:
            return
        if proc.is_alive():
            proc.join(timeout=timeout)
        if proc.is_alive():
            log.warning("Processo %s não encerrou em %.0fs; terminando.", getattr(proc, "name", "?"), timeout)
            proc.terminate()
            proc.join(timeout=5.0)

    def shutdown(self) -> None:
        self._stop.set()
        if self.stop_event is not None:
            self.stop_event.set()
        deadline = self.settings.shutdown_timeout_sec
        self._stop_process(self.trading, deadline)
        if self.trading is not None and self.trading_exitcode is None:
            self.trading_exitcode = self.trading.exitcode
        self._stop_process(self.dashboard, 5.0)
        log.info("Supervisor encerrado (trading exitcode=%s, dashboard restarts=%d).",
                 self.trading_exitcode, self.dashboard_restarts)
