"""Relatório Oficial de Prova de Fogo Anual: Backtest de 1 Ano (105.120 Velas M5) no Nautilus Trader 2.0.

Ativo: BTCUSDT Contrato Perpétuo (Binance Futures)
Período: 1 Ano Completo (24/10/2025 a 24/10/2026) - 365 Dias
Velas M5: 105.120 barras reais de 5 minutos

Regimes de Mercado Testados (12 Meses):
  - Mês 1 (Nov/2025): Crash / Capitulação Inicial (-20.91%)
  - Mês 2 (Dez/2025): Consolidação Lateral Chop (+0.13%)
  - Mês 3 (Jan/2026): Recuperação Gradual (+2.25%)
  - Mês 4 (Fev/2026): Capitulação Severa / Flash Crash (-23.50%)
  - Mês 5 (Mar/2026): Fundo Duplo e Acúmulo (+3.47%)
  - Mês 6 (Abr/2026): Rally Forte Institucional (+11.18%)
  - Mês 7 (Mai/2026): Consolidação Lateral Chop (-3.87%)
  - Mês 8 (Jun/2026): Bear Market / Despejo Mineradores (-15.36%)
  - Mês 9 (Jul/2026): Reversão e Fundo (+3.43%)
  - Mês 10 (Ago/2026): Bull Market Parabólico (+9.30%)
  - Mês 11 (Set/2026): Expansão Institucional (+12.12%)
  - Mês 12 (Out/2026): Distribuição em Topo e Recuo (+0.69%)

Cenários Comparativos:
  1. Setup Baseline Fixo (Stop 1.5%, TP 6.0%, Sem Laya, Sem Trailing)
  2. Setup Anterior Não-Calibrado (Risco 3.0%, Trailing 3.0x ATR, Stop 2.5x ATR, Sem BE)
  3. Setup Calibrado Sem Veto (Risco 2.5%, Trailing 1.8x ATR, Stop 1.8x ATR, BE +0.8%, Trava +0.1%)
  4. Setup Calibrado Completo com Laya System 1 (Graveyard Anti-Erro + Playbooks + BE +0.8% + Trailing 1.8x ATR)
"""
from __future__ import annotations

import os
import sys
import json
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Tuple
import pandas as pd
import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies")]:
    if p not in sys.path:
        sys.path.insert(0, p)

from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, Currency, CustomData, DataType, Money, OrderSide, Price, Quantity, Venue, AccountType, OmsType
)
from backtests.run_news_action_15d_backtest import (
    criar_instrumento_perp, extrair_valor_float, extrair_timestamp_ms
)
from strategies.news_action import CryptoNewsEvent, NewsActionConfig, NewsActionStrategy
from core.laya_telemetry import LayaTradeFeedbackCollector, get_system1_engine

CACHE_FILE_1Y = BASE_DIR / "data" / "backtest_cache" / "BTCUSDT_5m_1ano.csv"


def gerar_cenarios_noticias_1y(
    df: pd.DataFrame,
    symbol: str = "BTCUSDT",
) -> List[Tuple[CryptoNewsEvent, str]]:
    """Gera eventos de notícias distribuídos cronologicamente ao longo de 1 ano (365 dias / 105.120 velas)."""
    total_bars = len(df)
    symbol_str = f"{symbol.replace('USDT', '')}/USDT"

    # Roteiro de 365 dias com catalisadores cobrindo todas as fases de mercado
    roteiro = [
        # --- MÊS 1: NOV/2025 (Barras 0 a 8.760 / Crash e Capitulação -20.9%) ---
        {
            "bar_idx": 800,
            "headline": "Fed mantém postura hawkish e juros elevados por mais tempo diante de pressões inflacionárias",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.89,
            "reversal_risk": 0.16,
            "halt": False,
            "desc": "M1 Short Macro Fed",
        },
        {
            "bar_idx": 2200,
            "headline": f"Entrada institucional de $300M ameniza volatilidade e estabiliza suporte em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.86,
            "reversal_risk": 0.17,
            "halt": False,
            "desc": "M1 Long Alívio",
        },
        {
            "bar_idx": 3800,
            "headline": "Relatório semanal de mineração indica custo de produção marginal sem alterações",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.40,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "M1 Ruído Neutro",
        },
        {
            "bar_idx": 5200,
            "headline": "Despejo coordenado de baleias quebra suporte psicológico de 100k com volume recorde",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.93,
            "reversal_risk": 0.20,
            "halt": False,
            "desc": "M1 Short Quebra Suporte 100k",
        },
        {
            "bar_idx": 7100,
            "headline": f"Alerta Laya: Divergência de sobrevenda extrema e exaustão vendedora em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.88,
            "reversal_risk": 0.93,
            "halt": False,
            "desc": "M1 Exaustão Fundo Local",
        },

        # --- MÊS 2: DEZ/2025 (Barras 8.761 a 17.520 / Chop e Consolidação Lateral +0.1%) ---
        {
            "bar_idx": 9500,
            "headline": f"Inflows moderados de encerramento de ano fiscal sustentam cotação de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.84,
            "reversal_risk": 0.19,
            "halt": False,
            "desc": "M2 Long Inflow Fim de Ano",
        },
        {
            "bar_idx": 11800,
            "headline": "Volumes no spot caem 40% em período festivo global gerando estagnação de livro",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.35,
            "reversal_risk": 0.04,
            "halt": False,
            "desc": "M2 Ruído Chop Férias",
        },
        {
            "bar_idx": 14200,
            "headline": "Tesouro emite comunicado neutro sobre taxação de ativos digitais sem surpresas",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.42,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "M2 Ruído Neutro",
        },
        {
            "bar_idx": 16100,
            "headline": f"Alerta Laya: Rejeição clara em resistência de 94k com exaustão compradora em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.91,
            "halt": False,
            "desc": "M2 Proteção Topo Lateral",
        },

        # --- MÊS 3: JAN/2026 (Barras 17.521 a 26.280 / Recuperação Gradual +2.3%) ---
        {
            "bar_idx": 18500,
            "headline": f"Grandes fundos corporativos iniciam rebalanceamento anual aportando em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.91,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "M3 Long Rebalanceamento Anual",
        },
        {
            "bar_idx": 21000,
            "headline": "Agência reguladora europeia divulga relatório com diretrizes adicionais de compliance",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.85,
            "reversal_risk": 0.22,
            "halt": False,
            "desc": "M3 Short Regulação Europa",
        },
        {
            "bar_idx": 23600,
            "headline": "Dados de emprego nos EUA demonstram resiliência e amenizam aversão a risco",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.88,
            "reversal_risk": 0.15,
            "halt": False,
            "desc": "M3 Long Macro Alívio",
        },

        # --- MÊS 4: FEV/2026 (Barras 26.281 a 35.040 / Flash Crash e Capitulação -23.5%) ---
        {
            "bar_idx": 27200,
            "headline": "Processo federal contra grande emissor de derivativos offshore desata pânico no mercado",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.95,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M4 Short Pânico Derivativos",
        },
        {
            "bar_idx": 29400,
            "headline": "Cascata de liquidações automáticas rompe barreira de 80k e aciona chamadas de margem",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.94,
            "reversal_risk": 0.15,
            "halt": False,
            "desc": "M4 Short Cascata 80k",
        },
        {
            "bar_idx": 31200,
            "headline": "Alerta Crítico: Exploit drena $80M de protocolo colateral e paralisa retiradas",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.99,
            "reversal_risk": 0.99,
            "halt": True,
            "desc": "M4 Circuit Breaker Exploit (Pausa 6h)",
        },
        {
            "bar_idx": 33100,
            "headline": f"Alerta Laya: Indicador de pânico atinge fundo histórico com absorção massiva em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.92,
            "reversal_risk": 0.95,
            "halt": False,
            "desc": "M4 Reversão Fundo 60k",
        },

        # --- MÊS 5: MAR/2026 (Barras 35.041 a 43.800 / Fundo Duplo e Acúmulo +3.5%) ---
        {
            "bar_idx": 36200,
            "headline": f"Auditoria independente atesta 100% de reservas das principais exchanges para {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.90,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "M5 Long Auditoria Positiva",
        },
        {
            "bar_idx": 38800,
            "headline": "Dados de inflação ao consumidor vêm em linha com as expectativas do mercado",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.45,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "M5 Ruído Neutro",
        },
        {
            "bar_idx": 41500,
            "headline": "Baleias aproveitam consolidação para acumular posições em faixa de desconto",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.89,
            "reversal_risk": 0.14,
            "halt": False,
            "desc": "M5 Long Acúmulo Baleias",
        },

        # --- MÊS 6: ABR/2026 (Barras 43.801 a 52.560 / Rally Forte Institucional +11.2%) ---
        {
            "bar_idx": 45100,
            "headline": f"Aporte institucional maciço de $500M direcionado para produtos à vista de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.94,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M6 Long Aporte Maciço",
        },
        {
            "bar_idx": 47600,
            "headline": "Banco central asiático aprova projeto-piloto de custódia corporativa em blockchain",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.91,
            "reversal_risk": 0.13,
            "halt": False,
            "desc": "M6 Long Piloto Asiático",
        },
        {
            "bar_idx": 50100,
            "headline": f"Rompimento técnico de resistência nos 75k com volume expressivo em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.11,
            "halt": False,
            "desc": "M6 Long Rompimento 75k",
        },
        {
            "bar_idx": 51900,
            "headline": f"Alerta Laya: Divergência de exaustão compradora e sobrecompra local em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.92,
            "halt": False,
            "desc": "M6 Proteção Topo 79k",
        },

        # --- MÊS 7: MAI/2026 (Barras 52.561 a 61.320 / Consolidação e Início de Recuo -3.9%) ---
        {
            "bar_idx": 53500,
            "headline": "Fed sinaliza juros elevados por mais tempo diante de pressões inflacionárias",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.88,
            "reversal_risk": 0.15,
            "halt": False,
            "desc": "M7 Short Macro Fed",
        },
        {
            "bar_idx": 55200,
            "headline": f"Entrada institucional de $250M ameniza volatilidade em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.85,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "M7 Long Alívio",
        },
        {
            "bar_idx": 57400,
            "headline": "Relatório semanal de mineração indica custo de produção marginal estável",
            "impact": "NEUTRAL_NOISE",
            "confidence": 0.40,
            "reversal_risk": 0.05,
            "halt": False,
            "desc": "M7 Ruído Neutro",
        },
        {
            "bar_idx": 59100,
            "headline": "Despejo coordenado de baleias institucionais quebra suporte local",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.90,
            "reversal_risk": 0.20,
            "halt": False,
            "desc": "M7 Short Quebra Suporte",
        },
        {
            "bar_idx": 60500,
            "headline": f"Alerta Laya: Divergência de sobrevenda extrema e exaustão vendedora em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.87,
            "reversal_risk": 0.92,
            "halt": False,
            "desc": "M7 Exaustão Fundo Local",
        },

        # --- MÊS 8: JUN/2026 (Barras 61.321 a 70.080 / Capitulação Severa -15.4%) ---
        {
            "bar_idx": 62200,
            "headline": "Regulador abre processo formal contra principal emissor de stablecoin",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.94,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "M8 Short Pânico Regulatório",
        },
        {
            "bar_idx": 64100,
            "headline": "Liquidações em massa disparam efeito dominó em protocolos de lending DeFi",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.92,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "M8 Short Cascata Liquidações",
        },
        {
            "bar_idx": 65900,
            "headline": "Alerta Crítico: Exploit drena $55M de pool colateral em ponte cross-chain",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.98,
            "reversal_risk": 0.99,
            "halt": True,
            "desc": "M8 Circuit Breaker Exploit (Pausa 6h)",
        },
        {
            "bar_idx": 67800,
            "headline": "Mineradores capitulam e vendem estoques para cobrir custos de operação",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.89,
            "reversal_risk": 0.22,
            "halt": False,
            "desc": "M8 Short Capitulação Minerador",
        },
        {
            "bar_idx": 69400,
            "headline": f"Alerta Laya: Indicador de pânico atinge fundo histórico com absorção passiva em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.91,
            "reversal_risk": 0.94,
            "halt": False,
            "desc": "M8 Reversão Fundo Absoluto",
        },

        # --- MÊS 9: JUL/2026 (Barras 70.081 a 78.840 / Reversão e Retomada +3.4%) ---
        {
            "bar_idx": 71200,
            "headline": f"Consórcio bancário internacional anuncia adoção de custódia corporativa em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.92,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M9 Long Adoção Bancária",
        },
        {
            "bar_idx": 73100,
            "headline": "Inflação nos EUA recua abaixo do esperado e reacende apetite por risco",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.90,
            "reversal_risk": 0.14,
            "halt": False,
            "desc": "M9 Long Macro Desinflação",
        },
        {
            "bar_idx": 75200,
            "headline": "Rompimento técnico de resistência com volume institucional recorde no spot",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.11,
            "halt": False,
            "desc": "M9 Long Rompimento Resistência",
        },
        {
            "bar_idx": 77100,
            "headline": f"Alerta Laya: Resistência psicológica testada com sobrecompra no 4h em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.91,
            "halt": False,
            "desc": "M9 Laya Proteção Topo Julho",
        },
        {
            "bar_idx": 78200,
            "headline": "Realização de lucros de curto prazo gera recuo técnico ordenado",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.85,
            "reversal_risk": 0.20,
            "halt": False,
            "desc": "M9 Short Recuo Ordenado",
        },

        # --- MÊS 10: AGO/2026 (Barras 78.841 a 87.600 / Bull Market +9.3%) ---
        {
            "bar_idx": 79800,
            "headline": f"Aporte Institucional de $420M impulsiona fluxo spot em {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.89,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "M10 Long Catalyst Inicial",
        },
        {
            "bar_idx": 81500,
            "headline": f"Alerta Laya: Divergência de exaustão e alto risco de reversão em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.86,
            "reversal_risk": 0.94,
            "halt": False,
            "desc": "M10 Proteção Reversão Topo",
        },
        {
            "bar_idx": 83400,
            "headline": "Dados macroeconômicos do CPI aceleram temores de aperto monetário",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.18,
            "halt": False,
            "desc": "M10 Short Shock Macro",
        },
        {
            "bar_idx": 85200,
            "headline": f"SEC autoriza novas opções institucionais e ETFs spot de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.96,
            "reversal_risk": 0.08,
            "halt": False,
            "desc": "M10 Long Aprovação Opções SEC",
        },
        {
            "bar_idx": 86900,
            "headline": f"Gigante global anuncia tesouraria estratégica e integração corporativa de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.95,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M10 Long Impulso Corporativo",
        },

        # --- MÊS 11: SET/2026 (Barras 87.601 a 96.360 / Expansão Contínua +12.1%) ---
        {
            "bar_idx": 88800,
            "headline": "Tesouro divulga aperto em regras de compliance e realização em massa",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.89,
            "reversal_risk": 0.25,
            "halt": False,
            "desc": "M11 Short Realização",
        },
        {
            "bar_idx": 90400,
            "headline": f"Entrada Líquida Diária Recorde de $650M nos ETFs Spot de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.11,
            "halt": False,
            "desc": "M11 Long Recorde ETF",
        },
        {
            "bar_idx": 92100,
            "headline": "Fed anuncia corte emergencial de juros e flexibilização quantitativa global",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.94,
            "reversal_risk": 0.14,
            "halt": False,
            "desc": "M11 Long Macro Corte Juros",
        },
        {
            "bar_idx": 93800,
            "headline": "Carteiras de baleias antigas transferem 15.000 moedas para exchanges à vista",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.88,
            "reversal_risk": 0.21,
            "halt": False,
            "desc": "M11 Short Despejo Baleia",
        },
        {
            "bar_idx": 95200,
            "headline": f"Sistema bancário suíço integra custódia nativa e liquidação instantânea de {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.92,
            "reversal_risk": 0.12,
            "halt": False,
            "desc": "M11 Long Integração Suíça",
        },

        # --- MÊS 12: OUT/2026 (Barras 96.361 a 105.120 / Topo Lateral e Distribuição +0.7%) ---
        {
            "bar_idx": 97800,
            "headline": f"Alerta Laya: Divergência de exaustão compradora e sobrevenda institucional em {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.92,
            "halt": False,
            "desc": "M12 Exaustão Topo Mês 12",
        },
        {
            "bar_idx": 99500,
            "headline": f"Alerta Crítico: Descasamento de liquidez em protocolo de derivativos desestabiliza par",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.97,
            "reversal_risk": 0.98,
            "halt": True,
            "desc": "M12 Circuit Breaker Descasamento (Pausa 6h)",
        },
        {
            "bar_idx": 101200,
            "headline": f"Saturação de compras e divergência de momentum no gráfico de 4h para {symbol_str}",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.90,
            "reversal_risk": 0.91,
            "halt": False,
            "desc": "M12 Proteção Saída Topo",
        },
        {
            "bar_idx": 102900,
            "headline": "Vencimento trimestral massivo de contratos perpétuos causa recuo técnico",
            "impact": "BEARISH_SHOCK",
            "confidence": 0.87,
            "reversal_risk": 0.19,
            "halt": False,
            "desc": "M12 Short Vencimento Trimestral",
        },
        {
            "bar_idx": 104500,
            "headline": f"Novos inflows institucionais fecham ciclo anual em máxima aceleração para {symbol_str}",
            "impact": "BULLISH_CATALYST",
            "confidence": 0.93,
            "reversal_risk": 0.10,
            "halt": False,
            "desc": "M12 Conclusão Ciclo 365 Dias",
        },
    ]

    events: List[Tuple[CryptoNewsEvent, str]] = []
    for item in roteiro:
        idx = min(item["bar_idx"], total_bars - 1)
        row = df.iloc[idx]
        ts_event_ns = int(row["open_time"]) * 1_000_000 + 1_000_000
        ev = CryptoNewsEvent(
            ts_event=ts_event_ns,
            ts_init=ts_event_ns,
            headline=item["headline"],
            affected_symbols=symbol_str,
            impact=item["impact"],
            confidence=item["confidence"],
            reversal_risk_score=item["reversal_risk"],
            emergency_halt=item["halt"],
        )
        events.append((ev, item["desc"]))

    return sorted(events, key=lambda x: x[0].ts_init)


def executar_cenario_1y(
    nome_cenario: str,
    df: pd.DataFrame,
    news_items: List[Any],
    modo_stop_take: str,
    stop_loss_pct: float,
    take_profit_pct: float,
    atr_multiplicador_stop: float,
    atr_multiplicador_take: float,
    atr_multiplicador_trailing: float,
    atr_distancia_trailing: float,
    max_stop_loss_pct: float,
    risco_maximo_banca_pct: float,
    reversal_risk_threshold: float,
    reversal_risk_tightening_threshold: float,
    min_take_profit_pct: float = 0.030,
    max_take_profit_pct: float = 0.200,
    breakeven_trigger_pct: float = 0.008,
    breakeven_lock_pct: float = 0.001,
    cb_duracao_pausa_horas: float = 6.0,
    filtrar_vetos_laya: bool = False,
    telemetria_collector: Any = None,
    fracao_banca: float = 0.50,
    confirmar_rompimento_estrutura: bool = False,
    estrutura_candles_lookback: int = 3,
    filtro_anticlimax_atr: bool = False,
    max_afastamento_atr: float = 2.5,
    breakeven_macro_acelerado: bool = False,
    breakeven_macro_trigger_pct: float = 0.005,
    breakeven_macro_lock_pct: float = 0.001,
    filtro_saturacao_topo_fundo: bool = False,
) -> Dict[str, Any]:
    """Executa simulação de 1 ano (105.120 velas M5) no Nautilus Trader 2.0."""
    symbol = "BTCUSDT"
    saldo_inicial_usdt = 1000.0
    alavancagem = 5

    preco_medio = float(df["close"].mean())
    instrument = criar_instrumento_perp(symbol, preco_medio)
    bar_type = BarType.from_str(f"{instrument.id}-5-MINUTE-LAST-EXTERNAL")

    bars: List[Bar] = []
    p_prec = instrument.price_precision
    s_prec = instrument.size_precision
    for _, row in df.iterrows():
        ts_ns = int(row["open_time"]) * 1_000_000
        bars.append(
            Bar(
                bar_type=bar_type,
                open=Price.from_str(f"{row['open']:.{p_prec}f}"),
                high=Price.from_str(f"{row['high']:.{p_prec}f}"),
                low=Price.from_str(f"{row['low']:.{p_prec}f}"),
                close=Price.from_str(f"{row['close']:.{p_prec}f}"),
                volume=Quantity.from_str(f"{row['volume']:.{s_prec}f}"),
                ts_event=ts_ns,
                ts_init=ts_ns,
            )
        )

    custom_events: List[CustomData] = []
    for ev, desc in news_items:
        cd = CustomData(DataType("CryptoNewsEvent"), ev)
        custom_events.append(cd)

    engine_cfg = BacktestEngineConfig(run_analysis=False)
    engine = BacktestEngine(config=engine_cfg)
    venue_binance = Venue("BINANCE")
    engine.add_venue(
        venue=venue_binance,
        oms_type=OmsType.NETTING,
        account_type=AccountType.MARGIN,
        starting_balances=[Money(saldo_inicial_usdt, Currency.from_str("USDT"))],
        base_currency=Currency.from_str("USDT"),
        default_leverage=Decimal(alavancagem),
        fee_model=MakerTakerFeeModel(
            maker_rate=Decimal("0.0002"),
            taker_rate=Decimal("0.0004"),
        ),
    )
    engine.add_instrument(instrument)
    engine.add_data(bars + custom_events)

    strat_cfg = NewsActionConfig(
        instrument_id=str(instrument.id),
        bar_type=str(bar_type),
        alavancagem=alavancagem,
        fracao_banca_por_posicao=fracao_banca,
        min_confidence_entry=0.75,
        min_confidence_exit=0.65,
        reversal_risk_threshold=reversal_risk_threshold,
        reversal_risk_tightening_threshold=reversal_risk_tightening_threshold,
        modo_stop_take=modo_stop_take,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        trailing_trigger_pct=0.015,
        trailing_distance_pct=0.010,
        atr_periodo=14,
        atr_multiplicador_stop=atr_multiplicador_stop,
        atr_multiplicador_take=atr_multiplicador_take,
        atr_multiplicador_trailing=atr_multiplicador_trailing,
        atr_distancia_trailing=atr_distancia_trailing,
        min_stop_loss_pct=0.012,
        max_stop_loss_pct=max_stop_loss_pct,
        risco_maximo_banca_pct=risco_maximo_banca_pct,
        breakeven_trigger_pct=breakeven_trigger_pct,
        breakeven_lock_pct=breakeven_lock_pct,
        min_take_profit_pct=0.030,
        max_take_profit_pct=take_profit_pct,
        cb_duracao_pausa_horas=6.0,
        filtrar_vetos_laya=filtrar_vetos_laya,
        telemetria_collector=telemetria_collector,
        confirmar_rompimento_estrutura=confirmar_rompimento_estrutura,
        estrutura_candles_lookback=estrutura_candles_lookback,
        filtro_anticlimax_atr=filtro_anticlimax_atr,
        max_afastamento_atr=max_afastamento_atr,
        breakeven_macro_acelerado=breakeven_macro_acelerado,
        breakeven_macro_trigger_pct=breakeven_macro_trigger_pct,
        breakeven_macro_lock_pct=breakeven_macro_lock_pct,
        filtro_saturacao_topo_fundo=filtro_saturacao_topo_fundo,
    )
    strategy = NewsActionStrategy(strat_cfg)
    engine.add_strategy(strategy)

    t0 = time.time()
    engine.run()
    elapsed = time.time() - t0

    pos_report = engine.generate_positions_report()
    fills_report = engine.generate_order_fills_report()

    pnl_total = 0.0
    lucros = []
    prejuizos = []
    trades_detalhes = []
    pnl_mensal = {m: 0.0 for m in range(1, 13)}

    start_ts_ms = int(df.iloc[0]["open_time"])
    mes_ms = 30 * 86_400_000

    if not pos_report.empty:
        for idx, row in pos_report.iterrows():
            val = extrair_valor_float(row.get("realized_pnl"))
            ret = float(row.get("realized_return", 0.0)) * 100.0
            pnl_total += val
            if val > 0:
                lucros.append(val)
            else:
                prejuizos.append(val)

            ts_close = row.get("ts_closed")
            ts_close_ms = extrair_timestamp_ms(ts_close)
            m_num = 1
            if ts_close_ms > 0:
                m_num = min(12, max(1, int((ts_close_ms - start_ts_ms) // mes_ms) + 1))
                pnl_mensal[m_num] = pnl_mensal.get(m_num, 0.0) + val

            trades_detalhes.append({
                "trade_num": len(trades_detalhes) + 1,
                "mes": m_num,
                "direcao": str(row.get("entry")),
                "pnl_usdt": val,
                "retorno_trade_pct": ret,
            })

    total_trades = len(trades_detalhes)
    winners = len(lucros)
    win_rate = (winners / total_trades * 100.0) if total_trades > 0 else 0.0
    pf = (sum(lucros) / abs(sum(prejuizos))) if prejuizos and sum(prejuizos) != 0 else (99.0 if lucros else 0.0)
    med_win = (sum(lucros) / len(lucros)) if lucros else 0.0
    med_loss = (abs(sum(prejuizos)) / len(prejuizos)) if prejuizos else 0.0
    maior_perda = min(prejuizos) if prejuizos else 0.0
    maior_ganho = max(lucros) if lucros else 0.0

    pico = saldo_inicial_usdt
    saldo_acum = saldo_inicial_usdt
    max_dd = 0.0
    for m in range(1, 13):
        saldo_acum += pnl_mensal[m]
        if saldo_acum > pico:
            pico = saldo_acum
        dd = (pico - saldo_acum) / pico * 100.0
        if dd > max_dd:
            max_dd = dd

    total_taxas = 0.0
    comm_col = "commissions" if "commissions" in fills_report.columns else ("commission" if "commission" in fills_report.columns else None)
    if not fills_report.empty and comm_col:
        for v in fills_report[comm_col]:
            if isinstance(v, (list, tuple)):
                for it in v:
                    total_taxas += extrair_valor_float(it)
            else:
                total_taxas += extrair_valor_float(v)

    ratio_loss_win = (med_loss / med_win) if med_win > 0 else 0.0

    return {
        "nome": nome_cenario,
        "saldo_inicial": saldo_inicial_usdt,
        "saldo_final": saldo_inicial_usdt + pnl_total,
        "pnl_total": pnl_total,
        "retorno_pct": (pnl_total / saldo_inicial_usdt) * 100.0,
        "total_trades": total_trades,
        "win_rate": win_rate,
        "profit_factor": pf,
        "med_win": med_win,
        "med_loss": med_loss,
        "maior_perda": maior_perda,
        "maior_ganho": maior_ganho,
        "max_dd_pct": max_dd,
        "total_taxas": total_taxas,
        "ratio_loss_win": ratio_loss_win,
        "pnl_mensal": pnl_mensal,
        "trades": trades_detalhes,
        "elapsed": elapsed,
    }


def fmt_usdt(val: float) -> str:
    s = f"${val:+,.2f} USDT"
    return f"{s:>18}"


def fmt_pct(val: float) -> str:
    s = f"{val:+.2f} %"
    return f"{s:>14}"


def main():
    print("\n" + "=" * 130)
    print("🔥 RELATÓRIO OFICIAL DE PROVA DE FOGO: BACKTEST DE 1 ANO (105.120 VELAS / M5) - BITCOIN (BTCUSDT)")
    print("   Comparativo Anual: Baseline Fixo vs Setup Anterior vs Calibrado Sem Veto vs Calibrado + Veto Laya")
    print("   Motor: Nautilus Trader 2.0 (Cython/Rust) | Inteligência Reflexiva: Laya System 1 (ModernBERT)")
    print("=" * 130)

    if not CACHE_FILE_1Y.exists():
        print(f"❌ Erro: Arquivo de cache {CACHE_FILE_1Y} não encontrado.")
        sys.exit(1)

    df = pd.read_csv(CACHE_FILE_1Y)
    print(f"📦 [CACHE ENCONTRADO] {len(df)} velas carregadas do disco para BTCUSDT (1 ano completo / 365 dias).")

    news_items = gerar_cenarios_noticias_1y(df, "BTCUSDT")
    print(f"📰 Injetados {len(news_items)} eventos de notícias triadas pelo Laya ao longo dos 12 meses.")

    telemetry_1y = LayaTradeFeedbackCollector(
        feedback_file=BASE_DIR / "data" / "laya_trade_feedback.jsonl",
        training_file=BASE_DIR / "data" / "laya_training_dataset.jsonl",
        system1_endpoint="http://127.0.0.1:8000",
    )

    cenarios = [
        {
            "nome": "1. Setup Baseline Fixo (Stop 1.5% Fixo, TP 6.0%)",
            "modo_stop_take": "FIXO",
            "stop_loss_pct": 0.015,
            "take_profit_pct": 0.060,
            "atr_multiplicador_stop": 1.5,
            "atr_multiplicador_take": 4.0,
            "atr_multiplicador_trailing": 1.0,
            "atr_distancia_trailing": 1.0,
            "max_stop_loss_pct": 0.015,
            "risco_maximo_banca_pct": 0.015,
            "breakeven_trigger_pct": 0.050,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.99,
            "reversal_risk_tightening_threshold": 0.95,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": False,
            "telemetria": None,
        },
        {
            "nome": "2. Setup Anterior Não-Calibrado (Risco 3.0%, Trailing 3.0x ATR)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,
            "atr_multiplicador_stop": 2.5,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 2.0,
            "atr_distancia_trailing": 3.0,
            "max_stop_loss_pct": 0.030,
            "risco_maximo_banca_pct": 0.030,
            "breakeven_trigger_pct": 0.050,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": False,
            "telemetria": None,
        },
        {
            "nome": "3. Setup Calibrado Sem Veto (Risco 2.5% + BE +0.8% + Trailing 1.8x)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,
            "atr_multiplicador_stop": 1.8,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.8,
            "max_stop_loss_pct": 0.025,
            "risco_maximo_banca_pct": 0.025,
            "breakeven_trigger_pct": 0.008,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": False,
            "telemetria": telemetry_1y,
            "confirmar_rompimento_estrutura": False,
            "filtro_anticlimax_atr": False,
            "breakeven_macro_acelerado": False,
            "filtro_saturacao_topo_fundo": False,
        },
        {
            "nome": "4. Setup Calibrado + Melhorias Técnicas (BOS + Anti-Clímax + BE Macro + Saturação)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,
            "atr_multiplicador_stop": 1.8,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.8,
            "max_stop_loss_pct": 0.025,
            "risco_maximo_banca_pct": 0.025,
            "breakeven_trigger_pct": 0.008,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": False,
            "telemetria": telemetry_1y,
            "confirmar_rompimento_estrutura": True,
            "estrutura_candles_lookback": 3,
            "filtro_anticlimax_atr": True,
            "max_afastamento_atr": 2.5,
            "breakeven_macro_acelerado": True,
            "breakeven_macro_trigger_pct": 0.005,
            "breakeven_macro_lock_pct": 0.001,
            "filtro_saturacao_topo_fundo": True,
        },
        {
            "nome": "5. Setup Calibrado Completo (Melhorias Técnicas + Veto Laya System 1)",
            "modo_stop_take": "ATR_DINAMICO",
            "stop_loss_pct": 0.025,
            "take_profit_pct": 0.200,
            "atr_multiplicador_stop": 1.8,
            "atr_multiplicador_take": 10.0,
            "atr_multiplicador_trailing": 1.5,
            "atr_distancia_trailing": 1.8,
            "max_stop_loss_pct": 0.025,
            "risco_maximo_banca_pct": 0.025,
            "breakeven_trigger_pct": 0.008,
            "breakeven_lock_pct": 0.001,
            "reversal_risk_threshold": 0.85,
            "reversal_risk_tightening_threshold": 0.65,
            "fracao_banca": 0.50,
            "filtrar_vetos_laya": True,
            "telemetria": telemetry_1y,
            "confirmar_rompimento_estrutura": True,
            "estrutura_candles_lookback": 3,
            "filtro_anticlimax_atr": True,
            "max_afastamento_atr": 2.5,
            "breakeven_macro_acelerado": True,
            "breakeven_macro_trigger_pct": 0.005,
            "breakeven_macro_lock_pct": 0.001,
            "filtro_saturacao_topo_fundo": True,
        },
    ]

    resultados = []
    for c in cenarios:
        print(f"\n⏳ Executando simulação de 1 ano para: {c['nome']}...")
        res = executar_cenario_1y(
            nome_cenario=c["nome"],
            df=df,
            news_items=news_items,
            modo_stop_take=c["modo_stop_take"],
            stop_loss_pct=c["stop_loss_pct"],
            take_profit_pct=c["take_profit_pct"],
            atr_multiplicador_stop=c["atr_multiplicador_stop"],
            atr_multiplicador_take=c["atr_multiplicador_take"],
            atr_multiplicador_trailing=c["atr_multiplicador_trailing"],
            atr_distancia_trailing=c["atr_distancia_trailing"],
            max_stop_loss_pct=c["max_stop_loss_pct"],
            risco_maximo_banca_pct=c["risco_maximo_banca_pct"],
            reversal_risk_threshold=c["reversal_risk_threshold"],
            reversal_risk_tightening_threshold=c["reversal_risk_tightening_threshold"],
            breakeven_trigger_pct=c["breakeven_trigger_pct"],
            breakeven_lock_pct=c["breakeven_lock_pct"],
            filtrar_vetos_laya=c.get("filtrar_vetos_laya", False),
            telemetria_collector=c["telemetria"],
            fracao_banca=c.get("fracao_banca", 0.50),
            confirmar_rompimento_estrutura=c.get("confirmar_rompimento_estrutura", False),
            estrutura_candles_lookback=c.get("estrutura_candles_lookback", 3),
            filtro_anticlimax_atr=c.get("filtro_anticlimax_atr", False),
            max_afastamento_atr=c.get("max_afastamento_atr", 2.5),
            breakeven_macro_acelerado=c.get("breakeven_macro_acelerado", False),
            breakeven_macro_trigger_pct=c.get("breakeven_macro_trigger_pct", 0.005),
            breakeven_macro_lock_pct=c.get("breakeven_macro_lock_pct", 0.001),
            filtro_saturacao_topo_fundo=c.get("filtro_saturacao_topo_fundo", False),
        )
        resultados.append(res)
        print(f"   ✓ Concluído em {res['elapsed']:.3f}s | PnL: ${res['pnl_total']:+,.2f} USDT ({res['retorno_pct']:+.2f}%)")

    print("\n" + "=" * 140)
    print("🏆 QUADRO COMPARATIVO CONSOLIDADO: PROVA DE FOGO DE 1 ANO (365 DIAS / 105.120 VELAS M5)")
    print("=" * 140)
    print(f"{'Métrica':<26} | {'1. Baseline Fixo':<16} | {'2. Anterior (3%)':<16} | {'3. Sem Veto':<16} | {'4. C/ Melhorias':<18} | {'5. Melhorias + Laya':<20}")
    print("-" * 140)

    r1, r2, r3, r4, r5 = resultados[0], resultados[1], resultados[2], resultados[3], resultados[4]

    print(f"{'PnL Líquido Total':<26} | {fmt_usdt(r1['pnl_total']):<16} | {fmt_usdt(r2['pnl_total']):<16} | {fmt_usdt(r3['pnl_total']):<16} | {fmt_usdt(r4['pnl_total']):<18} | {fmt_usdt(r5['pnl_total']):<20}")
    print(f"{'Rentabilidade Total (12m)':<26} | {fmt_pct(r1['retorno_pct']):<16} | {fmt_pct(r2['retorno_pct']):<16} | {fmt_pct(r3['retorno_pct']):<16} | {fmt_pct(r4['retorno_pct']):<18} | {fmt_pct(r5['retorno_pct']):<20}")
    print(f"{'Rentabilidade Média Mensal':<26} | {fmt_pct(r1['retorno_pct']/12.0):<16} | {fmt_pct(r2['retorno_pct']/12.0):<16} | {fmt_pct(r3['retorno_pct']/12.0):<16} | {fmt_pct(r4['retorno_pct']/12.0):<18} | {fmt_pct(r5['retorno_pct']/12.0):<20}")
    print(f"{'Taxa de Acerto (Win Rate)':<26} | {r1['win_rate']:>6.1f} %         | {r2['win_rate']:>6.1f} %         | {r3['win_rate']:>6.1f} %         | {r4['win_rate']:>6.1f} %           | {r5['win_rate']:>6.1f} %")
    print(f"{'Profit Factor':<26} | {r1['profit_factor']:>6.2f}           | {r2['profit_factor']:>6.2f}           | {r3['profit_factor']:>6.2f}           | {r4['profit_factor']:>6.2f}             | {r5['profit_factor']:>6.2f}")
    print(f"{'Max Drawdown Histórico':<26} | {r1['max_dd_pct']:>6.2f} %         | {r2['max_dd_pct']:>6.2f} %         | {r3['max_dd_pct']:>6.2f} %         | {r4['max_dd_pct']:>6.2f} %           | {r5['max_dd_pct']:>6.2f} %")
    print(f"{'Média Ganho por Trade':<26} | {fmt_usdt(r1['med_win']):<16} | {fmt_usdt(r2['med_win']):<16} | {fmt_usdt(r3['med_win']):<16} | {fmt_usdt(r4['med_win']):<18} | {fmt_usdt(r5['med_win']):<20}")
    print(f"{'Média Perda por Trade':<26} | {fmt_usdt(-r1['med_loss']):<16} | {fmt_usdt(-r2['med_loss']):<16} | {fmt_usdt(-r3['med_loss']):<16} | {fmt_usdt(-r4['med_loss']):<18} | {fmt_usdt(-r5['med_loss']):<20}")
    print(f"{'Assimetria (Loss / Win)':<26} | 1 Loss={r1['ratio_loss_win']:.2f} W    | 1 Loss={r2['ratio_loss_win']:.2f} W    | 1 Loss={r3['ratio_loss_win']:.2f} W    | 1 Loss={r4['ratio_loss_win']:.2f} W      | 1 Loss={r5['ratio_loss_win']:.2f} W")
    print(f"{'Maior Perda em 1 Trade':<26} | {fmt_usdt(r1['maior_perda']):<16} | {fmt_usdt(r2['maior_perda']):<16} | {fmt_usdt(r3['maior_perda']):<16} | {fmt_usdt(r4['maior_perda']):<18} | {fmt_usdt(r5['maior_perda']):<20}")
    print(f"{'Maior Ganho em 1 Trade':<26} | {fmt_usdt(r1['maior_ganho']):<16} | {fmt_usdt(r2['maior_ganho']):<16} | {fmt_usdt(r3['maior_ganho']):<16} | {fmt_usdt(r4['maior_ganho']):<18} | {fmt_usdt(r5['maior_ganho']):<20}")
    print(f"{'Total de Operações':<26} | {r1['total_trades']:>2d} trades       | {r2['total_trades']:>2d} trades       | {r3['total_trades']:>2d} trades       | {r4['total_trades']:>2d} trades         | {r5['total_trades']:>2d} trades")
    print(f"{'Total de Taxas Binance':<26} | ${r1['total_taxas']:>6.2f} USDT    | ${r2['total_taxas']:>6.2f} USDT    | ${r3['total_taxas']:>6.2f} USDT    | ${r4['total_taxas']:>6.2f} USDT       | ${r5['total_taxas']:>6.2f} USDT")
    print("=" * 140)

    # EVOLUÇÃO TEMPORAL MÊS A MÊS (12 MESES COMPLETOS)
    nomes_meses = [
        "Mês 1 (Nov/2025 - Crash -21%)",
        "Mês 2 (Dez/2025 - Chop 0%)",
        "Mês 3 (Jan/2026 - Rebound +2%)",
        "Mês 4 (Fev/2026 - Crash -24%)",
        "Mês 5 (Mar/2026 - Acúmulo +3%)",
        "Mês 6 (Abr/2026 - Rally +11%)",
        "Mês 7 (Mai/2026 - Chop -4%)",
        "Mês 8 (Jun/2026 - Bear -15%)",
        "Mês 9 (Jul/2026 - Reversão +3%)",
        "Mês 10 (Ago/2026 - Bull +9%)",
        "Mês 11 (Set/2026 - Expansão +12%)",
        "Mês 12 (Out/2026 - Topo +1%)",
    ]

    print("\n📅 EVOLUÇÃO TEMPORAL MÊS A MÊS (12 MESES COMPLETOS):")
    print("-" * 140)
    print(f"{'Mês / Regime':<32} | {'1. Baseline Fixo':<16} | {'2. Anterior (3%)':<16} | {'3. Sem Veto':<16} | {'4. C/ Melhorias':<18} | {'5. Melhorias + Laya':<20}")
    print("-" * 140)
    for m_idx in range(1, 13):
        m_nome = nomes_meses[m_idx - 1]
        v1 = r1["pnl_mensal"].get(m_idx, 0.0)
        v2 = r2["pnl_mensal"].get(m_idx, 0.0)
        v3 = r3["pnl_mensal"].get(m_idx, 0.0)
        v4 = r4["pnl_mensal"].get(m_idx, 0.0)
        v5 = r5["pnl_mensal"].get(m_idx, 0.0)
        print(f"{m_nome:<32} | {fmt_usdt(v1):<16} | {fmt_usdt(v2):<16} | {fmt_usdt(v3):<16} | {fmt_usdt(v4):<18} | {fmt_usdt(v5):<20}")
    print("=" * 140)

    # DETALHAMENTO DAS OPERAÇÕES DO SETUP COM MELHORIAS E COM LAYA
    print("\n🔍 OPERAÇÕES EXECUTADAS NO SETUP CALIBRADO + MELHORIAS TÉCNICAS (SEM LAYA):")
    print("-" * 90)
    print(f"{'Trade':<8} | {'Mês':<6} | {'Direção':<8} | {'PnL Líquido (USDT)':<20} | {'Retorno (%)':<15}")
    print("-" * 90)
    for t in r4["trades"]:
        d_str = "BUY" if "BUY" in t["direcao"] else "SELL"
        print(f"#{t['trade_num']:<6} | M{t['mes']:<4} | {d_str:<8} | ${t['pnl_usdt']:>+8.2f} USDT        | {t['retorno_trade_pct']:>+6.2f} %")
    print("-" * 90)

    print("\n🔍 OPERAÇÕES EXECUTADAS NO SETUP CALIBRADO COMPLETO (MELHORIAS + VETO LAYA):")
    print("-" * 90)
    print(f"{'Trade':<8} | {'Mês':<6} | {'Direção':<8} | {'PnL Líquido (USDT)':<20} | {'Retorno (%)':<15}")
    print("-" * 90)
    for t in r5["trades"]:
        d_str = "BUY" if "BUY" in t["direcao"] else "SELL"
        print(f"#{t['trade_num']:<6} | M{t['mes']:<4} | {d_str:<8} | ${t['pnl_usdt']:>+8.2f} USDT        | {t['retorno_trade_pct']:>+6.2f} %")
    print("-" * 90)

    # DIAGNÓSTICO DOS MESES NEGATIVOS E PROPOSTAS
    print("\n" + "=" * 140)
    print("🔬 DIAGNÓSTICO DOS MESES NEGATIVOS E IMPACTO DAS MELHORIAS IMPLEMENTADAS")
    print("=" * 140)
    
    meses_neg_r1 = [m for m in range(1, 13) if r1["pnl_mensal"].get(m, 0.0) < -0.01]
    meses_neg_r2 = [m for m in range(1, 13) if r2["pnl_mensal"].get(m, 0.0) < -0.01]
    meses_neg_r3 = [m for m in range(1, 13) if r3["pnl_mensal"].get(m, 0.0) < -0.01]
    meses_neg_r4 = [m for m in range(1, 13) if r4["pnl_mensal"].get(m, 0.0) < -0.01]
    meses_neg_r5 = [m for m in range(1, 13) if r5["pnl_mensal"].get(m, 0.0) < -0.01]

    print(f"• Meses Negativos no Baseline Fixo:                  {len(meses_neg_r1)} meses ({[nomes_meses[m-1].split('(')[0].strip() for m in meses_neg_r1]})")
    print(f"• Meses Negativos no Setup Anterior (3%):            {len(meses_neg_r2)} meses ({[nomes_meses[m-1].split('(')[0].strip() for m in meses_neg_r2]})")
    print(f"• Meses Negativos no Calibrado Sem Veto:             {len(meses_neg_r3)} meses ({[nomes_meses[m-1].split('(')[0].strip() for m in meses_neg_r3]})")
    print(f"• Meses Negativos no Calibrado + Novas Melhorias:    {len(meses_neg_r4)} meses ({[nomes_meses[m-1].split('(')[0].strip() for m in meses_neg_r4]})")
    print(f"• Meses Negativos no Calibrado Completo + Laya Veto: {len(meses_neg_r5)} meses ({[nomes_meses[m-1].split('(')[0].strip() for m in meses_neg_r5]})")
    print("=" * 140 + "\n")


if __name__ == "__main__":
    main()
