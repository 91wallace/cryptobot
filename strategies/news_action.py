"""Estratégia 'News Action' para Criptoativos com Laya System 1 e Nautilus Trader.

Recursos:
  - Operação Ativa orientada a Choques de Notícias (BUY em Bullish Catalyst, SELL em Bearish Shock)
  - Proteção de Reversão no Positivo: Encerra imediatamente a mercado se o trade estiver no lucro
    e o Laya sinalizar alto risco de exaustão ou reversão iminente
  - Circuit Breaker de Emergência: Liquidação preventiva e suspensão em hacks/exploits catastróficos
  - Suporte nativo a Majors (BTC, ETH) e até 6 pares de alta volatilidade (SOL, DOGE, PEPE, WIF, SUI, NEAR)
  - Dual Mode: Funciona nativamente no Nautilus Trader (event-driven) e no motor BaseStrategy do bot
"""
from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Dict, List, Optional, NamedTuple
import pandas as pd
import numpy as np


class SimpleBar(NamedTuple):
    open: float
    high: float
    low: float
    close: float

# Interface Base do CryptoBot
from strategies.base import BaseStrategy, Direcao, Sinal, StrategyRegistry
from core.news_collector import NewsSignal, TARGET_SYMBOLS_MAP

# Telemetria e Retroalimentação Contínua do Laya System 1
try:
    from core.laya_telemetry import default_telemetry_collector, LayaTradeFeedbackCollector
except ImportError:
    try:
        from laya_telemetry import default_telemetry_collector, LayaTradeFeedbackCollector
    except ImportError:
        default_telemetry_collector = None
        LayaTradeFeedbackCollector = None

log = logging.getLogger("news_action")

# Tentativa de import do ecossistema Nautilus Trader (compatível com v1.x e v2.x)
try:
    try:
        # Nautilus 2.0+
        from nautilus_trader.config import StrategyConfig
        from nautilus_trader.model import (
            Bar, BarType, CustomData, OrderSide, TimeInForce,
            InstrumentId, MarketOrder, OrderFilled
        )
        from nautilus_trader.trading import Strategy
    except ImportError:
        # Nautilus 1.x
        from nautilus_trader.config import StrategyConfig
        from nautilus_trader.model.data import Bar, BarType, CustomData
        from nautilus_trader.model.enums import OrderSide, TimeInForce
        from nautilus_trader.model.identifiers import InstrumentId
        from nautilus_trader.model.orders import MarketOrder
        from nautilus_trader.model.events import OrderFilled
        from nautilus_trader.trading.strategy import Strategy
    NAUTILUS_AVAILABLE = True
except ImportError:
    class Strategy:  # type: ignore
        def __init__(self, config: Any) -> None:
            self.config = config
            import logging
            self.log = logging.getLogger("strategy")
    class StrategyConfig:  # type: ignore
        def __init__(self, **kwargs: Any) -> None:
            for k, v in kwargs.items():
                setattr(self, k, v)
    class CustomData:  # type: ignore
        def __init__(self, ts_event: int = 0, ts_init: int = 0) -> None:
            self.ts_event = ts_event
            self.ts_init = ts_init
    NAUTILUS_AVAILABLE = False


# ============================================================================== #
# 1. Evento Customizado de Notícia para o Nautilus Trader
# ============================================================================== #
try:
    from nautilus_trader.model.custom import customdataclass
    from nautilus_trader.model import register_custom_data_class

    @customdataclass()
    class CryptoNewsEvent:
        """Evento assíncrono de notícia cripto triada pelo Laya para o Nautilus Trader."""
        headline: str = ""
        affected_symbols: str = ""
        impact: str = ""
        confidence: float = 0.0
        reversal_risk_score: float = 0.0
        emergency_halt: bool = False

    try:
        register_custom_data_class(CryptoNewsEvent)
    except Exception:
        pass

except Exception:
    class CryptoNewsEvent(CustomData):
        """Evento assíncrono de notícia cripto triada pelo Laya para o Nautilus Trader (v1 / Fallback)."""

        def __init__(
            self,
            ts_event: int = 0,
            ts_init: int = 0,
            headline: str = "",
            affected_symbols: Any = "",
            impact: str = "",
            confidence: float = 0.0,
            reversal_risk_score: float = 0.0,
            emergency_halt: bool = False,
        ) -> None:
            super().__init__(ts_event=ts_event, ts_init=ts_init)
            self.headline = headline
            self.affected_symbols = affected_symbols
            self.impact = impact
            self.confidence = confidence
            self.reversal_risk_score = reversal_risk_score
            self.emergency_halt = emergency_halt


# ============================================================================== #
# 2. Configuração da Estratégia Nautilus
# ============================================================================== #
class NewsActionConfig(StrategyConfig):
    """Configuração da estratégia News Action para o Nautilus Trader."""

    def __init__(
        self,
        instrument_id: str = "BTCUSDT-PERP.BINANCE",
        bar_type: str = "BTCUSDT-PERP.BINANCE-5-MINUTE-LAST-EXTERNAL",
        alavancagem: int = 5,
        fracao_banca_por_posicao: float = 0.333,
        min_confidence_entry: float = 0.75,
        min_confidence_exit: float = 0.65,
        reversal_risk_threshold: float = 0.85,
        reversal_risk_tightening_threshold: float = 0.65,
        stop_loss_pct: float = 0.025,
        take_profit_pct: float = 0.060,
        trailing_trigger_pct: float = 0.015,
        trailing_distance_pct: float = 0.010,
        cb_duracao_pausa_horas: float = 6.0,
        simulated_latency_ms: int = 150,
        # Parâmetros de Stop & Take Dinâmicos por ATR (Calibrados para Carregar Runners)
        modo_stop_take: str = "ATR_DINAMICO",
        atr_periodo: int = 14,
        atr_multiplicador_stop: float = 1.8,   # Stop técnico ajustado para não deixar falso rompimento machucar
        atr_multiplicador_take: float = 10.0,
        atr_multiplicador_trailing: float = 1.5,
        atr_distancia_trailing: float = 1.8,   # Devolve menos lucro no recuo (trava mais no topo)
        min_stop_loss_pct: float = 0.012,
        max_stop_loss_pct: float = 0.025,
        risco_maximo_banca_pct: float = 0.025, # Risco 2.5% da banca equilibrado
        breakeven_trigger_pct: float = 0.008,  # Puxa Stop para 0 a 0 ao atingir +0.8% de lucro
        breakeven_lock_pct: float = 0.001,     # Garante +0.1% para cobrir taxas de corretagem
        min_take_profit_pct: float = 0.040,
        max_take_profit_pct: float = 0.200,
        filtrar_vetos_laya: bool = True,       # Consulta Graveyard do System 1 para vetar falsos rompimentos conhecidos
        telemetria_collector: Any = None,
        # Propostas de Melhoria Institucional (BOS, Anti-Clímax, Breakeven Macro e Saturação)
        confirmar_rompimento_estrutura: bool = False,
        estrutura_candles_lookback: int = 3,
        filtro_anticlimax_atr: bool = False,
        max_afastamento_atr: float = 2.5,
        breakeven_macro_acelerado: bool = False,
        breakeven_macro_trigger_pct: float = 0.005,
        breakeven_macro_lock_pct: float = 0.001,
        filtro_saturacao_topo_fundo: bool = False,
        **kwargs: Any,
    ) -> None:
        try:
            super().__init__(**kwargs)
        except TypeError:
            try:
                super().__init__()
            except Exception:
                pass
        self.filtrar_vetos_laya = filtrar_vetos_laya
        self.telemetria_collector = telemetria_collector
        self.breakeven_trigger_pct = breakeven_trigger_pct
        self.breakeven_lock_pct = breakeven_lock_pct
        self.confirmar_rompimento_estrutura = confirmar_rompimento_estrutura
        self.estrutura_candles_lookback = estrutura_candles_lookback
        self.filtro_anticlimax_atr = filtro_anticlimax_atr
        self.max_afastamento_atr = max_afastamento_atr
        self.breakeven_macro_acelerado = breakeven_macro_acelerado
        self.breakeven_macro_trigger_pct = breakeven_macro_trigger_pct
        self.breakeven_macro_lock_pct = breakeven_macro_lock_pct
        self.filtro_saturacao_topo_fundo = filtro_saturacao_topo_fundo
        self.instrument_id = instrument_id
        self.bar_type = bar_type
        self.alavancagem = alavancagem
        self.fracao_banca_por_posicao = fracao_banca_por_posicao
        self.min_confidence_entry = min_confidence_entry
        self.min_confidence_exit = min_confidence_exit
        self.reversal_risk_threshold = reversal_risk_threshold
        self.reversal_risk_tightening_threshold = reversal_risk_tightening_threshold
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.trailing_trigger_pct = trailing_trigger_pct
        self.trailing_distance_pct = trailing_distance_pct
        self.cb_duracao_pausa_horas = cb_duracao_pausa_horas
        self.simulated_latency_ms = simulated_latency_ms
        self.modo_stop_take = modo_stop_take
        self.atr_periodo = atr_periodo
        self.atr_multiplicador_stop = atr_multiplicador_stop
        self.atr_multiplicador_take = atr_multiplicador_take
        self.atr_multiplicador_trailing = atr_multiplicador_trailing
        self.atr_distancia_trailing = atr_distancia_trailing
        self.min_stop_loss_pct = min_stop_loss_pct
        self.max_stop_loss_pct = max_stop_loss_pct
        self.risco_maximo_banca_pct = risco_maximo_banca_pct
        self.min_take_profit_pct = min_take_profit_pct
        self.max_take_profit_pct = max_take_profit_pct


# ============================================================================== #
# 3. Estratégia Institucional Nautilus Trader
# ============================================================================== #
class NewsActionStrategy(Strategy):
    """Estratégia 'News Action' executada nativamente pelo motor de eventos do Nautilus."""

    strategy_id: str = "STRAT_NEWS_ACTION_V1"
    strategy_name: str = "news_action"

    def __init__(self, config: NewsActionConfig) -> None:
        super().__init__(config)
        self.cfg = config
        self.instrument: Optional[Any] = None
        if NAUTILUS_AVAILABLE:
            self.bar_type = BarType.from_str(config.bar_type)

        # Indicador de Volatilidade ATR
        self.atr: Optional[Any] = None
        if NAUTILUS_AVAILABLE:
            try:
                from nautilus_trader.indicators import AverageTrueRange
                self.atr = AverageTrueRange(config.atr_periodo)
            except Exception:
                self.atr = None

        # Estado da Posição Ativa
        self.posicao_ativa: Optional[str] = None  # "COMPRA" | "VENDA" | None
        self.preco_entrada: float = 0.0
        self.quantidade_posicao: Decimal = Decimal("0")
        self.max_preco_atingido: float = 0.0
        self.min_preco_atingido: float = 0.0
        self.trailing_ativo: bool = False
        self.stop_loss_atual: float = 0.0

        # Níveis de Stop/Take Dinâmicos por ATR (calculados na entrada de cada trade)
        self.stop_loss_pct_atual: float = config.stop_loss_pct
        self.take_profit_pct_atual: float = config.take_profit_pct
        self.trailing_trigger_pct_atual: float = config.trailing_trigger_pct
        self.trailing_distance_pct_atual: float = config.trailing_distance_pct

        # Circuit Breaker e Suspensão
        self.suspenso_ate_ts: float = 0.0
        self.ultimo_sinal_noticia: Optional[CryptoNewsEvent] = None
        self.noticia_gatilho_ativa: Optional[CryptoNewsEvent] = None
        self.trade_id_ativo: Optional[str] = None

        # Telemetria e Retroalimentação Contínua de Aprendizado Laya
        self.telemetria = getattr(config, "telemetria_collector", None) or default_telemetry_collector

        # Rastreamento de Saídas e Diagnóstico
        self.exit_counts: Dict[str, int] = {
            "REVERSAL_RISK_PROFIT_PROTECTION": 0,
            "TRAILING_STOP": 0,
            "TAKE_PROFIT": 0,
            "STOP_LOSS": 0,
            "EMERGENCY_HALT": 0,
        }

        # Histórico de Velas para Filtros Institucionais (BOS, Saturação, Anti-Clímax)
        self.recent_bars: deque[SimpleBar] = deque(maxlen=60)
        self.breakeven_trigger_ativo: float = getattr(config, "breakeven_trigger_pct", 0.008)
        self.breakeven_lock_ativo: float = getattr(config, "breakeven_lock_pct", 0.001)

    def on_start(self) -> None:
        """Inicializa subscriptions do instrumento e dados no Nautilus."""
        if not NAUTILUS_AVAILABLE:
            return
        self.instrument = self.cache.instrument(InstrumentId.from_str(str(self.config.instrument_id)))
        if not self.instrument:
            self.log.error(f"Instrumento não encontrado: {self.config.instrument_id}")
            return

        self.subscribe_bars(self.bar_type)
        try:
            from nautilus_trader.model import DataType
            self.subscribe_data(DataType("CryptoNewsEvent"))
        except Exception:
            pass
        self.log.info(f"🚀 Estratégia 'News Action' iniciada com sucesso para {self.instrument.id}")

    def on_data(self, data: Any) -> None:
        """Recebe eventos de dados customizados no Nautilus 2.0."""
        if hasattr(data, "data"):
            self.on_custom_data(data.data)
        else:
            self.on_custom_data(data)

    def on_custom_data(self, data: Any) -> None:
        """Processa eventos de notícias geradas pelo Laya em tempo real ou histórico."""
        if not isinstance(data, CryptoNewsEvent):
            return

        ts_segundos = data.ts_init / 1_000_000_000.0 if hasattr(data, "ts_init") else 0.0
        self.ultimo_sinal_noticia = data

        # 1. CIRCUIT BREAKER DE EMERGÊNCIA (Hack / Exploit / Colapso Sistêmico)
        if data.emergency_halt:
            self.log.warning(
                f"🚨 [CIRCUIT BREAKER DE EMERGÊNCIA ATIVADO] '{data.headline[:65]}...' "
                f"Liquidando posições e suspendendo entradas por {self.cfg.cb_duracao_pausa_horas}h!"
            )
            self._fechar_posicao_a_mercado("EMERGENCY_HALT")
            self.suspenso_ate_ts = ts_segundos + (self.cfg.cb_duracao_pausa_horas * 3600.0)
            return

        # 2. PROTEÇÃO DE REVERSÃO NO POSITIVO
        # Requisito: fechar a ordem se estiver no positivo e tiver alto risco de reversão
        if self.posicao_ativa is not None:
            self._verificar_protecao_reversao_positivo(data)

    def on_bar(self, bar: Any) -> None:
        """Gerencia condução de trailing stop e novas entradas em cada vela."""
        # Alimenta o indicador ATR a cada nova vela
        if self.atr is not None:
            self.atr.handle_bar(bar)

        preco_close = float(bar.close)
        preco_high = float(bar.high)
        preco_low = float(bar.low)
        preco_open = float(bar.open) if hasattr(bar, "open") else preco_close
        self.recent_bars.append(SimpleBar(preco_open, preco_high, preco_low, preco_close))
        ts_segundos = bar.ts_init / 1_000_000_000.0 if hasattr(bar, "ts_init") else 0.0

        # 1. Se estiver posicionado, gerencia risco e trailing
        if self.posicao_ativa is not None:
            if self.telemetria and self.trade_id_ativo:
                self.telemetria.update_trade_price(self.trade_id_ativo, preco_high, preco_low, preco_close)
            self._gerenciar_saida_posicao(preco_high, preco_low, preco_close)
            return

        # 2. Se suspenso pelo Circuit Breaker, aguarda tempo expirar
        if ts_segundos < self.suspenso_ate_ts:
            return

        # 3. Se houver sinal de notícia recente não consumido, avalia entrada
        if self.ultimo_sinal_noticia is not None:
            self._avaliar_disparo_noticia(preco_close, ts_segundos)

    def _verificar_protecao_reversao_positivo(self, news: CryptoNewsEvent) -> None:
        """Gatilho de Exaustão Neural com Laya: Aperta Trailing Stop ou fecha imediatamente no positivo."""
        if self.posicao_ativa is None or self.preco_entrada <= 0:
            return

        # Obtém o preço atual de mercado mais recente
        ultimo_preco = self.max_preco_atingido if self.posicao_ativa == "COMPRA" else self.min_preco_atingido
        if ultimo_preco <= 0:
            return

        # Calcula o PnL percentual não realizado atual
        if self.posicao_ativa == "COMPRA":
            pnl_pct = (ultimo_preco - self.preco_entrada) / self.preco_entrada
            reversao_oposta = news.impact == "BEARISH_SHOCK"
        else:
            pnl_pct = (self.preco_entrada - ultimo_preco) / self.preco_entrada
            reversao_oposta = news.impact == "BULLISH_CATALYST"

        # Só atua se a posição estiver no positivo (lucro mínimo > 0.3%)
        if pnl_pct <= 0.003:
            return

        # NÍVEL 2: EXAUSTÃO CRÍTICA / REVERSÃO IMINENTE (Fechamento Imediato no Lucro)
        risco_critico = news.reversal_risk_score >= self.cfg.reversal_risk_threshold
        reversao_forte = reversao_oposta and (news.confidence >= self.cfg.min_confidence_exit)

        if risco_critico or reversao_forte:
            if self.telemetria and self.trade_id_ativo:
                self.telemetria.record_exhaustion_alert(self.trade_id_ativo, stage=2, reversal_risk_score=news.reversal_risk_score)
            self.log.info(
                f"🛡️ [GATILHO DE EXAUSTÃO NEURAL LAYA - FECHAMENTO IMEDIATO] Lucro de {pnl_pct*100:.2f}% travado a mercado! "
                f"Motivo: Laya Risco Reversão={news.reversal_risk_score:.2f} | Notícia: '{news.headline[:50]}...'"
            )
            self._fechar_posicao_a_mercado("REVERSAL_RISK_PROFIT_PROTECTION")
            return

        # NÍVEL 1: EXAUSTÃO MODERADA / ALERTA DE TOPO (Neural Trailing Tightening)
        # Se risco entre 0.65 e limiar crítico, aperta o Trailing Stop para colar no topo (40% da distância original)
        if news.reversal_risk_score >= self.cfg.reversal_risk_tightening_threshold or reversao_oposta:
            if self.telemetria and self.trade_id_ativo:
                self.telemetria.record_exhaustion_alert(self.trade_id_ativo, stage=1, reversal_risk_score=news.reversal_risk_score)
            distancia_apertada = self.trailing_distance_pct_atual * 0.40
            if self.posicao_ativa == "COMPRA":
                novo_stop = self.max_preco_atingido * (1.0 - distancia_apertada)
                self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)
            else:
                novo_stop = self.min_preco_atingido * (1.0 + distancia_apertada)
                self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)
            self.trailing_ativo = True
            self.log.info(
                f"🧠 [GATILHO DE EXAUSTÃO NEURAL LAYA - APERTO DE TRAILING] "
                f"Trailing stop colado no topo (distância reduzida para {distancia_apertada*100:.2f}%)! "
                f"Motivo: Laya Alerta Reversão={news.reversal_risk_score:.2f} | Notícia: '{news.headline[:50]}...'"
            )

    def _avaliar_disparo_noticia(self, preco_atual: float, ts_segundos: float) -> None:
        """Executa entrada a mercado conforme sinal de impacto da notícia."""
        news = self.ultimo_sinal_noticia
        if not news or news.impact == "NEUTRAL_NOISE":
            return

        # 1. Filtro de Segurança Anti-Entrada Impulsiva
        # Notícias de Circuit Breaker (Halt) ou Exaustão Extrema (>= 0.85) NUNCA abrem posição a mercado
        if news.emergency_halt or news.reversal_risk_score >= self.cfg.reversal_risk_threshold:
            self.ultimo_sinal_noticia = None
            return

        # 2. Filtro de Veto Laya System 1 (Consulta ao Graveyard Anti-Erro)
        if getattr(self.cfg, "filtrar_vetos_laya", True) and self.telemetria is not None:
            if hasattr(self.telemetria, "is_action_vetoed"):
                vetoed, reason = self.telemetria.is_action_vetoed(news.headline)
                if vetoed:
                    self.log.info(
                        f"🛡️ [LAYA VETO ANTI-ERRO] Entrada vetada pelo Graveyard: '{news.headline[:45]}...' | Motivo: {reason}"
                    )
                    self.ultimo_sinal_noticia = None
                    return

        # Verifica confiança mínima do Laya
        if news.confidence < self.cfg.min_confidence_entry:
            return

        # Verifica se o símbolo atual é um dos afetados pela notícia
        simbolo_inst = str(self.config.instrument_id).split("-")[0].replace("USDT", "").replace("/USDT", "")
        symbols_str = news.affected_symbols if isinstance(news.affected_symbols, str) else ",".join(news.affected_symbols)
        afeta_este_par = (simbolo_inst in symbols_str) or ("BTC" in symbols_str)
        if not afeta_este_par:
            return

        # 3. Filtro de Saturação de Topo / Fundo (Evita comprar topo de 50 barras ou vender fundo de 50 barras)
        if getattr(self.cfg, "filtro_saturacao_topo_fundo", False) and len(self.recent_bars) >= 20:
            highest_n = max(b.high for b in self.recent_bars)
            lowest_n = min(b.low for b in self.recent_bars)
            if news.impact == "BULLISH_CATALYST" and preco_atual >= highest_n * 0.998 and news.confidence < 0.95:
                self.log.info(
                    f"🛡️ [FILTRO SATURAÇÃO TOPO] Compra bloqueada: Preço no topo extremo ({preco_atual:.2f} ~= {highest_n:.2f}) sem convicção máxima (conf={news.confidence:.2f} < 0.95)."
                )
                self.ultimo_sinal_noticia = None
                return
            elif news.impact == "BEARISH_SHOCK" and preco_atual <= lowest_n * 1.002 and news.confidence < 0.95:
                self.log.info(
                    f"🛡️ [FILTRO SATURAÇÃO FUNDO] Venda bloqueada: Preço no fundo extremo ({preco_atual:.2f} ~= {lowest_n:.2f}) sem convicção máxima (conf={news.confidence:.2f} < 0.95)."
                )
                self.ultimo_sinal_noticia = None
                return

        # 4. Trava Anti-Clímax de ATR (Preço excessivamente esticado da média móvel rápida)
        if (
            getattr(self.cfg, "filtro_anticlimax_atr", False)
            and len(self.recent_bars) >= 20
            and self.atr is not None
            and self.atr.initialized
            and self.atr.value > 0
        ):
            media_20 = sum(b.close for b in list(self.recent_bars)[-20:]) / 20.0
            dist_media = abs(preco_atual - media_20)
            limite_dist = float(self.atr.value) * getattr(self.cfg, "max_afastamento_atr", 2.5)
            if news.impact == "BULLISH_CATALYST" and (preco_atual - media_20) > limite_dist:
                self.log.info(
                    f"🛡️ [FILTRO ANTI-CLÍMAX ATR] Compra bloqueada: Preço esticado +{dist_media:.2f} (> {limite_dist:.2f}) acima da média 20. Risco de topo parabólico."
                )
                self.ultimo_sinal_noticia = None
                return
            elif news.impact == "BEARISH_SHOCK" and (media_20 - preco_atual) > limite_dist:
                self.log.info(
                    f"🛡️ [FILTRO ANTI-CLÍMAX ATR] Venda bloqueada: Preço esticado -{dist_media:.2f} (> {limite_dist:.2f}) abaixo da média 20. Risco de capitulação exausta."
                )
                self.ultimo_sinal_noticia = None
                return

        # 5. Confirmação de Rompimento de Estrutura (BOS / Anti-Chop)
        lookback_bos = getattr(self.cfg, "estrutura_candles_lookback", 3)
        if getattr(self.cfg, "confirmar_rompimento_estrutura", False) and len(self.recent_bars) >= lookback_bos:
            ultimas_velas = list(self.recent_bars)[-lookback_bos:]
            ultima_vela = ultimas_velas[-1]
            if news.impact == "BULLISH_CATALYST":
                max_anterior = max(b.high for b in ultimas_velas[:-1]) if len(ultimas_velas) > 1 else ultimas_velas[0].high
                if preco_atual < max_anterior and ultima_vela.close < ultima_vela.open:
                    self.log.info(
                        f"🛡️ [FILTRO ESTRUTURA BOS] Compra bloqueada: Vela recente negativa ({ultima_vela.close:.2f} < {ultima_vela.open:.2f}) sem rompimento de swing high ({max_anterior:.2f})."
                    )
                    self.ultimo_sinal_noticia = None
                    return
            elif news.impact == "BEARISH_SHOCK":
                min_anterior = min(b.low for b in ultimas_velas[:-1]) if len(ultimas_velas) > 1 else ultimas_velas[0].low
                if preco_atual > min_anterior and ultima_vela.close > ultima_vela.open:
                    self.log.info(
                        f"🛡️ [FILTRO ESTRUTURA BOS] Venda bloqueada: Vela recente positiva ({ultima_vela.close:.2f} > {ultima_vela.open:.2f}) sem rompimento de swing low ({min_anterior:.2f})."
                    )
                    self.ultimo_sinal_noticia = None
                    return

        # Disparo Direcional
        if news.impact == "BULLISH_CATALYST":
            self.noticia_gatilho_ativa = news
            self._executar_ordem_mercado("COMPRA", preco_atual)
            self.ultimo_sinal_noticia = None
        elif news.impact == "BEARISH_SHOCK":
            self.noticia_gatilho_ativa = news
            self._executar_ordem_mercado("VENDA", preco_atual)
            self.ultimo_sinal_noticia = None

    def _executar_ordem_mercado(self, direcao: str, preco_atual: float) -> None:
        """Dispara ordem a mercado de entrada com sizing de risco limitado a no máximo 3% da banca."""
        if not self.instrument or not NAUTILUS_AVAILABLE:
            return

        try:
            saldo_conta = float(self.portfolio.account(self.instrument.venue).balance_total(self.instrument.quote_currency).as_double())
        except Exception:
            saldo_conta = 1000.0

        # 1. Stop Loss & Take Profit: Fixo vs ATR Dinâmico
        if (
            self.cfg.modo_stop_take == "ATR_DINAMICO"
            and self.atr is not None
            and self.atr.initialized
            and self.atr.value > 0
        ):
            atr_pct = float(self.atr.value) / preco_atual
            stop_pct = max(
                self.cfg.min_stop_loss_pct,
                min(self.cfg.max_stop_loss_pct, atr_pct * self.cfg.atr_multiplicador_stop)
            )
            take_pct = max(
                self.cfg.min_take_profit_pct,
                min(self.cfg.max_take_profit_pct, atr_pct * self.cfg.atr_multiplicador_take)
            )
            trailing_trig = max(0.010, atr_pct * self.cfg.atr_multiplicador_trailing)
            trailing_dist = max(0.005, atr_pct * self.cfg.atr_distancia_trailing)
        else:
            stop_pct = self.cfg.stop_loss_pct
            take_pct = self.cfg.take_profit_pct
            trailing_trig = self.cfg.trailing_trigger_pct
            trailing_dist = self.cfg.trailing_distance_pct

        self.stop_loss_pct_atual = stop_pct
        self.take_profit_pct_atual = take_pct
        self.trailing_trigger_pct_atual = trailing_trig
        self.trailing_distance_pct_atual = trailing_dist

        if direcao == "COMPRA":
            self.stop_loss_atual = preco_atual * (1.0 - stop_pct)
        else:
            self.stop_loss_atual = preco_atual * (1.0 + stop_pct)

        # 2. Dimensionamento por Risco Fixo na Banca (Máximo de 3% por trade incluindo taxas)
        risco_usdt_max = saldo_conta * self.cfg.risco_maximo_banca_pct
        distancia_stop = abs(preco_atual - self.stop_loss_atual)
        perda_unitaria = distancia_stop + (preco_atual * 0.0008)  # Taxas Taker roundtrip Binance (0.08%)

        if perda_unitaria > 0:
            qtd_por_risco = risco_usdt_max / perda_unitaria
        else:
            qtd_por_risco = (saldo_conta * self.cfg.alavancagem * self.cfg.fracao_banca_por_posicao) / preco_atual

        qtd_max_alavancagem = (saldo_conta * self.cfg.alavancagem * self.cfg.fracao_banca_por_posicao) / preco_atual
        qtd_float = min(qtd_por_risco, qtd_max_alavancagem)

        qty = self.instrument.make_qty(Decimal(f"{qtd_float:.{self.instrument.size_precision}f}"))
        if self.instrument.min_quantity is not None and qty < self.instrument.min_quantity:
            qty = self.instrument.min_quantity

        side = OrderSide.BUY if direcao == "COMPRA" else OrderSide.SELL
        order: MarketOrder = self.order_factory.market(
            instrument_id=self.instrument.id,
            order_side=side,
            quantity=qty,
            time_in_force=TimeInForce.GTC,
        )
        self.submit_order(order)

        self.posicao_ativa = direcao
        self.preco_entrada = preco_atual
        self.quantidade_posicao = qty
        self.max_preco_atingido = preco_atual
        self.min_preco_atingido = preco_atual
        self.trailing_ativo = False

        # Configuração de Breakeven Antecipado para Eventos Macro de Alta Volatilidade
        macro_keywords = ["fed", "juros", "cpi", "inflação", "inflacao", "regulador", "processo", "sec", "tesouro"]
        headline_lower = (self.noticia_gatilho_ativa.headline if self.noticia_gatilho_ativa else "").lower()
        is_macro = any(k in headline_lower for k in macro_keywords)
        if getattr(self.cfg, "breakeven_macro_acelerado", False) and is_macro:
            self.breakeven_trigger_ativo = getattr(self.cfg, "breakeven_macro_trigger_pct", 0.005)
            self.breakeven_lock_ativo = getattr(self.cfg, "breakeven_macro_lock_pct", 0.001)
            self.log.info(
                f"🎯 [BREAKEVEN MACRO ACELERADO] Gatilho antecipado para +{self.breakeven_trigger_ativo*100:.2f}% (trava +{self.breakeven_lock_ativo*100:.2f}%) para mitigar volatilidade de evento macro."
            )
        else:
            self.breakeven_trigger_ativo = getattr(self.cfg, "breakeven_trigger_pct", 0.008)
            self.breakeven_lock_ativo = getattr(self.cfg, "breakeven_lock_pct", 0.001)

        # Inicia rastreamento de telemetria Laya
        if self.telemetria:
            news = self.noticia_gatilho_ativa
            headline = news.headline if news else "Entrada Direcional Laya"
            impact = news.impact if news else ("BULLISH_CATALYST" if direcao == "COMPRA" else "BEARISH_SHOCK")
            conf = float(news.confidence) if news else 0.85
            rev = float(news.reversal_risk_score) if news else 0.0
            symbol_name = str(self.instrument.id) if self.instrument else "BTC/USDT"
            take_target = preco_atual * (1.0 + take_pct) if direcao == "COMPRA" else preco_atual * (1.0 - take_pct)
            news_lat = 0.0
            news_src = "CryptoPanic"
            news_scope = "SPECIFIC_ASSET"
            if news:
                if hasattr(news, "timestamp_epoch") and news.timestamp_epoch > 0:
                    import time as _t
                    news_lat = max(0.0, round(_t.time() - news.timestamp_epoch, 1))
                if hasattr(news, "source") and news.source:
                    news_src = news.source
                if hasattr(news, "affected_symbols") and isinstance(news.affected_symbols, list):
                    news_scope = "SPECIFIC_ASSET" if len(news.affected_symbols) == 1 else "MARKET_WIDE"

            planned_rr = round(take_pct / stop_pct, 2) if stop_pct > 0 else 0.0

            ctx = self.telemetria.start_trade(
                symbol=symbol_name,
                direction=direcao,
                entry_price=preco_atual,
                headline=headline,
                predicted_impact=impact,
                confidence=conf,
                reversal_risk_score=rev,
                stop_loss_initial=self.stop_loss_atual,
                take_profit_initial=take_target,
                strategy_id=self.strategy_id,
                strategy_name=self.strategy_name,
                broker="KuCoin",
                broker_mode=os.getenv("MODO", "paper").lower(),
                timeframe=getattr(self.cfg, "timeframe", "5m"),
                market_regime="TENDENCIA",
                volatility_atr_pct=round(stop_pct / max(0.1, getattr(self.cfg, "atr_multiplicador_stop", 1.8)), 4),
                volume_surge_ratio=1.0,
                order_type="MARKET_TAKER",
                news_latency_seconds=news_lat,
                news_source=news_src,
                specific_vs_market_wide=news_scope,
                leverage=float(getattr(self.cfg, "alavancagem", 5.0)),
                planned_rr_ratio=planned_rr,
            )
            self.trade_id_ativo = ctx.trade_id

        self.log.info(
            f"⚡ [NEWS ACTION ENTRADA - {direcao}] @ {preco_atual:.4f} | "
            f"Stop Dinâmico: {self.stop_loss_atual:.4f} ({stop_pct*100:.2f}%) | "
            f"Take: {take_pct*100:.2f}% | Trailing Trigger: {trailing_trig*100:.2f}% | "
            f"Risco Max Banca: {self.cfg.risco_maximo_banca_pct*100:.1f}% (${risco_usdt_max:.2f}) | Qtd: {qty}"
        )

    def _gerenciar_saida_posicao(self, high: float, low: float, close: float) -> None:
        """Monitora Stop Loss, Take Profit e ativação de Trailing Stop dinâmicos."""
        if self.posicao_ativa == "COMPRA":
            self.max_preco_atingido = max(self.max_preco_atingido, high)
            lucro_max_pct = (self.max_preco_atingido - self.preco_entrada) / self.preco_entrada

            # 0. Breakeven Dinâmico (Proteção Anti-Loss ao atingir trigger de lucro)
            be_trig = getattr(self, "breakeven_trigger_ativo", getattr(self.cfg, "breakeven_trigger_pct", 0.008))
            be_lock = getattr(self, "breakeven_lock_ativo", getattr(self.cfg, "breakeven_lock_pct", 0.001))
            if lucro_max_pct >= be_trig:
                stop_be = self.preco_entrada * (1.0 + be_lock)
                self.stop_loss_atual = max(self.stop_loss_atual, stop_be)

            # 1. Ativa Trailing Stop quando passar do limiar dinâmico de trigger
            if lucro_max_pct >= self.trailing_trigger_pct_atual:
                self.trailing_ativo = True
                novo_stop = self.max_preco_atingido * (1.0 - self.trailing_distance_pct_atual)
                self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)

            # 2. Verifica Stop Loss / Trailing batido
            if low <= self.stop_loss_atual:
                motivo = "TRAILING_STOP" if self.trailing_ativo else "STOP_LOSS"
                self._fechar_posicao_a_mercado(motivo)
                return

            # 3. Take Profit Dinâmico
            if high >= self.preco_entrada * (1.0 + self.take_profit_pct_atual):
                self._fechar_posicao_a_mercado("TAKE_PROFIT")

        elif self.posicao_ativa == "VENDA":
            self.min_preco_atingido = min(self.min_preco_atingido, low) if self.min_preco_atingido > 0 else low
            lucro_max_pct = (self.preco_entrada - self.min_preco_atingido) / self.preco_entrada

            # 0. Breakeven Dinâmico (Proteção Anti-Loss ao atingir trigger de lucro)
            be_trig = getattr(self, "breakeven_trigger_ativo", getattr(self.cfg, "breakeven_trigger_pct", 0.008))
            be_lock = getattr(self, "breakeven_lock_ativo", getattr(self.cfg, "breakeven_lock_pct", 0.001))
            if lucro_max_pct >= be_trig:
                stop_be = self.preco_entrada * (1.0 - be_lock)
                self.stop_loss_atual = min(self.stop_loss_atual, stop_be)

            if lucro_max_pct >= self.trailing_trigger_pct_atual:
                self.trailing_ativo = True
                novo_stop = self.min_preco_atingido * (1.0 + self.trailing_distance_pct_atual)
                self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

            if high >= self.stop_loss_atual:
                motivo = "TRAILING_STOP" if self.trailing_ativo else "STOP_LOSS"
                self._fechar_posicao_a_mercado(motivo)
                return

            if low <= self.preco_entrada * (1.0 - self.take_profit_pct_atual):
                self._fechar_posicao_a_mercado("TAKE_PROFIT")

    def _fechar_posicao_a_mercado(self, motivo: str) -> None:
        """Encerra a posição a mercado e reseta os estados."""
        if self.posicao_ativa is None:
            return

        # Preço estimado de fechamento baseado no motivo
        if self.posicao_ativa == "COMPRA":
            if motivo in ("STOP_LOSS", "TRAILING_STOP"):
                preco_saida = self.stop_loss_atual
            elif motivo == "TAKE_PROFIT":
                preco_saida = self.preco_entrada * (1.0 + self.take_profit_pct_atual)
            else:
                preco_saida = self.max_preco_atingido if self.max_preco_atingido > 0 else self.preco_entrada
        else:
            if motivo in ("STOP_LOSS", "TRAILING_STOP"):
                preco_saida = self.stop_loss_atual
            elif motivo == "TAKE_PROFIT":
                preco_saida = self.preco_entrada * (1.0 - self.take_profit_pct_atual)
            else:
                preco_saida = self.min_preco_atingido if self.min_preco_atingido > 0 else self.preco_entrada

        # Telemetria Laya e Retroalimentação
        if self.telemetria and self.trade_id_ativo:
            try:
                pnl_usdt = 0.0
                if self.posicao_ativa == "COMPRA":
                    pnl_pct = (preco_saida - self.preco_entrada) / self.preco_entrada if self.preco_entrada > 0 else 0.0
                else:
                    pnl_pct = (self.preco_entrada - preco_saida) / self.preco_entrada if self.preco_entrada > 0 else 0.0
                pnl_usdt = float(self.quantidade_posicao) * self.preco_entrada * pnl_pct
                self.telemetria.close_trade(
                    trade_id=self.trade_id_ativo,
                    exit_price=preco_saida,
                    exit_reason=motivo,
                    realized_pnl_usdt=pnl_usdt,
                )
            except Exception as e:
                self.log.warning(f"Erro ao registrar telemetria de fechamento: {e}")
            self.trade_id_ativo = None
            self.noticia_gatilho_ativa = None

        if self.instrument and NAUTILUS_AVAILABLE:
            try:
                self.close_all_positions(self.instrument.id)
            except Exception:
                side = OrderSide.SELL if self.posicao_ativa == "COMPRA" else OrderSide.BUY
                order: MarketOrder = self.order_factory.market(
                    instrument_id=self.instrument.id,
                    order_side=side,
                    quantity=self.quantidade_posicao,
                    time_in_force=TimeInForce.IOC,
                )
                self.submit_order(order)

        self.log.info(f"🚪 [NEWS ACTION FECHAMENTO] Motivo: {motivo}")
        self.exit_counts[motivo] = self.exit_counts.get(motivo, 0) + 1

        self.posicao_ativa = None
        self.preco_entrada = 0.0
        self.trailing_ativo = False
        self.stop_loss_atual = 0.0


# ============================================================================== #
# 4. Implementação BaseStrategy (Compatível com o motor leve do CryptoBot)
# ============================================================================== #
@StrategyRegistry.register("news_action")
class NewsActionBaseStrategy(BaseStrategy):
    """Adaptador da estratégia 'News Action' para o loop de trading direto do CryptoBot."""

    strategy_id: ClassVar[str] = "STRAT_NEWS_ACTION_V1"
    name = "news_action"
    display_name = "News Action (Laya Driven)"
    default_symbol = "BTC/USDT:USDT"
    default_timeframe = "5m"

    def __init__(
        self,
        min_confidence: float = 0.75,
        reversal_threshold: float = 0.85,
        stop_loss_pct: float = 0.025,
        take_profit_pct: float = 0.060,
        modo_stop_take: str = "ATR_DINAMICO",
        atr_periodo: int = 14,
        atr_multiplicador_stop: float = 1.8,
        atr_multiplicador_take: float = 10.0,
        atr_distancia_trailing: float = 1.8,
        min_stop_loss_pct: float = 0.012,
        max_stop_loss_pct: float = 0.025,
        risco_maximo_banca_pct: float = 0.025,
        breakeven_trigger_pct: float = 0.008,
        breakeven_lock_pct: float = 0.001,
        min_take_profit_pct: float = 0.040,
        max_take_profit_pct: float = 0.200,
        filtrar_vetos_laya: bool = True,
        confirmar_rompimento_estrutura: bool = False,
        estrutura_candles_lookback: int = 3,
        filtro_anticlimax_atr: bool = False,
        max_afastamento_atr: float = 2.5,
        breakeven_macro_acelerado: bool = False,
        breakeven_macro_trigger_pct: float = 0.005,
        breakeven_macro_lock_pct: float = 0.001,
        filtro_saturacao_topo_fundo: bool = False,
    ) -> None:
        self.min_confidence = min_confidence
        self.reversal_threshold = reversal_threshold
        self.stop_loss_pct = stop_loss_pct
        self.take_profit_pct = take_profit_pct
        self.modo_stop_take = modo_stop_take
        self.atr_periodo = atr_periodo
        self.atr_multiplicador_stop = atr_multiplicador_stop
        self.atr_multiplicador_take = atr_multiplicador_take
        self.atr_distancia_trailing = atr_distancia_trailing
        self.min_stop_loss_pct = min_stop_loss_pct
        self.max_stop_loss_pct = max_stop_loss_pct
        self.risco_maximo_banca_pct = risco_maximo_banca_pct
        self.breakeven_trigger_pct = breakeven_trigger_pct
        self.breakeven_lock_pct = breakeven_lock_pct
        self.min_take_profit_pct = min_take_profit_pct
        self.max_take_profit_pct = max_take_profit_pct
        self.filtrar_vetos_laya = filtrar_vetos_laya
        self.confirmar_rompimento_estrutura = confirmar_rompimento_estrutura
        self.estrutura_candles_lookback = estrutura_candles_lookback
        self.filtro_anticlimax_atr = filtro_anticlimax_atr
        self.max_afastamento_atr = max_afastamento_atr
        self.breakeven_macro_acelerado = breakeven_macro_acelerado
        self.breakeven_macro_trigger_pct = breakeven_macro_trigger_pct
        self.breakeven_macro_lock_pct = breakeven_macro_lock_pct
        self.filtro_saturacao_topo_fundo = filtro_saturacao_topo_fundo
        self.ultimo_sinal_noticia: Optional[NewsSignal] = None
        self.telemetria = default_telemetry_collector

    def registrar_fechamento_trade(
        self,
        trade_id: str,
        preco_saida: float,
        motivo_saida: str,
        pnl_usdt: float = 0.0,
    ) -> Optional[Any]:
        """Permite que o orquestrador do CryptoBot registre o fechamento do trade para o Laya."""
        if self.telemetria:
            return self.telemetria.close_trade(
                trade_id=trade_id,
                exit_price=preco_saida,
                exit_reason=motivo_saida,
                realized_pnl_usdt=pnl_usdt,
            )
        return None

    def atualizar_noticia(self, news: NewsSignal) -> None:
        """Injeta nova notícia recebida do coletor."""
        self.ultimo_sinal_noticia = news

    def _calcular_atr_pct(self, df: pd.DataFrame, preco_fechamento: float) -> float:
        """Calcula a volatilidade percentual da vela via ATR clássico."""
        if len(df) < self.atr_periodo:
            return 0.01  # Fallback 1%

        high = df["high"]
        low = df["low"]
        close_prev = df["close"].shift(1)
        tr = pd.concat([
            high - low,
            (high - close_prev).abs(),
            (low - close_prev).abs()
        ], axis=1).max(axis=1)

        atr_val = float(tr.rolling(self.atr_periodo).mean().iloc[-1])
        if preco_fechamento > 0:
            return atr_val / preco_fechamento
        return 0.01

    def avaliar(self, df: pd.DataFrame) -> Optional[Sinal]:
        """Avalia se a notícia atual gera um novo sinal de entrada com stop/take dinâmicos."""
        if df.empty or not self.ultimo_sinal_noticia:
            return None

        news = self.ultimo_sinal_noticia
        if news.impact == "NEUTRAL_NOISE" or news.confidence < self.min_confidence:
            return None

        # Filtro de Veto Laya System 1 (Graveyard Anti-Erro)
        if self.filtrar_vetos_laya and self.telemetria is not None:
            if hasattr(self.telemetria, "is_action_vetoed"):
                vetoed, reason = self.telemetria.is_action_vetoed(news.headline)
                if vetoed:
                    self.ultimo_sinal_noticia = None
                    return None

        preco_fechamento = float(df["close"].iloc[-1])
        compra = news.impact == "BULLISH_CATALYST"
        direcao = Direcao.COMPRA if compra else Direcao.VENDA

        # Filtros Institucionais de Proteção Anti-Armadilha
        if self.filtro_saturacao_topo_fundo and len(df) >= 20:
            highest_n = df["high"].tail(20).max()
            lowest_n = df["low"].tail(20).min()
            if compra and preco_fechamento >= highest_n * 0.998 and news.confidence < 0.95:
                self.ultimo_sinal_noticia = None
                return None
            elif not compra and preco_fechamento <= lowest_n * 1.002 and news.confidence < 0.95:
                self.ultimo_sinal_noticia = None
                return None

        if self.filtro_anticlimax_atr and len(df) >= 20:
            media_20 = float(df["close"].tail(20).mean())
            atr_val = self._calcular_atr_pct(df, preco_fechamento) * preco_fechamento
            limite_dist = atr_val * self.max_afastamento_atr
            if compra and (preco_fechamento - media_20) > limite_dist:
                self.ultimo_sinal_noticia = None
                return None
            elif not compra and (media_20 - preco_fechamento) > limite_dist:
                self.ultimo_sinal_noticia = None
                return None

        if self.confirmar_rompimento_estrutura and len(df) >= self.estrutura_candles_lookback:
            sub = df.tail(self.estrutura_candles_lookback)
            last_bar = sub.iloc[-1]
            if compra:
                max_ant = sub["high"].iloc[:-1].max() if len(sub) > 1 else sub["high"].iloc[0]
                if preco_fechamento < max_ant and last_bar["close"] < last_bar["open"]:
                    self.ultimo_sinal_noticia = None
                    return None
            else:
                min_ant = sub["low"].iloc[:-1].min() if len(sub) > 1 else sub["low"].iloc[0]
                if preco_fechamento > min_ant and last_bar["close"] > last_bar["open"]:
                    self.ultimo_sinal_noticia = None
                    return None

        # Cálculo de Stop Loss & Take Profit Dinâmicos por ATR
        if self.modo_stop_take == "ATR_DINAMICO" and len(df) >= self.atr_periodo:
            atr_pct = self._calcular_atr_pct(df, preco_fechamento)
            stop_pct = max(
                self.min_stop_loss_pct,
                min(self.max_stop_loss_pct, atr_pct * self.atr_multiplicador_stop)
            )
            take_pct = max(
                self.min_take_profit_pct,
                min(self.max_take_profit_pct, atr_pct * self.atr_multiplicador_take)
            )
        else:
            stop_pct = self.stop_loss_pct
            take_pct = self.take_profit_pct

        stop = preco_fechamento * (1.0 - stop_pct) if compra else preco_fechamento * (1.0 + stop_pct)
        alvo = preco_fechamento * (1.0 + take_pct) if compra else preco_fechamento * (1.0 - take_pct)

        # Consome o sinal
        self.ultimo_sinal_noticia = None

        return Sinal(
            direcao=direcao,
            preco_entrada=preco_fechamento,
            stop_loss=stop,
            alvos=[alvo],
            motivo=f"NewsAction: '{news.headline[:40]}...' (Stop Dinâmico: {stop_pct*100:.2f}%, Take: {take_pct*100:.2f}%)",
            grade={
                "reversal_risk": news.reversal_risk_score,
                "emergency_halt": news.emergency_halt,
                "stop_pct": stop_pct,
                "take_pct": take_pct,
            },
            strategy_id=self.strategy_id,
            strategy_name=self.name,
        )

    def checar_reversao_positivo(self, posicao: Any, preco_atual: float, news: NewsSignal) -> bool:
        """Retorna True se a posição estiver no positivo e houver alto risco de reversão."""
        if not posicao or not news:
            return False

        preco_entrada = float(getattr(posicao, "preco_entrada", 0.0))
        if preco_entrada <= 0:
            return False

        side = str(getattr(posicao, "direcao", "buy")).lower()
        if side in ("buy", "compra"):
            pnl_pct = (preco_atual - preco_entrada) / preco_entrada
            reversao_oposta = news.impact == "BEARISH_SHOCK"
        else:
            pnl_pct = (preco_entrada - preco_atual) / preco_entrada
            reversao_oposta = news.impact == "BULLISH_CATALYST"

        risco_alto = news.reversal_risk_score >= self.reversal_threshold
        # Fecha no positivo se tiver lucro > 0.3% e alto risco
        return pnl_pct > 0.003 and (risco_alto or reversao_oposta)
