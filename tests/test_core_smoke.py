import os
import pytest
from pathlib import Path
from tui.fetcher import BotDataFetcher, BotSnapshot

def test_fetcher_initialization():
    fetcher = BotDataFetcher()
    assert fetcher.base_dir.exists()

def test_fetcher_snapshot_structure():
    fetcher = BotDataFetcher()
    snapshot = fetcher.fetch_snapshot(fetch_network=False)
    assert isinstance(snapshot, BotSnapshot)
    assert snapshot.symbol != ""
    assert snapshot.timeframe != ""
