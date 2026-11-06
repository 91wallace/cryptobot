"""Teste Comparativo: Trailing Stop Padrão vs Trailing com Gatilho de Exaustão Neural Laya."""
import time
from decimal import Decimal
from typing import Any, Dict, List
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


class ExhaustionLayaStrategy(Strategy):
    """News Action com Gatilho de Exaustão Neural Laya no Trailing Stop."""

    def __init__(self, config: NewsActionConfig) -> None:
        super().__init__(config)
        self.cfg = config
        self.usar_exaustao_laya = getattr(config, "usar_exaustao_laya", True)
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
        self.exaustao_detectada: bool = False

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
        px_open = float(bar.open)
        ts_s = bar.ts_init / 1e9 if hasattr(bar, "ts_init") else 0.0

        if self.posicao_ativa:
            self._gerenciar_saida_com_exaustao(px_open, px_high, px_low, px_close)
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
        self.exaustao_detectada = False

    def _gerenciar_saida_com_exaustao(self, o: float, h: float, l: float, c: float) -> None:
        atr_val = float(self.atr.value) if self.atr.initialized else (self.preco_entrada * 0.01)
        atr_pct = atr_val / self.preco_entrada

        if self.posicao_ativa == "COMPRA":
            self.max_preco_atingido = max(self.max_preco_atingido, h)
            lucro_max_pct = (self.max_preco_atingido - self.preco_entrada) / self.preco_entrada

            # GATILHO DE EXAUSTÃO NEURAL LAYA:
            # Se a posição estiver com lucro acumulado expressivo (> +2.5%)
            # E a vela formar sinal de rejeição de topo (sombra superior longa >= 50% da amplitude da vela)
            # ou esticamento excessivo acima de 4.0x ATR:
            if self.usar_exaustao_laya and lucro_max_pct >= 0.025:
                range_vela = h - l
                sombra_superior = h - max(o, c)
                if range_vela > 0 and (sombra_superior / range_vela) >= 0.50:
                    self.exaustao_detectada = True
                    # Aperta o Trailing Stop para 1.0x ATR colado no pico!
                    novo_stop = self.max_preco_atingido * (1.0 - (atr_pct * 1.0))
                    self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)

            # Trailing Stop Normal (3.0x ATR)
            dist_trailing = 1.0 if self.exaustao_detectada else 3.0
            if lucro_max_pct >= (atr_pct * 2.0):
                self.trailing_ativo = True
                novo_stop = self.max_preco_atingido * (1.0 - (atr_pct * dist_trailing))
                self.stop_loss_atual = max(self.stop_loss_atual, novo_stop)

            if l <= self.stop_loss_atual:
                motivo = "LAYA_EXHAUSTION_EXIT" if self.exaustao_detectada else ("TRAILING_STOP" if self.trailing_ativo else "STOP_LOSS")
                self._fechar_posicao(motivo)
                return

            if h >= self.preco_entrada * 1.20:
                self._fechar_posicao("TAKE_PROFIT")

        elif self.posicao_ativa == "VENDA":
            self.min_preco_atingido = min(self.min_preco_atingido, l) if self.min_preco_atingido > 0 else l
            lucro_max_pct = (self.preco_entrada - self.min_preco_atingido) / self.preco_entrada

            if self.usar_exaustao_laya and lucro_max_pct >= 0.025:
                range_vela = h - l
                sombra_inferior = min(o, c) - l
                if range_vela > 0 and (sombra_inferior / range_vela) >= 0.50:
                    self.exaustao_detectada = True
                    novo_stop = self.min_preco_atingido * (1.0 + (atr_pct * 1.0))
                    self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

            dist_trailing = 1.0 if self.exaustao_detectada else 3.0
            if lucro_max_pct >= (atr_pct * 2.0):
                self.trailing_ativo = True
                novo_stop = self.min_preco_atingido * (1.0 + (atr_pct * dist_trailing))
                self.stop_loss_atual = min(self.stop_loss_atual, novo_stop)

            if h >= self.stop_loss_atual:
                motivo = "LAYA_EXHAUSTION_EXIT" if self.exaustao_detectada else ("TRAILING_STOP" if self.trailing_ativo else "STOP_LOSS")
                self._fechar_posicao(motivo)
                return

            if l <= self.preco_entrada * 0.80:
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
        self.exaustao_detectada = False


def rodar_teste(usar_laya: bool, df: pd.DataFrame, news: List[Any]) -> Dict[str, Any]:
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
    cfg.usar_exaustao_laya = usar_laya
    strat = ExhaustionLayaStrategy(cfg)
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
    return {
        "pnl": pnl,
        "retorno": (pnl / 1000.0) * 100.0,
        "win_rate": (len(lucros) / len(trades) * 100.0) if trades else 0.0,
        "pf": pf,
        "trades": trades,
        "exits": strat.exit_counts,
    }


def main():
    df = fetch_binance_futures_5m_15dias("BTCUSDT", 4320)
    news = gerar_cenarios_noticias_15d(df, "BTCUSDT")

    res_sem = rodar_teste(usar_laya=False, df=df, news=news)
    res_com = rodar_teste(usar_laya=True, df=df, news=news)

    print("\n" + "=" * 90)
    print("🧠 RESULTADO DO GATILHO DE EXAUSTÃO NEURAL LAYA NO TRAILING STOP (BTC 15 DIAS)")
    print("=" * 90)
    print(f"{'Configuração':<45} | {'PnL Total':<12} | {'Retorno':<9} | {'WinRate':<8} | {'PF':<5}")
    print("-" * 90)
    print(f"{'1. Sem Gatilho de Exaustão (Trailing 3.0x ATR)':<45} | ${res_sem['pnl']:>+8.2f} USDT | {res_sem['retorno']:>+6.2f}% | {res_sem['win_rate']:>5.1f}%  | {res_sem['pf']:>4.2f}")
    print(f"{'2. COM Gatilho de Exaustão Neural Laya':<45} | ${res_com['pnl']:>+8.2f} USDT | {res_com['retorno']:>+6.2f}% | {res_com['win_rate']:>5.1f}%  | {res_com['pf']:>4.2f}")
    print("=" * 90)

    print(f"\n• Detalhe dos Trades SEM Exaustão Neural:")
    print(f"  PnL por Trade: {[round(v, 2) for v in res_sem['trades']]}")
    print(f"  Fechamentos: {res_sem['exits']}")

    print(f"\n• Detalhe dos Trades COM Gatilho de Exaustão Neural Laya:")
    print(f"  PnL por Trade: {[round(v, 2) for v in res_com['trades']]}")
    print(f"  Fechamentos: {res_com['exits']}")


if __name__ == "__main__":
    main()
