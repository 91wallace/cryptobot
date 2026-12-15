"""Dashboard/TUI strategy list must never expose archived strategies."""

import tui.fetcher as fetcher


def test_archived_strategy_is_hidden(monkeypatch):
    monkeypatch.setattr(fetcher, "ARCHIVED_STRATEGIES", frozenset({"apex_dinamics"}))
    ids = [s["id"] for s in fetcher.available_strategies("SOL/USDT:USDT", "5m")]
    assert ids == ["news_action"]


def test_default_list_has_live_strategies_and_no_grid_fork():
    ids = [s["id"] for s in fetcher.available_strategies("SOL/USDT:USDT", "5m")]
    assert "apex_dinamics" in ids
    assert "news_action" in ids
    assert "apex_dinamics_grid" not in ids


def test_archived_active_strategy_falls_back(monkeypatch, tmp_path):
    monkeypatch.setattr(fetcher, "ARCHIVED_STRATEGIES", frozenset({"apex_dinamics"}))
    monkeypatch.setenv("ESTRATEGIA", "apex_dinamics")
    snapshot = fetcher.BotDataFetcher(tmp_path).fetch_snapshot(fetch_network=False)
    assert snapshot.strategy_id == "news_action"
    assert all(s["id"] != "apex_dinamics" for s in snapshot.available_strategies)
