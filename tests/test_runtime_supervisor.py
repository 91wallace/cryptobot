"""Supervisor tests: watchdog restarts only the dashboard; trading stays isolated."""

import queue
import threading
from dataclasses import replace

from runtime.settings import RuntimeSettings
from runtime.supervisor import Supervisor


class _FakeProcess:
    def __init__(self, name: str):
        self.name = name
        self.pid = 999
        self.alive = True
        self.exitcode = None
        self.started = False
        self.joined = []
        self.terminated = False

    def start(self):
        self.started = True

    def is_alive(self):
        return self.alive

    def join(self, timeout=None):
        self.joined.append(timeout)
        self.alive = False

    def terminate(self):
        self.terminated = True
        self.alive = False


class _FakeContext:
    def Queue(self, maxsize=0):
        return queue.Queue(maxsize=maxsize)

    def Event(self):
        return threading.Event()


class _Factory:
    def __init__(self):
        self.created = []
        self._dashboard_n = 0

    def __call__(self, *, target, args, name):
        if name == "cryptobot-dashboard":
            self._dashboard_n += 1
            name = f"{name}#{self._dashboard_n}"
        proc = _FakeProcess(name)
        self.created.append(proc)
        return proc


def _settings(**over):
    base = RuntimeSettings(dashboard_restart_limit=2, dashboard_restart_window_sec=600.0, shutdown_timeout_sec=0.1)
    return replace(base, **over) if over else base


def _supervisor(settings=None):
    clock = [0.0]
    factory = _Factory()
    sup = Supervisor(
        settings or _settings(),
        context=_FakeContext(),
        process_factory=factory,
        clock=lambda: clock[0],
        sleep=lambda _s: None,
    )
    return sup, factory, clock


def test_start_spawns_trading_and_dashboard():
    sup, factory, _ = _supervisor()
    sup.start()
    assert sup.trading.started and sup.dashboard.started
    assert len(factory.created) == 2


def test_dashboard_crash_is_restarted_but_trading_is_not():
    sup, factory, _ = _supervisor()
    sup.start()
    sup.dashboard.alive = False
    sup.dashboard.exitcode = 1
    sup._check_children()
    assert sup.dashboard_restarts == 1
    assert len(factory.created) == 3  # trading + dashboard + restarted dashboard
    assert sup.trading_exitcode is None

    sup.trading.alive = False
    sup.trading.exitcode = 137
    sup._check_children()
    assert sup.trading_exitcode == 137
    assert len(factory.created) == 3  # no trading restart


def test_restart_limit_stops_watchdog():
    sup, factory, _ = _supervisor()
    sup.start()
    for _ in range(5):
        sup.dashboard.alive = False
        sup.dashboard.exitcode = 1
        sup._check_children()
    assert sup.dashboard_restarts == 2  # limit from settings
    assert sup._dashboard_exhausted is True


def test_restart_window_expires():
    sup, factory, clock = _supervisor()
    sup.start()
    sup.dashboard.alive = False
    sup._check_children()
    clock[0] = 1000.0
    sup.dashboard.alive = False
    sup._check_children()
    assert sup.dashboard_restarts == 2


def test_no_restart_after_stop_request():
    sup, factory, _ = _supervisor()
    sup.start()
    sup.request_stop()
    sup.dashboard.alive = False
    sup._check_children()
    assert sup.dashboard_restarts == 0


def test_shutdown_signals_and_joins_children():
    sup, _, _ = _supervisor()
    sup.start()
    trading, dashboard = sup.trading, sup.dashboard
    sup.shutdown()
    assert sup.stop_event.is_set()
    assert trading.joined and dashboard.joined
    assert not trading.terminated and not dashboard.terminated
