"""Teste de Validação com Filtro de Veto Laya System 1 e Calibrações de Entrada."""
import sys
from pathlib import Path
import pandas as pd
from decimal import Decimal

BASE_DIR = Path("/home/opc/cryptobot")
for p in [str(BASE_DIR), str(BASE_DIR / "core"), str(BASE_DIR / "strategies"), "/home/opc/system1-reflexive"]:
    if p not in sys.path:
        sys.path.insert(0, p)

from engine import System1ContinuousEngine
s1 = System1ContinuousEngine()

from nautilus_trader.backtest import BacktestEngine, BacktestEngineConfig
from nautilus_trader.execution import MakerTakerFeeModel
from nautilus_trader.model import (
    Bar, BarType, Currency, CustomData, DataType, Money, Price, Quantity, Venue, AccountType, OmsType
)
from backtests.run_news_action_15d_backtest import criar_instrumento_perp, extrair_valor_float
from backtests.run_60d_backtest import gerar_cenarios_noticias_60d
from strategies.news_action import NewsActionConfig, NewsActionStrategy

df = pd.read_csv(BASE_DIR / "data" / "backtest_cache" / "BTCUSDT_5m_60dias.csv")
news_items = gerar_cenarios_noticias_60d(df)

# Filtra eventos usando Laya System 1: se for vetoed com BM25 >= 15.0, descarta o evento
filtered_events = []
discarded = []
for ev, desc in news_items:
    res = s1.validate_action(ev.headline)
    is_vetoed = False
    if res.get("vetoed"):
        for mv in res.get("matching_vetos", []):
            if mv.get("bm25_score", 0.0) >= 15.0:
                is_vetoed = True
                discarded.append((ev.headline[:50], mv.get("veto_rule")[:50], mv.get("bm25_score")))
                break
    if not is_vetoed:
        filtered_events.append((ev, desc))

print(f"Total Original: {len(news_items)} | Mantidos: {len(filtered_events)} | Vetados pelo Laya: {len(discarded)}")
for h, v, sc in discarded:
    print(f"  🛡️ VETADO (BM25: {sc:.1f}): '{h}' -> Regra: {v}")

symbol = "BTCUSDT"
preco_medio = float(df["close"].mean())
instrument = criar_instrumento_perp(symbol, preco_medio)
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
        ts_event=ts_ns,
        ts_init=ts_ns,
    ))

custom_events = [CustomData(DataType("CryptoNewsEvent"), ev) for ev, _ in filtered_events]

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

cfg = NewsActionConfig(
    instrument_id=str(instrument.id),
    bar_type=str(bar_type),
    alavancagem=5,
    fracao_banca_por_posicao=0.50,
    modo_stop_take="ATR_DINAMICO",
    stop_loss_pct=0.025,
    take_profit_pct=0.200,
    atr_periodo=14,
    atr_multiplicador_stop=1.8,
    atr_multiplicador_take=10.0,
    atr_multiplicador_trailing=1.5,
    atr_distancia_trailing=1.8,
    min_stop_loss_pct=0.012,
    max_stop_loss_pct=0.025,
    risco_maximo_banca_pct=0.025,
    breakeven_trigger_pct=0.008,
    breakeven_lock_pct=0.001,
    reversal_risk_threshold=0.85,
    reversal_risk_tightening_threshold=0.65,
)
strat = NewsActionStrategy(cfg)
engine.add_strategy(strat)
engine.run()

pos = engine.generate_positions_report()
pnls = [extrair_valor_float(r["realized_pnl"]) for _, r in pos.iterrows()]
total_pnl = sum(pnls)
wins = [p for p in pnls if p > 0]
losses = [p for p in pnls if p < 0]
med_win = sum(wins) / len(wins) if wins else 0.0
med_loss = abs(sum(losses) / len(losses)) if losses else 0.0
pf = sum(wins) / abs(sum(losses)) if losses else 99.0

print(f"\n=======================================================")
print(f"RESULTADO 60 DIAS COM FILTRO DE VETO LAYA ATIVO:")
print(f"=======================================================")
print(f"PnL Total:        ${total_pnl:+.2f} USDT ({total_pnl/10.0:+.2f}%)")
print(f"Taxa de Acerto:   {len(wins)}/{len(pnls)} ({len(wins)/len(pnls)*100:.1f}%)")
print(f"Profit Factor:    {pf:.2f}")
print(f"Média Ganho:      ${med_win:+.2f} USDT")
print(f"Média Perda:      ${-med_loss:.2f} USDT")
print(f"Assimetria:       1 Loss equivale a {med_loss/med_win:.2f} Wins")
print(f"Trades Detalhes:  {len(wins)} vitórias, {len(losses)} derrotas")
for i, p in enumerate(pnls):
    print(f"  Trade #{i+1:02d}: ${p:>+6.2f} USDT")
