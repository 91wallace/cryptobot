"""Testes unitários para o sistema Multi-Estratégia."""
import pytest
import pandas as pd
import numpy as np
from pathlib import Path
import sqlite3

from strategies.base import BaseStrategy, StrategyRegistry
from strategies.strategy import EstrategiaApexDinamics, Direcao
from strategies.news_action import NewsActionStrategy


def test_strategy_registry_available():
    available = StrategyRegistry.list_available()
    assert "apex_dinamics" in available
    assert "news_action" in available
    assert available["apex_dinamics"] == "Apex Dinamics (Lite-3.8)"
    assert available["news_action"] == "News Action (Laya Driven)"


def test_strategy_instantiation():
    apex = StrategyRegistry.get("apex_dinamics")
    assert isinstance(apex, BaseStrategy)
    assert apex.name == "apex_dinamics"

    news = StrategyRegistry.get("news_action")
    assert isinstance(news, BaseStrategy)
    assert news.name == "news_action"
    assert news.default_symbol == "BTC/USDT:USDT"
    assert news.default_timeframe == "5m"


def test_sqlite_strategy_column():
    conn = sqlite3.connect("data/bot.db")
    c = conn.cursor()
    c.execute("PRAGMA table_info(ordens);")
    cols = [row[1] for row in c.fetchall()]
    assert "strategy" in cols

    c.execute("PRAGMA table_info(sinais);")
    sinais_cols = [row[1] for row in c.fetchall()]
    assert "strategy" in sinais_cols
    conn.close()
