"""Non-blocking IPC between the trading engine and the dashboard.

The trading process must never wait for the UI. Snapshots go through a bounded
``multiprocessing.Queue``; when it is full the oldest snapshot is discarded and
the newest is kept. Payloads are size-capped and must be picklable plain dicts.
"""
from __future__ import annotations

import json
import queue
import threading
import time
from typing import Any, Dict, Optional

MAX_SNAPSHOT_BYTES = 64 * 1024
DEFAULT_POLL_SEC = 0.5


class SnapshotPublisher:
    """Producer side: always non-blocking, drops the oldest snapshot on overflow."""

    def __init__(self, queue_obj: Any, max_bytes: int = MAX_SNAPSHOT_BYTES) -> None:
        self.queue = queue_obj
        self.max_bytes = max_bytes
        self.published = 0
        self.dropped = 0
        self.too_large = 0

    def publish(self, snapshot: Dict[str, Any]) -> bool:
        try:
            size = len(json.dumps(snapshot, default=str).encode("utf-8"))
        except (TypeError, ValueError):
            self.dropped += 1
            return False
        if size > self.max_bytes:
            self.too_large += 1
            return False
        for _ in range(2):
            try:
                self.queue.put_nowait(snapshot)
                self.published += 1
                return True
            except queue.Full:
                try:
                    self.queue.get_nowait()
                    self.dropped += 1
                except queue.Empty:
                    pass
        self.dropped += 1
        return False

    def stats(self) -> Dict[str, int]:
        return {"published": self.published, "dropped": self.dropped, "too_large": self.too_large}


def drain_latest(queue_obj: Any, timeout: float = DEFAULT_POLL_SEC) -> Optional[Dict[str, Any]]:
    """Return the newest available snapshot, discarding older queued ones."""
    try:
        latest = queue_obj.get(timeout=timeout)
    except queue.Empty:
        return None
    while True:
        try:
            latest = queue_obj.get_nowait()
        except queue.Empty:
            return latest
        except (OSError, EOFError):
            return latest


class SnapshotFeed:
    """Consumer side for the dashboard process: keeps only the latest snapshot."""

    def __init__(self, queue_obj: Any, stop_event: Any = None,
                 poll_sec: float = DEFAULT_POLL_SEC) -> None:
        self.queue = queue_obj
        self.stop_event = stop_event
        self.poll_sec = poll_sec
        self._lock = threading.Lock()
        self._latest: Optional[Dict[str, Any]] = None
        self._received_at: Optional[float] = None
        self._local_stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="snapshot-feed", daemon=True)

    def start(self) -> "SnapshotFeed":
        self._thread.start()
        return self

    def _run(self) -> None:
        while not self._local_stop.is_set():
            if self.stop_event is not None and self.stop_event.is_set():
                break
            item = drain_latest(self.queue, timeout=self.poll_sec)
            if item is None:
                continue
            with self._lock:
                self._latest = item
                self._received_at = time.time()

    def latest(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            if self._latest is None:
                return None
            snapshot = dict(self._latest)
            snapshot["_feed_age_sec"] = round(time.time() - (self._received_at or time.time()), 3)
            return snapshot

    def stop(self, timeout: float = 2.0) -> None:
        self._local_stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=timeout)
