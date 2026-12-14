"""IPC tests: bounded queue, drop-oldest, payload caps and feed cleanup."""

import queue
import time

from runtime.ipc import MAX_SNAPSHOT_BYTES, SnapshotFeed, SnapshotPublisher, drain_latest


def test_publish_never_blocks_and_keeps_newest():
    q = queue.Queue(maxsize=2)
    pub = SnapshotPublisher(q)
    assert pub.publish({"n": 1}) is True
    assert pub.publish({"n": 2}) is True
    assert pub.publish({"n": 3}) is True  # drops 1 instead of blocking
    assert pub.dropped == 1
    assert drain_latest(q, timeout=0.1) == {"n": 3}


def test_oversized_snapshot_is_dropped():
    q = queue.Queue(maxsize=2)
    pub = SnapshotPublisher(q, max_bytes=64)
    assert pub.publish({"blob": "x" * 200}) is False
    assert pub.too_large == 1
    assert q.empty()


def test_unserializable_snapshot_is_dropped():
    q = queue.Queue(maxsize=2)
    pub = SnapshotPublisher(q)
    circular: dict = {}
    circular["self"] = circular
    assert pub.publish(circular) is False
    assert pub.dropped == 1


def test_default_payload_cap_is_bounded():
    assert 0 < MAX_SNAPSHOT_BYTES <= 1024 * 1024


def test_drain_latest_empty_returns_none():
    assert drain_latest(queue.Queue(), timeout=0.01) is None


def test_snapshot_feed_keeps_latest_and_stops():
    q = queue.Queue(maxsize=2)
    pub = SnapshotPublisher(q)
    feed = SnapshotFeed(q, poll_sec=0.01).start()
    try:
        pub.publish({"heartbeat_epoch": 1.0})
        pub.publish({"heartbeat_epoch": 2.0})
        deadline = time.time() + 2.0
        latest = None
        while time.time() < deadline:
            latest = feed.latest()
            if latest and latest.get("heartbeat_epoch") == 2.0:
                break
            time.sleep(0.01)
        assert latest is not None
        assert latest["heartbeat_epoch"] == 2.0
        assert latest["_feed_age_sec"] >= 0.0
    finally:
        feed.stop()
    assert not feed._thread.is_alive()
