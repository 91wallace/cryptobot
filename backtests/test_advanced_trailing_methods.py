"""Pesquisa e Otimização Avançada do Trailing Stop no Nautilus Trader (15 Dias BTC).

Compara 4 técnicas institucionais de otimização de Trailing Stop:
1. Baseline: Trailing Dinâmico Simples (3.0x ATR)
2. Otimização A: Trailing com Breakeven Precoce (Gatilho 1.2x ATR -> Stop na Entrada + 0.1%)
3. Otimização B: Trailing Progressivo em 3 Estágios (Multi-Stage Ratchet / Chandelier)
   - Estágio 1: Lucro >= 1.2x ATR -> Breakeven (Risco Zero)
   - Estágio 2: Lucro >= 2.0x ATR -> Distância Folgada 2.5x ATR (Surfar sem violino)
   - Estágio 3: Lucro >= 4.5x ATR -> Distância Aperta para 1.2x ATR (Travar o Topo)
4. Otimização C: Trailing Conduzido por Velas Anteriores (Price Action Lows 3 velas)
"""
from __future__ import annotations

import time
from decimal import Decimal
from typing import Any, Dict, List
import pandas as pd
import numpy as np

from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, CryptoPerpetual, Currency, CustomData, DataType,
    Money, OrderSide, Price, Quantity, TimeInForce, Venue, AccountType, OmsType
)
from nautilus_trader.trading import Strategy
from nautilus_trader.indicators import AverageTrueRange

from backtests.run_news_action_15d_backtest import (
    fetch_binance_futures_5m_15dias,
    criar_instrumento_perp,
    gerar_cenarios_noticias_15d,
    extrair_valor_float,
)
from strategies.news_action import CryptoNewsEvent, NewsActionConfig


class AdvancedTrailingStrategy(Strategy):
    """Estratégia News Action com Modos Avançados de Trailing Stop."""

    def __init__(self, config: NewsActionConfig) -> None:
        super().__init__(config)
        self.cfg = config
        self.modo_trailing = getattr(config, "modo_trailing", "BASELINE")
        self.instrument: Any = None
        self.bar_type = BarType.from_str(config.bar_type)
        self.atr = AverageTrueRange(config.atr_periodo)

        self.posicao_ativa: str | None = None
        self.preco_entrada: float = 0.0
        self.quantidade_posicao: Decimal = Decimal("0")
        self.max_preco_atingido: float = 0.0
        self.min_preco_atingido: float = 0.0
        self.stop_loss_atual: float = 0.0
        self.trailing_ativo: bool = False
        self.be_ativo: bool = False

        self.recent_lows: List[float] = []
        self.recent_highs: List[float] = []

        self.suspenso_ate_ts: float = 0.0
        self.ultimo_sinal_noticia: CryptoNewsEvent | None = None
        self.exit_counts: Dict[str, int] = {}

    def on_start(self) -> None:
        self.instrument = self.cache.instrument(self.bar_type.instrument_id)
        self.subscribe_bars(self.bar_type)
        self.subscribe_data(DataType("CryptoNewsEvent"))

    def on_data(self, data: Any) -> None:
        if hasattr(data, "data"):
            self.on_custom_data(data.data)
        else:
            self.on_custom_data(data)

    def on_custom_data(self, data: Any) -> None:
        if not isinstance(data, CryptoNewsEvent):
            return
        ts_s = data.ts_init / 1e9 if hasattr(data, "ts_init") else 0.0
        self.ultimo_sinal_noticia = data
        if data.emergency_halt and self.posicao_ativa:
            self._fechar_posicao("EMERGENCY_HALT")
            self.suspenso_ate_ts = ts_s + 21600.0

    def on_bar(self, bar: Any) -> None:
        self.atr.handle_bar(bar)
        px_close = float(bar.close)
        px_high = float(bar.high)
        px_low = float(bar.low)
        ts_s = bar.ts_init / 1e9 if hasattr(bar, "ts_init") else 0.0

        self.recent_lows.append(px_low)
        self.recent_highs.append(px_high)
        if len(self.recent_lows) > 5:
            self.recent_lows.pop(0)
            self.recent_highs.pop(0)

        if self.posicao_ativa:
            self._gerenciar_trailing_avancado(px_high, px_low, px_close)
            return

        if ts_s < self.suspenso_ate_ts:
            return

        if self.ultimo_sinal_noticia:
            news = self.ultimo_sinal_noticia
            if news.confidence >= 0.75:
                if news.impact == "BULLISH_CATALYST":
                    self._executar_entrada("COMPRA", px_close)
                elif news.impact == "BEARISH_SHOCK":
                    self._executar_entrada("VENDA", px_close)
            self.ultimo_sinal_noticia = None

    def _executar_entrada(self, direcao: str, preco_atual: float) -> None:
        saldo = float(self.portfolio.account(self.instrument.venue).balance_total(self.instrument.quote_currency).as_double())
        atr_val = float(self.atr.value) if self.atr.initialized else (preco_atual * 0.01)
        atr_pct = atr_val / preco_atual

        # Stop inicial técnico (2.5x ATR, min 1.5%, max 3.0%)
        stop_pct = max(0.015, min(0.030, atr_pct * 2.5))
        if direcao == "COMPRA":
            self.stop_loss_atual = preco_atual * (1.0 - stop_pct)
        else:
            self.stop_loss_atual = preco_atual * (1.0 + stop_pct)

        # Dimensionamento por Risco Fixo na Banca (max 3%)
        risco_max_usdt = saldo * 0.030
        dist_stop = abs(preco_atual - self.stop_loss_atual)
        perda_unitaria = dist_stop + (preco_atual * 0.0008)
        qtd_float = min(risco_max_usdt / perda_unitaria, (saldo * 5 * 0.5) / preco_atual)
        qty = self.instrument.make_qty(Decimal(f"{qtd_float:.{self.instrument.size_precision}f}"))

        side = OrderSide.BUY if direcao == "COMPRA" else OrderSide.SELL
        order = self.order_factory.market(instrument_id=self.instrument.id, order_side=side, quantity=qty)
        self.submit_order(order)

        self.posicao_ativa = direcao
        self.preco_entrada = preco_atual
        self.quantidade_posicao = qty
        self.max_preco_atingido = preco_atual
        self.min_preco_atingido = preco_atual
        self.trailing_ativo = False
        self.be_ativo = False

    def _gerenciar_trailing_avancado(self, high: float, low: float, close: float) -> None:
        atr_val = float(self.atr.value) if self.atr.initialized else (self.preco_entrada * 0.01)
        atr_pct = atr_val / self.preco_entrada

        if self.posicao_ativa == "COMPRA":
            self.max_preco_atingido = max(self.max_preco_atingido, high)
            lucro_max_pct = (self.max_preco_atingido - self.preco_entrada) / self.preco_entrada

            if self.modo_trailing == "BASELINE":
                # Trailing Simples 3.0x ATR após 2.0x ATR
                if lucro_max_pct >= (atr_pct * 2.0):
                    self.trailing_ativo = True
                    novo_stop = self.max_preco_atingido * (1.0 - (atr_pct * 3.0))
                    self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)

            elif self.modo_trailing == "BREAKEVEN_PLUS":
                # 1. Breakeven em 1.2x ATR
                if lucro_max_pct >= (atr_pct * 1.2) and not self.be_ativo:
                    self.be_ativo = True
                    self.stop_loss_atual = max(self.stop_loss_atual, self.preco_entrada * 1.0015)
                # 2. Trailing em 2.0x ATR
                if lucro_max_pct >= (atr_pct * 2.0):
                    self.trailing_ativo = True
                    novo_stop = self.max_preco_atingido * (1.0 - (atr_pct * 3.0))
                    self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)

            elif self.modo_trailing == "MULTI_STAGE_RATCHET":
                # Estágio 1: Breakeven Rápido (em 1.2x ATR)
                if lucro_max_pct >= (atr_pct * 1.2) and not self.be_ativo:
                    self.be_ativo = True
                    self.stop_loss_atual = max(self.stop_loss_atual, self.preco_entrada * 1.0015)

                # Estágio 2: Surfe Livre (entre 2.0x ATR e 4.5x ATR -> Distância 2.5x ATR)
                if (atr_pct * 2.0) <= lucro_max_pct < (atr_pct * 4.5):
                    self.trailing_ativo = True
                    novo_stop = self.max_preco_atingido * (1.0 - (atr_pct * 2.5))
                    self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)

                # Estágio 3: Colheita de Topo (acima de 4.5x ATR -> Aperta para 1.2x ATR)
                elif lucro_max_pct >= (atr_pct * 4.5):
                    self.trailing_ativo = True
                    novo_stop = self.max_preco_atingido * (1.0 - (atr_pct * 1.2))
                    self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)

            elif self.modo_trailing == "PRICE_ACTION_CANDLES":
                # Move o stop para a mínima das últimas 2 velas assim que estiver no lucro
                if lucro_max_pct >= (atr_pct * 1.2):
                    self.trailing_ativo = True
                    if len(self.recent_lows) >= 2:
                        min_2_velas = min(self.recent_lows[-2:])
                        self.stop_loss_atual = max(self.stop_loss_atual, min_2_velas)

            # Executa fechamento se bater no stop
            if low <= self.stop_loss_atual:
                motivo = "TRAILING_STOP" if self.trailing_ativo else ("BREAKEVEN" if self.be_ativo else "STOP_LOSS")
                self._fechar_posicao(motivo)
                return

            # Take profit amplo (20%)
            if high >= self.preco_entrada * 1.20:
                self._fechar_posicao("TAKE_PROFIT")

        elif self.posicao_ativa == "VENDA":
            self.min_preco_atingido = min(self.min_preco_atingido, low) if self.min_preco_atingido > 0 else low
            lucro_max_pct = (self.preco_entrada - self.min_preco_atingido) / self.preco_entrada

            if self.modo_trailing == "BASELINE":
                if lucro_max_pct >= (atr_pct * 2.0):
                    self.trailing_ativo = True
                    novo_stop = self.min_preco_atingido * (1.0 + (atr_pct * 3.0))
                    self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

            elif self.modo_trailing == "BREAKEVEN_PLUS":
                if lucro_max_pct >= (atr_pct * 1.2) and not self.be_ativo:
                    self.be_ativo = True
                    self.stop_loss_atual = min(self.stop_loss_atual, self.preco_entrada * 0.9985)
                if lucro_max_pct >= (atr_pct * 2.0):
                    self.trailing_ativo = True
                    novo_stop = self.min_preco_atingido * (1.0 + (atr_pct * 3.0))
                    self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

            elif self.modo_trailing == "MULTI_STAGE_RATCHET":
                if lucro_max_pct >= (atr_pct * 1.2) and not self.be_ativo:
                    self.be_ativo = True
                    self.stop_loss_atual = min(self.stop_loss_atual, self.preco_entrada * 0.9985)

                if (atr_pct * 2.0) <= lucro_max_pct < (atr_pct * 4.5):
                    self.trailing_ativo = True
                    novo_stop = self.min_preco_atingido * (1.0 + (atr_pct * 2.5))
                    self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

                elif lucro_max_pct >= (atr_pct * 4.5):
                    self.trailing_ativo = True
                    novo_stop = self.min_preco_atingido * (1.0 + (atr_pct * 1.2))
                    self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

            elif self.modo_trailing == "PRICE_ACTION_CANDLES":
                if lucro_max_pct >= (atr_pct * 1.2):
                    self.trailing_ativo = True
                    if len(self.recent_highs) >= 2:
                        max_2_velas = max(self.recent_highs[-2:])
                        self.stop_loss_atual = min(self.stop_loss_atual, max_2_velas)

            if high >= self.stop_loss_atual:
                motivo = "TRAILING_STOP" if self.trailing_ativo else ("BREAKEVEN" if self.be_ativo else "STOP_LOSS")
                self._fechar_posicao(motivo)
                return

            if low <= self.preco_entrada * 0.80:
                self._fechar_posicao("TAKE_PROFIT")

    def _fechar_posicao(self, motivo: str) -> None:
        if not self.posicao_ativa:
            return
        side = OrderSide.SELL if self.posicao_ativa == "COMPRA" else OrderSide.BUY
        order = self.order_factory.market(instrument_id=self.instrument.id, order_side=side, quantity=self.quantidade_posicao, time_in_force=TimeInForce.IOC)
        self.submit_order(order)
        self.exit_counts[motivo] = self.exit_counts.get(motivo, 0) + 1
        self.posicao_ativa = None
        self.preco_entrada = 0.0
        self.trailing_ativo = False
        self.be_ativo = False


def testar_modo(nome: str, modo: str, df: pd.DataFrame, news_items: List[Any]) -> Dict[str, Any]:
    instrument = criar_instrumento_perp("BTCUSDT", float(df["close"].mean()))
    bar_type = BarType.from_str(f"{instrument.id}-5-MINUTE-LAST-EXTERNAL")
    bars = [
        Bar(bar_type=bar_type, open=Price.from_str(f"{r['open']:.2f}"), high=Price.from_str(f"{r['high']:.2f}"),
            low=Price.from_str(f"{r['low']:.2f}"), close=Price.from_str(f"{r['close']:.2f}"),
            volume=Quantity.from_str(f"{r['volume']:.3f}"), ts_event=int(r['open_time'])*1_000_000, ts_init=int(r['open_time'])*1_000_000)
        for _, r in df.iterrows()
    ]
    events = [CustomData(DataType("CryptoNewsEvent"), ev) for ev, _ in news_items]

    engine = BacktestEngine(config=BacktestEngineConfig(run_analysis=False))
    engine.add_venue(Venue("BINANCE"), oms_type=OmsType.NETTING, account_type=AccountType.MARGIN,
                     starting_balances=[Money(1000.0, Currency.from_str("USDT"))], base_currency=Currency.from_str("USDT"),
                     default_leverage=Decimal(5), fee_model=MakerTakerFeeModel(maker_rate=Decimal("0.0002"), taker_rate=Decimal("0.0004")))
    engine.add_instrument(instrument)
    engine.add_data(bars + events)

    cfg = NewsActionConfig(instrument_id=str(instrument.id), bar_type=str(bar_type), alavancagem=5, fracao_banca_por_posicao=0.5, risco_maximo_banca_pct=0.030)
    cfg.modo_trailing = modo
    strat = AdvancedTrailingStrategy(cfg)
    engine.add_strategy(strat)
    engine.run()

    pos = engine.generate_positions_report()
    pnl = 0.0
    lucros = []
    prejuizos = []
    trades = []
    if not pos.empty:
        for _, row in pos.iterrows():
            val = extrair_valor_float(row.get("realized_pnl"))
            pnl += val
            if val > 0:
                lucros.append(val)
            else:
                prejuizos.append(val)
            trades.append(val)

    pf = (sum(lucros) / abs(sum(prejuizos))) if prejuizos and sum(prejuizos) != 0 else 99.0
    med_win = (sum(lucros) / len(lucros)) if lucros else 0.0
    return {
        "nome": nome,
        "pnl": pnl,
        "retorno": (pnl / 1000.0) * 100.0,
        "win_rate": (len(lucros) / len(trades) * 100.0) if trades else 0.0,
        "pf": pf,
        "med_win": med_win,
        "trades": trades,
        "exits": strat.exit_counts,
    }


def main():
    df = fetch_binance_futures_5m_15dias("BTCUSDT", 4320)
    news = gerar_cenarios_noticias_15d(df, "BTCUSDT")

    testes = [
        ("1. Baseline Atual (Dist. Fixa 3.0x ATR)", "BASELINE"),
        ("2. Otimização A (Breakeven Rápido + Trailing 3.0x ATR)", "BREAKEVEN_PLUS"),
        ("3. Otimização B (Multi-Stage Ratchet / Progressivo 3 Estágios)", "MULTI_STAGE_RATCHET"),
        ("4. Otimização C (Price Action: Mínima das Últimas 2 Velas)", "PRICE_ACTION_CANDLES"),
    ]

    resultados = []
    for nome, modo in testes:
        res = testar_modo(nome, modo, df, news)
        resultados.append(res)

    print("\n" + "=" * 90)
    print("🏆 RESULTADO COMPARATIVO DE TÉCNICAS DE OTIMIZAÇÃO DO TRAILING STOP (BTC 15 DIAS)")
    print("=" * 90)
    print(f"{'Modelo de Trailing':<35} | {'PnL Total':<12} | {'Retorno':<9} | {'WinRate':<8} | {'Méd/Win':<10} | {'PF':<5}")
    print("-" * 90)
    for r in resultados:
        print(f"{r['nome']:<35} | ${r['pnl']:>+8.2f} USDT | {r['retorno']:>+6.2f}% | {r['win_rate']:>5.1f}%  | ${r['med_win']:>+7.2f}  | {r['pf']:>4.2f}")
    print("=" * 90)

    for r in resultados:
        trades_str = ", ".join([f"T{i+1}: ${v:+.1f}" for i, v in enumerate(r['trades'])])
        print(f"\n• {r['nome']}:")
        print(f"  Trades: {trades_str}")
        print(f"  Fechamentos: {r['exits']}")


if __name__ == "__main__":
    main()
