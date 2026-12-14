"""Tests for the dashboard's read-only paper trading consolidation."""

import json
from datetime import datetime, timedelta, timezone

import pytest
from aiohttp.test_utils import TestClient, TestServer

import fast_dashboard as fd


def _heartbeat(offset_sec: int = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset_sec)).isoformat()


def _state(heartbeat: str | None = None) -> dict:
    return {
        "version": "15.0.0",
        "symbol": "SOL/USDT:USDT",
        "exchange": "kucoinfutures",
        "heartbeat_utc": heartbeat or _heartbeat(),
        "observation_cycles": 10,
        "execution_model_version": "15.0.0",
        "shadows": {
            "s1": {
                "name": "Shadow 1",
                "active_dir": "SHORT",
                "equity_mtm": 110.5,
                "capital_initial": 100.0,
                "realized_pnl": 10.5,
                "unrealized_pnl": 0.0,
                "fees_paid": 0.5,
                "funding_net": -0.02,
                "completed_cycles": 5,
                "stop_outs": 1,
                "maker_fills": 7,
                "taker_fills": 1,
                "post_only_rejections": 9,
                "max_drawdown_pct": -2.0,
                "open_slots": {"a": {}},
                "pending_orders": {},
                "config_hash": "abc123",
            }
        },
    }


def _write(tmp_path, payload: dict):
    path = tmp_path / "state.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_load_paper_strategies(tmp_path):
    payload = fd.load_paper_strategies(path=_write(tmp_path, _state()))
    assert payload["runner"]["status"] == "running"
    assert payload["runner"]["symbol"] == "SOL/USDT:USDT"
    shadow = payload["strategies"][0]
    assert shadow["id"] == "paper_s1"
    assert shadow["mode"] == "paper"
    assert shadow["direction"] == "SHORT"
    assert shadow["timeframe"] == "15m"
    assert shadow["net_pct"] == 10.5
    assert shadow["open_slots"] == 1
    assert shadow["cycles"] == 5


def test_missing_state_file_is_not_running(tmp_path):
    payload = fd.load_paper_strategies(path=tmp_path / "missing.json")
    assert payload["runner"]["status"] == "not_running"
    assert payload["strategies"] == []


def test_stale_heartbeat_marks_runner_and_shadows(tmp_path):
    payload = fd.load_paper_strategies(path=_write(tmp_path, _state(heartbeat="2020-01-01T00:00:00+00:00")))
    assert payload["runner"]["status"] == "stale"
    assert payload["strategies"][0]["status"] == "stale"
    assert payload["strategies"][0]["net_pct"] == 10.5


def test_invalid_json_does_not_raise(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{not json", encoding="utf-8")
    payload = fd.load_paper_strategies(path=path)
    assert payload["runner"]["status"] == "error"
    assert payload["strategies"] == []


@pytest.mark.asyncio
async def test_status_endpoint_includes_and_selects_paper_strategy(tmp_path, monkeypatch):
    monkeypatch.setattr(fd, "PAPER_STATE_PATH", _write(tmp_path, _state()))

    class _FakeStateManager:
        def get_snapshot(self):
            return fd.BotSnapshot()

        def get_freshness(self):
            return {"fetch_error": None, "snapshot_age_sec": 1.0}

    monkeypatch.setattr(fd, "get_state_manager", lambda: _FakeStateManager())
    async with TestClient(TestServer(fd.create_app())) as client:
        resp = await client.get("/api/status?strategy=paper_s1")
        assert resp.status == 200
        data = await resp.json()
    assert data["paper_strategies"][0]["id"] == "paper_s1"
    assert data["selected_paper"]["id"] == "paper_s1"
    assert data["strategy_id"] == "paper_s1"
    assert data["timeframe"] == "15m"


def test_index_exposes_strategy_strip_and_paper_panel():
    html = fd.INDEX_HTML
    for token in (
        'id="strategy-strip"',
        'id="paper-panel"',
        'id="active-strategy-name"',
        "function renderStrategyStrip",
        "function renderPaperPanel",
        "function scrollStrategyStrip",
    ):
        assert token in html
