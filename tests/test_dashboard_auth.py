"""Dashboard security, resilience and WebSocket-bound tests."""

import asyncio
import base64
import time

import pytest
from aiohttp import WSServerHandshakeError
from aiohttp.test_utils import TestClient, TestServer

import fast_dashboard as fd


class _FakeState:
    def get_snapshot(self):
        return fd.BotSnapshot()

    def get_freshness(self):
        return {"fetch_error": None, "snapshot_age_sec": 1.0}


@pytest.fixture(autouse=True)
def _isolate_runtime(monkeypatch):
    fd.configure_runtime({}, None)
    monkeypatch.setattr(fd, "get_state_manager", lambda: _FakeState())
    monkeypatch.setattr(fd, "load_paper_strategies",
                        lambda *a, **k: {"runner": {"status": "not_running"}, "strategies": []})
    yield
    fd.configure_runtime({}, None)


def _basic(user: str, password: str) -> dict:
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


@pytest.mark.asyncio
async def test_no_auth_configured_allows_status():
    async with TestClient(TestServer(fd.create_app())) as client:
        resp = await client.get("/api/status")
        assert resp.status == 200


@pytest.mark.asyncio
async def test_bearer_token_protects_api():
    fd.configure_runtime({"api_token": "s3cret"}, None)
    async with TestClient(TestServer(fd.create_app())) as client:
        assert (await client.get("/api/status")).status == 401
        assert (await client.get("/api/status", headers={"Authorization": "Bearer wrong"})).status == 401
        ok = await client.get("/api/status", headers={"Authorization": "Bearer s3cret"})
        assert ok.status == 200
        assert (await client.get("/health")).status == 200  # health stays public


@pytest.mark.asyncio
async def test_basic_auth_protects_api():
    fd.configure_runtime({"basic_user": "op", "basic_password": "pw"}, None)
    async with TestClient(TestServer(fd.create_app())) as client:
        assert (await client.get("/api/status")).status == 401
        assert (await client.get("/api/status", headers=_basic("op", "bad"))).status == 401
        assert (await client.get("/api/status", headers=_basic("op", "pw"))).status == 200


@pytest.mark.asyncio
async def test_token_query_bootstraps_cookie_on_index():
    fd.configure_runtime({"api_token": "abc"}, None)
    async with TestClient(TestServer(fd.create_app())) as client:
        resp = await client.get("/?token=abc")
        assert resp.status == 200
        assert fd.COOKIE_NAME in resp.cookies
        assert (await client.get("/api/status")).status == 200  # cookie sent automatically


@pytest.mark.asyncio
async def test_start_strategy_validates_input():
    async with TestClient(TestServer(fd.create_app())) as client:
        bad_type = await client.post("/api/start_strategy", data="x", headers={"Content-Type": "text/plain"})
        assert bad_type.status == 415
        bad_json = await client.post("/api/start_strategy", data="{not json",
                                     headers={"Content-Type": "application/json"})
        assert bad_json.status == 400
        paper = await client.post("/api/start_strategy", json={"strategy_id": "paper_shadow_a"})
        assert paper.status == 400
        unknown = await client.post("/api/start_strategy", json={"strategy_id": "rm -rf /"})
        assert unknown.status == 400


@pytest.mark.asyncio
async def test_start_strategy_is_blocked_under_supervisor(monkeypatch):
    monkeypatch.setenv("CRYPTOBOT_SUPERVISED", "1")
    async with TestClient(TestServer(fd.create_app())) as client:
        resp = await client.post("/api/start_strategy", json={"strategy_id": "apex_dinamics"})
        assert resp.status == 409


class _TickingFeed:
    def __init__(self):
        self.n = 0

    def latest(self):
        self.n += 1
        return {"heartbeat_epoch": float(self.n), "bot_running": True, "_feed_age_sec": 0.0}


@pytest.mark.asyncio
async def test_websocket_throttles_limits_and_cleans_up():
    hub = fd.LiveWebSocketHub(_TickingFeed(), None, max_clients=1, max_hz=10.0)
    async with TestClient(TestServer(fd.create_app(hub=hub))) as client:
        ws = await client.ws_connect("/ws/status")
        first = await ws.receive_json()
        t1 = time.monotonic()
        second = await ws.receive_json()
        t2 = time.monotonic()
        assert first["type"] == "tick" and second["type"] == "tick"
        assert (t2 - t1) >= 0.09  # throttled to <= 10 Hz

        with pytest.raises(WSServerHandshakeError) as exc:
            await client.ws_connect("/ws/status")
        assert exc.value.status == 503  # max clients

        await ws.close()
        for _ in range(100):
            if not hub.clients:
                break
            await asyncio.sleep(0.02)
        assert not hub.clients
