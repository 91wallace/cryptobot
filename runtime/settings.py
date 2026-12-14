"""Runtime settings shared by the supervisor and both child processes."""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class RuntimeSettings:
    dashboard_host: str = "127.0.0.1"
    dashboard_port: int = 8501
    snapshot_queue_size: int = 2
    dashboard_restart_limit: int = 5
    dashboard_restart_window_sec: float = 600.0
    shutdown_timeout_sec: float = 30.0
    ws_max_clients: int = 8
    ws_max_hz: float = 2.0
    api_token: str = ""
    basic_user: str = ""
    basic_password: str = ""

    @classmethod
    def from_env(cls) -> "RuntimeSettings":
        return cls(
            dashboard_host=os.getenv("DASHBOARD_HOST", "127.0.0.1"),
            dashboard_port=int(os.getenv("DASHBOARD_PORT", os.getenv("PORT", "8501"))),
            snapshot_queue_size=max(1, int(os.getenv("DASHBOARD_SNAPSHOT_QUEUE", "2"))),
            dashboard_restart_limit=max(0, int(os.getenv("DASHBOARD_RESTART_LIMIT", "5"))),
            dashboard_restart_window_sec=float(os.getenv("DASHBOARD_RESTART_WINDOW_SEC", "600")),
            shutdown_timeout_sec=float(os.getenv("DASHBOARD_SHUTDOWN_TIMEOUT_SEC", "30")),
            ws_max_clients=max(1, int(os.getenv("DASHBOARD_WS_MAX_CLIENTS", "8"))),
            ws_max_hz=max(0.1, float(os.getenv("DASHBOARD_WS_MAX_HZ", "2"))),
            api_token=os.getenv("DASHBOARD_API_TOKEN", "").strip(),
            basic_user=os.getenv("DASHBOARD_USER", "").strip(),
            basic_password=os.getenv("DASHBOARD_PASSWORD", ""),
        )

    def auth_enabled(self) -> bool:
        return bool(self.api_token or (self.basic_user and self.basic_password))

    def as_dict(self) -> dict:
        return asdict(self)
