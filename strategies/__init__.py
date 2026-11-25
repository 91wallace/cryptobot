"""Módulos de estratégias quantitativas e técnicas (Apex Dinamics, News Action, Fimathe)."""
from .base import BaseStrategy, StrategyRegistry
from .strategy import (
    Direcao,
    Sinal,
    EstrategiaFimathe,
    EstrategiaApexDinamics,
    EstrategiaApexDinamicsGrid,
    ApexDinamicsStrategy,
    detectar_pivos,
    identificar_canal_referencia,
    identificar_tendencia,
)
from .fimathe import (
    calcular_grade_fimathe,
    calcular_atr,
    calibrar_amplitude_volatilidade,
    calcular_metricas_rompimento,
    selecionar_melhor_modo_stop,
)
from .news_action import (
    NewsActionStrategy,
    NewsActionConfig,
    NewsActionBaseStrategy,
    CryptoNewsEvent,
)

__all__ = [
    "BaseStrategy",
    "StrategyRegistry",
    "Direcao",
    "Sinal",
    "EstrategiaFimathe",
    "EstrategiaApexDinamics",
    "EstrategiaApexDinamicsGrid",
    "ApexDinamicsStrategy",
    "NewsActionStrategy",
    "NewsActionConfig",
    "NewsActionBaseStrategy",
    "CryptoNewsEvent",
    "detectar_pivos",
    "identificar_canal_referencia",
    "identificar_tendencia",
    "calcular_grade_fimathe",
    "calcular_atr",
    "calibrar_amplitude_volatilidade",
    "calcular_metricas_rompimento",
    "selecionar_melhor_modo_stop",
]
