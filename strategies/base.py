"""Interface base e registro para estratégias de trading (BaseStrategy).

Padroniza o contrato de estratégias no CryptoBot para suporte multi-estratégia.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, ClassVar, Type
import pandas as pd


class Direcao(str, Enum):
    COMPRA = "buy"
    VENDA = "sell"


@dataclass
class Sinal:
    direcao: Direcao
    preco_entrada: float
    stop_loss: float
    alvos: list[float]
    motivo: str
    grade: dict = field(repr=False, default_factory=dict)
    strategy_id: str = "STRAT_BASE"
    strategy_name: str = "base"


class BaseStrategy(ABC):
    """Contrato base que toda estratégia deve implementar."""

    strategy_id: ClassVar[str] = "STRAT_BASE"
    name: ClassVar[str] = "base"
    display_name: ClassVar[str] = "Base Strategy"
    default_symbol: ClassVar[str] = "SOL/USDT:USDT"
    default_timeframe: ClassVar[str] = "5m"

    @abstractmethod
    def avaliar(self, df: pd.DataFrame) -> Sinal | None:
        """Avalia candles OHLCV fechados e retorna um Sinal ou None."""
        pass

    def calcular_novo_stop(self, posicao: Any, preco_atual: float) -> float | None:
        """Calcula o novo nível de trailing stop para a posição aberta.
        
        Retorna o novo preço de stop se ele deve ser atualizado, ou None caso contrário.
        """
        return None


class StrategyRegistry:
    """Registro e Factory dinâmico de estratégias.

    Regra de governança: qualquer mudança de lógica de estratégia deve ser um
    novo fork (nova classe, novo ``name`` e novo ``strategy_id``), preservando a
    estratégia anterior registrada. O registro recusa substituir um nome ou
    reutilizar um ``strategy_id`` já associado a outra classe.
    """

    _registry: ClassVar[dict[str, Type[BaseStrategy]]] = {}

    @staticmethod
    def _same_logical_strategy(left: Type[BaseStrategy], right: Type[BaseStrategy]) -> bool:
        """True when both classes are the same strategy imported through different paths.

        main.py imports ``strategy`` directly while other code imports
        ``strategies.strategy``; that creates two class objects for the same source.
        """
        return (
            left.__qualname__ == right.__qualname__
            and left.__module__.rsplit(".", 1)[-1] == right.__module__.rsplit(".", 1)[-1]
            and getattr(left, "strategy_id", None) == getattr(right, "strategy_id", None)
        )

    @classmethod
    def register(cls, name: str | None = None):
        """Decorator para registrar uma classe de estratégia.

        Re-registrar o mesmo nome com a mesma classe é idempotente (aliases são
        permitidos). Substituir a classe de um nome existente ou reutilizar o
        ``strategy_id`` de outra classe levanta ``ValueError``: crie um fork.
        """
        def decorator(subclass: Type[BaseStrategy]):
            key = (name or subclass.name).strip().lower()
            existing = cls._registry.get(key)
            if existing is not None and existing is not subclass and not cls._same_logical_strategy(existing, subclass):
                raise ValueError(
                    f"Estratégia '{key}' já registrada como {existing.__name__} "
                    f"({getattr(existing, 'strategy_id', '?')}). Mudanças de lógica exigem um "
                    f"novo fork com novo nome e strategy_id; a versão anterior deve ser preservada."
                )
            strategy_id = getattr(subclass, "strategy_id", None)
            if strategy_id:
                for other_key, other in cls._registry.items():
                    if (other is not subclass
                            and getattr(other, "strategy_id", None) == strategy_id
                            and not cls._same_logical_strategy(other, subclass)):
                        raise ValueError(
                            f"strategy_id '{strategy_id}' já pertence a {other.__name__} "
                            f"('{other_key}'). Forkes devem ter strategy_id único e versionado."
                        )
            cls._registry[key] = subclass
            return subclass
        return decorator

    @classmethod
    def get(cls, name: str, **kwargs) -> BaseStrategy:
        """Instancia a estratégia pelo identificador."""
        key = name.strip().lower()
        if key not in cls._registry:
            raise ValueError(
                f"Estratégia '{name}' não encontrada. Disponíveis: {list(cls._registry.keys())}"
            )
        return cls._registry[key](**kwargs)

    @classmethod
    def list_available(cls) -> dict[str, str]:
        """Retorna dicionário {key: display_name} das estratégias registradas."""
        return {key: strat_cls.display_name for key, strat_cls in cls._registry.items()}

    @classmethod
    def get_strategy_id(cls, name: str) -> str:
        """Retorna o identificador imutável (strategy_id) de uma estratégia registrada."""
        key = name.strip().lower()
        strat_cls = cls._registry.get(key)
        if strat_cls and hasattr(strat_cls, "strategy_id"):
            return getattr(strat_cls, "strategy_id")
        return "STRAT_UNKNOWN"
