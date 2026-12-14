"""Worker payload tests: snapshot must be cheap, JSON-safe and exchange-free."""

import json
from dataclasses import dataclass

from runtime.workers import build_live_snapshot


@dataclass
class _Position:
    symbol: str = "SOL/USDT:USDT"
    side: str = "sell"
    entrada: float = 100.0
    stop: float = 102.0
    alvo: float = 96.0
    quantidade: float = 1.0


class _Exchange:
    market_type = "futures"
    modo = "paper"

    def __getattr__(self, item):
        raise AssertionError(f"build_live_snapshot must not touch the exchange ({item})")


class _Strategy:
    name = "apex_dinamics"
    display_name = "Apex Dinamics"


class _Config:
    symbol = "SOL/USDT:USDT"
    timeframe = "15m"


class _Bot:
    def __init__(self, posicao=None, pendente=None, cb=None):
        self.cb = cb or {"suspenso_ate": 0.0}
        self.posicao = posicao
        self.pendente = pendente
        self.iniciado_em = 1.0
        self.estrategia = _Strategy()
        self.cfg = _Config()
        self.ultimo_preco = 101.5
        self.ultimo_capital = 250.0
        self.pnl_dia = 3.5
        self.exchange = _Exchange()


def test_build_live_snapshot_is_json_safe():
    snap = build_live_snapshot(_Bot())
    assert snap["bot_running"] is True
    assert snap["price"] == 101.5
    assert snap["balance"] == 250.0
    assert snap["open_position"] is None
    assert snap["circuit_breaker_active"] is False
    json.dumps(snap)


def test_build_live_snapshot_serializes_position_and_pending():
    snap = build_live_snapshot(_Bot(posicao=_Position(), pendente={"nivel": 99.0}))
    assert snap["open_position"]["side"] == "sell"
    assert snap["pending_entry"] is True
    json.dumps(snap)


def test_circuit_breaker_flag_uses_cached_state():
    snap = build_live_snapshot(_Bot(cb={"suspenso_ate": 9_999_999_999.0}))
    assert snap["circuit_breaker_active"] is True
    assert snap["circuit_breaker_until_epoch"] == 9_999_999_999.0
