"""Teste de Otimização do Trailing Stop com ATR Dinâmico Vela a Vela e Laya Tightening."""
import time
from decimal import Decimal
from typing import Any
import pandas as pd
from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, CustomData, DataType, Money, Currency, OrderSide, Price, Quantity, TimeInForce, Venue, AccountType, OmsType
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


class DynamicLiveATRStrategy(Strategy):
    """Trailing Stop com ATR atualizado dinamicamente em tempo real vela a vela."""

    def __init__(self, config: NewsActionConfig) -> None:
        super().__init__(config)
        self.cfg = config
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

        self.suspenso_ate_ts: float = 0.0
        self.ultimo_sinal_noticia: CryptoNewsEvent | None = None
        self.exit_counts: dict = {}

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

        # Otimização Laya: Se a posição estiver no lucro e o Laya acusar alto risco de reversão,
        # aperta o trailing stop para 1.0x ATR para proteger imediatamente o topo!
        if self.posicao_ativa and data.reversal_risk_score >= 0.85:
            if self.atr.initialized:
                atr_val = float(self.atr.value)
                if self.posicao_ativa == "COMPRA":
                    pnl_pct = (self.max_preco_atingido - self.preco_entrada) / self.preco_entrada
                    if pnl_pct > 0.01:
                        # Aperta o trailing stop
                        novo_stop = self.max_preco_atingido - (atr_val * 1.0)
                        self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)
                elif self.posicao_ativa == "VENDA":
                    pnl_pct = (self.preco_entrada - self.min_preco_atingido) / self.preco_entrada
                    if pnl_pct > 0.01:
                        novo_stop = self.min_preco_atingido + (atr_val * 1.0)
                        self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

        if data.emergency_halt and self.posicao_ativa:
            self._fechar_posicao("EMERGENCY_HALT")
            self.suspenso_ate_ts = ts_s + 21600.0

    def on_bar(self, bar: Any) -> None:
        self.atr.handle_bar(bar)
        px_close = float(bar.close)
        px_high = float(bar.high)
        px_low = float(bar.low)
        ts_s = bar.ts_init / 1e9 if hasattr(bar, "ts_init") else 0.0

        if self.posicao_ativa:
            self._gerenciar_trailing_live_atr(px_high, px_low, px_close)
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

        stop_pct = max(0.015, min(0.030, atr_pct * 2.5))
        if direcao == "COMPRA":
            self.stop_loss_atual = preco_atual * (1.0 - stop_pct)
        else:
            self.stop_loss_atual = preco_atual * (1.0 + stop_pct)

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

    def _gerenciar_trailing_live_atr(self, high: float, low: float, close: float) -> None:
        # Usa o ATR da vela atual mais recente
        atr_val = float(self.atr.value) if self.atr.initialized else (self.preco_entrada * 0.01)

        if self.posicao_ativa == "COMPRA":
            self.max_preco_atingido = max(self.max_preco_atingido, high)
            lucro_max = self.max_preco_atingido - self.preco_entrada

            # Ativação do Trailing ao passar de 2.0x ATR
            if lucro_max >= (atr_val * 2.0):
                self.trailing_ativo = True
                # Distância dinâmica ajustada pelo ATR corrente da vela
                novo_stop = self.max_preco_atingido - (atr_val * 3.0)
                self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)

            if low <= self.stop_loss_atual:
                motivo = "TRAILING_STOP" if self.trailing_ativo else "STOP_LOSS"
                self._fechar_posicao(motivo)
                return

            if high >= self.preco_entrada * 1.20:
                self._fechar_posicao("TAKE_PROFIT")

        elif self.posicao_ativa == "VENDA":
            self.min_preco_atingido = min(self.min_preco_atingido, low) if self.min_preco_atingido > 0 else low
            lucro_max = self.preco_entrada - self.min_preco_atingido

            if lucro_max >= (atr_val * 2.0):
                self.trailing_ativo = True
                novo_stop = self.min_preco_atingido + (atr_val * 3.0)
                self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

            if high >= self.stop_loss_atual:
                motivo = "TRAILING_STOP" if self.trailing_ativo else "STOP_LOSS"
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


def main():
    df = fetch_binance_futures_5m_15dias("BTCUSDT", 4320)
    news = gerar_cenarios_noticias_15d(df, "BTCUSDT")

    instrument = criar_instrumento_perp("BTCUSDT", float(df["close"].mean()))
    bar_type = BarType.from_str(f"{instrument.id}-5-MINUTE-LAST-EXTERNAL")
    bars = [
        Bar(bar_type=bar_type, open=Price.from_str(f"{r['open']:.2f}"), high=Price.from_str(f"{r['high']:.2f}"),
            low=Price.from_str(f"{r['low']:.2f}"), close=Price.from_str(f"{r['close']:.2f}"),
            volume=Quantity.from_str(f"{r['volume']:.3f}"), ts_event=int(r['open_time'])*1_000_000, ts_init=int(r['open_time'])*1_000_000)
        for _, r in df.iterrows()
    ]
    events = [CustomData(DataType("CryptoNewsEvent"), ev) for ev, _ in news]

    engine = BacktestEngine(config=BacktestEngineConfig(run_analysis=False))
    engine.add_venue(Venue("BINANCE"), oms_type=OmsType.NETTING, account_type=AccountType.MARGIN,
                     starting_balances=[Money(1000.0, Currency.from_str("USDT"))], base_currency=Currency.from_str("USDT"),
                     default_leverage=Decimal(5), fee_model=MakerTakerFeeModel(maker_rate=Decimal("0.0002"), taker_rate=Decimal("0.0004")))
    engine.add_instrument(instrument)
    engine.add_data(bars + events)

    cfg = NewsActionConfig(instrument_id=str(instrument.id), bar_type=str(bar_type), alavancagem=5, fracao_banca_por_posicao=0.5, risco_maximo_banca_pct=0.030)
    strat = DynamicLiveATRStrategy(cfg)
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
    print("\n" + "=" * 80)
    print("📈 RESULTADO DO TRAILING STOP OTIMIZADO COM LIVE ATR & LAYA TIGHTENING:")
    print("=" * 80)
    print(f"PnL Total: ${pnl:+,.2f} USDT ({(pnl/1000.0)*100:+.2f}%)")
    print(f"Win Rate: {(len(lucros)/len(trades)*100):.1f}%")
    print(f"Profit Factor: {pf:.2f}")
    print(f"Fechamentos: {strat.exit_counts}")
    print(f"Trades: {trades}")
    print("=" * 80)


if __name__ == "__main__":
    main()
