from backtests.run_news_action_15d_backtest import (
    fetch_binance_futures_5m_15dias,
    criar_instrumento_perp,
    gerar_cenarios_noticias_15d,
    extrair_valor_float,
)
from strategies.news_action import NewsActionConfig, NewsActionStrategy, CryptoNewsEvent
from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, CustomData, DataType, Price, Quantity, Money, Currency, Venue, OmsType, AccountType
)
from decimal import Decimal

df = fetch_binance_futures_5m_15dias('BTCUSDT', 4320)
instrument = criar_instrumento_perp('BTCUSDT', float(df['close'].mean()))
bar_type = BarType.from_str(f"{instrument.id}-5-MINUTE-LAST-EXTERNAL")

bars = []
for _, row in df.iterrows():
    ts_ns = int(row["open_time"]) * 1_000_000
    bars.append(Bar(
        bar_type=bar_type,
        open=Price.from_str(f"{row['open']:.2f}"),
        high=Price.from_str(f"{row['high']:.2f}"),
        low=Price.from_str(f"{row['low']:.2f}"),
        close=Price.from_str(f"{row['close']:.2f}"),
        volume=Quantity.from_str(f"{row['volume']:.3f}"),
        ts_event=ts_ns, ts_init=ts_ns,
    ))

news_items = gerar_cenarios_noticias_15d(df, "BTCUSDT")
custom_events = [CustomData(DataType("CryptoNewsEvent"), ev) for ev, _ in news_items]

engine = BacktestEngine(config=BacktestEngineConfig(run_analysis=False))
engine.add_venue(
    venue=Venue("BINANCE"),
    oms_type=OmsType.NETTING,
    account_type=AccountType.MARGIN,
    starting_balances=[Money(1000.0, Currency.from_str("USDT"))],
    base_currency=Currency.from_str("USDT"),
    default_leverage=Decimal(5),
    fee_model=MakerTakerFeeModel(maker_rate=Decimal("0.0002"), taker_rate=Decimal("0.0004")),
)
engine.add_instrument(instrument)
engine.add_data(bars + custom_events)

strat_cfg = NewsActionConfig(
    instrument_id=str(instrument.id),
    bar_type=str(bar_type),
    alavancagem=5,
    fracao_banca_por_posicao=0.50,
    modo_stop_take="ATR_DINAMICO",
)
strategy = NewsActionStrategy(strat_cfg)
engine.add_strategy(strategy)
engine.run()

pos = engine.generate_positions_report()
fills = engine.generate_order_fills_report()
print("=" * 80)
print("RELATÓRIO DE POSIÇÕES:")
print(pos[['entry', 'avg_px_open', 'avg_px_close', 'realized_pnl', 'realized_return']])
print("=" * 80)
print("DETALHE DO TRADE 2 (PERDA):")
row2 = pos.iloc[1]
print(dict(row2))
